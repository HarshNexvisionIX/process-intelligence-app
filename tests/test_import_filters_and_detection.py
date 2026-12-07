"""Import data: a click / activity-alias column is never taken for a case ID, application names are asked only
when masked applications matter, and rows can be filtered (keep / leave out) in both modes."""
import hashlib
import random
from datetime import datetime, timedelta

import pandas as pd
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


def _clicks(tmp_path, users=3, days=20, app_value=lambda a: a):
    """A task-mining export without a case ID: one-word click aliases used every day by a few people."""
    rnd = random.Random(3)
    apps = ["Workday", "Outlook", "Excel", "ServiceNow"]
    aliases = [f"{v}_{o}" for v in ("Click", "Open", "Select") for o in ("Submit", "Search", "Save", "Menu", "Row",
                                                                         "Filter", "Reply")]
    rows, t0 = [], datetime(2026, 6, 1, 9)
    for d in range(days):
        for u in range(users):
            t = t0 + timedelta(days=d)
            for _ in range(60):
                a = rnd.choice(apps)
                t += timedelta(seconds=rnd.randint(5, 90))
                rows.append({"User": f"emp{u}", "Application": app_value(a), "Activity Alias": rnd.choice(aliases),
                             "Window title": f"{a} - page {rnd.randint(1, 8)}",
                             "Is Process": "1" if a != "Outlook" else "0",
                             "Start time": t.strftime("%Y-%m-%d %H:%M:%S")})
    p = tmp_path / "clicks.parquet"
    pd.DataFrame(rows).to_parquet(p, index=False)
    return p


def test_activity_alias_is_not_a_case_id(tmp_path):
    from app.core.db import connect
    from app.core.ingest import open_source
    from app.intake.mode_detect import detect
    for users in (1, 3):
        con = connect()
        open_source(con, _clicks(tmp_path, users=users), tmp_path / f"w{users}")
        d = detect(con)
        assert d["decision"] == "no_case", d["message"]
        alias = next(c for c in d["candidates"] if c["column"] == "Activity Alias")
        assert not alias["passed"]


def test_a_real_case_column_is_still_found(tmp_path):
    from app.core.db import connect
    from app.core.ingest import open_source
    from app.intake.mode_detect import detect
    rows, t = [], datetime(2026, 3, 2, 8)
    for c in range(300):
        for k, act in enumerate(["Open Case", "Update Case", "Approve", "Close Case"]):
            rows.append({"Case ID": f"C{c:05d}", "Activity": act, "User": f"u{c % 9}",
                         "Time": (t + timedelta(hours=3 * c, minutes=20 * k)).strftime("%Y-%m-%d %H:%M:%S")})
    p = tmp_path / "cases.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    con = connect()
    open_source(con, p, tmp_path / "w")
    d = detect(con)
    assert d["decision"] == "case" and d["column"] == "Case ID", d["message"]


def test_app_names_are_asked_only_when_masked_apps_matter():
    import pandas as pd
    from app.core import apps
    assert not apps.is_masked("-") and not apps.is_masked("0") and not apps.is_masked("N/A")
    assert apps.is_masked(hashlib.md5(b"x").hexdigest()) and apps.is_masked("1042")
    inv = pd.DataFrame({"raw_value": ["Workday", "Outlook", "1042"], "events": [5000, 4990, 10],
                        "masked": [False, False, True], "real_name": [None, None, None]})
    assert apps.inventory_summary(inv)["ask"] is False                 # 0.1% of events: not worth asking
    inv.loc[2, "events"] = 900
    assert apps.inventory_summary(inv)["ask"] is True


def test_row_filters_in_both_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api.server import app
    c = TestClient(app)
    path = _clicks(tmp_path)
    jid = c.post("/api/jobs/from-path", json={"path": str(path), "dataset_class": "public",
                                              "new_process": "Clicks"}).json()["job"]["job_id"]
    prof = c.get(f"/api/jobs/{jid}/profile").json()
    assert prof["detection"]["workflow"] == "nocase"
    v = c.get(f"/api/jobs/{jid}/values", params={"column": "Is Process"}).json()
    assert {x["value"] for x in v["values"]} == {"0", "1"} and v["rows"] == sum(x["rows"] for x in v["values"])
    keep = next(x["rows"] for x in v["values"] if x["value"] == "1")
    assert c.get(f"/api/jobs/{jid}/values", params={"column": "nope"}).status_code == 400

    cols = {"ts": "Start time", "actor": "User", "app": "Application", "screen": "Window title",
            "action": "Activity Alias"}
    r = c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": cols, "dataset_class": "public",
                                                        "keep_rows_where": {"Is Process": ["1"]}})
    assert r.status_code == 200, r.text
    assert r.json()["scope"]["in_scope"] == keep

    # case mode: the same rules through the case mapping's scope
    from app.core.mapping import scope_where
    from app.core.db import connect
    con = connect()
    con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{path.as_posix()}')")
    n = lambda w: con.execute(f"SELECT COUNT(*) FROM src WHERE {w}").fetchone()[0]  # noqa: E731
    assert n(scope_where({"scope": {"keep_rows_where": {"Is Process": ["1"]}}})) == keep
    total = n("TRUE")
    outlook = n("Application = 'Outlook'")
    assert n(scope_where({"scope": {"drop_rows_where": {"Application": ["Outlook"]}}})) == total - outlook
    assert n(scope_where({"scope": {"keep_rows_where": {"Application": [""]}}})) == 0     # (blank) matches empty only


