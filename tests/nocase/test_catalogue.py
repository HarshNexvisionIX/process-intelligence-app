"""Build the process from the data (work catalogue): the whole flow through the API, with an AI that answers like a
correct model (it reads only the request it is sent and the truth of the synthetic data), as the buttons do it:
build -> prepare -> approve -> design -> edit -> prepare -> approve -> classify -> apply -> run -> map / Level 4 /
report. Also: requests fit their token budget, carry no names of things, and a provider error keeps the rest."""
import json
import time

import pandas as pd
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from tests.nocase.test_discover_steps import COMPANIES, FLOW, _file, _job  # noqa: E402

STAGES = ["Intake", "Setup", "Close"]


def _codebook():
    st = {}
    for stage, step, app, screens in FLOW:
        st.setdefault(stage, []).append({"name": step, "definition": f"{step} in {app}",
                                         "clues": {"apps": [app], "words": step.lower().split()},
                                         "activities": [{"name": f"{step} - work", "definition": "the screens"}]})
    return {"stages": [{"name": s, "definition": s, "steps": st[s]} for s in STAGES]}


def _truth_of_patterns(folder, truth):
    from app.nocase.engine import catalogue as C
    ev, cat, _co = C.build(folder)
    ev["truth"] = [truth[i - 1] or "OTHER" for i in ev["eid"]]
    pid = ev["pat"].map(dict(zip(cat.index, cat["pid"])))
    return ev.assign(pid=pid).dropna(subset=["pid"]).groupby("pid")["truth"].agg(lambda s: s.value_counts().index[0]).to_dict()


def _answer(task, messages, major):
    body = json.loads(messages[-1]["content"]) if messages[-1]["role"] == "user" else json.loads(messages[1]["content"])
    rows = []
    for p in body["patterns"]:
        t = major.get(p["id"], "OTHER")
        rows.append({"id": p["id"], "step": None if t == "OTHER" else t,
                     "activity": None if t == "OTHER" else f"{t} - work", "other_work": t == "OTHER",
                     "confidence": "high"})
    return json.dumps({"codebook": _codebook(), "patterns": rows} if task == "nc_design_process" else {"patterns": rows})


def _approve(c, jid, kind):
    t = c.get(f"/api/jobs/{jid}/ai/{kind}").json()["tasks"][0]
    r = c.post(f"/api/jobs/{jid}/ai/{kind}/approve", json={"task": t["task"], "task_fingerprint": t["task_fingerprint"], "by": "T"})
    assert r.status_code == 200, r.text


