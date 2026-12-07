"""AI readout = ProcessLens's "AI Analyst": the seven-section transformation readout, with ProcessLens's exact JSON.

    summary    the ProcessLens aggregate summary (ai_summary.safe_ai_payload, schema_version 1.1) of this analysis.
    evidence   ProcessLens's transformation context built from it (ai_summary.build_transformation_context): schema
               processlens-transformation-readout-v1, scope, evidence_catalog E01-E11 (id, topic, observed_fact,
               limitation), case_stage_summary, no_case_navigation_categories, rules. Without a case ID this app adds
               its own evidence in the same format (E12 ...: hours by approved step, work not linked to a step, steps
               not seen, transitions, back-and-forth, run-time variation, repetitive activities) and
               no_case_step_summary (the approved steps, measured).
    request    ProcessLens's system prompt and user line, then the context as compact JSON, exactly as ProcessLens
               sends it to Gemini. One AI request (task nc_readout) through the approval gate (ai_packages.py):
               prepared, shown as JSON with its SHA-256, sent only after a named reviewer approves it.
    answer     ProcessLens's TransformationReadoutResult keys: headline, transformation_objective, executive_message,
               findings, risks, interventions, orchestrator_role, agents, outcomes, decisions. Checked as ProcessLens
               checks it (every finding, risk and intervention cites one evidence_id of the catalog; sizes bounded)
               plus this app's rule that the free text contains no numbers (ProcessLens's prompt asks the same).
               One small retry with the problems, then the reason is shown.
The readout is saved as readout.json in the job folder, with the fingerprint, provider and model.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

TASK = "nc_readout"
FILE = "readout.json"
BOUNDS = {"findings": (2, 4), "risks": (1, 3), "interventions": (2, 5), "agents": (1, 3), "outcomes": (2, 3),
          "decisions": (1, 3)}

# ProcessLens v2.8 services/ai.py TRANSFORMATION_SYSTEM, unchanged ...
TRANSFORMATION_SYSTEM = """You are a senior operations transformation analyst authoring a SEVEN-SLIDE
business readout, using only a small reviewed, anonymous aggregate evidence catalog.
The required storyline is (1) Transformation objective and scope, (2) Where work is concentrated,
(3) As-Is business process (will be drawn from measured case stage flows),
(4) Where effort and handoffs concentrate, (5) Five targeted interventions,
(6) To-Be agent orchestration, (7) Outcomes and scale path.
Return concise structured JSON, not slide layouts or counts. The deterministic app adds visuals,
actual metrics and case transitions to the slide templates.
Create 3-4 findings, 2-3 risks, 3-5 specific interventions, three agent roles,
three outcomes, and three implementation decisions. Each finding, risk and intervention
MUST cite exactly one evidence_id present in evidence_catalog, without inventing other IDs.
The same evidence may be used for different insights, but avoid repetitive recommendations.
Propose potential causes and solutions as HYPOTHESES; do not assert an unobserved root cause.
You may suggest conditional workflow/orchestration agents but cannot claim the source
has an actual orchestrator, approval policies, system integrations, or SLA targets.
Make recommendations specific to the available signals, explaining the validation gate
and a measurable KPI. If case coverage is low, prioritize correlation/measurement.
No invented numbers, percentages, business systems, brand names, staffing, savings, SLAs,
costs, case meanings or customer identities. A number in the text must be copied exactly from
the observed_fact of the evidence you cite; never compute or invent a number.
No-case user sessions are navigation only, NOT business transaction sequences.
For agents, each list of actions must have only two short, concrete actions; always
include human approval for consequential decisions. Three outcomes should cover
cycle time/control, productivity/throughput, and measured scale/adoption, with baseline
measurement and pilot validation. Keep each field to one short sentence, enough for a
board-ready graphical readout. Never imply effort hours are recoverable savings.
Return valid complete JSON. Do not include markdown."""

# Added: the readout must be specific to THIS process. ProcessLens's generic catalog alone produced readouts that
# read the same for every dataset ("streamline processes", "Email client dominates").
SPECIFIC_RULES = """WRITE FOR THE BUSINESS OWNER OF THIS PROCESS, NOT A GENERIC READOUT:
- Every finding, risk and intervention names the specific step, activity or application it is about, using the
  exact names in the evidence catalog, and says what it means for the work (where the time goes, what slows the
  cases, what is repeated, what is at risk).
