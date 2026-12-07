"""Process work and non-process work of an analysis: ONE definition, used by Data Insights and the AI readout.

    no case ID  an event is process work when the analysis linked it to an approved step of the process; the
                rest is non-process, with its reason: confirmed other work, general mailbox / spreadsheet time
                (nothing on screen names a step), or not linked to a step yet
    case ID     an event is process work when its activity is linked to an approved (documented) step on Review
                steps; without approved steps, when it is in the confirmed intended flow; the rest is non-process
                (not linked to a documented step / outside the intended flow)

Nothing here is tied to one process or one export: it reads only what the analysis itself decided. When the
analysis has not decided yet (no run, nothing approved, no confirmed flow) the split is not available and every
page shows all events, saying why.
"""
from __future__ import annotations

from pathlib import Path

from app.core.db import sql_literal

SCOPES = ("all", "process", "non_process")
REASON_OTHER, REASON_GENERAL, REASON_OPEN = ("Confirmed other work", "General mailbox / spreadsheet time",
                                             "Not linked to a step yet")
REASON_NOT_LINKED, REASON_OUT_OF_FLOW = "Not linked to a documented step", "Outside the intended flow"


def case_process_activities(job: dict, activities: list[str]) -> tuple[set[str] | None, str]:
    """Case ID: the activities that are process work, and the basis; (None, why) when nothing decides it yet."""
    from app.core import case_steps
    process = job.get("process")
    if not process:
        return None, "the analysis has no process yet (Business context)"
    if case_steps.approved_steps(process):
        linked = {r["activity"] for r in case_steps.links(process, activities) if r["step"]}
        return linked, "activities linked to an approved step on Review steps"
    rows = (case_steps.load_flow(process) or {}).get("rows") or []
    if rows:
        return {r["step"] for r in rows if r.get("in_flow", True)}, "steps in the confirmed intended flow"
    return None, "no approved steps and no confirmed intended flow yet (Review steps)"


def split_sql(folder: Path, job: dict, cols: set[str], activity_col: str = "activity") -> dict:
    """SQL for the split over the analysis' event file (`cols` = its columns):
    {available, reason, basis, process: <bool SQL>, why: <SQL of the non-process reason>}."""
    if job.get("mode") == "nocase":
        if "step" not in cols:
            return {"available": False, "reason": "Run the analysis first: it decides which events belong to the "
                                                  "process steps."}
        status = "step_status" if "step_status" in cols else "NULL"
        return {"available": True, "basis": "events linked to an approved step of the process",
                "process": "(step IS NOT NULL AND CAST(step AS VARCHAR) <> '')",
                "why": f"""CASE WHEN {status} = 'other_work' THEN {sql_literal(REASON_OTHER)}
                               WHEN {status} = 'general' THEN {sql_literal(REASON_GENERAL)}
                               ELSE {sql_literal(REASON_OPEN)} END"""}
    import duckdb
    path = folder / "events.parquet"
    if not path.exists() or activity_col not in cols:
        return {"available": False, "reason": "Convert the data first (Import data)."}
    con = duckdb.connect()
    acts = [r[0] for r in con.execute(f"SELECT DISTINCT CAST({activity_col} AS VARCHAR) FROM "
                                      f"read_parquet({sql_literal(path.as_posix())}) WHERE {activity_col} IS NOT NULL")
            .fetchall()]
    con.close()
    keep, basis = case_process_activities(job, acts)
    if keep is None:
        return {"available": False, "reason": f"Not available: {basis}."}
    listed = ", ".join(sql_literal(a) for a in sorted(keep)) or "NULL"
    why = REASON_NOT_LINKED if "linked" in basis else REASON_OUT_OF_FLOW
    return {"available": True, "basis": basis,
            "process": f"(CAST({activity_col} AS VARCHAR) IN ({listed}))", "why": sql_literal(why)}
