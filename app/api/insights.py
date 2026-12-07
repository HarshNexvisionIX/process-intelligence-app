"""Data Insights (adopted from ProcessLens): deterministic, no AI.

Computed from the converted events of an analysis:
    no case ID  nc_events_clean.parquet (after cleaning; actor is already a salted hash)
    case ID     events.parquet (resource is the mapped user column)
People are shown as P01, P02 ... (ordered by hours, then by the hash), never by name or ID. Devices are not a
standard column: when the export had none, the section says so instead of guessing.
"""
from __future__ import annotations

import re
from pathlib import Path

import duckdb

COPY_WORDS = ("copy", "paste", "ctrl+c", "ctrl+v", "clipboard")


def _qi(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _q(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _cols(con, path: Path) -> set[str]:
    return {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path.as_posix()}')").fetchall()}


def build(folder: Path, mode: str, min_active_days: int = 5, scope: str = "all", job: dict | None = None) -> dict:
    """scope: all | process | non_process (app/api/process_scope.py decides which events are process work). The
    people masks P01, P02 ... are made on ALL events, so a person keeps the same label in every scope."""
    from app.api import process_scope as ps
    path = folder / ("nc_events_clean.parquet" if mode == "nocase" else "events.parquet")
    if not path.exists():
        return {"available": False, "reason": "Convert the data first (Import data)."}
    con = duckdb.connect()
    cols = _cols(con, path)
    split = ps.split_sql(folder, {**(job or {}), "mode": mode}, cols)
    scope = scope if scope in ps.SCOPES and split["available"] else "all"
    if mode == "nocase":
        who, app, act, scr = "actor", "app", "action_clean", "screen_clean"
        secs = "COALESCE(active_s, 0)" if "active_s" in cols else "0"
    else:
        who = "resource" if "resource" in cols else None
        app = "application" if "application" in cols else None
        act, scr = "activity", None
        dur = "epoch(ts_end) - epoch(ts_start)" if "ts_end" in cols else "NULL"
        secs = f"COALESCE(active_s, {dur}, 0)" if "active_s" in cols else f"COALESCE({dur}, 0)"
    ts = "ts" if mode == "nocase" else ("ts_start" if "ts_start" in cols else "timestamp")
    who_sql = f"CAST({who} AS VARCHAR)" if who else "'(no user column)'"
    app_sql = f"COALESCE(CAST({app} AS VARCHAR), '(no application)')" if app else "'(no application column)'"
    flag = split["process"] if split["available"] else "TRUE"
    why = split["why"] if split["available"] else "NULL"
    scr_sql = f"CAST({scr} AS VARCHAR)" if scr else "NULL"
    # copy / paste: the export's own count column when it has one ("copy_paste": copies in the event), else a
    # keyword match on the click names (the activity and any click / alias column)
    cp_col = next((c for c in sorted(cols) if re.search(r"copy.?paste|clipboard", c, re.I)), None)
    click_cols = [act] + [c for c in sorted(cols) if c != act and re.search(r"alias|action|click", c, re.I)]
    click_sql = "COALESCE(" + ", ".join(f"CAST({_qi(c)} AS VARCHAR)" for c in click_cols) + ")"
    cp_sql = f"COALESCE(TRY_CAST({_qi(cp_col)} AS DOUBLE), 0)" if cp_col else "0"
    con.execute(f"""CREATE VIEW ev_all AS SELECT {ts} AS ts, {who_sql} AS who, {app_sql} AS app,
                   CAST({act} AS VARCHAR) AS act, {click_sql} AS click, {cp_sql} AS cp, {scr_sql} AS scr, {secs} AS secs,
                   COALESCE({flag}, FALSE) AS is_process,
                   {why} AS why FROM read_parquet('{path.as_posix()}')
                   WHERE {ts} IS NOT NULL""")
    # pad to the width of the largest number (lpad cuts longer text, so a fixed width of 2 merged P100+ into P10..P99)
    con.execute("""CREATE VIEW masks AS SELECT who, 'P' || lpad(CAST(row_number() OVER (ORDER BY SUM(secs) DESC,
                   hash(who)) AS VARCHAR), CAST(greatest(2, length(CAST(COUNT(*) OVER () AS VARCHAR))) AS INTEGER), '0') AS person
                   FROM ev_all GROUP BY who""")
    keep = {"all": "TRUE", "process": "is_process", "non_process": "NOT is_process"}[scope]
    con.execute(f"CREATE VIEW ev AS SELECT * FROM ev_all WHERE {keep}")
    con.execute("CREATE VIEW e AS SELECT ev.*, m.person, CAST(ts AS DATE) AS day FROM ev JOIN masks m USING (who)")
    scope_info = {"value": scope, "available": split["available"], "basis": split.get("basis"),
                  "reason": split.get("reason"),
                  **_q(con, """SELECT COUNT(*) AS events_all, SUM(secs)/3600.0 AS hours_all,
                               COUNT(*) FILTER (WHERE is_process) AS events_process,
                               SUM(secs) FILTER (WHERE is_process)/3600.0 AS hours_process FROM ev_all""")[0]}
    non_process = _non_process(con) if split["available"] else None

    o = _q(con, """SELECT COUNT(*) AS events, COUNT(DISTINCT person) AS participants, COUNT(DISTINCT app) AS apps,
                   COUNT(DISTINCT day) AS days, MIN(day) AS first_date, MAX(day) AS last_date,
                   SUM(secs) / 3600.0 AS hours FROM e""")[0]
    o["first_date"], o["last_date"] = str(o["first_date"]), str(o["last_date"])
    daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, COUNT(DISTINCT person) AS participants, COUNT(*) AS events, "
                    "SUM(secs)/3600.0 AS hours FROM e GROUP BY day ORDER BY day")
    people = _q(con, f"""SELECT person AS participant, COUNT(DISTINCT day) AS active_days, COUNT(*) AS events,
                        SUM(secs)/3600.0 AS hours, CAST(MIN(day) AS VARCHAR) AS first_seen,
                        CAST(MAX(day) AS VARCHAR) AS last_seen,
                        CASE WHEN COUNT(DISTINCT day) >= {int(min_active_days)} THEN 'Regular' ELSE 'Occasional' END
                        AS attendance FROM e GROUP BY person ORDER BY person""")
    attendance = _q(con, "SELECT DISTINCT person AS participant, CAST(day AS VARCHAR) AS date FROM e")
    apps = _q(con, "SELECT app AS application, COUNT(*) AS events, COUNT(DISTINCT person) AS participants, "
                   "SUM(secs)/3600.0 AS hours FROM e GROUP BY app ORDER BY hours DESC, events DESC")
    app_daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, app AS application, SUM(secs)/3600.0 AS hours "
                        "FROM e GROUP BY day, app ORDER BY day")
    hour = _q(con, "SELECT hour(ts) AS hour, COUNT(*) AS events, SUM(secs)/3600.0 AS hours FROM e GROUP BY 1 "
                   "ORDER BY 1")
    weekday = _q(con, "SELECT isodow(ts) AS weekday, COUNT(*) AS events, SUM(secs)/3600.0 AS hours FROM e "
                      "GROUP BY 1 ORDER BY 1")
    con.execute("""CREATE VIEW sw AS SELECT person, day, app, LAG(app) OVER (PARTITION BY person, day ORDER BY ts)
                   AS prev FROM e""")
    switches = _q(con, "SELECT COUNT(*) AS n FROM sw WHERE prev IS NOT NULL AND prev <> app")[0]["n"]
    switch_daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, COUNT(*) AS switches FROM sw WHERE prev IS NOT NULL "
                           "AND prev <> app GROUP BY day ORDER BY day")
    switch_flows = _q(con, "SELECT prev AS from_application, app AS to_application, COUNT(*) AS switches FROM sw "
                           "WHERE prev IS NOT NULL AND prev <> app GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 25")
    if cp_col:
        copy = _q(con, "SELECT app AS application, COALESCE(click, act) AS action, CAST(SUM(cp) AS BIGINT) AS events "
                       "FROM e WHERE cp > 0 GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 25")
        copy_total = int(_q(con, "SELECT COALESCE(SUM(cp), 0) AS n FROM e WHERE cp > 0")[0]["n"])
        copy_basis = f"the export's {cp_col.removeprefix('attr_')} column (copy / paste actions counted in each event)"
    else:
        like = " OR ".join(f"lower(click) LIKE '%{w}%'" for w in COPY_WORDS)
        copy = _q(con, f"SELECT app AS application, click AS action, COUNT(*) AS events FROM e WHERE {like} "
                       "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 25")
        copy_total = int(_q(con, f"SELECT COUNT(*) AS n FROM e WHERE {like}")[0]["n"])
        copy_basis = "a keyword match on the click names (copy, paste, Ctrl+C / Ctrl+V, clipboard)"
    top_actions = _q(con, "SELECT act AS action, COUNT(*) AS events FROM e WHERE act IS NOT NULL GROUP BY 1 "
                          "ORDER BY 2 DESC LIMIT 15")
    con.close()
    regular = sum(1 for p in people if p["attendance"] == "Regular")
    return {"available": True, "source": path.name, "scope": scope_info, "non_process": non_process, "overview": o,
            "participation": {"daily": daily, "people": people, "attendance": attendance,
                              "regular": regular, "occasional": len(people) - regular,
                              "min_active_days": min_active_days,
                              "devices": None, "devices_note": "No device column is part of the standard columns; "
                                                               "people are counted by the user column."},
            "applications": {"by_app": apps, "daily": app_daily},
            "time": {"hour_of_day": hour, "weekday": weekday},
            "interactions": {"switches": int(switches), "switch_daily": switch_daily, "switch_flows": switch_flows,
                             "copy_paste": copy, "copy_paste_events": copy_total, "copy_paste_basis": copy_basis,
                             "top_actions": top_actions},
            "notes": ([f"Showing {'process work only' if scope == 'process' else 'non-process work only'} "
                       f"({split['basis']}; the rest is non-process)."] if scope != "all" else [])
                     + ["Hours are active time where the export has it; otherwise end minus start; events without "
                      "either count as 0 hours.",
                      "Application switches are consecutive events of one person on one day in different "
                      "applications: navigation, not case handoffs.",
                      f"Copy / paste comes from {copy_basis}; it shows possible manual re-keying, not proven waste."]}