- Prefer the evidence about the process itself (hours, effort and time per step, activities, paths, waits, rework,
  applications used for the process) over data-coverage facts; at most ONE finding may be about data coverage or
  data quality, and only if it changes how the readout can be used.
- An intervention says WHAT changes, WHERE (which step / activity / application) and for WHOM, in plain words
  that a non-technical manager can act on; the KPI is measurable from this kind of data.
- The headline and executive_message state the main point about this process in one sentence each, naming it.
- Never use filler such as "streamline", "leverage", "enhance efficiency", "various", "a range of",
  "optimize processes", "plays a key role"."""

# ... and the TransformationReadoutResult schema, which ProcessLens passes to Gemini as response_schema. Other
# providers have no response_schema, so it is written out here.
OUTPUT_SCHEMA = """Return ONE JSON object with exactly these keys (TransformationReadoutResult):
{"headline": "...", "transformation_objective": "...", "executive_message": "...",
 "findings": [{"headline": "...", "interpretation": "...", "evidence_id": "E02"}],
 "risks": [{"headline": "...", "interpretation": "...", "evidence_id": "E08"}],
 "interventions": [{"title": "...", "evidence_id": "E05", "proposed_cause": "...", "proposed_change": "...",
                    "kpi_to_test": "...", "validation_gate": "...", "priority": "High|Medium|Low"}],
 "orchestrator_role": "...",
 "agents": [{"title": "...", "role": "...", "actions": ["...", "..."], "human_control": "..."}],
 "outcomes": [{"title": "...", "target_direction": "...", "kpi": "...", "how_to_measure": "...", "scale_gate": "..."}],
 "decisions": ["..."]}
Numbers in text only when copied from the cited evidence's observed_fact (the application also shows it)."""

SYSTEM = TRANSFORMATION_SYSTEM + "\n\n" + SPECIFIC_RULES + "\n\n" + OUTPUT_SCHEMA
USER_LINE = "Use this evidence catalog to write a concise seven-slide transformation readout:"   # ProcessLens


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(folder: Path, name: str, default=None):
    p = folder / name
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except ValueError:
        return default


def _pct(x) -> str:
    return f"{100 * float(x or 0):.0f}%"


def _dur(sec) -> str:
    from app.core.fmt import duration
    return duration(float(sec or 0) / 3600.0)


