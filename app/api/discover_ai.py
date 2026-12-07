"""AI task nc_discover_steps: name and organise the step groups found in the data (engine/discover.py).

The AI sees only the groups' CARDS (masked, aggregated: applications, screen templates with names of things
replaced, clicks, shares, which groups come before / after), the process name and - when there are any - the
documented / approved steps. Never rows, people, IDs, dates or names of things. Requests are chunked
(nocase.discover.cards_per_request) and each is prepared, shown and approved before it is sent.

Measured by reading the exact cards of three hard ground-truth datasets (35% generic titles): 92-97% of the
hours linked to the right step, other work kept out 93-96%.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings

TASK = "nc_discover_steps"
FILE = "nc_discovery_ai.json"
CONF = ("high", "medium", "low")

SYSTEM = """You are a process analyst. You receive GROUPS of screens found in desktop activity data (one group =
work people do together) and, when available, the documented steps of the process. For EVERY group return:
- "id": the group id as given;
- "other_work": true ONLY when the cards clearly show work outside the named process (another process, personal
  or general admin with no link to it). E-mail, spreadsheet and document work IS part of the process when it is
  how the process is done (sending, chasing, approving, tracking, recording) - name it as a step. When in doubt,
  give a step with confidence "low". If "scope" says the rows were already filtered to the process, almost every
  group belongs to it. "labels_level2_in_data" / "labels_level3_in_data" are the file's own process labels on the
  group's time: use them as strong evidence (they may be broad: split them into finer steps when the screens
  show different work);
- "step": a short business name for the step (verb + object, e.g. "Verify bank details"); when the group matches a
  documented step, use that step's exact name; null when other_work;
- "maps_to": the exact documented step name it matches, or null (no documented steps, or none fits);
- "stage": the stage (Level 2) it belongs to: a documented stage name when it fits, else a short name; null when
  other_work;
- "description": what the step is for, in at most 15 business words (no names, numbers or IDs); null when
  other_work;
- "confidence": "high", "medium" or "low";
- "why": at most 12 words naming the card evidence (applications / screens) you used.
Keep the answer compact (it covers every group): no other keys, no text outside the JSON.
Several groups may share one step: give groups that are the same work the SAME step name, so the steps add up to
a readable process ("aim" says how fine). "data_overview" describes the whole data (hours, people, days,
applications, the file's own labels); "documents" is the masked text of the process documents (SOP, notes), when
there are any: use their step names, stages and order where they fit the groups. Use only what the cards and
documents show; do not invent screens or applications.
Return ONE JSON object: {"groups": [...], "stage_order": [stage names in business order],
"step_order": [every step name you gave (not other work), in business order]}. Use business logic for the order
(e.g. data is collected before it is calculated, approved before it is posted); the "usually_after" /
"usually_before" hints come from one person's sessions only and miss hand-overs between people. No other text."""


def _cfg() -> dict:
    return settings()["nocase"]["discover"]


def payloads(disc: dict, process: str, steps: list[dict], scope: str = "", documents: str = "") -> list[dict]:
    """The requests: groups in chunks of cards_per_request (one request when they fit, so the names and the order
    are consistent), each with the process, how the rows were scoped, an overview of the whole data, the
    documented steps and the masked text of the process documents (cut to doc_chars)."""
    n = int(_cfg()["cards_per_request"])
    cards = [g["card"] for g in disc.get("groups") or [] if g.get("card")]
    cards = cards[:int(_cfg()["max_cards"])]
    doc = [{"stage": s.get("stage"), "step": s["step"], "description": str(s.get("description") or "")[:240]}
           for s in steps]
    chunks = [cards[i:i + n] for i in range(0, len(cards), n)] or [[]]
    return [{"process": process, "scope": scope, "aim": str(_cfg()["aim"]), "data_overview": disc.get("overview") or {},
             "documented_steps": doc, "documents": documents, "groups": ch, "part": f"{i + 1} of {len(chunks)}"}
            for i, ch in enumerate(chunks)]


def messages(p: dict) -> list[dict]:
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "Name and organise these groups.\n" + json.dumps(p, ensure_ascii=False)}]


def check(data, p: dict) -> list[str]:
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        return ['the answer must be one JSON object with a "groups" list']
    ids = {c["id"] for c in p["groups"]}
    docs = {s["step"] for s in p["documented_steps"]}
    errs, seen = [], set()
    for g in data["groups"]:
        if not isinstance(g, dict):
            errs.append("each group must be an object")
            continue
        gid = g.get("id")
        if gid not in ids:
            errs.append(f"unknown group id {gid!r}")
            continue
        seen.add(gid)
        if g.get("maps_to") not in (None, "") and g["maps_to"] not in docs:
            errs.append(f"{gid}: maps_to {g['maps_to']!r} is not a documented step name")
        if not g.get("other_work") and not str(g.get("step") or "").strip():
            errs.append(f"{gid}: a step name is needed (or other_work true)")
        if str(g.get("confidence") or "").lower() not in CONF:
            errs.append(f"{gid}: confidence must be high, medium or low")
    missing = sorted(ids - seen)
    if missing:
        errs.append("these groups are missing: " + ", ".join(missing[:20]))
    return errs[:20]


def retry_messages(p: dict, previous: str, problems: list[str]) -> list[dict]:
    return messages(p) + [{"role": "assistant", "content": str(previous)[:12000]},
                          {"role": "user", "content": "Your answer broke these rules:\n- " + "\n- ".join(problems)
                                                      + "\nReturn the whole corrected JSON object only."}]


def load(folder: Path) -> dict:
    p = Path(folder) / FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(folder: Path, parts: list[tuple[dict, object, str]]) -> dict:
    """Merge the answers of all parts: one entry per group id."""
    groups, order, step_order = {}, [], []
    meta = {}
    for data, answer, fp in parts:
        for g in data.get("groups") or []:
            groups[g["id"]] = {k: g.get(k) for k in ("step", "stage", "maps_to", "description", "level4", "other_work",
                                                     "confidence", "why")}
        for s in data.get("stage_order") or []:
            if s not in order:
                order.append(s)
        for s in data.get("step_order") or []:
            if isinstance(s, str) and s not in step_order:
                step_order.append(s)
        meta = {"provider": getattr(answer, "provider", None), "model": getattr(answer, "model", None)}
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(), **meta, "groups": groups,
           "stage_order": order, "step_order": step_order,
           "fingerprints": [fp for _, _, fp in parts]}
    (Path(folder) / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc
