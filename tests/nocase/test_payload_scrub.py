"""A few raw screens (an e-mail, an ID, a long number, a window-title ending, a name with its role) are masked in
place before the guard, so they no longer stop a whole AI request; the app's own unit ids stay readable."""
import pytest

from app.nocase.payloads import PayloadError, guard, problems, scrub_messages


def test_scrubbed_messages_pass_the_guard_and_keep_unit_ids():
    user = ("Units without a step (id | app | screen | click | share):\n"
            "U00012 | Outlook | Inbox - jane.doe@example.com | Reply | 12.5%\n"
            "U00013 | SAP | Purchase order 4500012345 | Save | 3.0%\n"
            "U00014 | Chrome | Supplier portal AB12345CD | Open | 1.0%\n"
            "U00015 | Excel | PO tracker | Type | 2.0%\n"
            "Prepared by:\nJane Smith\n"
            "S001 | Outlook | Inbox | clicks: Reply | 1.0% | with: Weekly report - Outlook")
    msgs = [{"role": "system", "content": "Fixed instructions 2026."}, {"role": "user", "content": user}]
    with pytest.raises(PayloadError):
        guard(msgs[1:])
    out = scrub_messages(msgs)
    assert out[0] == msgs[0]                                   # the app's own system text is untouched
    text = out[1]["content"]
    assert problems(text) == [] and guard(out[1:])
    for uid in ("U00012", "U00013", "U00014", "U00015"):
        assert uid in text                                     # unit ids are not masked as numbers
    assert "U00015 | Excel | PO tracker | Type | 2.0%" in text  # clean lines are unchanged
    assert "example.com" not in text and "4500012345" not in text and "AB12345CD" not in text
    assert len(text.splitlines()) == len(user.splitlines())


def test_scrub_is_stable_so_approved_fingerprints_match():
    from app.api.ai_packages import fingerprint
    msgs = [{"role": "user", "content": "U00012 | Outlook | Inbox - a.b@example.com | Reply | 1.0%"}]
    assert fingerprint(scrub_messages(msgs)) == fingerprint(scrub_messages(msgs))
    assert scrub_messages(scrub_messages(msgs)) == scrub_messages(msgs)


def test_approval_matches_the_masked_request_that_was_prepared():
    """Prepare keeps the masked request; send must compare the approval with the masked request too."""
    from app.api import ai_packages as aip
    msgs = [{"role": "system", "content": "Name the groups."},
            {"role": "user", "content": "Group G01: Inbox - jane.doe@example.com, Calendar - @example.com"}]
    gw = aip.PreviewGateway("public")
    gw.ask("t", msgs, lambda d: [])
    assert gw.packages and gw.packages[0]["fingerprint"] == aip.sent_fingerprint(msgs)
    assert aip.sent_fingerprint(msgs) != aip.fingerprint(msgs)          # masking changed the request


def test_json_numbers_written_by_json_dumps_stay_numbers():
    """json.dumps writes '"share": 0.1234' (a space after the colon): such computed values are kept, so the
    request stays valid JSON; a long number inside text is still masked."""
    import json
    from app.nocase.payloads import guard, scrub_messages
    body = json.dumps({"share_of_hours": 0.1234, "events": 41175, "screens": {"PO 4500012345 - Message": 0.25}})
    out = scrub_messages([{"role": "user", "content": body}])[0]["content"]
    data = json.loads(out)
    assert data["share_of_hours"] == 0.1234 and data["events"] == 41175
    assert "4500012345" not in out
    guard([{"role": "user", "content": out}])


def test_always_masked_words_never_reach_the_ai(monkeypatch):
    """A client's own name listed in nocase.payload.always_mask is replaced everywhere, in any letter case."""
    from app.core import config
    from app.nocase import payloads
    s = config.settings()
    monkeypatch.setitem(s["nocase"]["payload"], "always_mask", ["Acme Group", "acmeco"])
    out, counts = payloads.scrub_text("Inbox - ACME GROUP Purchasing | AcmeCo SAP | Acmeco2")
    assert "acme" not in out.lower().replace("acmeco2", "") and counts["always-masked words"] == 2
    assert "Acmeco2" in out                                     # only whole words
