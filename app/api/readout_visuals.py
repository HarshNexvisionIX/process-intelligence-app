"""The pictures of the AI readout, measured locally (no AI): where the process time goes by Level 3 step, and the
business process map as approved on the Process Map page (stages, their steps in order, the main hand-offs).

Case ID: from the analysed events (Level 1 / 2 / 3 of the file, process work only, in the approved order).
No case ID: from the approved steps of the run (nc_measures.json, nc_flow.json).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

TOP_EDGES = 10


def _load(folder: Path, name: str, default=None):
    p = Path(folder) / name
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except (OSError, ValueError):
        return default


def _stages(steps: list[dict]) -> list[dict]:
    out: list[dict] = []
    for s in steps:
        if not out or out[-1]["name"] != s["stage"]:
            hit = next((x for x in out if x["name"] == s["stage"]), None)
            if hit is None:
                out.append({"name": s["stage"], "hours": 0.0, "steps": []})
            else:                     # a stage seen again later keeps one lane, in first-seen order
                out.append(out.pop(out.index(hit)))
        out[-1]["steps"].append(s)
        out[-1]["hours"] += float(s.get("hours") or 0)
    return out


def case_visuals(frame: pd.DataFrame, intended: dict | None) -> dict:
    """Level 3 steps of the process work in the analysed cases, in the approved order."""
    from app.api.studio_discovery import case_stage
    f = frame[frame["analysable"] & frame["case_id"].notna()]
    if "app_type" in f and f["app_type"].eq("Process").any():
        f = f[f["app_type"].eq("Process")]
    if f.empty:
        return {"steps": [], "stages": [], "edges": [], "basis": "no process work with a case ID"}
    labelled = f["l3"].notna().mean() >= 0.5
    if labelled:
        names = case_stage(f, "level3")
        parts = names.str.split(" / ")
        stage = parts.str[1].fillna("Process")
        step = parts.str[-1]
        key = names
        basis = "Level 3 steps of the file (process work, case ID events)"
    else:
        step = f["activity"].fillna("Unknown activity").astype(str)
        stage = f["l2"].fillna("Process").astype(str)
        key = step
        basis = "activities (the file has no Level 3 labels)"
    d = pd.DataFrame({"case_id": f["case_id"].values, "ts": f["ts"].values, "ord": f["ord"].values,
                      "hours": f["hours"].values, "stage": stage.values, "step": step.values, "key": key.values})
    g = (d.groupby(["key", "stage", "step"], sort=False)
         .agg(hours=("hours", "sum"), cases=("case_id", "nunique"), events=("hours", "size")).reset_index())
    # order: the approved Level 3 order; else where the step usually starts in its cases
    order = [x for x in ((intended or {}).get("order") or [])]
    rank = {k: i for i, k in enumerate(order)}
    first = d.groupby(["case_id", "key"], sort=False)["ts"].min().reset_index()
    first["pos"] = first.groupby("case_id")["ts"].rank(method="first")
    typical = first.groupby("key")["pos"].median()
    g["order"] = [rank.get(k, len(rank) + float(typical.get(k, 999))) for k in g["key"]]
    g = g.sort_values(["order", "hours"], ascending=[True, False])
    steps = [{"stage": r.stage, "step": r.step, "hours": round(float(r.hours), 2), "cases": int(r.cases),
              "events": int(r.events)} for r in g.itertuples()]
    # hand-offs: the next different step in the same case
    d = d.sort_values(["case_id", "ts", "ord"], kind="stable")
    nxt = d["key"].shift(-1)
    same = d["case_id"].eq(d["case_id"].shift(-1)) & d["key"].ne(nxt)
    label = dict(zip(g["key"], g["step"]))
    e = (pd.DataFrame({"src": d.loc[same, "key"], "dst": nxt[same]}).value_counts().head(TOP_EDGES).reset_index())
    edges = [{"from": label.get(a, a), "to": label.get(b, b), "count": int(n)}
             for a, b, n in zip(e["src"], e["dst"], e[e.columns[-1]])] if len(e) else []
    return {"steps": steps, "stages": _stages(steps), "edges": edges, "basis": basis,
            "order_source": "approved order" if order else "typical order in the cases"}


def nocase_visuals(folder: Path) -> dict:
    """The approved steps of the no-case run, in business order, with the hand-offs seen across people and weeks."""
    from app.nocase.engine.measures import UNASSIGNED
    m = _load(folder, "nc_measures.json", {}) or {}
    flow = _load(folder, "nc_flow.json", {}) or {}
    rows = [s for s in m.get("steps") or [] if s.get("step") and s.get("step") != UNASSIGNED]
    if not rows:
        return {"steps": [], "stages": [], "edges": [], "basis": "build the process map first (Process Map page)"}
    order = [x if isinstance(x, str) else x.get("step") for x in (m.get("step_order") or [])]
    rank = {s: i for i, s in enumerate(order)}
    rows.sort(key=lambda s: (rank.get(s["step"], len(rank)), -float(s.get("hours") or 0)))
    steps = [{"stage": s.get("stage") or "Process", "step": s["step"], "hours": round(float(s.get("hours") or 0), 2),
              "cases": None, "events": int(s.get("events") or 0), "people": s.get("actors"),
              "runs": s.get("runs")} for s in rows]
    kept = sorted([e for e in flow.get("edges") or [] if e.get("kept") and e.get("src") != e.get("dst")],
                  key=lambda e: -int(e.get("count") or 0))[:TOP_EDGES]
    edges = [{"from": e["src"], "to": e["dst"], "count": int(e.get("count") or 0)} for e in kept]
    return {"steps": steps, "stages": _stages(steps), "edges": edges,
            "basis": "approved steps of the process (events linked by the approved rules)",
            "order_source": "approved order"}