def test_task_mining_export_with_step_run_ids_is_no_case(tmp_path):
    """The layout of a real task-mining export: activity_alias_name (clicks) and abstraction_instance_id (one run of
    one step) both repeat and cover every row, yet neither is a case."""
    from app.core.db import connect
    from app.core.ingest import open_source
    from app.intake.mode_detect import detect
    rnd = random.Random(7)
    apps = ["Workday", "Outlook", "Excel", "ServiceNow", "Chrome"]
    rows, t0, run = [], datetime(2026, 6, 1, 9), 0
    for d in range(20):
        for u in range(3):
            t = t0 + timedelta(days=d)
            for _ in range(15):
                run += 1
                a = rnd.choice(apps)
                for _ in range(rnd.randint(2, 8)):
                    t += timedelta(seconds=rnd.randint(5, 60))
                    rows.append({"user_name": f"emp{u}", "Application_name": a, "application_id": apps.index(a),
                                 "activity_alias_name": rnd.choice(["Click_Submit", "Open_Search", "Type_Name",
                                                                    "Select_Row", "Save_Form", "Reply_Mail"]),
                                 "abstraction_instance_id": run, "is_process": 1, "is_nonprocess": 0,
                                 "event_time": t.strftime("%Y-%m-%d %H:%M:%S")})
    p = tmp_path / "tm.parquet"
    pd.DataFrame(rows).to_parquet(p, index=False)
    con = connect()
    open_source(con, p, tmp_path / "w")
    d = detect(con)
    assert d["decision"] == "no_case", d["message"]
    for col in ("activity_alias_name", "abstraction_instance_id"):
        assert not next(c for c in d["candidates"] if c["column"] == col)["passed"]


