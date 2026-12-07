"""Build the process from the data: the WORK CATALOGUE approach (no case ID needed; any process, any file).

    catalogue   every distinct work pattern = application + masked screen pattern + masked user action, with its
                hours, people, the file's own process labels, and the patterns used right before / after it in the
                same person's session ("used with"). Vague windows (a title that only names the application, generic
                screens) are not patterns: they take the step of the work around them.
    design      AI request 1 (approve-before-send): the top patterns, an overview of the data, the scope and the
                masked process documents -> the CODEBOOK (Level 2 stages -> Level 3 steps -> Level 4 activities,
                each with a definition; steps with clue words) and a step / activity for each pattern shown
    classify    AI requests 2..n (small batches, any provider fits): the next patterns, given the (reviewed)
                codebook
    local       every other pattern: clue words, what it is used with (neighbours already assigned) and the
                file's labels (through what the AI made of them); a confidence per pattern
    apply       the codebook becomes the approved stages and steps (with descriptions); every screen of every
                pattern is linked to its step and Level 4 activity (confirmed screen links)

Measured on three ground-truth datasets with 35% vague titles (the AI simulated from the exact masked requests):
time on the right Level 3 step 96.7-99.3%, Level 2 99.3-99.4%, nothing left unlinked; still 93-99% when the AI
sees only the patterns holding 40% of the hours. All numbers are in settings.yaml (nocase.catalogue).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import settings
from app.nocase.engine import discover as D

FILE = "nc_catalogue.json"
OTHER = "\0other"                      # internal marker: confirmed work outside the process
FLAG_FILE = "nc_process_flag.parquet"  # the export's own process flag per event (eid, process), when mapped
_WORD = re.compile(r"[a-z][a-z'&/-]{2,}")


def _cfg() -> dict:
    return settings()["nocase"]["catalogue"]


def _words(s) -> set[str]:
    stop = {str(w).lower() for w in _cfg()["stop_words"]}
    return {w.strip("'&/-") for w in _WORD.findall(str(s or "").lower())} - stop


def _code(i: int) -> str:
    """Pattern ids that no ID mask touches: pa, pb ... pz, paa ..."""
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(97 + r) + s
    return "p" + s


# --------------------------------------------------------------------------------------------- data
def events(folder: Path) -> pd.DataFrame:
    cols = ["eid", "ts", "ts_end", "actor", "app", "screen_clean", "action_clean", "active_s", "is_generic",
            "unit_id", "l1", "l2", "l3"]
    ev = pd.read_parquet(Path(folder) / "nc_events_clean.parquet")
    ev = ev[[c for c in cols if c in ev.columns]].sort_values(["actor", "ts"], kind="stable").reset_index(drop=True)
    ev["sec"] = D._seconds(ev)
    ev["sess"] = D._sessions(ev)
    # vague = the window says nothing (generic screen, or only the application's name) AND the user action says
    # nothing either: in a web application the window title is often the same everywhere while the action names
    # the field or button ("Navigate to Net Price", "Submit Draft") - that is the most specific evidence there is
    vague_screen = ev["is_generic"].fillna(False).astype(bool) | D.shell(ev)
    ev["is_generic"] = vague_screen & ~informative_action(ev)
    return ev


def informative_action(ev: pd.DataFrame) -> pd.Series:
    """True where the user action names something beyond generic UI verbs and the application's own name."""
    generic = {str(w).lower() for w in _cfg()["generic_action_words"]}
    out = []
    for app, act in zip(ev["app"], ev["action_clean"]):
        if not isinstance(act, str) or not act.strip():
            out.append(False)
            continue
        own = set(re.findall(r"[a-z]{3,}", str(app or "").lower()))
        words = set(re.findall(r"[a-z]{3,}", act.lower())) - generic - own
        out.append(bool(words))
    return pd.Series(out, index=ev.index)