def _extra(folder: Path, job: dict) -> list[dict]:
    """This app's evidence that ProcessLens has no equivalent for (no case ID), in the catalog's format. Each fact
    names the real steps, applications and activities with their numbers, so a finding can say WHERE and HOW MUCH
    (the generic E01-E11 alone made every readout read the same)."""
    if job.get("mode") != "nocase":
        return _extra_case(folder)
    m = _load(folder, "nc_measures.json", {}) or {}
    flow = _load(folder, "nc_flow.json", {}) or {}
    ins = {s["step"]: s for s in (_load(folder, "nc_inside_step.json", {}) or {}).get("steps", [])}
    out = []
    steps = sorted([s for s in m.get("steps", []) if s.get("step") != "Unassigned"], key=lambda s: -float(s.get("hours") or 0))
    proc = sum(float(s.get("hours") or 0) for s in steps) or 0.0
    if steps:
        out.append({"topic": "Hours by approved process step",
                    "observed_fact": "; ".join(f"{s['step']}: {float(s.get('hours') or 0):,.1f}h"
                                               + (f" ({_pct(float(s.get('hours') or 0) / proc)} of process hours)" if proc else "")
                                               for s in steps[:6]),
                    "limitation": "Steps come from the approved process; screens are linked to them by approved rules."})

        def app_part(s):
            ta = [a for a in s.get("top_apps") or [] if a.get("app")]
            h = float(s.get("hours") or 0)
            return (f", mostly in {ta[0]['app']} ({_pct(float(ta[0].get('hours') or 0) / h)})" if ta and h else "")
        out.append({"topic": "Effort per step: people, runs and time per run",
                    "observed_fact": "; ".join(f"{s['step']}: {int(s.get('actors') or 0)} people, {int(s.get('runs') or 0):,} runs, "
                                               f"median {_dur(s.get('median_run_s'))} per run{app_part(s)}" for s in steps[:5]),
                    "limitation": "A run is one person's continuous work on the step; time is recorded or estimated active time."})
        inside = []
        for s in steps[:4]:
            ts = sorted((ins.get(s["step"]) or {}).get("time_split") or [], key=lambda x: -float(x.get("share") or 0))
            if ts:
                t = ts[0]
                inside.append(f"{s['step']}: {t['activity']} takes {_pct(t.get('share'))} of its time"
                              + (f" ({t['work_type']} work)" if t.get("work_type") else ""))
        if inside:
            out.append({"topic": "Where the time goes inside the biggest steps", "observed_fact": "; ".join(inside),
                        "limitation": "Activities inside a step are grouped from screens and clicks; names are proposals."})
    mx = m.get("matrix_step_app") or {}
    try:
        rows, cols, cells = mx.get("rows") or [], mx.get("columns") or [], mx.get("cells") or []
        by_app: dict[str, float] = {}
        other: dict[str, float] = {}
        for r, line in zip(rows, cells):
            for c, v in zip(cols, line):
                (other if r == "Unassigned" else by_app)[c] = (other if r == "Unassigned" else by_app).get(c, 0.0) + float(v or 0)
        top = sorted(by_app.items(), key=lambda kv: -kv[1])[:5]
        if top and proc:
            out.append({"topic": "Applications used for the process work",
                        "observed_fact": "; ".join(f"{a}: {h:,.1f}h ({_pct(h / proc)} of process hours)" for a, h in top if h > 0),
                        "limitation": "Hours of events linked to an approved step, by the application they were recorded in."})
        oth = sorted(other.items(), key=lambda kv: -kv[1])[:5]
        tot_o = sum(other.values())
        if oth and tot_o:
            out.append({"topic": "Work not linked to a process step, by application",
                        "observed_fact": "; ".join(f"{a}: {h:,.1f}h" for a, h in oth if h > 0),
                        "limitation": "Other work or screens not linked yet; it is not part of the process measures."})
    except (TypeError, ValueError):
        pass
    o = m.get("overall") or {}
    if o.get("unassigned_share") is not None:
        out.append({"topic": "Work not linked to a step yet",
                    "observed_fact": f"{_pct(o.get('unassigned_share'))} of hours "
                                     f"({float(o.get('unassigned_hours') or 0):,.1f}h)",
                    "limitation": "Includes other work and screens not reviewed yet; shrinks as rules are accepted."})
    missing = [x.get("step") if isinstance(x, dict) else x for x in flow.get("missing", [])]
    if missing:
        out.append({"topic": "Approved steps not seen in the data", "observed_fact": ", ".join(missing),
                    "limitation": "They may happen outside the recorded applications, or no rule links their "
                                  "screens yet."})
    kept = sorted([e for e in flow.get("edges", []) if e.get("kept")], key=lambda e: -int(e.get("count") or 0))
    if kept:
        out.append({"topic": "Step transitions seen across people and weeks",
                    "observed_fact": "; ".join(f"{e['src']} -> {e['dst']}: {int(e.get('count') or 0):,} times"
                                               for e in kept[:6]),
                    "limitation": "Order of work inside one person's working episode, not a case hand-off."})
    bf = sorted([s for s in ins.values() if s.get("back_and_forth_share")],
                key=lambda s: -float(s.get("back_and_forth_share") or 0))
    if bf:
        out.append({"topic": "Back-and-forth between activities inside a step",
                    "observed_fact": "; ".join(f"{s['step']}: {_pct(s['back_and_forth_share'])} of {int(s.get('runs') or 0):,} runs"
                                               for s in bf[:4]),
                    "limitation": "Switching between two activities may be normal checking, not rework."})
    sw = sorted([s for s in steps if float(s.get("switches_per_run") or 0) > 0], key=lambda s: -float(s.get("switches_per_run") or 0))
    if sw:
        out.append({"topic": "Application switching inside a step run",
                    "observed_fact": "; ".join(f"{s['step']}: {float(s['switches_per_run']):.1f} application switches per run"
                                               for s in sw[:4]),
                    "limitation": "Switching shows navigation between applications, not proven duplicate work."})
    var = sorted([s for s in ins.values() if (s.get("variation") or {}).get("flagged")],
                 key=lambda s: -float((s.get("variation") or {}).get("cv") or 0))
    if var:
        def spread(s):
            by = sorted(float(v) for v in ((s.get("variation") or {}).get("median_run_s_by_actor") or {}).values() if v is not None)
            return (f"{s['step']}: median run per person from {_dur(by[0])} to {_dur(by[-1])}" if len(by) >= 2
                    else s["step"])
        out.append({"topic": "Steps whose run time differs most between people",
                    "observed_fact": "; ".join(spread(s) for s in var[:3]),
                    "limitation": "Can reflect different case mixes; check with the SME before acting."})
    rep = [(s["step"], a["activity"]) for s in ins.values() for a in s.get("automation_candidates") or []]
    if rep:
        out.append({"topic": "Repetitive activities (same activity in most runs)",
                    "observed_fact": "; ".join(f"{a} in {s}" for s, a in rep[:6]),
                    "limitation": "Repetition is a signal for standardisation or automation, not proof."})
    return out


