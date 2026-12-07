"""Process Map data for the Studio UI: case flows (case IDs) and navigation flows (rows without a case ID).

Same output shape as the Studio screens expect (nodes, edges, boundaries, variants, cases, sessions). Works on the
`ev` view that studio.py builds, so it follows THIS app's mapping, hours and process split for any process.
"""
from __future__ import annotations

import re
from collections import defaultdict

import pandas as pd

# generic work verbs, not one process's words: used only for the "Inferred business stage" navigation view
STAGE_RULES = [
    ("Intake / Request", r"\b(intake|request\w*|inbox|incoming|enquir\w*|inquir\w*|new)\b"),
    ("Validate / Review", r"\b(validat\w*|check\w*|review\w*|verif\w*|reconcil\w*|match\w*|audit\w*)\b"),
    ("Create / Update", r"\b(create\w*|edit\w*|update\w*|entry|register\w*|draft\w*|enter\w*|maintain\w*)\b"),
    ("Approve / Decision", r"\b(approv\w*|authori[sz]\w*|reject\w*|sign.?off|decision)\b"),
    ("Send / Close", r"\b(send|sent|dispatch\w*|issue\w*|confirm\w*|close\w*|finish\w*|submit\w*|release\w*)\b"),
]
CASE_VIEWS = ("level1", "level2", "level3", "level3 + activity", "activity")
NAV_VIEWS = ("heuristic business stage", "application", "application + activity")


def semantic_stage(text) -> str:
    val = "" if text is None else str(text)
    for label, rx in STAGE_RULES:
        if re.search(rx, val, flags=re.I):
            return label
    return "Other / Unclassified"


def case_stage(ev: pd.DataFrame, granularity: str) -> pd.Series:
    """The business hierarchy at exactly the chosen depth; a missing level is an explicit Unknown, never the activity."""
    acts = ev["activity"].fillna("Unknown activity").astype(str)
    if granularity == "activity":
        return acts
    detailed = granularity == "level3 + activity"
    which = "level3" if detailed else granularity
    levels = {"level1": ["l1"], "level2": ["l1", "l2"], "level3": ["l1", "l2", "l3"]}.get(which)
    if not levels:
        raise ValueError("Unsupported case map detail.")
    parts = []
    for i, col in enumerate(levels, 1):
        v = ev[col].astype("string").str.strip().fillna("")
        parts.append(v.mask(v.eq(""), f"Unknown Level {i}"))
    names = parts[0]
    for p in parts[1:]:
        names = names.str.cat(p, sep=" / ")
    if detailed:
        names = names + " · " + acts
    return names.astype(str)


def _edges(seq: pd.DataFrame, group: str) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["source", "target", "count", "median_wait_minutes"])
    if seq.empty:
        return empty
    pg, ps, pt = seq[group].shift(), seq["stage"].shift(), seq["ts"].shift()
    keep = seq[group].eq(pg) & seq["stage"].ne(ps)
    t = seq.loc[keep, [group, "stage", "ts"]].copy()
    if t.empty:
        return empty
    t["source"] = ps.loc[keep].astype(str).values
    t["target"] = t["stage"].astype(str)
    t["wait_minutes"] = ((t["ts"] - pt.loc[keep]).dt.total_seconds().clip(lower=0) / 60).to_numpy()
    return (t.groupby(["source", "target"], as_index=False)
             .agg(count=("stage", "size"), median_wait_minutes=("wait_minutes", "median"))
             .sort_values("count", ascending=False))


