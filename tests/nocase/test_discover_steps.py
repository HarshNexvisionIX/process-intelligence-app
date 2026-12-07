"""Steps found in the data: groups match the true steps, cards are masked, the AI task is checked, and applied
groups become the stages and steps with confirmed screen links (counted as labelled hours in the run)."""
import random
from datetime import datetime, timedelta

import pandas as pd
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

FLOW = [("Intake", "Receive request", "Outlook", ["RE: Request from {c}", "New request {c}"]),
        ("Intake", "Log request", "ServiceNow", ["Create ticket", "Ticket {n} details"]),
        ("Setup", "Create vendor", "SAP GUI", ["XK01 Create Vendor: Address", "XK01 Create Vendor: Bank"]),
        ("Setup", "Approve vendor", "ServiceNow", ["Approval for {c}", "Approve record"]),
        ("Close", "Notify requester", "Outlook", ["Vendor {c} is set up", "Send confirmation"])]
OTHER = ("Teams", ["Chat - Team", "Calendar"])
COMPANIES = ["Riverside Stationery", "Bluefin Logistics", "Cobalt Systems", "Meadow Catering", "Granite Facilities",
             "Orchard Packaging", "Pioneer Cleaning", "Lumen Marketing"]


def _file(tmp_path, generic=0.3):
    rnd = random.Random(4)
    rows, truth, t0 = [], [], datetime(2026, 4, 6, 8)
    for d in range(15):
        for u in range(4):
            t = t0 + timedelta(days=d, minutes=10 * u)
            for _ in range(3):
                c = rnd.choice(COMPANIES)
                n = rnd.randint(10000, 99999)
                for stage, step, app_, screens in FLOW:
                    for _ in range(rnd.randint(3, 6)):
                        t += timedelta(seconds=rnd.randint(20, 90))
                        title = rnd.choice(screens).format(c=c, n=n)
                        if rnd.random() < generic:
                            title = app_
                        rows.append({"date_time": t, "user": f"u{u}", "Application_name": app_, "title": title,
                                     "activity_alias_name": rnd.choice(["Click_Ok", "Type_Text"]), "active_time": rnd.randint(5, 40)})
                        truth.append(step)
                t += timedelta(minutes=45)
                for _ in range(4):
                    t += timedelta(seconds=60)
                    rows.append({"date_time": t, "user": f"u{u}", "Application_name": OTHER[0], "title": rnd.choice(OTHER[1]),
                                 "activity_alias_name": "Click_Ok", "active_time": 30})
                    truth.append(None)
    p = tmp_path / "vendor.parquet"
    pd.DataFrame(rows).to_parquet(p, index=False)
    return p, truth


def _job(c, path):
    jid = c.post("/api/jobs/from-path", json={"path": str(path), "dataset_class": "public",
                                              "new_process": "Vendor setup"}).json()["job"]["job_id"]
    sug = c.get(f"/api/jobs/{jid}/profile").json()["nocase"]["suggested"]
    sug.pop("case_id", None)
    assert c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": sug, "dataset_class": "public"}).status_code == 200
    return jid


