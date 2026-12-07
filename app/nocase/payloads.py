"""Every AI payload of the no-case mode is built here, from CLEANED tables only, and passes a final guard.

The guard raises PayloadError when any text looks like an e-mail, a number of 4+ digits, an ID shape (5+ characters
with 3+ digits), a raw window title (a segment ending in an application name), or a person's name (a first name
from config/first_names.txt followed by a capitalised word, as milestones.mask_names finds them). Nothing raw
reaches the AI: no rows, titles, IDs, names or typed text.
"""
from __future__ import annotations

import re

import pandas as pd

from app.core.config import settings

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# an organisation's e-mail domain on its own ("Inbox - @company.com") names the client or employer
_DOMAIN = re.compile(r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_DIGITS = re.compile(r"\d{4,}")
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)*")


class PayloadError(ValueError):
    """A payload would send something raw to the AI."""


OWN_IDS = re.compile(r"\b[UE]\d{5,6}\b")     # the app's own unit / episode ids (U00012, E000034): not data
# A count or share the app computed and wrote as a JSON number value ("event_count":41175, "share": 0.1234 - with
# or without the space json.dumps puts after the colon): an aggregate, not an ID. Only bare numbers right after a
# JSON key are skipped; a number inside any text is still checked.
JSON_COUNT = re.compile(r'(?:(?<=":)|(?<=": ))-?\d+(?:\.\d+)?(?=\s*[,}\]])')
# A full name written with its role, as documents do ("owner: Jane Smith", "Jane Smith (Finance Lead)"): masked even
# when the first name is not in the first-name list.
_ROLE_WORDS = (r"owner|author|prepared by|approved by|reviewed by|checked by|contact|sent by|requested by|signed by|"
               r"presenter|interviewer|interviewee|(?:from|to|cc)\s*:")
_NAMED_ROLE = re.compile(rf"(?i:\b(?:{_ROLE_WORDS})\s*[:\-]?\s*)([A-Z][a-z]+(?:\s+[A-Z][A-Za-z'\-]+){{1,2}})\b")
_NAME_THEN_ROLE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][A-Za-z'\-]+){1,2})(?=\s*\((?:[^)]*\b(?:Lead|Manager|Analyst|"
                             r"Director|Head|Owner|Accountant|Controller|Specialist|Officer|Clerk|Partner|Assistant|"
                             r"Associate|Consultant|SME)\b[^)]*)\))")


def _role_names(text: str) -> list[str]:
    return [m.group(1) for m in _NAMED_ROLE.finditer(text)] + [m.group(1) for m in _NAME_THEN_ROLE.finditer(text)]


def problems(text: str) -> list[str]:
    from app.core.milestones import NAME_TOKEN, first_names, mask_names
    from app.core.screens import app_names
    cfg = settings()["nocase"]["id_shapes"]
    text = JSON_COUNT.sub("0", OWN_IDS.sub(" ", text))
    out = []
    if _EMAIL.search(text) or _DOMAIN.search(text):
        out.append("an e-mail address")
    if _DIGITS.search(text):
        out.append("a number of 4 or more digits")
    for tok in _TOKEN.findall(text):
        if len(tok) >= int(cfg["min_length"]) and sum(ch.isdigit() for ch in tok) >= int(cfg["min_digits"]):
            out.append("an ID-shaped value")
            break
    apps = "|".join(re.escape(a) for a in sorted(app_names(), key=len, reverse=True) if a)
    if apps and re.search(rf"\s[-|–]\s(?:{apps})\s*$", text, re.I | re.M):
        out.append("a raw window title")
    for line in text.splitlines():
        flat = " ".join(line.split())
        if mask_names(flat) != flat and NAME_TOKEN not in flat:
            out.append("a person's name")
            break
    if "a person's name" not in out and _role_names(text):
        out.append("a person's name")
    if "a person's name" not in out:
        from app.core.screens import vocabulary
        ok_words = vocabulary() | {str(w).lower() for w in settings()["nocase"]["payload"]["name_exceptions"]} \
            | {str(w).lower() for w in settings()["level4"].get("label_verbs") or []}
        names = first_names()
        if any(w.lower() in names and w.lower() not in ok_words for w in re.findall(r"\b[A-Z][a-z]+\b", text)):
            out.append("a person's name")
    return sorted(set(out))


MASKS = {"email": "<email>", "number": "<number>", "id": "<id>", "org": "<org>"}


def _email_mask(m) -> str:
    """<email> for an address. A cleaned screen keeps only the domain of a mailbox ("Inbox-.@company.com": the
    person part was removed before), and the e-mail pattern then swallows the screen word too: keep that word."""
    local = m.group(0).split("@", 1)[0]
    word = re.match(r"^(.*?[A-Za-z0-9])[-._+]+$", local)
    return f"{word.group(1)} - {MASKS['email']}" if word and not re.search(r"[A-Za-z0-9][._+][A-Za-z0-9]", local) \
        and "-" in local[len(word.group(1)):] else MASKS["email"]