def case_discovery(ev: pd.DataFrame, granularity: str, intended_order: list[str] | None = None,
                   intended_meta: dict | None = None) -> dict:
    # the events the case engine analyses (as the previous pages): a case ID, an activity and a realistic time;
    # exact duplicates (same case, activity, time, person, application, stage) counted once
    keep = ev["case_id"].notna() & (ev["analysable"].fillna(False).astype(bool) if "analysable" in ev.columns else True)
    o = (ev.loc[keep].sort_values(["case_id", "ts", "ord"], kind="stable")
         .drop_duplicates(subset=["case_id", "activity", "ts", "person", "app", "l1", "l2", "l3"]).copy())
    if o.empty:
        return {"nodes": [], "edges": [], "boundaries": [], "variants": [], "cases": [], "summary": _case_summary(None)}
    o["stage"] = case_stage(o, granularity)
    edges = _edges(o, "case_id")
    g = o.groupby("case_id", sort=False)
    first, last = g.head(1), g.tail(1)
    entries = first.groupby("stage", as_index=False).size().rename(columns={"size": "count", "stage": "target"})
    entries["source"], entries["type"] = "__PL_START__", "start"
    exits = last.groupby("stage", as_index=False).size().rename(columns={"size": "count", "stage": "source"})
    exits["target"], exits["type"] = "__PL_END__", "end"
    bounds = pd.concat([entries[["source", "target", "count", "type"]], exits[["source", "target", "count", "type"]]],
                       ignore_index=True)
    o["secs"] = o["hours"] * 3600
    nodes = (o.groupby("stage", as_index=False)
              .agg(events=("stage", "size"), hours=("hours", "sum"), cases=("case_id", "nunique"),
                   median_event_seconds=("secs", "median"))
              .sort_values("events", ascending=False))
    apps = defaultdict(list)
    for r in (o.groupby(["stage", "app"], as_index=False).agg(hours=("hours", "sum"), events=("app", "size"))
               .sort_values(["stage", "hours", "events"], ascending=[True, False, False]).itertuples(index=False)):
        apps[str(r.stage)].append({"application": str(r.app), "hours": round(float(r.hours), 4), "events": int(r.events)})
    acts = defaultdict(list)
    for r in (o.groupby(["stage", "activity"], as_index=False).agg(hours=("hours", "sum"), events=("activity", "size"))
               .sort_values(["stage", "hours", "events"], ascending=[True, False, False]).itertuples(index=False)):
        if len(acts[str(r.stage)]) < 40:
            acts[str(r.stage)].append({"activity": str(r.activity), "hours": round(float(r.hours), 4), "events": int(r.events)})
    cases = g.agg(first_event=("ts", "min"), last_event=("ts", "max"), events=("activity", "size"),
                  distinct_steps=("stage", "nunique"), participants=("person", "nunique"),
                  work_hours=("hours", "sum")).reset_index()
    cases["elapsed_hours"] = (cases["last_event"] - cases["first_event"]).dt.total_seconds().clip(lower=0) / 3600
    prev = g["person"].shift()
    moved = prev.notna() & o["person"].ne(prev)
    cases["handoffs"] = cases["case_id"].map(moved.groupby(o["case_id"]).sum()).fillna(0).astype(int)
    # a new visit to a step after another step is a revisit; back-to-back repeats are one visit
    # a visit: a stage entered from another stage (back-to-back events of one stage are one visit). At activity level
    # every event row is its own visit, as in the case engine (its import already merged duplicate events), so a
    # repeated activity is a repeat / rework, the same variants as the previous pages
    change = (pd.Series(True, index=o.index) if granularity == "activity" else o["stage"].ne(g["stage"].shift()))
    visits = o.loc[change].groupby(["case_id", "stage"]).size().sub(1).clip(lower=0)
    cases["repeat_visits"] = cases["case_id"].map(visits.groupby(level=0).sum()).fillna(0).astype(int)
    paths = o.loc[change].groupby("case_id", sort=False)["stage"].agg(lambda v: " → ".join(v.astype(str)))
    total = max(1, len(paths))
    variants = paths.value_counts().head(15).rename_axis("path").reset_index(name="cases")
    variants["share_pct"] = (100 * variants["cases"] / total).round(1)
    node_recs = _records(nodes, 60)
    for n in node_recs:
        n["applications"] = apps.get(str(n["stage"]), [])
        n["activities"] = acts.get(str(n["stage"]), [])
    intended = intended_flow(o.loc[change, ["case_id", "stage"]], node_recs, intended_order, intended_meta,
                             (intended_meta or {}).get("parent_order"), granularity)
    return {"intended": intended, "nodes": node_recs, "edges": _records(edges, 150), "boundaries": _records(bounds, 120),
            "variants": _records(variants, 12),
            "cases": _records(cases.sort_values("elapsed_hours", ascending=False), 30),
            "summary": _case_summary(cases)}


def typical_order(visits: pd.DataFrame) -> list[str]:
    """A proposed intended order from the data itself: each stage at the median of its first relative position in
    the cases (0 = first visit, 1 = last), ties by how many cases visit it. Only a proposal: the user approves it."""
    v = visits.copy()
    v["pos"] = v.groupby("case_id", sort=False).cumcount()
    n = v.groupby("case_id", sort=False)["pos"].transform("max").replace(0, 1)
    v["rel"] = v["pos"] / n
    first = v.groupby(["case_id", "stage"], sort=False)["rel"].min().reset_index()
    stats = first.groupby("stage").agg(med=("rel", "median"), cases=("case_id", "nunique")).reset_index()
    stats = stats.sort_values(["med", "cases", "stage"], ascending=[True, False, True])
    return [str(x) for x in stats["stage"]]


def parent_of(name: str, granularity: str) -> str | None:
    """The node one level up: "L1 / L2 / L3" -> "L1 / L2" (level3), "L1 / L2 / L3 · click" -> "L1 / L2 / L3"."""
    if granularity == "level3 + activity":
        return name.split(" · ", 1)[0]
    if granularity in ("level2", "level3") and " / " in name:
        return name.rsplit(" / ", 1)[0]
    return None