def _hours(h) -> str:
    from app.core.fmt import duration
    return duration(float(h or 0))


def _extra_case(folder: Path) -> list[dict]:
    """Case ID: the mined facts (mining.json) in the catalog's format, with the real activity names: case
    duration, the main path, the slowest hand-overs, rework, the busiest activities and the people hand-offs."""
    mi = _load(folder, "mining.json", {}) or {}

    def data(k):
        x = mi.get(k) or {}
        return (x.get("data") or {}) if x.get("available", True) else {}
    out = []
    k = data("kpis")
    if k.get("cases"):
        out.append({"topic": "Case duration (first to last event)",
                    "observed_fact": f"{int(k['cases']):,} cases; median {_hours(k.get('median_h'))}, slowest 10% over "
                                     f"{_hours(k.get('p90_h'))}; median {float(k.get('events_per_case_median') or 0):g} events per case",
                    "limitation": "Elapsed calendar time, including waiting; not hands-on work time."})
    v = data("variants")
    vs = v.get("variants") or []
    if vs:
        top = vs[0]
        out.append({"topic": "Most common path through the process",
                    "observed_fact": f"{_pct(top.get('share'))} of cases follow: " + " -> ".join(map(str, top.get("path") or []))
                                     + f"; {int(v.get('total_variants') or len(vs)):,} different paths, the top 10 cover "
                                       f"{_pct(v.get('coverage_top10'))} of cases",
                    "limitation": "Paths are the observed order of activities in each case."})
    mp = data("map")
    nodes = [n for n in mp.get("nodes") or [] if not str(n.get("activity", "")).startswith(("▶", "■"))]
    if nodes:
        tot = int(mp.get("cases") or k.get("cases") or 0)
        busy = sorted(nodes, key=lambda n: -int(n.get("cases") or 0))[:6]
        out.append({"topic": "Activities done in most cases",
                    "observed_fact": "; ".join(f"{n['activity']}: {int(n.get('cases') or 0):,} cases"
                                               + (f" ({_pct(int(n.get('cases') or 0) / tot)})" if tot else "") for n in busy),
                    "limitation": "Counts cases with the activity at least once."})
        rare = sorted([n for n in nodes if tot and int(n.get("cases") or 0) / tot < 0.2], key=lambda n: -int(n.get("cases") or 0))[:4]
        if rare:
            out.append({"topic": "Activities only some cases need",
                        "observed_fact": "; ".join(f"{n['activity']}: {_pct(int(n.get('cases') or 0) / tot)} of cases" for n in rare),
                        "limitation": "Optional or exception handling; the reason is not in the data."})
    b = data("bottlenecks")
    tr = [t for t in b.get("transitions") or [] if not t.get("low_support")]
    if tr:
        out.append({"topic": "Longest waits between two activities",
                    "observed_fact": "; ".join(f"{t['src']} -> {t['dst']}: median {_hours(t.get('median_wait_h'))} wait in "
                                               f"{int(t.get('cases') or 0):,} cases" for t in tr[:4]),
                    "limitation": "Waiting time between recorded events; the cause (queue, customer, batch) is not recorded."})
    acts = [a for a in b.get("activities") or [] if not a.get("low_support")] if isinstance(b.get("activities"), list) else []
    if acts:
        out.append({"topic": "Activities that take the longest to process",
                    "observed_fact": "; ".join(f"{a.get('activity')}: median {_hours(a.get('median_processing_h'))}" for a in acts[:4]),
                    "limitation": "Start to end time of the activity as recorded."})
    r = data("rework")
    rw = [a for a in r.get("activities") or [] if not a.get("low_support")]
    if rw:
        out.append({"topic": "Activities repeated in the same case (rework)",
                    "observed_fact": "; ".join(f"{a['activity']}: repeated in {int(a.get('cases') or 0):,} cases "
                                               f"({_pct(a.get('share'))})" for a in rw[:4]),
                    "limitation": "Repetition may be correction or a normal second check."})
    pp = [x for x in r.get("ping_pong") or [] if not x.get("low_support")]
    if pp:
        out.append({"topic": "Back-and-forth between two activities",
                    "observed_fact": "; ".join(f"{x['a']} <-> {x['b']}: {int(x.get('cases') or 0):,} cases" for x in pp[:3]),
                    "limitation": "A loop between two activities; may be clarification or correction."})
    rs = data("resources")
    if rs.get("total_handovers"):
        out.append({"topic": "Hand-offs between people",
                    "observed_fact": f"{int(rs['total_handovers']):,} hand-offs between {int(rs.get('total_resources') or 0)} people "
                                     f"in {int(k.get('cases') or 0):,} cases",
                    "limitation": "A hand-off is a change of person between two consecutive events of a case."})
    return out