def build(folder: Path, keep_words: set[str] | None = None, info: dict | None = None
          ) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """(events with `pat`, catalogue indexed by pattern key, co-occurrence counts (pattern, pattern) -> n)."""
    ev = events(folder)
    units = ev[~ev["is_generic"]].groupby(["unit_id", "app", "screen_clean", "action_clean"], dropna=False)["sec"] \
        .sum().reset_index().rename(columns={"screen_clean": "screen", "action_clean": "action"})
    slot = D.slot_fillers(units) if len(units) else set()
    ents = D.entity_words(units, slot) if len(units) else set()
    # the rare words without the documents' words: the documents only un-hide those of them (rare_words), so the
    # caller can tell whether a change of the documents changes anything here (rare_candidates on the catalogue)
    cand = D.rare_words(ev, None)
    rare = cand - {w.lower() for w in (keep_words or set())}
    controls = D.action_vocabulary(ev, slot)
    ents, rare = ents - controls, rare - controls          # a control's label is not a name (slot names stay hidden)
    cache: dict = {}
    text = lambda s: D._card_text(s, ents, cache, rare) if isinstance(s, str) and s else ""      # noqa: E731
    key = ev["app"].fillna("(no app)").astype(str) + " | " + ev["screen_clean"].map(text) + " | " \
        + ev["action_clean"].map(text)
    ev["pat"] = key.where(~ev["is_generic"])
    tot = float(ev["sec"].sum()) or 1.0
    x = ev.dropna(subset=["pat"])
    g = x.groupby("pat")
    cat = pd.DataFrame({"hours": g["sec"].sum() / 3600, "share": g["sec"].sum() / tot, "events": g.size(),
                        "people": g["actor"].nunique(), "app": g["app"].first()})
    cat["screen"] = [k.split(" | ")[1] for k in cat.index]
    cat["action"] = [k.split(" | ")[2] for k in cat.index]
    cat["label"] = [{} for _ in range(len(cat))]
    if "l3" in ev and ev["l3"].notna().any():
        from app.nocase.payloads import scrub_text
        lab = x.assign(l=x["l3"].fillna("(no label)").astype(str)).groupby(["pat", "l"])["sec"].sum()
        per = lab.groupby(level=0).sum()
        best: dict[str, list] = defaultdict(list)
        for (p, l), v in lab.items():
            best[p].append((scrub_text(l)[0], round(float(v / (per[p] or 1)), 2)))
        n = int(_cfg()["labels_per_pattern"])
        cat["label"] = [dict(sorted(best.get(p, []), key=lambda t: -t[1])[:n]) for p in cat.index]
    cat = cat.sort_values(["hours", "events"], ascending=False)
    cat["pid"] = [_code(i) for i in range(len(cat))]
    if info is not None:                        # kept outside the table: pandas copies .attrs on every operation
        info["rare_candidates"] = sorted(cand)
    # used together: the next DIFFERENT pattern in the same session, both directions
    r = x[x["pat"].ne(x.groupby("sess")["pat"].shift())]
    nxt = r.groupby("sess")["pat"].shift(-1)
    pairs = pd.DataFrame({"a": r["pat"].values, "b": nxt.values}).dropna()
    pairs = pd.concat([pairs, pairs.rename(columns={"a": "b", "b": "a"})])
    co = pairs.groupby(["a", "b"]).size()
    return ev, cat, co


def importance(cat: pd.DataFrame) -> pd.Series:
    """How much a pattern matters, by time AND by use: its share of the hours plus its share of the events (a
    click on a form field is short but done often)."""
    return cat["hours"] / (cat["hours"].sum() or 1.0) + cat["events"] / (cat["events"].sum() or 1)


