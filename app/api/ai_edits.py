"""Hand edits of an AI request's JSON, made on the page before approving it.

The reviewer may correct or remove parts of the JSON the AI will receive (a wrong label, a fact they do not want to
share). The edit is kept per request in ai_edits.json together with the fingerprint of the original JSON it was made
on: when the data change (a new analysis) the original changes, the edit no longer applies and the request is built
from the data again. An edited request goes through the same masking, privacy guard and approval as any other: the
approval is of the edited JSON, and its fingerprint is what is sent.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FILE = "ai_edits.json"


def key(kind: str, step: str | None = None, budget: str | None = None) -> str:
    return "::".join(x for x in (kind, step, budget) if x)


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def _load(folder: Path) -> dict:
    p = Path(folder) / FILE
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def apply(folder: Path, k: str, original: dict) -> dict:
    """The edited JSON when an edit was made on this very original; else the original."""
    e = _load(folder).get(k)
    if e and e.get("base") == _sha(original) and isinstance(e.get("json"), dict):
        return e["json"]
    return original


def info(folder: Path, k: str, original: dict) -> dict:
    e = _load(folder).get(k)
    if not e:
        return {"edited": False}
    if e.get("base") != _sha(original):
        return {"edited": False, "dropped": True, "note": "An earlier edit no longer applies: the data changed."}
    return {"edited": True, "by": e.get("by"), "at": e.get("at")}


def save(folder: Path, k: str, original: dict, edited: dict | None, by: str = "") -> dict:
    data = _load(folder)
    if edited is None:
        data.pop(k, None)
    else:
        data[k] = {"base": _sha(original), "json": edited, "by": by,
                   "at": datetime.now(timezone.utc).isoformat()}
    (Path(folder) / FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return info(folder, k, original)