def test_nocase_suggestions_map_process_levels_and_not_lookalike_columns(tmp_path):
    """A task-mining export: its Level 1/2/3 labels are mapped (they link most rows to steps), the click column is
    activity_alias_name (not abstraction_instance_id, which only contains the letters of "action"), the step-run
    ID and the wait time are mapped, and active time written as text still counts as a number."""
    from app.core.db import connect
    from app.core.ingest import open_source, profile
    from app.ui.nocase_mapping import suggestions
    rows = []
    for i in range(300):
        rows.append({"event_id": f"e{i}", "date_time": f"2026-10-21 09:{i // 60:02d}:{i % 60:02d}",
                     "participant_id": f"p{i % 3}", "Application_name": ["Outlook", "Excel", "SAP Logon"][i % 3],
                     "title": f"Window {i % 7} - Outlook", "simplified_title": f"Window {i % 7}",
                     "activity_alias_name": ["Click_Send", "Open_Mail", "Type_Text"][i % 3],
                     "abstraction_instance_id": str(i // 5), "active_time": str(1.5 + i % 4),
                     "wait_time": str(i % 2), "is_process": "1",
                     "level1_process_name": "PO Management Process" if i % 2 else "",
                     "level2_process_name": "Purchase Order Post Approval" if i % 2 else "",
                     "level3_process_name": "Post Approval Email Correspondence" if i % 2 else ""})
    p = tmp_path / "tm.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    con = connect()
    open_source(con, p, tmp_path / "w")
    s = suggestions(con, profile(con))
    assert s["l1"] == "level1_process_name" and s["l2"] == "level2_process_name" and s["l3"] == "level3_process_name"
    assert s["action"] == "activity_alias_name" and s["run_id"] == "abstraction_instance_id"
    assert s["active_s"] == "active_time" and s["wait_s"] == "wait_time"
    assert s["screen"] == "simplified_title" and s["ts"] == "date_time" and s["actor"] == "participant_id"


@pytest.mark.parametrize("case_col", ["ProcessInstanceId", "process_instance", "Instance ID", "Reference"])
def test_case_columns_with_neutral_names_are_still_found(tmp_path, case_col):
    """The click / step-name rules must not hide a real case column: names that merely contain "process" or
    "instance", or a neutral name, with long-running cases (each open on most days of a short file)."""
    from app.core.db import connect
    from app.core.ingest import open_source
    from app.intake.mode_detect import detect
    rnd = random.Random(11)
    rows, t0 = [], datetime(2026, 3, 2, 8)
    for c in range(120):                                       # 120 cases, each spread over ~3 weeks
        start = rnd.randint(0, 4)
        for k, act in enumerate(["Open Case", "Check", "Update Case", "Approve", "Pay", "Close Case"]):
            rows.append({case_col: f"PI-{c:05d}", "Activity": act, "User": f"u{(c + k) % 3}",
                         "Time": (t0 + timedelta(days=start + 4 * k, minutes=c)).strftime("%Y-%m-%d %H:%M:%S")})
    p = tmp_path / "long_cases.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    con = connect()
    open_source(con, p, tmp_path / "w")
    d = detect(con)
    assert d["decision"] in ("case", "confirm") and d["column"] == case_col, d["message"]


def test_nocase_suggestions_work_for_other_naming_styles(tmp_path):
    """CamelCase and acronym names still map; a non-numeric "wait" flag is not taken for the wait time."""
    from app.core.db import connect
    from app.core.ingest import open_source, profile
    from app.ui.nocase_mapping import suggestions
    rows = [{"Timestamp": f"2026-10-21 09:{i // 60:02d}:{i % 60:02d}", "UserName": f"u{i % 3}",
             "ApplicationName": ["Outlook", "Excel"][i % 2], "ScreenName": f"Screen {i % 5}",
             "UIAction": ["Click", "Type"][i % 2], "wait_flag": ["yes", "no"][i % 2]} for i in range(200)]
    p = tmp_path / "camel.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    con = connect()
    open_source(con, p, tmp_path / "w")
    s = suggestions(con, profile(con))
    assert "ScreenName" in (s.get("screen"), s.get("text")) and s.get("action") == "UIAction"
    assert "wait_s" not in s


def test_data_levels_become_the_stages_and_steps(tmp_path, monkeypatch):
    """A no-case export with its own Level 2 / 3 labels: Business context offers them (in their typical order of
    the day) as the stages and steps; approved as they are, the analysis links every labelled screen by its label
    and the map has no documented step outside the data's flow. Labels missing from the approved list are named."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    import time as _t
    from app.api.server import app
    c = TestClient(app)
    rnd = random.Random(5)
    flow = [("Request", "Raise request", "Outlook", "Inbox"), ("Request", "Check request", "Excel", "Tracker"),
            ("Ordering", "Create order", "SAP", "Create Purchase Order"), ("Ordering", "Send order", "Outlook", "New mail"),
            ("Receipt", "Record receipt", "SAP", "Goods Receipt")]
    rows, t0 = [], datetime(2026, 6, 1, 8)
    for d in range(10):
        for u in range(3):
            t = t0 + timedelta(days=d)
            for stage, step, app_, screen in flow:
                for _ in range(rnd.randint(4, 8)):
                    t += timedelta(seconds=rnd.randint(10, 90))
                    lab = rnd.random() < 0.7
                    rows.append({"date_time": t.strftime("%Y-%m-%d %H:%M:%S"), "participant_id": f"p{u}",
                                 "Application_name": app_, "simplified_title": screen,
                                 "activity_alias_name": rnd.choice(["Click_Ok", "Type_Text"]),
                                 "active_time": str(rnd.randint(2, 30)),
                                 "level1_process_name": "PO Process" if lab else "",
                                 "level2_process_name": stage if lab else "", "level3_process_name": step if lab else ""})
    p = tmp_path / "levels.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    jid = c.post("/api/jobs/from-path", json={"path": str(p), "dataset_class": "public",
                                              "new_process": "Levels"}).json()["job"]["job_id"]
    prof = c.get(f"/api/jobs/{jid}/profile").json()
    sug = prof["nocase"]["suggested"]
    assert sug["l3"] == "level3_process_name" and sug["l2"] == "level2_process_name"
    assert c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": sug, "dataset_class": "public"}).status_code == 200
    ctx = c.get(f"/api/jobs/{jid}/context").json()
    lv = ctx["data_levels"]
    assert [s["step"] for s in lv["steps"]] == [f[1] for f in flow]            # the order of a working day
    assert [s["stage"] for s in lv["steps"]] == [f[0] for f in flow] and lv["level1"] == ["PO Process"]
    assert 0.6 < lv["labelled_share"] < 0.8 and lv["not_approved"] == [s["step"] for s in lv["steps"]]
    key = ctx["process"]
    stages = []
    for s in lv["steps"]:
        if not stages or stages[-1]["name"] != s["stage"]:
            stages.append({"name": s["stage"], "steps": []})
        stages[-1]["steps"].append({"name": s["step"]})
    assert c.post(f"/api/processes/{key}/pack/approve", json={"by": "T", "stages": stages}).status_code == 200
    assert c.get(f"/api/jobs/{jid}/context").json()["data_levels"]["not_approved"] == []
    assert c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"}).status_code == 200
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        r = c.get(f"/api/jobs/{jid}/run").json()
        if not r.get("running"):
            break
        _t.sleep(0.5)
    assert r.get("ok"), r
    m = c.get(f"/api/jobs/{jid}/map").json()
    names = {n.get("label") or n.get("name") or n.get("id") for n in m.get("nodes") or []}
    assert {f[1] for f in flow} <= names, names
    assert not m.get("missing") and not m.get("documented_missing")