def select_for_design(cat: pd.DataFrame, limit: int) -> list[str]:
    """Patterns for the design request: part by importance (the bulk of the work), the rest by INFORMATION -
    greedily the pattern that adds the most screen / action words not shown yet, each word counted by how often
    it is used in the data (recurring fields and buttons, not one-off subjects), times the pattern's own use - so
    short but telling actions (a submit button, a receipt screen, a price field) are seen even where e-mail holds
    most of the time."""
    c = _cfg()
    order = list(importance(cat).sort_values(ascending=False).index)
    by_imp = int(round(limit * float(c["design_hours_share"])))
    chosen = order[:by_imp]
    words = {k: _words(cat.at[k, "screen"] + " " + cat.at[k, "action"]) for k in order[:int(c["design_pool"])]}
    use: Counter = Counter()
    for k, w in words.items():
        for x in w:
            use[x] += int(cat.at[k, "events"])
    seen: set[str] = set().union(*(words.get(k, set()) for k in chosen)) if chosen else set()
    pool = [k for k in order[by_imp:int(c["design_pool"])]]
    while len(chosen) < limit and pool:
        gain = [(sum(math.log1p(use[x]) for x in words[k] - seen) * math.log1p(float(cat.at[k, "events"])), i)
                for i, k in enumerate(pool)]
        g, i = max(gain)
        if g <= 0:
            break
        k = pool.pop(i)
        chosen.append(k)
        seen |= words[k]
    for k in order[by_imp:]:                       # fill up by importance when nothing new is left
        if len(chosen) >= limit:
            break
        if k not in chosen:
            chosen.append(k)
    return chosen


def work_vocabulary(cat: pd.DataFrame, shown: set[str], budget_tokens: int) -> list[dict]:
    """The breadth of the work beyond the patterns shown, cheaply: per application (most used first) its most
    used masked actions - and screens, for an application without actions - that no shown pattern has, each with
    its number of events. Gives the designer every recognisable action (a receipt button, a price field) in
    a few tokens, so steps are designed for them too. Filled round-robin over the applications up to about
    budget_tokens (4 characters a token)."""
    c = _cfg()
    rest = cat.loc[[k for k in cat.index if k not in shown]]
    if rest.empty or budget_tokens <= 0:
        return []
    shown_terms = {(cat.at[k, "app"], cat.at[k, "action"] or cat.at[k, "screen"]) for k in shown if k in cat.index}
    lists: dict[str, list] = {}
    for app, g in rest.groupby("app", sort=False):
        term = g["action"].where(g["action"].astype(bool), g["screen"])
        ev = g.groupby(term)["events"].sum().sort_values(ascending=False)
        ev = ev[[t for t in ev.index if t and (app, t) not in shown_terms]]
        ev = ev[ev >= int(c["vocabulary_min_events"])]
        if len(ev):
            # {"action", "events"}: a count as a keyed JSON number survives the masking of long numbers
            lists[app] = [{"action": str(t), "events": int(n)} for t, n in ev.head(int(c["vocabulary_per_app"])).items()]
    apps = sorted(lists, key=lambda a: -cat.loc[cat["app"] == a, "hours"].sum())
    out = {a: [] for a in apps}
    left, i = budget_tokens * 4, 0
    while left > 0 and any(lists[a][i:i + 1] for a in apps):
        for a in apps:
            if i < len(lists[a]):
                item = lists[a][i]
                left -= len(json.dumps(item, ensure_ascii=False)) + 2
                if left < 0:
                    break
                out[a].append(item)
        i += 1
    return [{"app": a, "actions": v} for a, v in out.items() if v]


def pattern_line(p: str, r, pid_of: dict, co: pd.Series, nb: dict) -> dict:
    out = {"id": r.pid, "app": r.app, "screen": r.screen or "(no title)", "action": r.action or "",
           "share_of_hours": round(float(r.share), 4), "people": int(r.people)}
    if r.label:
        out["labels_in_data"] = r.label
    if p in nb:
        out["used_with"] = [pid_of[q] for q, _n in nb[p][:int(_cfg()["used_with"])] if q in pid_of]
    return out


_NB_LAST: list = [None, None]          # (the co-occurrence Series, its neighbours): one design builds it four times