def test_catalogue_flow_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api import ai_packages as aip
    from app.api import server
    from app.core import jobs
    from app.core.config import settings
    from app.nocase.ai_gateway import Gateway
    from app.nocase.payloads import guard
    c = TestClient(server.app)
    path, truth = _file(tmp_path, generic=0.35)
    jid = _job(c, path)
    folder = jobs.job_folder(jid)
    major = _truth_of_patterns(folder, truth)
    # a correct model, through the same gateway machinery (fake mode = no network)
    monkeypatch.setattr(server.aip, "ApprovedGateway",
                        lambda cls, approved, folder: Gateway("public", "fake", fake=lambda t, m: _answer(t, m, major)))

    d = c.get(f"/api/jobs/{jid}/catalogue").json()
    cfg = settings()["nocase"]["catalogue"]
    assert d["patterns"] > 0 and d["design_request"]["approx_tokens"] <= int(cfg["design_tokens"]) * 1.2
    assert d["codebook"] is None
    assert c.post(f"/api/jobs/{jid}/catalogue/design/generate").status_code == 400          # not approved yet
    assert c.post(f"/api/jobs/{jid}/catalogue/design/prepare").json()["prepared"] == 1
    pk = c.get(f"/api/jobs/{jid}/ai/catalogue_design").json()["packages"][0]
    text = json.dumps(pk["messages"])
    assert not any(co.split()[0] in text for co in COMPANIES)                               # no names of things
    json.loads(pk["messages"][1]["content"])                                                  # valid JSON, numbers kept
    guard(pk["messages"])
    _approve(c, jid, "catalogue_design")
    r = c.post(f"/api/jobs/{jid}/catalogue/design/generate")
    assert r.status_code == 200, r.text
    assert r.json()["steps"] == len(FLOW)

    # the reviewer edits the design: renames one activity; the edit is what the rest uses
    cb = c.get(f"/api/jobs/{jid}/catalogue").json()["codebook"]
    cb["stages"][0]["steps"][0]["activities"][0]["name"] = "Read the request"
    assert c.put(f"/api/jobs/{jid}/catalogue/codebook", json={"codebook": {"stages": []}, "by": "T"}).status_code == 400
    assert c.put(f"/api/jobs/{jid}/catalogue/codebook", json={"codebook": cb, "by": "T"}).status_code == 200

    d = c.get(f"/api/jobs/{jid}/catalogue").json()
    if d["classify_request"]["requests"]:
        c.post(f"/api/jobs/{jid}/catalogue/classify/prepare")
        _approve(c, jid, "catalogue_classify")
        r = c.post(f"/api/jobs/{jid}/catalogue/classify/generate")
        assert r.status_code == 200, r.text
        for p in c.get(f"/api/jobs/{jid}/ai/catalogue_classify").json()["packages"]:
            assert p["approx_tokens"] <= int(cfg["classify_tokens"]) * 1.3
    prev = c.get(f"/api/jobs/{jid}/catalogue").json()["preview"]
    assert prev["not_linked_share"] < 0.02
    r = c.post(f"/api/jobs/{jid}/catalogue/apply", json={"by": "T"})
    assert r.status_code == 200, r.text
    assert r.json()["steps"] == len(FLOW)

    c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"})
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        if not c.get(f"/api/jobs/{jid}/run").json().get("running"):
            break
        time.sleep(0.5)
    # time on the right step, as the analysis links it
    ev = pd.read_parquet(folder / "nc_events_clean.parquet").sort_values("eid")
    t = pd.Series([truth[i - 1] for i in ev["eid"]], index=ev.index)
    w = ev["active_s"].fillna(0) + 1e-6
    ok = ev["step"].fillna("OTHER").eq(t.fillna("OTHER"))
    assert w[ok].sum() / w.sum() > 0.9
    m = c.get(f"/api/jobs/{jid}/map").json()
    real = [n for n in m["nodes"] if not n.get("boundary") and not n.get("missing")]
    assert {n["id"] for n in real} == {s for _, s, _, _ in FLOW}
    starts = [e["target"] for e in m["edges"] if e["source"].endswith("Start")]
    assert starts == [FLOW[0][1]]
    acts = pd.read_parquet(folder / "nc_activities.parquet")
    assert "Read the request" in set(acts["activity"]) and (acts["source"] == "library: design").any()
    rep = c.post(f"/api/jobs/{jid}/report/generate?use_ai=false").json()
    assert [x for x in rep["checks"]["checks"] if not x["passed"]] == []


def test_classification_keeps_answers_when_one_batch_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api import server
    from app.core import jobs
    from app.core.config import settings
    from app.nocase.ai_gateway import Gateway
    monkeypatch.setitem(settings()["nocase"]["catalogue"], "design_max_patterns", 3)
    monkeypatch.setitem(settings()["nocase"]["catalogue"], "classify_batch", 2)
    c = TestClient(server.app)
    path, truth = _file(tmp_path, generic=0.35)
    jid = _job(c, path)
    major = _truth_of_patterns(jobs.job_folder(jid), truth)
    bad = {}

    def flaky(task, messages):
        # the first classification batch always gets an answer that breaks the rules (also on the retry)
        body = json.loads(next(m["content"] for m in messages if m["role"] == "user"))
        if task == "nc_classify_patterns":
            first = body["patterns"][0]["id"]
            bad.setdefault("id", first)
            if bad["id"] == first:
                return json.dumps({"patterns": [{"id": "nope"}]})
        return _answer(task, messages, major)
    monkeypatch.setattr(server.aip, "ApprovedGateway", lambda cls, approved, folder: Gateway("public", "fake", fake=flaky))
    c.get(f"/api/jobs/{jid}/catalogue")
    c.post(f"/api/jobs/{jid}/catalogue/design/prepare")
    _approve(c, jid, "catalogue_design")
    assert c.post(f"/api/jobs/{jid}/catalogue/design/generate").status_code == 200
    c.post(f"/api/jobs/{jid}/catalogue/classify/prepare")
    _approve(c, jid, "catalogue_classify")
    r = c.post(f"/api/jobs/{jid}/catalogue/classify/generate")
    assert r.status_code == 200, r.text
    assert r.json()["patterns"] > 0 and len(r.json()["failed"]) == 1          # one batch failed, the rest kept
    d = c.get(f"/api/jobs/{jid}/catalogue").json()
    assert d["preview"]["not_linked_share"] < 0.05                     # the local placement fills the gaps