def evidence(folder: Path, job: dict, apply_edits: bool = True) -> dict:
    """ProcessLens's transformation context for this analysis (+ this app's extra evidence). No raw data."""
    from app.api import ai_summary
    payload = ai_summary.safe_ai_payload(folder, job)
    ctx = ai_summary.build_transformation_context(payload, _extra(folder, job))
    # a fact whose numbers are all zero ("0.0 process hours; 0.0 non-process hours" when nothing was classified)
    # says nothing about the process and only invites a generic finding
    def _empty(e):
        nums = re.findall(r"\d+(?:\.\d+)?", str(e.get("observed_fact", "")).replace(",", ""))
        return bool(nums) and all(float(x) == 0 for x in nums)
    ctx["evidence_catalog"] = [e for e in ctx["evidence_catalog"] if not _empty(e)]
    steps = []
    if job.get("mode") == "nocase":
        try:                                  # names allowed in the answer (step and stage names may hold digits)
            from app.nocase import library as packs
            pack = packs.load_pack(job.get("process")) or {}
            steps = [{"step": sp.get("name"), "stage": st.get("name")} for st in pack.get("stages") or []
                     for sp in st.get("steps") or [] if sp.get("name")]
        except (ValueError, OSError):
            steps = []
    if apply_edits:                           # the reviewer's hand edits of this JSON (app/api/ai_edits.py)
        from app.api import ai_edits
        edited = ai_edits.apply(folder, ai_edits.key("readout"), ctx)
        if edited is not ctx and isinstance(edited.get("evidence_catalog"), list):
            ctx = edited
    return {"context": ctx, "evidence_catalog": ctx["evidence_catalog"], "summary_payload": payload,
            "steps_in_business_order": steps, "mode": "no case ID" if job.get("mode") == "nocase" else "case ID"}


