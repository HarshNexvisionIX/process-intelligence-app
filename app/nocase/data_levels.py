"""The process levels an export already carries (Level 2 = stage, Level 3 = step), read from the converted events.

When a no-case export has its own labels (a task-mining tool's Process Level 2 / 3), those ARE the stages and steps
of the analysis: the screens are linked to them by the labels, not guessed. Documents stay separate (evidence on
Business context). Order: the typical position of each step inside a person's working day (median of the relative
position 0..1 of its events), stages ordered by their earliest step. Nothing here depends on one dataset.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.db import connect, sql_literal

EVENTS_FILE = "nc_events.parquet"


def data_levels(folder: Path, process: str | None = None) -> dict:
    """{"steps": [{stage, step, events, hours, share, position}], "labelled_share", "level1": [...]} or empty steps
    when the export has no Level 3 labels."""
    path = Path(folder) / EVENTS_FILE
    out = {"steps": [], "labelled_share": 0.0, "level1": []}
    if not path.exists():
        return out
    con = connect()
    src = f"read_parquet({sql_literal(path.as_posix())})"
    cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
    if "l3" not in cols:
        return out
    l2 = "NULLIF(TRIM(CAST(l2 AS VARCHAR)), '')" if "l2" in cols else "NULL"
    who = "CAST(actor AS VARCHAR)" if "actor" in cols else "''"
    hours = "COALESCE(TRY_CAST(active_s AS DOUBLE), 0)" if "active_s" in cols else "0"
    total, labelled = con.execute(f"""SELECT COUNT(*), COUNT(NULLIF(TRIM(CAST(l3 AS VARCHAR)), '')) FROM {src}""").fetchone()
    if not labelled:
        return out
    rows = con.execute(f"""
        WITH e AS (SELECT NULLIF(TRIM(CAST(l3 AS VARCHAR)), '') AS step, {l2} AS stage, {hours} AS sec,
                          percent_rank() OVER (PARTITION BY {who}, CAST(ts AS DATE) ORDER BY ts) AS pos
                   FROM {src} WHERE ts IS NOT NULL)
        SELECT step, mode(stage) AS stage, COUNT(*) AS events, SUM(sec) / 3600 AS hours, median(pos) AS position
        FROM e WHERE step IS NOT NULL GROUP BY step""").fetchall()
    if "l1" in cols:
        out["level1"] = [r[0] for r in con.execute(
            f"SELECT NULLIF(TRIM(CAST(l1 AS VARCHAR)), '') v, COUNT(*) n FROM {src} WHERE v IS NOT NULL "
            "GROUP BY 1 ORDER BY 2 DESC").fetchall()]
    steps = [{"stage": stage or "", "step": step, "events": int(n), "hours": round(float(h or 0), 2),
              "share": round(int(n) / labelled, 4), "position": round(float(p or 0), 4)}
             for step, stage, n, h, p in rows]
    out["order_basis"] = _order(steps, process, lambda: _precedence(con, src, who))
    out.update(steps=steps, labelled_share=round(labelled / total, 4) if total else 0.0)
    return out


_NUM = re.compile(r"^\s*(?:step|stage|level|phase)?\s*(\d+(?:[.\-]\d+)*)[.):\-\s]", re.I)


def _numbering(name: str) -> tuple | None:
    m = _NUM.match(str(name or ""))
    return tuple(int(x) for x in re.split(r"[.\-]", m.group(1))) if m else None


def _order(steps: list[dict], process: str | None, precedence) -> str:
    """Sort steps (stages kept together) by the best order evidence available; returns which one was used:
    numbering  - the names carry numbers ("1. Request", "2.3 Approve"): the export's own order
    documents  - the process's documented / approved steps, matched by name (same or similar)
    sessions   - which step comes first when one person works on two in a row: only a SUGGESTION, because without
                 a case ID one person's session can mix several cases; the reviewer checks it."""
    if steps and all(_numbering(s["step"]) or _numbering(s["stage"]) for s in steps):
        steps.sort(key=lambda s: (_numbering(s["stage"]) or (), _numbering(s["step"]) or (), s["step"]))
        return "numbering"
    doc: list[str] = []
    if process:
        try:
            from app.nocase import library
            pack = library.load_pack(process) or {}
            doc = library.step_order(pack)
            if not doc:
                prop = library.pack_dir(process) / "pack.proposed.yaml"
                if prop.exists():
                    import yaml
                    doc = library.step_order(yaml.safe_load(prop.read_text(encoding="utf-8")) or {})
        except Exception:  # noqa: BLE001 - no documented order
            doc = []
    rank = precedence()
    for s in steps:
        s["precedence"] = rank.get(s["step"])
    basis = "sessions"
    pos = {}
    if doc:
        from app.core.case_steps import match
        m = match([s["step"] for s in steps], doc)
        pos = {a: doc.index(d) / max(1, len(doc)) for a, (d, verdict) in m.items() if verdict in ("same", "similar")}
        if len(pos) >= max(2, len(steps) // 2):
            basis = "documents"
        else:
            pos = {}

    def key(s):
        if s["step"] in pos:
            return pos[s["step"]]
        return s["precedence"] if s["precedence"] is not None else s["position"]
    first: dict[str, float] = {}
    for s in steps:
        first[s["stage"]] = min(first.get(s["stage"], 2.0), key(s))
    steps.sort(key=lambda s: (first[s["stage"]], s["stage"], key(s), s["position"], s["step"]))
    return basis


def _precedence(con, src: str, who: str) -> dict[str, float]:
    """step -> 0..1, how early it comes: for every pair of steps worked on in the same session (one person, no gap
    over nocase.flow.session_gap_minutes), the share of those sessions in which it came first; averaged over the
    steps it meets, weighted by sessions. Steps met in no session with another step get none."""
    from app.core.config import settings
    gap = float(settings()["nocase"]["flow"].get("session_gap_minutes") or 30) * 60
    pairs = con.execute(f"""
        WITH e AS (SELECT {who} AS who, ts, NULLIF(TRIM(CAST(l3 AS VARCHAR)), '') AS step FROM {src}
                   WHERE ts IS NOT NULL),
             s AS (SELECT *, SUM(CASE WHEN lag_ts IS NULL OR epoch(ts) - epoch(lag_ts) > {gap} THEN 1 ELSE 0 END)
                              OVER (PARTITION BY who ORDER BY ts ROWS UNBOUNDED PRECEDING) AS sess
                   FROM (SELECT *, lag(ts) OVER (PARTITION BY who ORDER BY ts) AS lag_ts FROM e)),
             f AS (SELECT who, sess, step, MIN(ts) AS t0 FROM s WHERE step IS NOT NULL GROUP BY 1, 2, 3)
        SELECT a.step, b.step, SUM(CASE WHEN a.t0 < b.t0 THEN 1 ELSE 0 END), COUNT(*)
        FROM f a JOIN f b ON a.who IS NOT DISTINCT FROM b.who AND a.sess = b.sess AND a.step <> b.step
        GROUP BY 1, 2""").fetchall()
    num: dict[str, float] = {}
    den: dict[str, float] = {}
    for a, _b, first, n in pairs:
        num[a] = num.get(a, 0.0) + float(first)
        den[a] = den.get(a, 0.0) + float(n)
    return {s: round(1.0 - num[s] / den[s], 4) for s in num if den[s]}     # 0 = always first, 1 = always last


def mismatch(approved: list[str], levels: dict) -> list[str]:
    """Level 3 labels of the data that are not approved steps (they would be drawn outside the approved flow)."""
    have = {a.strip().lower() for a in approved}
    return [s["step"] for s in levels.get("steps") or [] if s["step"].strip().lower() not in have]