def intended_flow(visits: pd.DataFrame, nodes: list[dict], saved: list[str] | None, meta: dict | None,
                  parent_order: list[str] | None = None, granularity: str | None = None) -> dict:
    """The intended order of the stages (approved by the user, else proposed from the data) and how many cases
    follow it: a case follows it when it never goes back to an earlier stage of the order. With `parent_order` (the
    approved order one level up), the nodes are grouped by it: at Level 3 the steps follow the approved stage order
    and only their order inside each stage comes from the Level 3 approval or the data."""
    present = [str(n["stage"]) for n in nodes]
    source = "approved" if saved or (meta or {}).get("by") else "data"
    order = [s for s in (saved or []) if s in present] if saved else typical_order(visits)
    order += [s for s in typical_order(visits) if s not in order and s in present]      # new stages go last
    if parent_order and granularity:
        prank = {p: i for i, p in enumerate(parent_order)}
        pos = {s: i for i, s in enumerate(order)}
        order = sorted(order, key=lambda s: (prank.get(parent_of(s, granularity), len(prank)), pos[s]))
    rank = {s: i for i, s in enumerate(order)}
    v = visits.assign(r=visits["stage"].map(rank))
    back = (v["r"] < v.groupby("case_id", sort=False)["r"].shift()).groupby(v["case_id"], sort=False).any()
    total = int(len(back))
    spine = list(zip(order, order[1:]))
    nxt = v.assign(nr=v.groupby("case_id", sort=False)["stage"].shift(-1)).dropna(subset=["nr"])
    pair = nxt.groupby(["stage", "nr"]).size()
    return {"order": order, "source": source, "by": (meta or {}).get("by"), "at": (meta or {}).get("at"),
            "grouped_by_parent": bool(parent_order), "derived_from": (meta or {}).get("derived_from"),
            "cases": total, "following_cases": int(total - back.sum()),
            "following_pct": round(100 * (total - back.sum()) / total, 1) if total else 0.0,
            "spine": [{"source": a, "target": b, "observed": int(pair.get((a, b), 0))} for a, b in spine]}


def _case_summary(cases) -> dict:
    if cases is None or cases.empty:
        return {"count": 0, "median_elapsed_hours": 0, "mean_handoffs": 0, "repeat_case_pct": 0,
                "median_work_hours": 0, "total_handoffs": 0}
    return {"count": int(len(cases)), "median_elapsed_hours": _f(cases["elapsed_hours"].median()),
            "mean_handoffs": _f(cases["handoffs"].mean()), "repeat_case_pct": _f(100 * cases["repeat_visits"].gt(0).mean()),
            "median_work_hours": _f(cases["work_hours"].median()), "total_handoffs": int(cases["handoffs"].sum())}


def navigation_discovery(ev: pd.DataFrame, gap_minutes: int, view: str) -> dict:
    """Rows without a case ID, cut into per-person sessions (new day or a gap over `gap_minutes`). No case is inferred."""
    s = ev.loc[ev["case_id"].isna()].sort_values(["person", "ts", "ord"], kind="stable").copy()
    empty = {"nodes": [], "edges": [], "summary": {"sessions": 0, "median_session_minutes": 0,
                                                   "median_events_per_session": 0, "no_case_events": int(len(s))}}
    if s.empty:
        return empty
    last = s.groupby("person")["ts"].shift()
    new_day = s["day"].ne(s.groupby("person")["day"].shift())
    new = last.isna() | new_day | (s["ts"] - last).dt.total_seconds().gt(gap_minutes * 60)
    s["session_id"] = s["person"].astype(str) + "::" + new.groupby(s["person"]).cumsum().astype(str)
    if view == "application":
        s["stage"] = s["app"].astype(str)
    elif view == "application + activity":
        s["stage"] = s["app"].astype(str) + " · " + s["activity"].astype(str)
    elif view == "heuristic business stage":
        txt = (s["activity"].fillna("") + " " + s["title"].fillna("")).astype(str)
        u = txt.drop_duplicates()                       # once per distinct text, not per event
        s["stage"] = txt.map(dict(zip(u, map(semantic_stage, u))))
    else:
        raise ValueError("Invalid navigation view.")
    edges = _edges(s, "session_id")
    nodes = (s.groupby("stage", as_index=False)
              .agg(events=("stage", "size"), hours=("hours", "sum"), sessions=("session_id", "nunique"))
              .sort_values("events", ascending=False))
    st = s.groupby("session_id", as_index=False).agg(start=("ts", "min"), end=("ts", "max"), events=("stage", "size"))
    st["elapsed_minutes"] = (st["end"] - st["start"]).dt.total_seconds() / 60
    return {"nodes": _records(nodes, 60), "edges": _records(edges, 150),
            "summary": {"sessions": int(len(st)), "median_session_minutes": _f(st["elapsed_minutes"].median()),
                        "median_events_per_session": _f(st["events"].median()), "no_case_events": int(len(s))}}


def _f(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if v != v else round(v, 4)


def _records(df: pd.DataFrame, limit: int) -> list[dict]:
    out = []
    for rec in df.head(limit).to_dict("records"):
        for k, v in rec.items():
            if isinstance(v, pd.Timestamp):
                rec[k] = v.isoformat()
            elif isinstance(v, float):
                rec[k] = None if v != v else round(v, 4)
            elif hasattr(v, "item"):
                rec[k] = v.item()
        out.append(rec)
    return out
