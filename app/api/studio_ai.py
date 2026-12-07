"""The AI blocks of the Studio "analysis" object, built from THIS app's approve-before-send AI work.

Nothing here sends anything. It only shows what the existing gateway would send (aggregates, masked) and its
SHA-256, plus a whitelisted chart snapshot for the readout screens. Every send still goes through the app's own
prepare -> approve (with a name) -> generate endpoints (/api/jobs/{id}/ai-map, stage-ai, readout, catalogue).
"""
from __future__ import annotations

from pathlib import Path


def _ready(folder: Path, job: dict) -> tuple[bool, str]:
    nocase = job.get("mode") == "nocase"
    need = "nc_flow.json" if nocase else "mining.json"
    if not (folder / need).exists():
        return False, ("Approve the process steps first (Process Map → AI discovery), then the analysis runs."
                       if nocase else "Fill in Business context in Data & Settings and analyze again: the AI "
                                      "summaries are built from the full analysis.")
    return True, ""


def ai_block(folder: Path, job: dict, context_done: bool) -> dict:
    from app.api import ai_map, ai_packages as aip, ai_summary, readout as ro
    ok, why = _ready(folder, job)
    out = {"ready": ok, "reason": why, "payload": None, "fingerprint": None, "map_options": {}, "transformation": None}
    if not ok:
        return out
    try:
        base = ai_summary.safe_ai_payload(folder, job)
    except Exception as exc:  # noqa: BLE001 - shown, never hidden
        out.update(ready=False, reason=f"The AI summary could not be built: {exc}")
        return out
    out["payload"] = base
    out["fingerprint"] = aip.sent_fingerprint(ai_map.messages(ai_summary.compact_map_payload(base, "compact", "combined")))
    for scope in ai_map.SCOPES:
        for budget in ai_map.BUDGETS:
            p = ai_summary.compact_map_payload(base, budget, scope)
            out["map_options"].setdefault(scope, {})[budget] = {
                "payload": p, "fingerprint": aip.sent_fingerprint(ai_map.messages(p)),
                "approx_input_tokens": ai_summary.estimate_tokens(p)}
    facts = folder / ("nc_facts.json" if job.get("mode") == "nocase" else "facts.json")
    if context_done and facts.exists():
        ev = ro.evidence(folder, job)
        out["transformation"] = {"payload": ev["context"], "fingerprint": aip.sent_fingerprint(ro.messages(folder, job)),
                                 "approx_input_tokens": ai_summary.estimate_tokens(ev["context"])}
    else:
        out["transformation_reason"] = ("Business context is required before the readout." if not context_done else
                                        "The readout is written from the analysis's checked facts: analyze again.")
    return out


def snapshot(analysis: dict, payload: dict | None) -> dict | None:
    """ProcessLens's whitelisted chart inputs (no source labels) for the readout screens."""
    if not payload:
        return None
    p, o, q = payload, analysis.get("overview", {}), analysis.get("quality", {})
    return {
        "overview": {"events": int(p.get("event_count") or 0), "participants": int(p.get("participant_count") or 0),
                     "cases": int(p.get("observed_case_count") or 0),
                     "case_coverage_pct": float(p.get("case_coverage_pct") or 0),
                     "tracked_hours": float(p.get("recorded_or_estimated_hours") or 0),
                     "days": int(o.get("days") or 0), "process_hours": float(o.get("process_hours") or 0),
                     "process_applications": int(o.get("process_applications") or 0),
                     "process_classification_available": bool(o.get("process_classification_available")),
                     "first_date": str(o.get("first_date", ""))[:10], "last_date": str(o.get("last_date", ""))[:10]},
        "quality": {"duration_method": str(q.get("duration_method") or "Unknown")[:70],
                    "duration_hours_are_estimated": bool(q.get("duration_hours_are_estimated")),
                    "invalid_timestamp_rows": int(q.get("invalid_timestamp_rows_dropped") or 0),
                    "unclassified_app_events": int(q.get("unclassified_app_events") or 0)},
        "daily_participants": [{"date": str(x.get("date", ""))[:10], "participants": int(x.get("participants") or 0)}
                               for x in analysis.get("participation", {}).get("daily", [])[:366]],
        "daily_type": [{"date": str(x.get("date", ""))[:10], "type": x.get("app_type"),
                        "hours": max(0, float(x.get("hours") or 0))}
                       for x in analysis.get("applications", {}).get("daily", [])[:1200]
                       if x.get("app_type") in ("Process", "Non-process", "Unclassified")],
        "app_types": [{"type": x.get("type"), "events": int(x.get("events") or 0), "hours": max(0, float(x.get("hours") or 0))}
                      for x in p.get("application_type_totals", []) if x.get("type") in ("Process", "Non-process", "Unclassified")],
        "app_classes": [{"label": str(x.get("app_class", "Other application"))[:38],
                         "hours": max(0, float(x.get("hours") or 0)), "events": int(x.get("events") or 0)}
                        for x in p.get("application_class_totals", [])[:12]],
        "title_categories": [{"label": str(x.get("category", "Other / Unknown"))[:36], "events": int(x.get("events") or 0)}
                             for x in p.get("title_categories", [])[:25]],
        "case_flow": p.get("case_flow", {}), "navigation": p.get("no_case_navigation", {}),
        "operational_signals": {k: int((p.get("operational_signals") or {}).get(k) or 0)
                                for k in ("application_switches", "clipboard_keyword_matches")},
    }


