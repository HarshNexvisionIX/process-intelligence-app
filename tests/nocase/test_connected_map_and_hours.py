"""Process maps without a case ID read from Start to End with every step linked, arrows stay readable, and each
step's hours are split into observed (the data's own label / a confirmed rule) and inferred, adding up exactly."""
import random
from datetime import datetime, timedelta

import pandas as pd
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


def _file(tmp_path, numbered=False, label_share=0.7):
    rnd = random.Random(9)
    flow = [("Intake", "Receive request", "Outlook"), ("Intake", "Log request", "Excel"),
            ("Work", "Process request", "ERP"), ("Work", "Check result", "ERP"),
            ("Close", "Reply to requester", "Outlook"), ("Close", "Archive", "DMS")]
    rows, t0 = [], datetime(2026, 5, 4, 8)
    for d in range(12):
        for u in range(4):
            t = t0 + timedelta(days=d, hours=u)
            for k, (stage, step, app_) in enumerate(flow):
                if step == "Archive" and rnd.random() < 0.8:            # a rare step, done in its own session
                    continue
                for _ in range(rnd.randint(3, 6)):
                    t += timedelta(seconds=rnd.randint(20, 120))
                    lab = rnd.random() < label_share
                    s_name = f"{k + 1}. {step}" if numbered else step
                    rows.append({"date_time": t.strftime("%Y-%m-%d %H:%M:%S"), "participant_id": f"p{u}",
                                 "Application_name": app_, "simplified_title": f"{app_} {step}",
                                 "activity_alias_name": "Click_Ok", "active_time": str(rnd.randint(5, 40)),
                                 "level2_process_name": stage if lab else "", "level3_process_name": s_name if lab else ""})
            t += timedelta(hours=3)                                     # a long break: a new session
            rows.append({"date_time": t.strftime("%Y-%m-%d %H:%M:%S"), "participant_id": f"p{u}",
                         "Application_name": "DMS", "simplified_title": "DMS Archive", "activity_alias_name": "Click_Ok",
                         "active_time": "30", "level2_process_name": "Close",
                         "level3_process_name": "6. Archive" if numbered else "Archive"})
    p = tmp_path / "flow.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    return p, [f[1] for f in flow]


def _run(c, path, name):
    import time
    jid = c.post("/api/jobs/from-path", json={"path": str(path), "dataset_class": "public",
                                              "new_process": name}).json()["job"]["job_id"]
    sug = c.get(f"/api/jobs/{jid}/profile").json()["nocase"]["suggested"]
    assert c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": sug, "dataset_class": "public"}).status_code == 200
    ctx = c.get(f"/api/jobs/{jid}/context").json()
    lv = ctx["data_levels"]
    stages = []
    for s in lv["steps"]:
        if not stages or stages[-1]["name"] != s["stage"]:
            stages.append({"name": s["stage"], "steps": []})
        stages[-1]["steps"].append({"name": s["step"]})
    assert c.post(f"/api/processes/{ctx['process']}/pack/approve", json={"by": "T", "stages": stages}).status_code == 200
    c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"})
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        if not c.get(f"/api/jobs/{jid}/run").json().get("running"):
            break
        time.sleep(0.5)
    return jid, lv


def test_map_is_connected_readable_and_hours_add_up(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api.server import app
    from app.core.config import settings
    c = TestClient(app)
    path, steps = _file(tmp_path)
    jid, lv = _run(c, path, "Connected")
    for level in ("step", "stage"):
        m = c.get(f"/api/jobs/{jid}/map", params={"level": level}).json()
        ids = {n["id"] for n in m["nodes"]}
        assert {"▶ Start", "■ End"} <= ids
        real = [n for n in m["nodes"] if not n.get("boundary") and not n.get("missing")]
        obs = [e for e in m["edges"] if e["kind"] != "order"]
        linked = {e["source"] for e in obs} | {e["target"] for e in obs}
        assert all(n["id"] in linked for n in real), [n["id"] for n in real if n["id"] not in linked]
        if level == "step":
            assert len([e for e in obs if not e.get("boundary")]) <= settings()["nocase"]["flow"]["max_edges"] + len(real)
            for n in real:                                      # observed + inferred = hours, never negative
                assert n["hours_observed"] >= 0 and n["hours_inferred"] >= -1e-9
                assert abs(n["hours_observed"] + n["hours_inferred"] - n["hours"]) < 1e-5     # 6-decimal rounding
            assert any(n["hours_inferred"] > 0 for n in real)   # unlabelled rows of a labelled screen are inferred
    import json
    from app.core import jobs
    meas = json.loads((jobs.job_folder(jid) / "nc_measures.json").read_text(encoding="utf-8"))
    assert abs(sum(s["hours"] for s in meas["steps"]) - meas["overall"]["hours"]) < 1e-6


def test_data_step_order_uses_numbering_when_the_names_carry_it(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api.server import app
    c = TestClient(app)
    path, steps = _file(tmp_path, numbered=True)
    jid = c.post("/api/jobs/from-path", json={"path": str(path), "dataset_class": "public",
                                              "new_process": "Numbered"}).json()["job"]["job_id"]
    sug = c.get(f"/api/jobs/{jid}/profile").json()["nocase"]["suggested"]
    c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": sug, "dataset_class": "public"})
    lv = c.get(f"/api/jobs/{jid}/context").json()["data_levels"]
    assert lv["order_basis"] == "numbering"
    assert [s["step"] for s in lv["steps"]] == [f"{i + 1}. {s}" for i, s in enumerate(steps)]


def test_readable_edges_keep_every_step_linked():
    from app.api.server import _readable_edges
    kept = [{"src": f"S{i}", "dst": f"S{j}", "count": 100 + i * 8 + j} for i in range(8) for j in range(8) if i != j] + \
           [{"src": "Lone", "dst": "S3", "count": 1}]
    out = _readable_edges(kept)
    touched = {s for e in out for s in (e["src"], e["dst"])}
    assert "Lone" in touched and len(out) < len(kept)
