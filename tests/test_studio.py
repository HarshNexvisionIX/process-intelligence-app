"""Studio screens (/api/studio): the v2.13 analysis object on this app's own engine, for any process."""
import io

import pandas as pd
import pytest
from fastapi.testclient import TestClient


def _case_file(n_cases=60, no_case_rows=40):
    rows, t = [], pd.Timestamp("2026-03-02 09:00")
    for c in range(n_cases):
        for k, (stage, act, app) in enumerate([("Intake", "Register", "Mail"), ("Work", "Update", "ERP"),
                                               ("Close", "Confirm", "ERP")]):
            rows.append({"ref": f"C{c:04d}", "when": t + pd.Timedelta(minutes=7 * c + 2 * k), "who": f"u{c % 4}",
                         "app": app, "act": act, "lvl1": "Handle", "lvl2": stage, "secs": 60, "proc": 1, "scr": f"{act} form"})
    for i in range(no_case_rows):
        rows.append({"ref": None, "when": t + pd.Timedelta(minutes=3 * i + 1), "who": f"u{i % 4}", "app": "Chat",
                     "act": "Message", "lvl1": None, "lvl2": None, "secs": 30, "proc": 0, "scr": "Chat"})
    buf = io.BytesIO()
    pd.DataFrame(rows).to_parquet(buf, index=False)
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.api import server
    return TestClient(server.app)


def test_case_file_builds_the_studio_analysis(client):
    m = client.post("/api/studio/upload", files=[("files", ("x.parquet", _case_file(), "application/octet-stream"))]).json()
    assert m["mode"] == "case" and m["row_count"] == 220
    mp = dict(m["suggested_mapping"], timestamp="when", participant="who", application="app", activity="act", case_id="ref", duration="secs", process_flag="proc", level1="lvl1", level2="lvl2", title="scr")
    r = client.post("/api/studio/analyze", json={"dataset_id": m["dataset_id"], "mapping": mp})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["overview"]["cases"] == 60 and a["overview"]["events"] == 220
    assert a["process_discovery_route"]["route"] == "observed_hierarchy"
    types = {t["app_type"]: round(t["hours"], 2) for t in a["applications"]["type_summary"]}
    assert types == {"Process": 3.0, "Non-process": round(40 * 30 / 3600, 2)}
    assert a["case"]["summary"]["count"] == 60
    assert a["case"]["variants"][0]["cases"] == 60 and a["case"]["variants"][0]["share_pct"] == 100.0
    assert [n["stage"] for n in a["case"]["nodes"]][:1] and all(n["applications"] for n in a["case"]["nodes"])
    assert a["navigation"]["summary"]["no_case_events"] == 40


def test_no_case_suggestions_never_take_a_case_id(client):
    df = pd.DataFrame({"ts": pd.date_range("2026-01-05", periods=200, freq="min"), "user": ["a", "b"] * 100,
                       "application": ["Excel", "SAP", "Outlook", "Teams"] * 50, "action": ["Click", "Type"] * 100,
                       "title": [f"Sheet {i % 7}" for i in range(200)], "flag": [1, 1, 0, 0] * 50})
    buf = io.BytesIO(); df.to_parquet(buf, index=False)
    m = client.post("/api/studio/upload", files=[("files", ("n.parquet", buf.getvalue(), "application/octet-stream"))]).json()
    assert m["mode"] == "nocase"
    assert m["suggested_mapping"]["case_id"] is None
    used = [v for v in m["suggested_mapping"].values() if v]
    assert len(used) == len(set(used))                      # one column, one field
    mp = dict(m["suggested_mapping"], timestamp="ts", participant="user", application="application", activity="action",
              process_flag="flag")
    r = client.post("/api/studio/analyze", json={"dataset_id": m["dataset_id"], "mapping": mp})
    assert r.status_code == 200, r.text
    types = {t["app_type"]: t["events"] for t in r.json()["applications"]["type_summary"]}
    assert types == {"Process": 100, "Non-process": 100}           # the flag is read from each source row


def _loops_file():
    rows, t = [], pd.Timestamp("2026-05-04 09:00")
    paths = [["Receive", "Check", "Approve", "Pay"]] * 6 + [["Receive", "Approve", "Pay"]] * 2 + \
            [["Receive", "Check", "Approve", "Check", "Approve", "Pay"]] * 2
    for c, p in enumerate(paths * 5):
        for k, s in enumerate(p):
            rows.append({"case": f"K{c}", "ts": t + pd.Timedelta(minutes=9 * c + 3 * k), "user": f"u{(c + k) % 3}",
                         "app": ["Mail", "ERP"][k % 2], "act": s + " work", "stage": s, "l1": "AP", "secs": 60})
    buf = io.BytesIO()
    pd.DataFrame(rows).to_parquet(buf, index=False)
    return buf.getvalue()


def test_intended_flow_proposed_then_approved(client):
    m = client.post("/api/studio/upload", files=[("files", ("l.parquet", _loops_file(), "application/octet-stream"))]).json()
    mp = dict(m["suggested_mapping"], timestamp="ts", participant="user", application="app", activity="act",
              case_id="case", level1="l1", level2="stage", duration="secs", title="act")   # title may share a column
    r = client.post("/api/studio/analyze", json={"dataset_id": m["dataset_id"], "mapping": mp})
    assert r.status_code == 200, r.text
    it = r.json()["case"]["intended"]
    assert it["source"] == "data" and it["order"] == ["AP / Receive", "AP / Check", "AP / Approve", "AP / Pay"]
    assert it["cases"] == 50 and it["following_cases"] == 40            # 10 cases go back from Approve to Check
    assert {(e["source"], e["target"]): e["observed"] for e in it["spine"]}[("AP / Approve", "AP / Pay")] == 50
    a = client.post(f"/api/studio/intended/{m['dataset_id']}",
                    json={"granularity": "level2", "order": it["order"][::-1], "by": "Tester"}).json()
    it2 = a["case"]["intended"]
    assert it2["source"] == "approved" and it2["by"] == "Tester" and it2["following_cases"] == 0


def test_duplicate_mapping_names_the_fields(client):
    m = client.post("/api/studio/upload", files=[("files", ("x.parquet", _case_file(), "application/octet-stream"))]).json()
    mp = dict(m["suggested_mapping"], timestamp="when", participant="who", application="who", activity="act")
    r = client.post("/api/studio/analyze", json={"dataset_id": m["dataset_id"], "mapping": mp})
    assert r.status_code == 422 and "Participant and Application name use the same column" in r.json()["detail"]