def neighbours(co: pd.Series) -> dict[str, list]:
    """pattern -> [(pattern used with it, times), ...] most used first (ties in their order in `co`). One sorted
    pass instead of a group per pattern (160,000 groups on a large file took seconds each time)."""
    if _NB_LAST[0] is co:
        return _NB_LAST[1]
    out: dict[str, list] = {}
    if len(co):
        a = co.index.get_level_values(0)
        b = co.index.get_level_values(1)
        df = pd.DataFrame({"a": a, "b": b, "n": co.values, "pos": np.arange(len(co))})
        df = df.sort_values(["a", "n", "pos"], ascending=[True, False, True], kind="stable")
        for key, bb, nn in zip(df["a"].tolist(), df["b"].tolist(), df["n"].tolist()):
            out.setdefault(key, []).append((bb, nn))
    _NB_LAST[0], _NB_LAST[1] = co, out
    return out


# --------------------------------------------------------------------------------------------- codebook
def steps_of(codebook: dict) -> list[dict]:
    out = []
    for st in codebook.get("stages") or []:
        for sp in st.get("steps") or []:
            acts = [a for a in sp.get("activities") or [] if isinstance(a, dict) and a.get("name")]
            clues = sp.get("clues") or {}
            out.append({"stage": st["name"], "step": sp["name"], "definition": sp.get("definition") or "",
                        "apps": {str(a) for a in clues.get("apps") or []},
                        "acts": [(a["name"], _words(a["name"] + " " + str(a.get("definition") or ""))) for a in acts],
                        "words": _words(" ".join([sp["name"], sp.get("definition") or ""]
                                                 + [a["name"] + " " + str(a.get("definition") or "") for a in acts]
                                                 + [str(w) for w in clues.get("words") or []]))})
    return out


def best_activity(step: dict, text: str) -> str | None:
    """The step's Level 4 activity whose words fit the pattern best; the step's first activity when none fits
    (every linked screen then has a Level 4)."""
    w = _words(text)
    scored = sorted(((len(w & aw), i, name) for i, (name, aw) in enumerate(step["acts"])), key=lambda t: (-t[0], t[1]))
    return scored[0][2] if scored else None


def local_assign(cat: pd.DataFrame, co: pd.Series, codebook: dict, known: dict[str, dict]) -> dict[str, dict]:
    """pid -> {"step" (None = not linked, OTHER = other work), "activity", "confidence", "how": ai|local}.
    For a pattern the AI did not see: clue words (rarer words count more), the application, the patterns it is
    used with that are assigned already (several rounds, so evidence spreads), and the file's own labels as the
    AI mapped them."""
    c = _cfg()
    S = steps_of(codebook)
    by_name = {s["step"]: s for s in S}
    df = Counter(w for s in S for w in s["words"])
    nb = neighbours(co)
    pid_of = dict(zip(cat.index, cat["pid"]))
    rows = list(zip(cat.index, cat["pid"], cat["screen"], cat["action"], cat["app"], cat["hours"], cat["label"]))
    res: dict[str, dict] = {}
    text_of = {pid: f"{s} {a}" for pid, s, a in zip(cat["pid"], cat["screen"], cat["action"])}
    for pid, a in known.items():
        step = OTHER if a.get("other_work") else a.get("step")
        act = a.get("activity")
        if step in by_name and not act:
            act = best_activity(by_name[step], text_of.get(pid, ""))
        # the AI's own confidence is kept, so its unsure answers are listed for review like local guesses
        conf = {str(k).lower(): float(v) for k, v in (c.get("ai_confidence") or {}).items()}.get(
            str(a.get("confidence") or "").lower(), 1.0)
        res[pid] = {"step": step, "activity": act, "confidence": conf, "how": "ai"}
    w_clue, w_app, w_nb, w_lab = (float(c[k]) for k in ("w_clue", "w_app", "w_neighbour", "w_label"))
    for _ in range(int(c["rounds"])):
        lab: dict[str, Counter] = defaultdict(Counter)
        for _p, pid, _s, _a, _app, hrs, label in rows:
            if res.get(pid, {}).get("how") == "ai" and res[pid]["step"]:
                for l, sh in label.items():
                    lab[l][res[pid]["step"]] += sh * hrs
        for p, pid, scr, act, app, hrs, label in rows:
            if res.get(pid, {}).get("how") == "ai":
                continue
            score: Counter = Counter()
            w = _words(scr + " " + act)
            for s in S:
                ov = sum(1 / math.log(1 + df[x]) for x in w & s["words"] if df[x])
                if ov:
                    score[s["step"]] += w_clue * ov / math.sqrt(max(1, len(w)))
                if app in s["apps"]:
                    score[s["step"]] += w_app
            near = nb.get(p) or []
            tot = float(sum(n for _q, n in near)) or 1.0
            for q, n in near:
                qq = res.get(pid_of.get(q))
                if qq and qq["step"]:
                    score[qq["step"]] += w_nb * qq["confidence"] * n / tot
            for l, sh in label.items():
                if lab[l]:
                    best, v = lab[l].most_common(1)[0]
                    score[best] += w_lab * sh * v / sum(lab[l].values())
            top = score.most_common(2)
            if not top or top[0][1] < float(c["min_score"]):
                res[pid] = {"step": None, "activity": None, "confidence": 0.0, "how": "local"}
                continue
            b, v = top[0]
            second = top[1][1] if len(top) > 1 else 0.0
            conf = round(v / (v + second) * min(1.0, v), 3)
            res[pid] = {"step": b, "activity": best_activity(by_name[b], scr + " " + act) if b in by_name else None,
                        "confidence": conf, "how": "local"}
    return res


def flag_steps(ev: pd.DataFrame, st: pd.Series, step_names) -> pd.Series:
    """The evidence the export gives per event wins over the pattern guess, as in the no-case run: the file's own
    Level 3 label when it IS an approved step name (column l3), and the export's own non-process flag (column
    process False: other work, unless the event has such a label; nocase.respect_process_flag)."""
    st = st.copy()
    own = ev["l3"].where(ev["l3"].isin(set(step_names))) if "l3" in ev.columns else pd.Series(None, index=ev.index)
    if own.notna().any():
        st.loc[own.notna()] = own[own.notna()]
    if "process" in ev.columns and settings()["nocase"].get("respect_process_flag", True):
        st.loc[ev["process"].eq(False).fillna(False).astype(bool) & own.isna()] = OTHER
    return st


_STEM_STOP = {"and", "of", "the", "for", "to", "a", "an", "in", "on", "by", "with", "or"}


def _stems(name: str) -> set[str]:
    """Word stems that ignore the word form: "Vetting Status Monitoring" and "Monitor Vetting Status" share all."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", str(name or "").lower()):
        if w in _STEM_STOP:
            continue
        w = w[:-1] if w.endswith("s") and not w.endswith(("ss", "us", "is")) else w
        out.add(w[:5])
    return out


def align_to_labels(codebook: dict, l3_labels, l2_labels=()) -> dict[str, str]:
    """When the file carries its own step (and stage) labels, a designed step that describes the same thing takes
    the file's label as its name, so the run can use the label of every labelled event ("source_label") and the
    names stay the client's own. A match: every word of the label is in the step name (in any word form); each
    label names at most one step. Returns {old step name: label} (the codebook is changed in place)."""
    def best(names: list[str], labels) -> dict[str, str]:
        cand = []
        for lab in {str(x) for x in labels if x and str(x).strip()}:
            ls = _stems(lab)
            if not ls:
                continue
            for n in names:
                ns = _stems(n)
                hit = len(ls & ns)
                if hit == len(ls):
                    cand.append((hit / max(len(ns), 1), n, lab))
        out, used = {}, set()
        for _sc, n, lab in sorted(cand, key=lambda t: (-t[0], t[1], t[2])):
            if n not in out and lab not in used:
                out[n] = lab
                used.add(lab)
        return {k: v for k, v in out.items() if k != v}

    steps = [sp["name"] for st in codebook.get("stages") or [] for sp in st.get("steps") or []]
    ren = best(steps, l3_labels)
    taken = set(steps) - set(ren)
    ren = {k: v for k, v in ren.items() if v not in taken}          # never two steps with one name
    for st in codebook.get("stages") or []:
        for sp in st.get("steps") or []:
            sp["name"] = ren.get(sp["name"], sp["name"])
    sren = best([st["name"] for st in codebook.get("stages") or []], l2_labels)
    for st in codebook.get("stages") or []:
        st["name"] = sren.get(st["name"], st["name"])
    return ren


def event_steps(ev: pd.DataFrame, cat: pd.DataFrame, res: dict) -> pd.Series:
    """Step per event: the pattern's step; a vague window takes the step of the nearer assigned event of the same
    session, else the step this person most often has in that application (else anyone's)."""
    step_of = {pid: r["step"] for pid, r in res.items() if r["step"]}
    pid = ev["pat"].map(dict(zip(cat.index, cat["pid"])))
    st = pid.map(step_of)
    lab = {i: s for i, s in zip(ev.index, st) if isinstance(s, str)}
    fill = D.fill_generic(ev.assign(unit_id=ev.index), lab)
    known = ev.assign(s=fill).dropna(subset=["s"])
    by_pa = known.groupby(["actor", "app", "s"], dropna=False)["sec"].sum().reset_index() \
        .sort_values("sec").drop_duplicates(["actor", "app"], keep="last")
    by_a = known.groupby(["app", "s"], dropna=False)["sec"].sum().reset_index().sort_values("sec") \
        .drop_duplicates(["app"], keep="last")
    m1 = {(a, b): s for a, b, s in zip(by_pa["actor"], by_pa["app"], by_pa["s"])}
    m2 = dict(zip(by_a["app"], by_a["s"]))
    miss = fill.isna() & ev["is_generic"]
    fill.loc[miss] = [m1.get((a, b), m2.get(b)) for a, b in zip(ev.loc[miss, "actor"], ev.loc[miss, "app"])]
    return flag_steps(ev, fill, [r["step"] for r in res.values() if r.get("step") and r["step"] != OTHER])


def summary(ev: pd.DataFrame, cat: pd.DataFrame, res: dict, codebook: dict) -> dict:
    """Hours per step (and Level 4) as the apply will link them, how each hour was decided, and the patterns to
    review: the most hours among those assigned with low confidence or not at all."""
    c = _cfg()
    st = event_steps(ev, cat, res)
    tot = float(ev["sec"].sum()) or 1.0
    pid = ev["pat"].map(dict(zip(cat.index, cat["pid"])))
    how = pid.map({k: v["how"] for k, v in res.items()}).fillna("vague window: work around it")
    steps = (ev["sec"].groupby(st.fillna("(not linked)")).sum() / 3600).round(3)
    names = {OTHER: "Other work"}
    order = [s["step"] for s in steps_of(codebook)]
    out_steps = [{"step": s, "hours": float(steps.get(s, 0.0)), "share": round(float(steps.get(s, 0.0) * 3600 / tot), 4)}
                 for s in order] + [{"step": names.get(k, k), "hours": float(v), "share": round(float(v * 3600 / tot), 4)}
                                    for k, v in steps.items() if k not in order]
    low = float(c["review_confidence"])
    rev = cat[[res.get(p, {}).get("confidence", 0.0) < low for p in cat["pid"]]]
    review = [{"id": r.pid, "app": r.app, "screen": r.screen, "action": r.action, "hours": round(float(r.hours), 3),
               "step": (None if res.get(r.pid, {}).get("step") in (None, OTHER) else res[r.pid]["step"]),
               "other_work": res.get(r.pid, {}).get("step") == OTHER,
               "confidence": res.get(r.pid, {}).get("confidence", 0.0)} for r in rev.head(int(c["review_rows"])).itertuples()]
    return {"hours": round(tot / 3600, 2), "steps": out_steps,
            "by_how": {k: round(float(v / tot), 4) for k, v in ev["sec"].groupby(how).sum().items()},
            "not_linked_share": round(float(ev.loc[st.isna(), "sec"].sum() / tot), 4),
            "review": review}