def test_partial_case_ids_give_the_real_transitions(tmp_path, monkeypatch):
    """A file with case IDs on only some of the work (here a third of the cycles): the map's arrows come from
    those cases and follow the real order, and the order is kept for the rest."""
    import random
    from datetime import datetime, timedelta
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api import server
    from app.core import jobs
    from app.nocase.ai_gateway import Gateway
    rnd = random.Random(5)
    rows, truth, t0 = [], [], datetime(2026, 4, 6, 8)
    for d in range(15):
        for u in range(4):
            t = t0 + timedelta(days=d, minutes=10 * u)
            for k in range(3):
                case = f"REQ-{d:02d}{u}{k}" if rnd.random() < 0.34 else None
                for stage, step, app_, screens in FLOW:
                    for _ in range(rnd.randint(3, 6)):
                        t += timedelta(seconds=rnd.randint(20, 90))
                        rows.append({"date_time": t, "user": f"u{u}", "Application_name": app_,
                                     "title": rnd.choice(screens).format(c=rnd.choice(COMPANIES), n=rnd.randint(10000, 99999)),
                                     "activity_alias_name": "Click_Ok", "active_time": rnd.randint(5, 40), "request_id": case})
                        truth.append(step)
                t += timedelta(minutes=45)
    path = tmp_path / "cases.parquet"
    pd.DataFrame(rows).to_parquet(path, index=False)
    c = TestClient(server.app)
    jid = c.post("/api/jobs/from-path", json={"path": str(path), "dataset_class": "public", "new_process": "Vendor setup"}).json()["job"]["job_id"]
    sug = c.get(f"/api/jobs/{jid}/profile").json()["nocase"]["suggested"]
    sug["case_id"] = "request_id"
    r = c.post(f"/api/jobs/{jid}/convert/nocase", json={"columns": sug, "dataset_class": "public"})
    assert r.status_code == 200, r.text
    folder = jobs.job_folder(jid)
    major = _truth_of_patterns(folder, truth)
    monkeypatch.setattr(server.aip, "ApprovedGateway",
                        lambda cls, approved, folder: Gateway("public", "fake", fake=lambda t, m: _answer(t, m, major)))
    c.get(f"/api/jobs/{jid}/catalogue")
    c.post(f"/api/jobs/{jid}/catalogue/design/prepare")
    _approve(c, jid, "catalogue_design")
    assert c.post(f"/api/jobs/{jid}/catalogue/design/generate").status_code == 200
    assert c.post(f"/api/jobs/{jid}/catalogue/apply", json={"by": "T"}).status_code == 200
    c.post(f"/api/jobs/{jid}/context/confirm", json={"by": "T", "no_documents_reason": "test"})
    assert c.post(f"/api/jobs/{jid}/run", json={"use_ai": False}).status_code == 200
    for _ in range(240):
        if not c.get(f"/api/jobs/{jid}/run").json().get("running"):
            break
        time.sleep(0.5)
    m = c.get(f"/api/jobs/{jid}/map").json()
    assert m["flow_basis"] == "cases" and m["observed_cases"] >= 10
    arrows = {(e["source"], e["target"]) for e in m["edges"] if e["kind"] == "observed" and not e.get("boundary")}
    chain = {(FLOW[i][1], FLOW[i + 1][1]) for i in range(len(FLOW) - 1)}
    assert chain <= arrows                                  # every real hand-over is drawn
    assert len(arrows - chain) <= 1                         # and hardly anything else


def test_control_labels_stay_visible_but_slot_names_do_not():
    import pandas as pd
    from app.nocase.engine import discover as D
    rows = []
    for i in range(6):
        for f in ("Navigate to Zorblax Notes", "Click Zorblax Notes", "Field Zorblax", "Select Zorblax Tab", "Edit Zorblax"):
            rows.append({"actor": f"u{i}", "app": "Tool", "action_clean": f})
        rows.append({"actor": f"u{i}", "app": "Tool", "action_clean": "Select Quuxcorp"})
    ev = pd.DataFrame(rows)
    assert "zorblax" in D.action_vocabulary(ev, set())
    assert "zorblax" not in D.action_vocabulary(ev, {"zorblax"})          # a name slot keeps it hidden
    assert "quuxcorp" not in D.action_vocabulary(ev, set())               # one form only: not a control word


