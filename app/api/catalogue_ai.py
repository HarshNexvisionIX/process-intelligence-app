"""AI tasks of the work-catalogue approach (engine/catalogue.py), both approve-before-send:

    nc_design_process     the top work patterns + overview + scope + masked documents -> the codebook (Level 2 stages
                          -> Level 3 steps -> Level 4 activities, with definitions and clue words) and a step /
                          activity for every pattern shown
    nc_classify_patterns  the next patterns in small batches, given the (reviewed) codebook

Requests are filled up to nocase.catalogue.design_tokens / classify_tokens (estimated), so each one fits even a
small provider; a busy provider is retried by ai_client. The AI never sees rows, people, dates or IDs.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings

DESIGN, CLASSIFY = "nc_design_process", "nc_classify_patterns"
FILE = "nc_catalogue_ai.json"
CONF = ("high", "medium", "low")

SYS_DESIGN = """You are a process analyst. You receive the most used WORK PATTERNS of desktop activity data (one
pattern = application + screen title pattern + user action; names, e-mails, IDs and rare words are masked as <name>,
<org>, <email>, <id>, <number>, ...), an overview of the whole data, how the rows were scoped and, when there are
any, the masked process documents. Design the process and classify the patterns shown.
1. "codebook": {"stages": [...]} - the Level 2 stages in business order; each {"name", "definition", "steps": [...]}
   with its Level 3 steps in business order; each step {"name" (verb + object), "definition", "clues": {"apps":
   [...] (application names exactly as in the patterns), "words": [...]} (screen / action words that identify it), "activities": [...]} with 2-6 Level 4
   activities {"name", "definition"}. Definitions: at most 15 words. When the data overview lists the file's own
   labels (labels_level2_in_data, labels_level3_in_data), use those exact labels as the names of the stages and
   steps they describe; else use the documents' stage and step names where they fit the patterns. E-mail, spreadsheet and document work IS process work when it is how the process
   is done (sending, chasing, approving, tracking, recording). Aim: "aim".
2. "patterns": one entry for EVERY pattern shown: {"id", "step" (exact codebook step name) or null, "activity"
   (exact Level 4 name of that step) or null, "other_work": true only when the pattern is clearly not this process,
   "confidence": "high"|"medium"|"low"}. "used_with" lists patterns used right before / after it by the same
   person (evidence of the same or a neighbouring step); "labels_in_data" are the file's own process labels; if
   "scope" says the rows were already filtered to the process, almost every pattern belongs to it.
   "work_vocabulary" lists more actions per application (with their number of events) that are not shown as
   patterns: design steps and activities that cover them too (they are classified later); do not return them.