def _non_process(con) -> dict:
    """Every non-process hour, for review: by reason, application, screen, person and day (all events)."""
    tot = _q(con, """SELECT COUNT(*) FILTER (WHERE NOT is_process) AS events, SUM(secs) FILTER (WHERE NOT is_process)
                     / 3600.0 AS hours, COUNT(*) AS events_all, SUM(secs) / 3600.0 AS hours_all FROM ev_all""")[0]
    con.execute("""CREATE VIEW np AS SELECT ev_all.*, m.person, CAST(ts AS DATE) AS day FROM ev_all
                   JOIN masks m USING (who) WHERE NOT is_process""")
    return {**tot, "share_hours": (tot["hours"] or 0) / (tot["hours_all"] or 1),
            "by_reason": _q(con, "SELECT why AS reason, COUNT(*) AS events, SUM(secs)/3600.0 AS hours FROM np "
                                 "GROUP BY 1 ORDER BY hours DESC NULLS LAST"),
            "by_app": _q(con, "SELECT app AS application, COUNT(*) AS events, COUNT(DISTINCT person) AS participants, "
                              "SUM(secs)/3600.0 AS hours FROM np GROUP BY 1 ORDER BY hours DESC NULLS LAST, events DESC"),
            "by_screen": _q(con, "SELECT app AS application, COALESCE(scr, act) AS screen, why AS reason, COUNT(*) AS events, "
                                 "COUNT(DISTINCT person) AS participants, SUM(secs)/3600.0 AS hours FROM np "
                                 "GROUP BY 1, 2, 3 ORDER BY hours DESC NULLS LAST, events DESC LIMIT 300"),
            "by_person": _q(con, "SELECT person AS participant, COUNT(*) AS events, SUM(secs)/3600.0 AS hours FROM np "
                                 "GROUP BY 1 ORDER BY 1"),
            "daily": _q(con, "SELECT CAST(day AS VARCHAR) AS date, why AS reason, SUM(secs)/3600.0 AS hours FROM np "
                             "GROUP BY 1, 2 ORDER BY 1")}