def test_groups_match_true_steps_and_cards_are_masked(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api.server import app
    from app.core import jobs
    c = TestClient(app)
    path, truth = _file(tmp_path)
    jid = _job(c, path)
    d = c.get(f"/api/jobs/{jid}/discover").json()
    assert d["groups"] and d["linked_share"] > 0.9
    # purity: each group is (almost) one true step
    ev = pd.read_parquet(jobs.job_folder(jid) / "nc_events_clean.parquet").sort_values("eid")
    ev["truth"] = [truth[i - 1] for i in ev["eid"]]
    unit_group = {u["unit_id"]: g["id"] for g in d["groups"] for u in g["units"]}
    x = ev.assign(g=ev["unit_id"].map(unit_group)).dropna(subset=["g"])
    pure = x.groupby("g")["truth"].agg(lambda s: s.fillna("other").value_counts(normalize=True).iloc[0])
    assert (pure.mean()) > 0.9, pure.to_dict()
    text = str([g["card"] for g in d["groups"]])
    assert not any(co.split()[0] in text for co in COMPANIES)            # names of things never reach a card
    assert not any(ch.isdigit() and len(ch) >= 4 for ch in text.split())
    assert d["requests"] >= 1 and d["payload_preview"]["groups"]
    assert d["payload_preview"]["scope"] == "All rows of the file (no filter)."      # the AI is told how rows were scoped


def test_ai_answer_check_and_apply_makes_confirmed_links(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    import time
    from app.api import discover_ai as dai
    from app.api.server import app
    c = TestClient(app)
    path, _ = _file(tmp_path)
    jid = _job(c, path)
    d = c.get(f"/api/jobs/{jid}/discover").json()
    p = d["payload_preview"]
    ids = [g["id"] for g in p["groups"]]
    assert dai.check({"groups": [{"id": "X99", "step": "a", "confidence": "high"}]}, p)        # unknown + missing
    good = {"groups": [{"id": i, "step": f"Step {i}", "stage": "S", "confidence": "high"} for i in ids]}
    assert dai.check(good, p) == []
    # a reviewer applies: biggest group = other work, the rest steps
    rows = [{"group": g["id"], "step": f"Step {g['id']}", "stage": "Main", "other": i == len(d["groups"]) - 1}
            for i, g in enumerate(d["groups"])]
    r = c.post(f"/api/jobs/{jid}/discover/apply", json={"rows": rows, "by": "T"})
    assert r.status_code == 200, r.text
    assert r.json()["screen_links"] >= len(rows)
    # the applied steps came from the data itself: they are not offered back to the AI as documented steps
    assert c.get(f"/api/jobs/{jid}/discover").json()["documented_steps"] == []
    c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"})
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        if not c.get(f"/api/jobs/{jid}/run").json().get("running"):
            break
        time.sleep(0.5)
    m = c.get(f"/api/jobs/{jid}/map").json()
    real = [n for n in m["nodes"] if not n.get("boundary") and not n.get("missing")]
    assert len(real) >= 3
    assert sum(n["hours_observed"] for n in real) > 0.6 * sum(n["hours"] for n in real)   # confirmed links = labelled


def test_apply_orders_steps_and_map_reads_start_to_end(tmp_path, monkeypatch):
    """Steps applied in any row order are saved in the business order (here the AI's step order), with their
    descriptions; Start / End follow that order; confirmed other work is counted apart from unlinked work."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    import json
    import time
    from app.api import discover_ai as dai
    from app.api.server import app
    from app.core import jobs
    from app.nocase import library
    c = TestClient(app)
    path, truth = _file(tmp_path)
    jid = _job(c, path)
    folder = jobs.job_folder(jid)
    d = c.get(f"/api/jobs/{jid}/discover").json()
    ev = pd.read_parquet(folder / "nc_events_clean.parquet").sort_values("eid")
    ev["truth"] = [truth[i - 1] or "other" for i in ev["eid"]]
    g_of = {u["unit_id"]: g["id"] for g in d["groups"] for u in g["units"]}
    major = ev.assign(g=ev["unit_id"].map(g_of)).dropna(subset=["g"]).groupby("g")["truth"].agg(lambda s: s.value_counts().index[0])
    stage_of = {step: stage for stage, step, _, _ in FLOW}
    rows = [{"group": g, "step": None if s == "other" else s, "stage": stage_of.get(s), "other": s == "other",
             "description": f"Work to {s.lower()}"} for g, s in major.items()]
    rows.reverse()                                                         # row order must not matter
    true_order = [step for _, step, _, _ in FLOW]
    from app.api import ai_packages as aip
    fps = [aip.sent_fingerprint(dai.messages(p)) for p in dai.payloads(d, "Vendor setup", [], d["payload_preview"]["scope"])]
    (folder / dai.FILE).write_text(json.dumps({"groups": {}, "stage_order": ["Intake", "Setup", "Close"],
                                               "step_order": true_order, "fingerprints": fps}))
    r = c.post(f"/api/jobs/{jid}/discover/apply", json={"rows": rows, "by": "T", "stage_order": ["Intake", "Setup", "Close"]})
    assert r.status_code == 200, r.text
    assert r.json()["order_basis"] == "the AI's order"
    proc = json.loads((folder / "job.json").read_text())["process"]
    pack = library.load_pack(proc)
    assert library.step_order(pack) == true_order
    assert pack["stages"][0]["steps"][0]["description"] == "Work to receive request"
    c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"})
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        if not c.get(f"/api/jobs/{jid}/run").json().get("running"):
            break
        time.sleep(0.5)
    m = c.get(f"/api/jobs/{jid}/map").json()
    starts = [e["target"] for e in m["edges"] if e["source"].endswith("Start")]
    ends = [e["source"] for e in m["edges"] if e["target"].endswith("End")]
    assert starts == [true_order[0]] and ends == [true_order[-1]]
    assert m["other_work_hours"] > 0 and m["not_linked_hours"] < m["other_work_hours"]
    rep = c.post(f"/api/jobs/{jid}/report/generate?use_ai=false").json()          # the report's own self-checks
    assert [x for x in rep["checks"]["checks"] if not x["passed"]] == []


def test_every_ai_task_has_a_provider_route():
    """A task with no route can never be sent ("no usable AI provider for this task"), whatever is set up."""
    from app.api import ai_packages as aip
    from app.core.config import settings
    routes = settings()["ai"]["routes"]
    missing = [t for t in aip.TASKS if not routes.get(t)]
    assert not missing, missing
