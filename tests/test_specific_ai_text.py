"""The step summary and the readout must be specific: vague first answers are sent back once, never thrown away.

Run with:  pytest -q tests/test_specific_ai_text.py
"""
from app.api import readout as ro
from app.api import stage_explain as sx

PAYLOAD = {"stage": "Recording Goods Receipt", "step_facts": {"hours": 1.1, "people": 6,
           "main_screens": [{"name": "Manage Goods Receipt"}], "main_actions": [{"name": "Click Post"}]},
           "applications": [{"application": "SAP Logon"}], "activity_title_patterns": [], "level4_activities": []}
BASE = {"stage_business_summary": "x", "confidence": "Low", "evidence_limitations": "x",
        "key_work_patterns": [{"title": "t", "business_meaning": "m"}], "proposed_level4_steps": [{"name": "n", "rationale": "r"}],
        "possible_friction_points": [], "questions_for_sme": [], "level4_summaries": [],
        "summary_evidence": [{"point": "p", "data": "d"}, {"point": "p2", "data": "d2"}]}


def test_vague_step_summary_is_sent_back_once():
    vague = {**BASE, "step_summary": "Users perform various interactions related to the work."}
    run = sx.checker(PAYLOAD)
    first = run(vague)
    assert any("vague" in e for e in first) and any("real application" in e for e in first)
    assert not run(vague)                     # the retry is held to the structure only


def test_specific_step_summary_passes():
    good = {**BASE, "step_summary": "Six people post goods receipts on Manage Goods Receipt in SAP Logon, about 1.1 hours."}
    assert not sx.checker(PAYLOAD)(good)


def test_missing_summary_is_a_structure_error():
    assert any("step_summary" in e for e in sx.check({**BASE}, PAYLOAD))


EV = {"evidence_catalog": [{"id": "E12", "topic": "Hours by approved process step",
                            "observed_fact": "Post Approval Email Correspondence: 390.7h (91% of process hours)"},
                           {"id": "E16", "topic": "Longest waits",
                            "observed_fact": "T10 Check -> T05 Print: median 21.5 h wait in 102 cases"}],
      "steps_in_business_order": []}


def _readout(**over):
    r = {"headline": "Email follow-up takes most of the PO work", "transformation_objective": "o",
         "executive_message": "Post Approval Email Correspondence holds 91% of process hours.", "orchestrator_role": "r",
         "findings": [{"headline": "Post Approval Email Correspondence takes 390.7h", "interpretation": "i", "evidence_id": "E12"},
                      {"headline": "T10 Check waits before T05 Print", "interpretation": "21.5 h median", "evidence_id": "E16"}],
         "risks": [{"headline": "h", "interpretation": "i", "evidence_id": "E16"}],
         "interventions": [{"title": "Template replies in Post Approval Email Correspondence", "evidence_id": "E12"},
                           {"title": "Batch T05 Print after T10 Check", "evidence_id": "E16"}],
         "agents": [{"title": "a"}], "outcomes": [{"title": "a"}, {"title": "b"}], "decisions": ["d"]}
    r.update(over)
    return r


def test_readout_numbers_from_the_catalog_are_allowed_others_are_not():
    assert not ro.checker(EV)(_readout())
    bad = _readout(executive_message="Post Approval Email Correspondence holds 87% of process hours.")
    assert any("87" in e for e in ro.check(bad, EV))


def test_generic_readout_is_sent_back_once():
    generic = _readout(headline="Streamline processes",
                       findings=[{"headline": "Work is fragmented", "interpretation": "various tools", "evidence_id": "E12"},
                                 {"headline": "Waits exist", "interpretation": "i", "evidence_id": "E16"}])
    run = ro.checker(EV)
    first = run(generic)
    assert any("vague" in e for e in first) and any("names no step" in e for e in first)
    assert not run(generic)


def test_a_usable_first_answer_is_kept_when_the_wording_retry_cannot_be_sent():
    import json
    from app.nocase.ai_gateway import Gateway

    class G(Gateway):
        n = 0

        def why_not(self, task):
            return None

        def _call(self, task, messages, prefer):
            G.n += 1
            if G.n == 1:
                return json.dumps(_readout(findings=[{"headline": "Post Approval Email Correspondence takes 390.7h",
                                                     "interpretation": "i", "evidence_id": "E12"},
                                                    {"headline": "Waits exist", "interpretation": "i", "evidence_id": "E16"}])), "p", "m"
            raise RuntimeError("rate limited")
    ans = G("public", "online").ask(ro.TASK, [{"role": "user", "content": "x"}], ro.checker(EV))
    assert ans.ok and ans.data["findings"][1]["headline"] == "Waits exist" and any("first answer" in n for n in ans.notes)


def test_plan_sizes_are_allowed_but_invented_targets_are_not():
    ok = _readout(interventions=[{"title": "Template replies in Post Approval Email Correspondence", "evidence_id": "E12",
                                  "validation_gate": "2-week pilot on 20 POs"},
                                 {"title": "Batch T05 Print after T10 Check", "evidence_id": "E16"}])
    assert not ro.check(ok, EV)
    bad = _readout(interventions=[{"title": "Template replies in Post Approval Email Correspondence", "evidence_id": "E12",
                                   "validation_gate": "cut e-mail time by 50%"},
                                  {"title": "Batch T05 Print after T10 Check", "evidence_id": "E16"}])
    assert any("50" in e for e in ro.check(bad, EV))


def test_design_adds_a_level4_activity_the_codebook_forgot():
    from app.api import catalogue_ai as ca
    body = {"patterns": [{"id": "pa", "app": "Outlook"}, {"id": "pb", "app": "Excel"}]}
    data = {"codebook": {"stages": [{"name": "S", "steps": [{"name": "Follow up", "activities": [{"name": "Reply"}]}]}]},
            "patterns": [{"id": "pa", "step": "Follow up", "activity": "Review inbox", "confidence": "high"},
                         {"id": "pb", "step": "Follow up", "activity": "Reply", "confidence": "low"}]}
    assert not ca.check_design(data, body)
    assert {"name": "Review inbox"} in data["codebook"]["stages"][0]["steps"][0]["activities"]
    # an approved codebook (classification) is never extended
    cls = {"patterns": [{"id": "pa", "step": "Follow up", "activity": "Something new", "confidence": "high"},
                        {"id": "pb", "step": "Follow up", "activity": "Reply", "confidence": "low"}]}
    cb = {"stages": [{"name": "S", "steps": [{"name": "Follow up", "activities": [{"name": "Reply"}]}]}]}
    assert any("not a Level 4 activity" in e for e in ca.check_classify(cls, {**body, "codebook": cb}))