def always_masked() -> list[str]:
    """Words or phrases that never go to the AI, whatever the screens say (a client's or company's own name):
    nocase.payload.always_mask in settings plus config/mask_words.local.txt (one per line, # for comments; kept
    out of git)."""
    from app.core.config import PROJECT_ROOT
    words = [str(w).strip() for w in settings()["nocase"]["payload"].get("always_mask") or []]
    f = PROJECT_ROOT / "config" / "mask_words.local.txt"
    if f.exists():
        words += [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    return sorted({w for w in words if w}, key=len, reverse=True)


def scrub_text(text: str) -> tuple[str, dict[str, int]]:
    """Document text made safe for the AI, with the same rules the guard checks: e-mails, ID-shaped values,
    numbers of 4+ digits, window-title endings and person names are replaced by <email>, <id>, <number>,
    (nothing) and <name>. Returns (text, {what: how many were replaced}). Used for business documents
    (SOPs, transcripts) before they are sent: the guard then passes instead of stopping the whole request."""
    from app.core.milestones import NAME_TOKEN, first_names, mask_names
    from app.core.screens import app_names, vocabulary
    cfg = settings()["nocase"]["id_shapes"]
    counts = {"e-mail addresses": 0, "IDs and long numbers": 0, "person names": 0, "always-masked words": 0}
    # e-mails first: an always-masked word inside an address ("john@acme.com" -> "john@<org>.com") would otherwise
    # stop the address from being recognised and leave its first part in the text
    text, n = _EMAIL.subn(lambda m: _email_mask(m), text)
    counts["e-mail addresses"] += n
    for w in always_masked():
        text, n = re.subn(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", MASKS["org"], text, flags=re.I)
        counts["always-masked words"] += n

    def _sub(pattern, repl, value, key):
        new, n = re.subn(pattern, repl, value)
        counts[key] += n
        return new

    def _id(m):
        tok = m.group(0)
        if len(tok) >= int(cfg["min_length"]) and sum(ch.isdigit() for ch in tok) >= int(cfg["min_digits"]) \
                and not OWN_IDS.fullmatch(tok):
            counts["IDs and long numbers"] += 1
            return MASKS["id"]
        return tok

    ok_words = vocabulary() | {str(w).lower() for w in settings()["nocase"]["payload"]["name_exceptions"]} \
        | {str(w).lower() for w in settings()["level4"].get("label_verbs") or []}
    names = first_names()
    apps = "|".join(re.escape(a) for a in sorted(app_names(), key=len, reverse=True) if a)
    # What the guard itself does not count as data stays as it is: the app's own unit / episode ids (U00012) and
    # counts written as JSON number values ("events":41175). They are set aside behind one-character markers.
    kept: list[str] = []

    def _keep(m):
        kept.append(m.group(0))
        return chr(0xE000 + len(kept) - 1)
    text = JSON_COUNT.sub(_keep, OWN_IDS.sub(_keep, text))
    # a role and its name can sit on two lines ("Prepared by:" then the name): mask those on the whole text first,
    # as the guard reads the whole text
    for full in sorted(set(_role_names(text)), key=len, reverse=True):
        counts["person names"] += text.count(full)
        text = text.replace(full, NAME_TOKEN)
    out = []
    for line in text.splitlines():
        for full in _role_names(line):
            counts["person names"] += line.count(full)
            line = line.replace(full, NAME_TOKEN)
        line = _sub(_EMAIL, _email_mask, line, "e-mail addresses")
        line = _sub(_DOMAIN, "@<domain>", line, "e-mail addresses")
        line = _TOKEN.sub(_id, line)
        line = _sub(_DIGITS, MASKS["number"], line, "IDs and long numbers")
        if apps:
            line = re.sub(rf"\s[-|–]\s(?:{apps})\s*$", "", line, flags=re.I)
        flat = " ".join(line.split())
        masked = mask_names(flat)
        if masked != flat:
            counts["person names"] += masked.count(NAME_TOKEN) - flat.count(NAME_TOKEN)
            line = masked

        def _single(m):
            w = m.group(0)
            if w.lower() in names and w.lower() not in ok_words:
                counts["person names"] += 1
                return NAME_TOKEN
            return w
        out.append(re.sub(r"\b[A-Z][a-z]+\b", _single, line))
    result = re.sub("[\ue000-\uf8ff]", lambda m: kept[ord(m.group(0)) - 0xE000]
                    if ord(m.group(0)) - 0xE000 < len(kept) else m.group(0), "\n".join(out))
    return result, {k: v for k, v in counts.items() if v}


def scrub_messages(messages: list[dict]) -> list[dict]:
    """The messages with every non-system content scrubbed (scrub_text): a few screens holding an e-mail address,
    an ID, a long number, a name or a window-title ending are masked in place, so they no longer stop the whole
    request. The system message is the app's own fixed text and is left as it is. The guard still runs after."""
    out = []
    for m in messages:
        if m.get("role") == "system" or not isinstance(m.get("content"), str):
            out.append(m)
        else:
            out.append({**m, "content": scrub_text(m["content"])[0]})
    return out


def guard(messages: list[dict]) -> list[dict]:
    """The messages unchanged, or PayloadError naming what was found (never the value itself)."""
    for m in messages:
        found = problems(str(m.get("content") or ""))
        if found:
            raise PayloadError("The AI payload was stopped: it contains " + ", ".join(found) + ".")
    return messages


def unit_lines(units: pd.DataFrame, total: int) -> list[str]:
    """"U0123 | app | screen | click | 1.2%" from the units table (cleaned values only)."""
    out = []
    for r in units.itertuples():
        out.append(f"{r.unit_id} | {r.app or '-'} | {r.screen_clean or '-'} | {r.action_clean or '-'} | "
                   f"{100 * r.events / max(total, 1):.1f}%")
    return out


def step_lines(pack: dict) -> list[str]:
    out = []
    for s in pack.get("stages") or []:
        for st in s.get("steps") or []:
            out.append(f"{st['name']} (stage: {s['name']}): {st.get('description') or ''}".strip())
    return out