Return ONE JSON object {"codebook": {...}, "patterns": [...]}. No other text."""

SYS_CLASSIFY = """You are a process analyst. You receive the CODEBOOK of a process (Level 2 stages, Level 3 steps
with definitions and clue words, Level 4 activities) and a batch of WORK PATTERNS from desktop activity data
(application + masked screen title pattern + user action). For EVERY pattern return {"id", "step" (exact codebook
step name) or null, "activity" (exact Level 4 name of that step) or null, "other_work": true only when it is clearly
not this process, "confidence": "high"|"medium"|"low"}. "used_with" lists patterns used right before / after it by
the same person; "labels_in_data" are the file's own process labels; e-mail and spreadsheet work IS process work
when it is how the process is done. Do not change the codebook. Return ONE JSON object {"patterns": [...]}."""


def _cfg() -> dict:
    return settings()["nocase"]["catalogue"]


def _tokens(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False)) // 4


def token_cap(task: str) -> int:
    """The token budget of one request of `task`: the configured design_tokens / classify_tokens, but never more
    than the SMALLEST usable provider of the task's route can take (its context or tokens per minute, minus the
    answer, x ai.request_share). A provider that is rate-limited or down hands over to the next one, so the
    request must fit every one of them (e.g. Gemini 429 -> Cerebras with an 8,192-token context)."""
    from app.core import ai_client as ac
    budget = int(_cfg()["design_tokens" if task == DESIGN else "classify_tokens"])
    known = ac.providers()
    sizes = []
    for name in ac.route(task):
        pr = known.get(name)
        if pr and ac.usable(pr)[0]:
            sizes += [int(x) for x in (pr.get("context_tokens"), (pr.get("limits") or {}).get("tpm")) if x]
    if sizes:
        room = int((min(sizes) - int(settings()["ai"]["max_output_tokens"])) * float(settings()["ai"]["request_share"]))
        budget = min(budget, max(int(_cfg()["min_request_tokens"]), room))
    return budget


def design_payload(cat, co, overview: dict, scope: str, documents: str, process: str) -> dict:
    """The design request, filled with patterns and the work vocabulary, then measured as it will be sent and
    shrunk until it fits token_cap (the parts are estimated one by one, which can undercount)."""
    cap = token_cap(DESIGN)
    fill = cap
    for _ in range(6):
        body = _design_body(cat, co, overview, scope, documents, process, fill)
        over = _tokens(messages(DESIGN, body)) - cap
        if over <= 0 or not body["patterns"]:
            return body
        fill -= over + int(0.05 * cap)
    return body


def _design_body(cat, co, overview: dict, scope: str, documents: str, process: str, fill: int) -> dict:
    from app.nocase.engine.catalogue import neighbours, pattern_line
    c = _cfg()
    pid_of = dict(zip(cat.index, cat["pid"]))
    nb = neighbours(co)
    body = {"process": process, "scope": scope, "aim": str(c["aim"]), "data_overview": overview,
            "documents": documents[:int(c["design_doc_chars"])], "patterns": []}
    from app.nocase.engine.catalogue import select_for_design, work_vocabulary
    vocab = min(int(c["design_vocabulary_tokens"]), fill // 5)
    budget = fill - vocab - _tokens(body) - _tokens(SYS_DESIGN)
    shown: list[str] = []
    for p in select_for_design(cat, int(c["design_max_patterns"])):
        line = pattern_line(p, cat.loc[p], pid_of, co, nb)
        if _tokens(line) > budget and body["patterns"]:
            break
        budget -= _tokens(line)
        body["patterns"].append(line)
        shown.append(p)
    voc = work_vocabulary(cat, set(shown), vocab + max(budget, 0))
    if voc:
        body["work_vocabulary"] = voc
    return body


def classify_payloads(cat, co, codebook: dict, skip: set[str]) -> list[dict]:
    """Batches of the next patterns (most important first: share of hours + share of events) until
    classify_coverage of that importance or classify_max_patterns, each batch filled up to classify_tokens."""
    from app.nocase.engine.catalogue import neighbours, pattern_line
    c = _cfg()
    pid_of = dict(zip(cat.index, cat["pid"]))
    nb = neighbours(co)
    from app.nocase.engine.catalogue import importance
    imp = importance(cat).sort_values(ascending=False)
    cum = (imp.cumsum() / (imp.sum() or 1.0)).shift(fill_value=0)
    keep = cum[cum < float(c["classify_coverage"])].index
    todo = cat.loc[keep]
    todo = todo[~todo["pid"].isin(skip)].head(int(c["classify_max_patterns"]))
    base = {"codebook": codebook, "patterns": []}
    room = token_cap(CLASSIFY) - _tokens(base) - _tokens(SYS_CLASSIFY)
    out, cur, used = [], [], 0
    for p, r in todo.iterrows():
        line = pattern_line(p, r, pid_of, co, nb)
        t = _tokens(line)
        if cur and (used + t > room or len(cur) >= int(c["classify_batch"])):
            out.append(cur)
            cur, used = [], 0
        cur.append(line)
        used += t
    if cur:
        out.append(cur)
    return [{"codebook": codebook, "patterns": b, "part": f"{i + 1} of {len(out)}"} for i, b in enumerate(out)]


def messages(task: str, body: dict) -> list[dict]:
    sys_text = SYS_DESIGN if task == DESIGN else SYS_CLASSIFY
    return [{"role": "system", "content": sys_text},
            {"role": "user", "content": json.dumps(body, ensure_ascii=False)}]


def _as_sent(values) -> dict[str, list[str]]:
    """Each value as the AI saw it (every request is masked before it is sent: scrub_messages) -> the real values.
    The AI can only echo the masked form ("Exion (exion.<org>.co.in)"), so an answer is matched on that form and
    mapped back to the real value, which the local steps need."""
    from app.nocase.payloads import scrub_text
    out: dict[str, list[str]] = {}
    for v in values:
        out.setdefault(scrub_text(str(v))[0], []).append(str(v))
    return out


def _real(value, known: set[str], sent: dict[str, list[str]]) -> list[str] | None:
    """The real value(s) behind an echoed one: itself when known, else the values that mask to it (None: no match)."""
    v = str(value)
    if v in known:
        return [v]
    from app.nocase.payloads import scrub_text
    return sent.get(v) or sent.get(scrub_text(v)[0]) or None


def _step_dicts(codebook: dict) -> dict:
    return {sp["name"]: sp for st in (codebook.get("stages") or []) if isinstance(st, dict)
            for sp in (st.get("steps") or []) if isinstance(sp, dict) and sp.get("name")}


def _check_patterns(rows, ids: set[str], codebook: dict, extend: bool = False) -> list[str]:
    """extend (the design answer only, where the AI writes the codebook itself): a pattern that names a Level 4
    activity its own step does not list yet adds it to that step (up to max_activities), instead of failing the
    whole answer over a name the AI forgot to repeat in the codebook. Approved codebooks are never extended."""
    from app.nocase.engine.catalogue import steps_of
    if extend and isinstance(rows, list):
        cap, steps = int(_cfg()["max_activities"]), _step_dicts(codebook)
        for r in rows:
            if not isinstance(r, dict) or r.get("other_work") is True or r.get("activity") in (None, ""):
                continue
            sp = steps.get(r.get("step"))
            if sp is None:
                continue
            acts = sp.setdefault("activities", [])
            if not isinstance(acts, list):
                continue
            names = {a.get("name") for a in acts if isinstance(a, dict)}
            if str(r["activity"]) not in names:
                if len(acts) < cap:
                    acts.append({"name": str(r["activity"])})
                else:
                    r["activity"] = None          # the step is full: the pattern stays on the step, no activity
    acts = {s["step"]: {a for a, _w in s["acts"]} for s in steps_of(codebook)}
    sent_steps = _as_sent(acts)
    sent_acts = {k: _as_sent(v) for k, v in acts.items()}
    if not isinstance(rows, list):
        return ['"patterns" must be a list']
    errs, seen = [], set()
    for r in rows:
        if not isinstance(r, dict) or r.get("id") not in ids:
            errs.append(f"unknown pattern id {r.get('id') if isinstance(r, dict) else r!r}")
            continue
        seen.add(r["id"])
        if r.get("other_work") is True:
            continue
        real = _real(r.get("step"), set(acts), sent_steps) if r.get("step") is not None else None
        if real and len(real) == 1:
            r["step"] = real[0]                           # the masked step name the AI echoed -> the real one
        if r.get("step") in acts and r.get("activity") not in (None, ""):
            ra = _real(r["activity"], acts[r["step"]], sent_acts[r["step"]])
            if ra and len(ra) == 1:
                r["activity"] = ra[0]
        if r.get("step") not in acts:
            errs.append(f"{r['id']}: step {r.get('step')!r} is not a codebook step name (or set other_work true)")
        elif r.get("activity") not in (None, "") and r["activity"] not in acts[r["step"]]:
            errs.append(f"{r['id']}: activity {r['activity']!r} is not a Level 4 activity of {r['step']!r}")
        if str(r.get("confidence") or "").lower() not in CONF:
            errs.append(f"{r['id']}: confidence must be high, medium or low")
    missing = sorted(ids - seen)
    if missing:
        errs.append("these patterns are missing: " + ", ".join(missing[:30]))
    return errs


def check_codebook(cb) -> list[str]:
    c = _cfg()
    if not isinstance(cb, dict) or not isinstance(cb.get("stages"), list) or not cb["stages"]:
        return ['"codebook" must be {"stages": [...]} with at least one stage']
    errs, names = [], []
    for st in cb["stages"]:
        if not isinstance(st, dict) or not str(st.get("name") or "").strip():
            errs.append("every stage needs a name")
            continue
        steps = st.get("steps")
        if not isinstance(steps, list) or not steps:
            errs.append(f"stage {st['name']!r} needs at least one step")
            continue
        for sp in steps:
            if not isinstance(sp, dict) or not str(sp.get("name") or "").strip():
                errs.append(f"every step of {st['name']!r} needs a name")
                continue
            names.append(sp["name"])
            acts = sp.get("activities") or []
            if not isinstance(acts, list) or len(acts) > int(c["max_activities"]):
                errs.append(f"step {sp['name']!r}: at most {c['max_activities']} Level 4 activities")
            an = [a.get("name") for a in acts if isinstance(a, dict)]
            if len(an) != len(set(an)) or not all(isinstance(a, str) and a.strip() for a in an):
                errs.append(f"step {sp['name']!r}: activity names must be unique and not empty")
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        errs.append("step names must be unique: " + ", ".join(dup))
    if len(names) > int(c["max_steps"]):
        errs.append(f"at most {c['max_steps']} steps in all")
    return errs


def check_design(data, body: dict) -> list[str]:
    if not isinstance(data, dict):
        return ['the answer must be one JSON object {"codebook": {...}, "patterns": [...]}']
    errs = check_codebook(data.get("codebook"))
    if errs:
        return errs[:20]
    # clue applications must be applications of the data (a system named in the documents, e.g. "SAP Cloud", is
    # matched to nothing): only then can the patterns the AI did not see be placed by their application
    apps = {str(p.get("app")) for p in body["patterns"]} | {str(v.get("app")) for v in body.get("work_vocabulary") or []}
    sent = _as_sent(apps)
    bad = []
    for st in data["codebook"]["stages"]:
        for sp in st.get("steps") or []:
            clues = sp.get("clues") if isinstance(sp, dict) else None
            if not isinstance(clues, dict) or not isinstance(clues.get("apps"), list):
                continue
            real = []
            for a in clues["apps"]:
                r = _real(a, apps, sent)
                if r is None:
                    bad.append(str(a))
                else:
                    real += [x for x in r if x not in real]
            clues["apps"] = real                          # masked names the AI echoed -> the real application names
    if bad:
        errs.append("clues.apps must be application names exactly as in the patterns (" + ", ".join(sorted(sent))
                    + "); not: " + ", ".join(sorted(set(bad))))
    return (errs + _check_patterns(data.get("patterns"), {p["id"] for p in body["patterns"]}, data["codebook"],
                                   extend=True))[:20]


def check_classify(data, body: dict) -> list[str]:
    if not isinstance(data, dict):
        return ['the answer must be one JSON object {"patterns": [...]}']
    return _check_patterns(data.get("patterns"), {p["id"] for p in body["patterns"]}, body["codebook"])[:20]


def retry_messages(task: str, body: dict, previous: str, problems: list[str]) -> list[dict]:
    """The same request again with the rules the answer broke. The retry must fit the same provider limits as the
    first request (a batch is filled close to them): the earlier answer goes along only as far as the request's
    own token budget (design_tokens / classify_tokens) leaves room for it, else it is left out and the AI answers
    again from the request and the list of problems."""
    base = messages(task, body)
    note = ("Your answer broke these rules:\n- " + "\n- ".join(problems[:20])
            + "\nReturn the whole corrected JSON object only.")
    budget = token_cap(task)
    room = (budget - _tokens(base) - _tokens(note)) * 4                   # characters left for the earlier answer
    if room >= int(_cfg().get("retry_min_previous_chars", 2000)):
        return base + [{"role": "assistant", "content": str(previous)[:room]}, {"role": "user", "content": note}]
    return base + [{"role": "user", "content": "An earlier answer to this request was rejected. " + note}]


# --------------------------------------------------------------------------------------------- storage
def load(folder: Path) -> dict:
    p = Path(folder) / FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(folder: Path, doc: dict) -> dict:
    (Path(folder) / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def now() -> str:
    return datetime.now(timezone.utc).isoformat()
