"""Process work vs non-process work (app/api/process_scope.py) in Data Insights and the AI readout."""
from datetime import datetime, timedelta

import pandas as pd

from app.api import ai_summary, insights


def _nocase_folder(tmp_path):
    t = datetime(2026, 3, 2, 8)
    rows = []
    for i in range(40):
        kind = ["step", "other_work", "general", "unassigned"][i % 4]
        rows.append({"eid": i, "ts": t + timedelta(minutes=5 * i), "actor": f"a{i % 3}", "app": "ERP" if kind == "step" else "Chat",
                     "action_clean": "Click", "screen_clean": f"screen {i % 4}", "active_s": 60.0,
                     "step": "Approve" if kind == "step" else None, "step_status": "rule" if kind == "step" else kind})
    pd.DataFrame(rows).to_parquet(tmp_path / "nc_events_clean.parquet")
    return tmp_path


def test_insights_scopes_and_the_non_process_review(tmp_path):
    f = _nocase_folder(tmp_path)
    full = insights.build(f, "nocase", 1, "all", {"mode": "nocase"})
    proc = insights.build(f, "nocase", 1, "process", {"mode": "nocase"})
    non = insights.build(f, "nocase", 1, "non_process", {"mode": "nocase"})
    assert full["overview"]["events"] == 40 and proc["overview"]["events"] == 10 and non["overview"]["events"] == 30
    assert abs(proc["overview"]["hours"] + non["overview"]["hours"] - full["overview"]["hours"]) < 1e-9
    assert proc["scope"]["value"] == "process" and proc["scope"]["events_process"] == 10
    np_ = full["non_process"]
    assert np_["events"] == 30 and abs(np_["share_hours"] - 0.75) < 1e-9
    assert {r["reason"] for r in np_["by_reason"]} == {"Confirmed other work", "General mailbox / spreadsheet time",
                                                      "Not linked to a step yet"}
    assert {r["application"] for r in np_["by_app"]} == {"Chat"}
    # the same person label in every scope
    assert {p["participant"] for p in proc["participation"]["people"]} <= {p["participant"] for p in full["participation"]["people"]}


def test_without_a_run_every_scope_shows_all_events(tmp_path):
    pd.DataFrame({"eid": [1, 2], "ts": [datetime(2026, 1, 1), datetime(2026, 1, 2)], "actor": ["a", "b"],
                  "app": ["X", "Y"], "action_clean": ["c", "d"], "screen_clean": ["s", "t"], "active_s": [1.0, 2.0]}
                 ).to_parquet(tmp_path / "nc_events_clean.parquet")
    r = insights.build(tmp_path, "nocase", 1, "process", {"mode": "nocase"})
    assert r["scope"]["value"] == "all" and not r["scope"]["available"] and r["non_process"] is None
    assert r["overview"]["events"] == 2


def test_readout_payload_process_only_keeps_the_split_visible():
    ev = pd.DataFrame({"participant": ["a", "b", "a", "c"], "application": ["ERP", "Chat", "ERP", "Chat"],
                       "timestamp": pd.to_datetime(["2026-01-01 08:00", "2026-01-01 09:00", "2026-01-02 08:00",
                                                    "2026-01-03 08:00"]),
                       "hours": [1.0, 2.0, 1.5, 3.0], "activity": ["x", "y", "x", "y"], "title": ["t"] * 4,
                       "app_type": ["Process", "Non-process", "Process", "Non-process"]})
    ev["date"] = ev["timestamp"].dt.date
    allp, onlyp = ai_summary._empty_payload(), ai_summary._empty_payload()
    ai_summary._common(allp, ev)
    ai_summary._common(onlyp, ev, only_process=True)
    assert allp["recorded_or_estimated_hours"] == 7.5 and onlyp["recorded_or_estimated_hours"] == 2.5
    assert onlyp["event_count"] == 2 and onlyp["participant_count"] == 1
    assert {x["type"]: x["hours"] for x in onlyp["application_type_totals"]} == {"Process": 2.5, "Non-process": 5.0}
    ctx = ai_summary.build_transformation_context(onlyp)
    e01 = next(e for e in ctx["evidence_catalog"] if e["id"] == "E01")
    assert "Process work only" in e01["limitation"]
