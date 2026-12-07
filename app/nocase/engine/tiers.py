"""How much a step's time is backed by what the screen shows: one evidence tier per event -> column `evidence`.

    match      the window / action text shares a word with the step's own vocabulary (its name, stage, description,
               synonyms, Level 4 activities in the approved pack)
    specific   the text names something specific (a subject, a file, a field, a screen) but not in the step's words
    label      the export's own process label is the only support: the text is a container (an inbox, a calendar,
               an untitled message, a blank or app-only window)
    neighbour  a vague window that took the step of the work around it
    source     the export's own label IS the approved step (observed)
    general    container time with no label and no specific text: it is left OUT of the steps (step None, status
               "general") - "General mailbox / spreadsheet time" - so it no longer piles up in whichever step the
               container (an inbox, a blank workbook) was linked to
Calendar / meeting windows (nocase.tiers.never_step_words) are general unless the text also names the step.
A container is a text whose words are all container words, app names, UI words or masked tokens; every list is in
settings nocase.tiers, nothing here is tied to one process.
"""
from __future__ import annotations

import re

import pandas as pd

from app.core.config import settings

TIERS = ("source", "match", "specific", "neighbour", "label", "general")
SEEN = ("source", "match", "specific")          # backed by the screen (or the export's own step label)
_WORD = re.compile(r"[A-Za-z][A-Za-z'&-]{2,}")


def _cfg() -> dict:
    return settings()["nocase"]["tiers"]


_ADDR = re.compile(r"\S*@\S*|https?://\S+|\bwww\.\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|co|uk|gov|io|in|eu)\b",
                   re.IGNORECASE)


def _words(s) -> set[str]:
    """Words of a text, without e-mail addresses, web addresses and domains (a mailbox's address names no work)."""
    return {w.lower().strip("'&-") for w in _WORD.findall(_ADDR.sub(" ", str(s or "")))}


def container_words() -> set[str]:
    from app.core.screens import app_names
    c = _cfg()
    out = {str(w).lower() for w in c.get("container_words") or []}
    out |= {w for a in app_names() for w in _words(a)}
    return out - {str(w).lower() for w in c.get("never_container") or []}


def step_vocab(pack: dict | None) -> dict[str, set[str]]:
    """step -> the words of its name, stage, description, synonyms and activities (approved pack)."""
    stop = {str(w).lower() for w in _cfg().get("stop_words") or []}
    out: dict[str, set[str]] = {}

    def texts(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from texts(v)
        elif isinstance(o, list):
            for v in o:
                yield from texts(v)
    for stage in (pack or {}).get("stages") or []:
        for st in stage.get("steps") or []:
            w = _words(stage.get("name")) | {x for t in texts(st) for x in _words(t)}
            out[st["name"]] = w - stop
    return out


def unit_tiers(units: pd.DataFrame, pack: dict | None) -> pd.DataFrame:
    """Per unit (app, screen_clean, action_clean): its content words (beyond containers / UI / app names) and
    whether it is a calendar-type window. Returns unit_id -> content (frozenset), never_step (bool)."""
    from app.core.screens import app_names
    cont = container_words()
    known = {str(a).lower() for a in app_names()}
    never = {str(w).lower() for w in _cfg().get("never_step_words") or []}
    rows = []
    for uid, app, scr, act in zip(units["unit_id"], units["app"], units["screen_clean"], units["action_clean"]):
        w = _words(scr) | _words(act)
        # a general tool's name (Outlook, Excel) names no work; a dedicated application's name does (a screening
        # portal), so it stays content when it appears in the title
        general_tool = str(app).lower() in known or not (_words(app) - cont)
        # in a dedicated application (not a general tool, not an unnamed one) the application itself is evidence
        content = frozenset((w - cont - (_words(app) if general_tool else set()) - never)
                            | (set() if general_tool else _words(app) - cont))
        rows.append((uid, content, bool(w & never)))
    return pd.DataFrame(rows, columns=["unit_id", "content", "never_step"]).set_index("unit_id")


def apply(ev: pd.DataFrame, units: pd.DataFrame, labels: pd.Series, pack: dict | None,
          vague: set | None = None, refill: bool = False) -> pd.DataFrame:
    """ev: eid, unit_id, step, step_source, step_status (+ stage). labels: eid -> the export's own l3 (or None).
    Adds `evidence`; container time with no label and no specific text (and calendar-type time not naming the
    step) loses its step: status "general". `vague`: units of windows that only name their application - they are
    left to the neighbour passes (the work around them), never marked general here; with `refill` (the neighbour
    pass of the screen links runs next) a step such a window got from a link is dropped too, so a blank workbook
    or an app-only window takes the step - or the general time - of the work around it. Returns ev."""
    if not bool(_cfg().get("enabled", True)) or ev.empty:
        ev["evidence"] = None
        return ev
    t = unit_tiers(units, pack)
    vocab = step_vocab(pack)
    content = ev["unit_id"].map(t["content"])
    never = ev["unit_id"].map(t["never_step"]).fillna(False).astype(bool)
    lab = ev["eid"].map(labels).notna() if labels is not None and len(labels) else pd.Series(False, index=ev.index)
    has = content.map(lambda c: bool(c) if isinstance(c, frozenset) else False)
    match = pd.Series([bool(c and vocab.get(s, set()) & c) if isinstance(c, frozenset) and isinstance(s, str) else False
                       for c, s in zip(content, ev["step"])], index=ev.index)
    tier = pd.Series("label", index=ev.index, dtype=object)
    tier[~lab & ~has] = "general"
    tier[has] = "specific"
    tier[match] = "match"
    tier[never & ~match] = "general"                       # a calendar is never a process step on its own
    tier[ev["step_source"].isin(["session_neighbours", "episode_neighbours"])] = "neighbour"
    tier[ev["step_source"].eq("source_label")] = "source"
    if vague:
        v = ev["unit_id"].isin(vague) & ~never
        tier[v & tier.eq("general")] = "neighbour"        # until the neighbour passes decide
        if refill:
            r = v & ev["step_source"].eq("rule") & tier.eq("neighbour")
            ev.loc[r, ["step", "stage"]] = None
            ev.loc[r, ["step_source", "step_status"]] = ["unassigned", "unassigned"]
    stepped = ev["step"].notna()
    drop = stepped & tier.eq("general")
    ev["evidence"] = tier.where(stepped | tier.eq("general"), None)
    ev.loc[drop, ["step", "stage"]] = None
    ev.loc[drop, ["step_source", "step_status"]] = ["general", "general"]
    # time that was not linked anyway but is container time: general too (not "waiting for a step")
    open_ = ev["step"].isna() & ev["step_status"].isin(["unassigned"]) & tier.eq("general")
    ev.loc[open_, ["step_source", "step_status", "evidence"]] = ["general", "general", "general"]
    return ev