def messages(folder: Path, job: dict) -> list[dict]:
    """Exactly what ProcessLens sends: the system instruction, then its user line + the context as compact JSON."""
    from app.api import ai_summary
    ev = evidence(folder, job)
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": USER_LINE + "\n" + ai_summary.to_json(ev["context"])}]


def retry_messages(ev: dict, previous: str, problems: list[str]) -> list[dict]:
    """A small retry: the rules, the valid IDs, the previous answer and what to fix (not the whole evidence again),
    so it stays within the providers' per-minute token limits."""
    ids = "\n".join(f"{e['id']} | {e['topic']}" for e in ev["evidence_catalog"])
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "Valid evidence IDs (id | topic):\n" + ids
                                        + "\n\nYour previous answer:\n" + str(previous)[:12000]
                                        + "\n\nIt broke these rules:\n- " + "\n- ".join(problems[:15])
                                        + "\nReturn the whole corrected JSON object only; keep what was right."}]


_ALLOWED = re.compile(r"\b(?:E\d{2}|Level\s?[1-5]|L[1-5]|S/4\s?HANA|Q[1-4]|24/7|B2B|P2P|O2C|R2R)\b", re.I)


def _names(ev: dict) -> list[str]:
    out = [s["step"] for s in ev.get("steps_in_business_order", [])] + \
          [s["stage"] for s in ev.get("steps_in_business_order", []) if s.get("stage")]
    for e in ev["evidence_catalog"]:
        out += re.split(r"[;:,]| -> ", str(e.get("topic", "")))
    return sorted({x.strip() for x in out if x and x.strip()}, key=len, reverse=True)


# Fields that describe how to test or roll out a change, not what the data shows: plan sizes allowed there.
PLAN_FIELDS = {"validation_gate", "kpi_to_test", "how_to_measure", "scale_gate", "target_direction", "actions",
               "human_control", "decisions"}
SOFT = "(wording) "     # a style problem: asked once to fix; never a reason to lose a usable answer

_KEYS = ("headline", "transformation_objective", "executive_message", "findings", "risks", "interventions",
         "orchestrator_role", "agents", "outcomes", "decisions")


def _unwrap(report: dict) -> None:
    """An answer wrapped in one outer key ({"TransformationReadoutResult": {...}}, {"readout": {...}}) is the
    inner object: moved up in place, so the saved answer is the readout itself."""
    if any(k in report for k in _KEYS):
        return
    for v in list(report.values()):
        if isinstance(v, dict) and sum(k in v for k in _KEYS) >= 3:
            report.clear()
            report.update(v)
            return


def check(report, ev: dict) -> list[str]:
    """Problems with an AI answer (empty = usable)."""
    if not isinstance(report, dict):
        return ["the answer is not one JSON object"]
    _unwrap(report)
    problems = []
    ids = {e["id"] for e in ev["evidence_catalog"]}
    for k in ("headline", "transformation_objective", "executive_message", "orchestrator_role"):
        if not str(report.get(k) or "").strip():
            problems.append(f"'{k}' is missing")
    for k, (lo, hi) in BOUNDS.items():
        v = report.get(k)
        if not isinstance(v, list) or len(v) < lo:
            problems.append(f"'{k}' needs at least {lo} item(s)")
        elif len(v) > hi:
            report[k] = v[:hi]
    for k in ("findings", "risks", "interventions"):
        for i, x in enumerate(report.get(k) or []):
            if not isinstance(x, dict) or x.get("evidence_id") not in ids:
                problems.append(f"{k}[{i}] cites an evidence_id that is not in the catalog")
    names = _names(ev)
    allowed = _catalog_numbers(ev)

    def scan(value, path):
        if isinstance(value, dict):
            for kk, vv in value.items():
                if kk != "evidence_id":
                    scan(vv, f"{path}.{kk}")
        elif isinstance(value, list):
            for j, vv in enumerate(value):
                scan(vv, f"{path}[{j}]")
        elif isinstance(value, str):
            t = value
            for n in names:
                t = t.replace(n, " ")
            t = _ALLOWED.sub(" ", t)
            if path.rsplit(".", 1)[-1].split("[")[0] in PLAN_FIELDS:
                # a pilot plan may name its own size or length ("a 2-week pilot", "20 cases"), never a result or
                # a target: a percentage, an amount or a saving still has to come from the evidence
                t = re.sub(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?(?![\d.,])(?!\s*%)(?!\s*(?:percent|pct))", " ", t)
                t = re.sub(r"(?:[$\u20ac\u00a3\u20b9]|\b(?:USD|EUR|GBP|INR)\b)\s*\d", "#", t)
            bad = [x for x in re.findall(r"\d[\d,]*(?:\.\d+)?", t) if _num(x) not in allowed]
            if bad:
                problems.append(f"{path} has the number {bad[0]}, which is not in the evidence catalog: copy numbers "
                                "exactly from the observed_fact of the cited evidence, or leave them out")
    scan({k: v for k, v in report.items()}, "answer")
    return problems[:30]


def _num(x: str) -> str:
    x = x.replace(",", "")
    return x.rstrip("0").rstrip(".") if "." in x else x


def _catalog_numbers(ev: dict) -> set[str]:
    out = set()
    for e in ev["evidence_catalog"]:
        for x in re.findall(r"\d[\d,]*(?:\.\d+)?", f"{e.get('observed_fact', '')} {e.get('topic', '')}"):
            out.add(_num(x))
    return out


def _fact_names(ev: dict) -> list[str]:
    """The step, activity and application names in the catalog facts ("Step A: 4.2h; Step B: ..." -> Step A ...)."""
    out = [s["step"] for s in ev.get("steps_in_business_order", []) if s.get("step")]
    for e in ev["evidence_catalog"]:
        for part in str(e.get("observed_fact", "")).split(";"):
            head = part.split(":")[0]
            for nm in re.split(r" -> | <-> | in ", head):
                nm = nm.strip()
                if len(nm) >= 4 and re.search(r"[A-Za-z]{3}", nm) and not re.match(r"^\d", nm):
                    out.append(nm)
    return sorted({n for n in out}, key=len, reverse=True)


def style_problems(report: dict, ev: dict) -> list[str]:
    """Generic, vague readouts: filler words, and findings that name nothing from this process. Asked once to fix."""
    from app.core.config import settings
    if not isinstance(report, dict):
        return []
    vague = [v.lower() for v in settings()["ai"].get("vague_phrases") or []]
    texts = {"headline": report.get("headline"), "executive_message": report.get("executive_message")}
    for k in ("findings", "risks", "interventions"):
        for i, x in enumerate(report.get(k) or []):
            if isinstance(x, dict):
                for f in ("headline", "interpretation", "title", "proposed_change"):
                    if x.get(f):
                        texts[f"{k}[{i}].{f}"] = x[f]
    errs = []
    for path, t in texts.items():
        low = str(t or "").lower()
        hit = [v for v in vague if re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", low)]
        if hit:
            errs.append(f"{SOFT}{path} is vague (\"{hit[0]}\"): say the concrete work, step or application instead")
    names = [n.lower() for n in _fact_names(ev)]
    if names:
        for k in ("findings", "interventions"):
            for i, x in enumerate(report.get(k) or []):
                if isinstance(x, dict):
                    blob = " ".join(str(x.get(f) or "") for f in ("headline", "interpretation", "title", "proposed_change")).lower()
                    if not any(n in blob for n in names):
                        errs.append(f"{SOFT}{k}[{i}] names no step, activity or application from the evidence: say which one")
    return errs[:12]


def checker(ev: dict):
    """The gateway check: the first answer must also be specific (style_problems); the retry is held to the rules
    of the catalog only, so a usable readout is never thrown away for its wording."""
    calls = {"n": 0}

    def run(report) -> list[str]:
        calls["n"] += 1
        errs = check(report, ev)
        if calls["n"] == 1:
            errs += style_problems(report, ev)
        return errs
    return run


def load(folder: Path) -> dict | None:
    return _load(folder, FILE)


def save(folder: Path, report: dict, answer, fp: str) -> dict:
    doc = {"generated_at": _now(), "provider": answer.provider, "model": answer.model, "fingerprint": fp,
           "report": report}
    (folder / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc
