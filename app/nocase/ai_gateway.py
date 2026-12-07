"""The AI door of the no-case mode: wraps app.core.ai_client.complete (no new client).

    modes    off (rules only) | fake (tests and the bench: a callable answers, every payload is recorded) |
             online (the routes nc_* in settings ai.routes, with ai_client's pacing, 429 retries and fallback)
    privacy  a CLIENT dataset only ever reaches providers with `private: true` in config/ai_providers.yaml; when
             none is usable the call is not made ("no private AI provider for client data")
    payloads every message passes app/nocase/payloads.guard first
    answers  parsed as JSON and checked by the caller's schema check; one retry with the errors on the SAME
             provider, then the caller falls back to rules with the reason. Provider and model are recorded.
"""
from __future__ import annotations

SOFT = "(wording) "   # check problems that only concern wording (app/api/readout.py, stage_explain.py)

import json
from dataclasses import dataclass, field
from typing import Callable

from app.core.config import settings
from app.nocase.payloads import guard, scrub_messages

MODES = ("off", "fake", "online")


def _unwrap(data):
    """{"report": {...}} or {"stage_explanation": {...}}: some models put the whole answer under one key of their own;
    an answer is always several fields, so a single key holding an object is unwrapped (once)."""
    if isinstance(data, dict) and len(data) == 1:
        inner = next(iter(data.values()))
        if isinstance(inner, dict) and len(inner) > 1:
            return inner
    return data


@dataclass
class Answer:
    data: object = None                     # the parsed, valid answer, or None (then use rules)
    provider: str | None = None
    model: str | None = None
    reason: str | None = None               # why there is no answer
    notes: list[str] = field(default_factory=list)
    text: str | None = None                 # the last answer as the AI wrote it, when it was not usable

    @property
    def ok(self) -> bool:
        return self.data is not None


@dataclass
class Gateway:
    dataset_class: str = "client"
    mode: str = "online"
    fake: Callable[[str, list[dict]], str] | None = None
    calls: list[dict] = field(default_factory=list)       # what was sent (after the guard)
    blocked: list[dict] = field(default_factory=list)     # payloads the guard stopped (never sent)

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"AI mode must be one of {', '.join(MODES)}")
        if self.mode == "online" and not settings()["nocase"].get("ai_enabled", True):
            self.mode = "off"

    # ------------------------------------------------------------------ who may answer
    def providers_for(self, task: str) -> list[str]:
        """The task's route, private providers only for a client dataset; usable ones only."""
        from app.core import ai_client
        known = ai_client.providers()
        out = []
        for name in ai_client.route(task):
            p = known.get(name)
            if not p or not ai_client.usable(p)[0]:
                continue
            if self.dataset_class != "public" and not p.get("private"):
                continue
            if p.get("private") and not p.get("base_url"):
                continue                       # a private provider without an address would go to the internet
            out.append(name)
        return out

    def why_not(self, task: str) -> str | None:
        if self.mode == "off":
            return "AI switched off for this run"
        if self.mode == "fake":
            return None if self.fake else "no fake answer given"
        from app.core.narrative import ai_status
        ok, why = ai_status()
        if not ok and self.dataset_class == "public":
            return f"AI not available: {why}"
        if not self.providers_for(task):
            return ("AI not available (client data: private providers only)" if self.dataset_class != "public"
                    else "no usable AI provider for this task")
        return None

    # ------------------------------------------------------------------ one task
    def ask(self, task: str, messages: list[dict], check: Callable[[object], list[str]],
            retry: Callable[[str, list[str]], list[dict]] | None = None) -> Answer:
        """A valid answer (check returns no problems) or the reason why not. Never raises: a payload that breaks
        the privacy guard is NOT sent and comes back as a reason (the run goes on with rules for that part), so
        one AI-written value (an answer fed back on a retry, a proposed label) can never stop the whole analysis."""
        from app.core.narrative import parse_reply
        from app.nocase.payloads import PayloadError
        messages = scrub_messages(messages)          # mask the few raw values first; the guard then checks
        try:
            guard(messages)
        except PayloadError as exc:
            self.blocked.append({"task": task, "why": str(exc)})
            return Answer(reason=f"not sent: {exc}")
        why = self.why_not(task)
        if why:
            return Answer(reason=why)
        msgs = list(messages)
        provider = model = None
        notes: list[str] = []
        usable = None      # a first answer whose only problems are wording ("(wording) ..."): kept if the retry fails
        for attempt in (1, 2):
            try:
                text, provider, model = self._call(task, msgs, provider)
            except Exception as err:  # noqa: BLE001 - AI trouble falls back to rules
                short = err.short() if hasattr(err, "short") else f"{type(err).__name__}"
                if usable is not None:
                    return Answer(data=usable[0], provider=usable[1], model=usable[2],
                                  notes=notes + [f"the retry to improve the wording could not be sent ({short}); "
                                                 "the first answer is used"])
                return Answer(reason=f"AI not available: {short}", notes=notes, provider=provider, model=model)
            data = _unwrap(parse_reply(text))
            errors = ["the answer is not one JSON object"] if not isinstance(data, dict) else check(data)
            soft = all(str(e).startswith(SOFT) for e in errors)
            if not errors or (soft and usable is not None):    # the retry only has wording left: use it
                return Answer(data=data, provider=provider, model=model, notes=notes)
            if soft:
                usable = (data, provider, model)
            notes.append(f"attempt {attempt}: " + "; ".join(errors[:5]))
            if attempt == 1 and retry is not None:      # the caller builds a smaller retry (large requests)
                msgs = scrub_messages(retry(str(text), errors))
                try:
                    guard(msgs)
                except PayloadError as exc:
                    self.blocked.append({"task": task, "why": str(exc)})
                    return Answer(reason=f"retry not sent: {exc}", notes=notes, provider=provider, model=model)
            elif attempt == 1:
                msgs = msgs + scrub_messages([{"role": "assistant", "content": str(text)[:4000]},
                               {"role": "user", "content": "Your answer broke these rules:\n- " + "\n- ".join(errors[:20])
                                + "\nReturn the corrected JSON object only."}])
                try:
                    guard(msgs[-2:])           # the AI's own answer goes back too: it is checked like any payload
                except PayloadError as exc:
                    self.blocked.append({"task": task, "why": str(exc)})
                    return Answer(reason=f"retry not sent: {exc}", notes=notes, provider=provider, model=model)
        if usable is not None:      # the retry made it worse: the first answer only had wording problems
            return Answer(data=usable[0], provider=usable[1], model=usable[2],
                          notes=notes + ["the retry did not pass the checks; the first answer is used"])
        return Answer(reason="the AI answer was invalid after one retry: " + notes[-1], notes=notes,
                      provider=provider, model=model, text=str(text)[:30000])

    def _call(self, task: str, messages: list[dict], prefer: str | None) -> tuple[str, str, str]:
        self.calls.append({"task": task, "messages": messages})
        if self.mode == "fake":
            return self.fake(task, messages), "fake", "fake-model"
        from app.core import ai_client
        from app.core.privacy import set_dataset_class
        set_dataset_class(self.dataset_class)
        names = self.providers_for(task)
        if self.dataset_class != "public":               # client: walk the private providers only
            last = None
            for name in ([prefer] if prefer in names else []) + [n for n in names if n != prefer]:
                try:
                    r = ai_client.complete(task, messages, only=name, max_output_tokens=_out(task))
                    return r.text, r.provider, r.model
                except ai_client.AIUnavailable as err:
                    last = err
            raise last or ai_client.AIUnavailable(["AI not available (client data: private providers only)"])
        r = ai_client.complete(task, messages, prefer=prefer, max_output_tokens=_out(task))
        return r.text, r.provider, r.model

    def payload_text(self) -> str:
        return json.dumps(self.calls, ensure_ascii=False)


def _out(task: str) -> int | None:
    """The answer budget of a task: ai.task_max_output_tokens[task], else ai.max_output_tokens. A long answer (the
    readout's ten sections) from a reasoning model, which spends part of the budget thinking, is cut off at 2,000."""
    from app.core.config import settings
    v = (settings()["ai"].get("task_max_output_tokens") or {}).get(task)
    return int(v) if v else None


def gateway(dataset_class: str | None, mode: str | None = None, fake=None) -> Gateway:
    return Gateway(dataset_class or "client", mode or "online", fake)
