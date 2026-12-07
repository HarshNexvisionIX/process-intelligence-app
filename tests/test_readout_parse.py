"""The readout answer is found however the model wraps it."""
from app.api import readout
from app.core.narrative import parse_reply


def test_the_longest_object_is_the_answer_not_a_small_example_before_it():
    text = 'Each item cites {"evidence_id": "E02"}. Answer:\n{"headline": "h", "findings": [{"evidence_id": "E01"}]}'
    assert parse_reply(text)["headline"] == "h"
    assert parse_reply('{"a": 1}') == {"a": 1} and parse_reply("no json") is None


def test_a_wrapped_answer_is_unwrapped_in_place():
    ev = {"evidence_catalog": [{"id": "E01", "topic": "t"}], "steps_in_business_order": []}
    r = {"TransformationReadoutResult": {"headline": "h", "transformation_objective": "o", "executive_message": "m",
                                         "orchestrator_role": "r", "findings": [], "risks": []}}
    problems = readout.check(r, ev)
    assert r["headline"] == "h" and not any("'headline' is missing" in p for p in problems)
