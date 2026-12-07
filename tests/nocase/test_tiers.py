"""Evidence tiers: container time with nothing on screen leaves the steps; a calendar never stays in a step."""
import pandas as pd

from app.nocase.engine import tiers

PACK = {"stages": [{"name": "Ordering", "steps": [
    {"name": "Track purchase orders", "description": "Follow up orders with suppliers",
     "activities": [{"name": "Chase supplier"}]},
    {"name": "Record receipt", "description": "Goods receipt in the ERP"}]}]}


def _run(rows, labels=None):
    units = pd.DataFrame([{"unit_id": u, "app": a, "screen_clean": s, "action_clean": c} for u, a, s, c in
                          {(r[1], r[2], r[3], r[4]) for r in rows}])
    ev = pd.DataFrame([{"eid": r[0], "unit_id": r[1], "step": r[5], "stage": "Ordering" if r[5] else None,
                        "step_source": r[6], "step_status": "confirmed" if r[5] else "unassigned"} for r in rows])
    return tiers.apply(ev, units, pd.Series(labels or {}, dtype=object), PACK).set_index("eid")


def test_tiers_and_general_time():
    rows = [
        (1, "u1", "Outlook", "Inbox - someone@x.com", "Inbox Outlook", "Track purchase orders", "rule"),
        (2, "u1", "Outlook", "Inbox - someone@x.com", "Inbox Outlook", "Track purchase orders", "rule"),
        (3, "u2", "Outlook", "Supplier orders folder", "Inbox Outlook", "Track purchase orders", "rule"),
        (4, "u3", "Outlook", "RE: Quarterly budget", "Replied Email", "Track purchase orders", "rule"),
        (5, "u4", "Outlook", "Calendar", "Calendar", "Track purchase orders", "rule"),
        (6, "u5", "Excel", "", "excel", None, "unassigned"),
        (7, "u6", "ERP", "Goods receipt", "Click Save", "Record receipt", "source_label"),
    ]
    out = _run(rows, labels={2: "Some export task", 5: "Some export task"})
    assert pd.isna(out.at[1, "step"]) and out.at[1, "step_status"] == "general"      # inbox, no label
    assert out.at[2, "step"] == "Track purchase orders" and out.at[2, "evidence"] == "label"
    assert out.at[3, "evidence"] == "match"
    assert out.at[4, "evidence"] == "specific"
    assert pd.isna(out.at[5, "step"]) and out.at[5, "evidence"] == "general"        # calendar, even with a label
    assert out.at[6, "step_status"] == "general"                                    # blank workbook, unlinked
    assert out.at[7, "evidence"] == "source"


def test_disabled_changes_nothing(monkeypatch):
    monkeypatch.setattr(tiers, "_cfg", lambda: {"enabled": False})
    rows = [(1, "u1", "Outlook", "Inbox", "Inbox Outlook", "Track purchase orders", "rule")]
    out = _run(rows)
    assert out.at[1, "step"] == "Track purchase orders" and pd.isna(out.at[1, "evidence"])

