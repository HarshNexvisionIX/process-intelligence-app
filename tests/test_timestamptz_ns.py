"""A time column that carries a time zone is read with its own offset whatever DuckDB calls its type: DuckDB 2 reads
nanosecond ones (pandas' default) as TIMESTAMPTZ_NS, which does not cast to TIMESTAMP - read as "native" every
value became NULL and a whole file was dropped as "unreadable time"."""
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.db import connect
from app.core.mapping import detect_timestamp_format, timestamp_sql


def test_every_timezone_type_name_is_native_tz():
    con = connect()
    con.execute("CREATE TABLE t AS SELECT TIMESTAMPTZ '2026-03-02 08:00:00+00' AS d")
    for name in ("TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ", "TIMESTAMPTZ_NS", "timestamptz_ns"):
        assert detect_timestamp_format(con, "t", "d", name)[0] == "native_tz", name
    for name in ("TIMESTAMP", "TIMESTAMP_NS", "DATE"):
        assert detect_timestamp_format(con, "t", "d", name)[0] == "native", name


def test_a_nanosecond_utc_parquet_column_keeps_every_value(tmp_path):
    f = tmp_path / "ns.parquet"
    rng = pd.date_range("2026-03-02 08:00", periods=50, freq="3min", tz="UTC")
    pq.write_table(pa.table({"d": pa.array(rng).cast(pa.timestamp("ns", tz="UTC"))}), f)
    con = connect()
    con.execute(f"CREATE VIEW s AS SELECT * FROM read_parquet('{f.as_posix()}')")
    dtype = con.execute("DESCRIBE s").fetchall()[0][1]
    fmt, _ = detect_timestamp_format(con, "s", "d", dtype)
    got = con.execute(f"SELECT COUNT({timestamp_sql('d', fmt, 'Asia/Kolkata')}), MIN({timestamp_sql('d', fmt)}) FROM s").fetchone()
    assert got[0] == 50 and str(got[1]) == "2026-03-02 08:00:00"
