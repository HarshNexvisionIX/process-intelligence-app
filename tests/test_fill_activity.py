"""Case ID mode: events with a case but no activity take the activity of the nearest labelled event of their case."""
import duckdb
import pandas as pd

from app.core.ingest import fill_activity_sql


def test_nearest_labelled_event_of_the_case():
    con = duckdb.connect()
    t = pd.Timestamp("2026-01-01 09:00")
    df = pd.DataFrame({"case_id": ["A"] * 5 + ["B"] * 2,
                       "activity": ["Open", None, None, "Close", None, None, None],
                       "ts_start": [t, t + pd.Timedelta(seconds=10), t + pd.Timedelta(seconds=95),
                                    t + pd.Timedelta(seconds=100), t + pd.Timedelta(seconds=200), t, t],
                       "src_row": range(7)})
    con.register("d", df)
    out = con.execute(fill_activity_sql("SELECT * FROM d", {}) + " ORDER BY src_row").df()
    assert list(out["activity"][:5]) == ["Open", "Open", "Close", "Close", "Close"]
    assert list(out["activity_filled"][:5]) == [False, True, True, False, True]
    assert out["activity"][5:].isna().all() and not out["activity_filled"][5:].any()   # no label in the case
    off = con.execute(fill_activity_sql("SELECT * FROM d", {"fill_missing_activity": False})).df()
    assert off["activity"].isna().sum() == 5 and not off["activity_filled"].any()