def test_work_vocabulary_lists_unshown_actions_within_budget():
    import pandas as pd
    from app.nocase.engine.catalogue import work_vocabulary
    cat = pd.DataFrame({"app": ["A", "A", "B", "B"], "screen": ["s", "s", "t", "t"],
                        "action": ["Click Save", "Click Receive", "Open Queue", ""],
                        "events": [50, 20, 9, 4], "hours": [3.0, 1.0, 2.0, 0.5]},
                       index=["A|s|Click Save", "A|s|Click Receive", "B|t|Open Queue", "B|t|"])
    voc = work_vocabulary(cat, {"A|s|Click Save"}, 500)
    flat = {(v["app"], a["action"]) for v in voc for a in v["actions"]}
    assert ("A", "Click Receive") in flat and ("B", "Open Queue") in flat and ("B", "t") in flat
    assert ("A", "Click Save") not in flat
    assert work_vocabulary(cat, set(), 0) == []


def test_retry_stays_within_the_request_budget():
    from app.api import catalogue_ai as A
    from app.core.config import settings
    body = {"codebook": {"stages": []}, "patterns": [{"id": f"p{i}", "app": "A", "screen": "s" * 40, "action": "a" * 40}
                                                     for i in range(60)]}
    first = A._tokens(A.messages(A.CLASSIFY, body))
    msgs = A.retry_messages(A.CLASSIFY, body, "{" + "x" * 60000 + "}", ["p1 is missing"] * 30)
    budget = int(settings()["nocase"]["catalogue"]["classify_tokens"])
    assert sum(len(m["content"]) for m in msgs) // 4 <= max(budget, first) + 400
    assert "broke these rules" in msgs[-1]["content"]


def test_work_vocabulary_counts_survive_masking():
    """A large event count must reach the AI as a number: the request stays valid JSON after masking."""
    import json
    import pandas as pd
    from app.nocase.engine.catalogue import work_vocabulary
    from app.nocase.payloads import scrub_text
    cat = pd.DataFrame({"app": ["A", "A"], "screen": ["s", "s"], "action": ["Click Save", "View Change Personal Data"],
                        "events": [50, 12345], "hours": [3.0, 1.0]}, index=["A|s|Click Save", "A|s|View"])
    body = {"work_vocabulary": work_vocabulary(cat, {"A|s|Click Save"}, 500)}
    out = json.loads(scrub_text(json.dumps(body))[0])
    assert out["work_vocabulary"][0]["actions"][0]["events"] == 12345


def test_requests_fit_the_smallest_usable_provider(tmp_path, monkeypatch):
    """A provider that is rate-limited hands over to the next one, so every catalogue request must fit the
    SMALLEST usable provider of its route (here 8,000 tokens per minute, answer included) - measured on the
    request as it is sent, not on its parts."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.api import catalogue_ai as A
    from app.api import server
    from app.core import ai_client as ac
    from app.core.config import settings
    small = {"big": {"context_tokens": 1000000, "limits": {}}, "tiny": {"context_tokens": 131072, "limits": {"tpm": 8000}}}
    monkeypatch.setattr(ac, "providers", lambda: small)
    monkeypatch.setattr(ac, "usable", lambda p: (True, None))
    monkeypatch.setattr(ac, "route", lambda task: ["big", "tiny"])
    out = int(settings()["ai"]["max_output_tokens"])
    assert A.token_cap(A.DESIGN) <= 8000 - out and A.token_cap(A.CLASSIFY) <= 8000 - out
    c = TestClient(server.app)
    path, _ = _file(tmp_path)
    jid = _job(c, path)
    job = server._job(jid)
    _, cat, co, design = server._cat_parts(job)
    msgs = A.messages(A.DESIGN, design)
    assert design["patterns"] and ac.estimate_tokens(msgs) <= 8000
    for part in A.classify_payloads(cat, co, {"stages": [{"name": "S", "steps": [{"name": "X"}]}]}, set()):
        assert ac.estimate_tokens(A.messages(A.CLASSIFY, part)) <= 8000