def candidates(snap: dict | None) -> list[dict]:
    """ProcessLens's deterministic investigation suggestions, only when the telemetry shows the signal."""
    if not snap:
        return []
    out, o = [], snap["overview"]
    cov = o["case_coverage_pct"]
    if o["events"] > 0 and cov < 90:
        out.append({"title": "Improve case reference capture", "priority": "Validate first",
                    "evidence": f"{cov:.1f}% of events carry a case ID ({100 - cov:.1f}% without one).",
                    "approach": "Trace case-ID capture across the source systems and set a correlation rule.",
                    "benefit": "More complete traceability and stronger process measurements.",
                    "gate": "SME + data owner: check case-ID completeness and join accuracy."})
    classes = {x["label"]: x["hours"] for x in snap["app_classes"]}
    es = classes.get("Email client", 0) + classes.get("Spreadsheet", 0)
    if es > 0 and o["tracked_hours"] > 0:
        out.append({"title": "Assess intake and validation workflow", "priority": "Investigate",
                    "evidence": f"Email + spreadsheet: {es:.1f} attributed hours ({100 * es / o['tracked_hours']:.0f}% of total).",
                    "approach": "Sample common request types; test structured intake and validation rules.",
                    "benefit": "Potentially less manual re-entry and clearer exception handling.",
                    "gate": "SME: confirm what work is genuinely repetitive and in scope."})
    cm = (snap.get("case_flow") or {}).get("case_metrics", {}) or {}
    rework, hand = float(cm.get("cases_with_revisits_pct") or 0), float(cm.get("mean_handoffs") or 0)
    if o["cases"] > 0 and (rework > 0 or hand > 0):
        out.append({"title": "Review handoffs and repeated stages", "priority": "Investigate",
                    "evidence": f"{rework:.1f}% cases revisit a stage; {hand:.1f} mean participant changes per case.",
                    "approach": "Validate repeat paths, ownership, rules and approval exceptions before automating.",
                    "benefit": "Potentially smoother case routing and fewer unnecessary checks.",
                    "gate": "Process owner: classify legitimate loops vs avoidable repeats."})
    swaps = snap["operational_signals"]["application_switches"]
    if swaps and len(out) < 3:
        out.append({"title": "Investigate cross-application journeys", "priority": "Investigate",
                    "evidence": f"{swaps:,} same-day application changes recorded.",
                    "approach": "Observe journeys and test integrations only for proven duplicate steps.",
                    "benefit": "Possible reduction in repeated navigation or duplicate input.",
                    "gate": "Shadow users: verify causes and measure baseline handling time."})
    if not out:
        out.append({"title": "Confirm process definition and data scope", "priority": "Validate first",
                    "evidence": f"{o['events']:,} analyzed events; {o['cases']:,} identified case IDs.",
                    "approach": "Agree intended start/end activities, population and source completeness.",
                    "benefit": "A stronger basis for selecting measurable automation pilots.",
                    "gate": "Process owner: validate system coverage and definitions."})
    return out[:3]
