"""The case rule (intake.min_case_coverage, 50%): a case mapping whose case IDs fill under half of the rows in
scope is refused (the file goes the no-case way); from half up the rows without a case ID are left out of the case
analysis and counted - they never block it."""
from datetime import datetime, timedelta

import pandas as pd

from app.core.config import settings
from app.core.db import connect
from app.core.ingest import open_source
from app.core.mapping import validate_mapping

RULE = float(settings()["intake"]["min_case_coverage"])


def _file(tmp_path, cover, name):
    rows, t = [], datetime(2026, 3, 2, 8)
    n_cases = 200
    for c in range(n_cases):
        for k, a in enumerate(["Open", "Check", "Approve", "Close"]):
            rows.append({"case": f"C{c:04d}" if (c * 4 + k) % 100 < cover * 100 else None, "act": a,
                         "ts": (t + timedelta(hours=c, minutes=5 * k)).strftime("%Y-%m-%d %H:%M:%S")})
    p = tmp_path / name
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


def _mapping(drop=False):
    return {"case_id": "case", "activity": "act", "timestamp": "ts", "timestamp_format": "iso",
            "scope": {"drop_missing_case": drop}}


def _check(tmp_path, cover, drop=False):
    con = connect()
    p = _file(tmp_path, cover, f"f{int(cover * 100)}{drop}.csv")
    open_source(con, p, tmp_path / "w")
    return validate_mapping(con, _mapping(drop), con.execute("SELECT COUNT(*) FROM src").fetchone()[0])


def test_under_half_is_refused_even_with_leave_out_ticked(tmp_path):
    for drop in (False, True):
        checks = _check(tmp_path, 0.4, drop)
        err = [c for c in checks if c.severity == "error" and not c.ok]
        assert err and err[0].name == "Case ID coverage" and "No case ID" in err[0].message


def test_half_or_more_converts_and_rows_without_a_case_are_left_out_not_blocking(tmp_path):
    checks = _check(tmp_path, 0.7)
    assert not [c for c in checks if c.severity == "error" and not c.ok]
    case = next(c for c in checks if c.name == "Case ID completeness")
    assert "left out of the case analysis" in case.message


def test_quality_rows_without_a_case_are_counted_not_a_failure_until_under_half(tmp_path):
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_quality import quality_of
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    some = quality_of(tmp_path / "a", "--missing-case", "0.2")["checks"]["required_fields"]
    assert some.status == "warn" and "left out of the case analysis" in some.shown
    most = quality_of(tmp_path / "b", "--missing-case", "0.6")["checks"]["required_fields"]
    assert most.status == "fail" and "No case ID" in (most.fix or "")
