"""The only exit to a model provider. Mirrors docs/MODEL_GATEWAY.md section 3."""

import hashlib
import hmac
import json
import os
import re
import time
import uuid
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any, Literal, Protocol

from pydantic import Field, JsonValue, ValidationError

from ..core.contract.models import Sensitivity, Strict
from ..core.privacy.detectors import Unclassifiable, normalise, scan

MAX_BYTES = 200_000
MAX_FORM = 60_000
MAX_WAIT = 30                                 # seconds, also when a provider asks for more
RETRYABLE = ("RATE_LIMITED", "TIMEOUT", "UNAVAILABLE")


class Label(Strict):
    """An agent may raise the sensitivity of a value. It cannot lower one."""
    text: str
    sensitivity: Sensitivity


class Message(Strict):
    role: Literal["system", "user", "assistant", "tool"]
    text: str
    labels: tuple[Label, ...] = ()


class Form(Strict):
    """The form an answer must have: the few words of JSON schema that we use, and no others.
    No text patterns and no large counts, because they can keep a model program busy for long."""
    type: Literal["object", "array", "string", "integer", "number", "boolean", "null"] | None = None
    const: str | None = None
    enum: tuple[JsonValue, ...] | None = None
    properties: dict[str, "Form"] | None = None
    required: tuple[str, ...] | None = None
    items: "Form | None" = None
    anyOf: tuple["Form", ...] | None = None
    minItems: Annotated[int, Field(ge=0, le=1)] | None = None
    maxItems: Annotated[int, Field(ge=1, le=100)] | None = None
    maxLength: Annotated[int, Field(ge=1, le=300)] | None = None


class Request(Strict):
    task_id: str
    provider: str
    model: str
    messages: tuple[Message, ...]
    attachments: tuple[JsonValue, ...] = ()
    max_output_tokens: int = 1024
    wants_action: bool = False
    form: Form | None = None                  # used only by a model on this computer


class Action(Strict):
    action: str
    arguments: dict[str, JsonValue]
    reason: str
    expected_effect: dict[str, JsonValue]


class ProviderError(Exception):
    def __init__(self, kind: str, wait: float | None = None):
        super().__init__(kind)
        self.kind, self.wait = kind, wait


class Provider(Protocol):
    hosted: bool
    # `constrains = True`: it can force the form of the answer. Hosted providers do not get one.
    def probe(self, model: str) -> dict[str, Any]: ...
    def complete(self, body: bytes, timeout: float) -> dict[str, Any]: ...
    def count_tokens(self, body: bytes) -> int: ...
    def cancel(self) -> None: ...


class Blocked(Exception):
    pass


class Masker:
    """Placeholders for one request. Personal ones are reversed in the answer."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}
        self.counts: Counter[str] = Counter()

    def name(self, kind: str, value: str) -> str:
        if value not in self.names:
            self.counts[kind] += 1
            self.names[value] = f"[{kind}_G{self.counts[kind]}]"
        return self.names[value]

    def text(self, raw: str, labels: tuple[Label, ...], hide_personal: bool) -> str:
        t = normalise(raw)
        try:
            hits = scan(t)
        except Unclassifiable as exc:
            raise Blocked(f"UNKNOWN:{exc}") from exc
        for h in reversed(hits):
            if h.sensitivity is Sensitivity.SECRET or hide_personal:
                t = t[:h.start] + self.name(h.kind, t[h.start:h.end]) + t[h.end:]
        for x in labels:
            if x.sensitivity is Sensitivity.UNKNOWN:
                raise Blocked("UNKNOWN:LABEL")
            secret = x.sensitivity is Sensitivity.SECRET
            if x.text and (secret or (x.sensitivity is Sensitivity.PERSONAL and hide_personal)):
                value = normalise(x.text)
                t = t.replace(value, self.name("SECRET" if secret else "PERSON", value))
        return t

    def restore(self, text: str, personal: tuple[str, ...] = ("EMAIL", "PHONE", "PERSON")) -> str:
        for value, name in self.names.items():
            if name[1:].startswith(personal):
                text = text.replace(name, value)
        return text


class Gateway:
    def __init__(self, providers: dict[str, Provider], allowed: set[str],
                 reserve: Callable[[dict[str, Any]], bool],
                 record: Callable[[str, str], Any], local_only: bool = False,
                 timeout: float = 30.0, sleep: Callable[[float], None] = time.sleep):
        self.providers, self.allowed = providers, allowed
        self.reserve, self.record = reserve, record
        self.local_only, self.timeout, self.sleep = local_only, timeout, sleep
        self._key = os.urandom(32)

    def ask(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Returns text or a checked action. Never raises, and never explains with content."""
        try:
            req = Request.model_validate_json(json.dumps(raw))
        except (ValidationError, TypeError, ValueError):
            return {"error": "BLOCKED_LOCALLY", "detail": "BAD_REQUEST"}
        result = self._once(req)
        if result.get("error") == "BAD_OUTPUT":
            fix = Message(role="user", text="Answer again with one valid action in JSON.")
            result = self._once(req.model_copy(update={"messages": (*req.messages, fix)}))
        return result

    def _once(self, req: Request) -> dict[str, Any]:
        provider = self.providers.get(req.provider)
        masker, body, why = Masker(), b"", None
        if provider is None or req.provider not in self.allowed:
            why = "PROVIDER_NOT_ALLOWED"
        elif self.local_only and provider.hosted:
            why = "LOCAL_ONLY"
        elif req.attachments:
            why = "UNSUPPORTED_CONTENT"           # images arrive with the vision phase
        else:
            try:
                texts = [masker.text(m.text, m.labels, provider.hosted) for m in req.messages]
                # A secret can be split between two messages.
                for sep in ("", " "):
                    joined = normalise(sep.join(texts))
                    if any(h.sensitivity is Sensitivity.SECRET for h in scan(joined)):
                        raise Blocked("SPLIT_SECRET")
                if any(h.sensitivity is Sensitivity.SECRET for h in scan(normalise(req.model))):
                    raise Blocked("SECRET_IN_MODEL_NAME")
                form = {}
                if req.form and getattr(provider, "constrains", False):
                    form = {"form": req.form.model_dump(mode="json", exclude_none=True)}
                    said = json.dumps(form, ensure_ascii=False)
                    if len(said) > MAX_FORM:
                        raise Blocked("FORM_TOO_LARGE")
                    if any(h.sensitivity is Sensitivity.SECRET for h in scan(normalise(said))):
                        raise Blocked("SECRET_IN_FORM")
                body = json.dumps({
                    "model": req.model, "max_tokens": req.max_output_tokens,
                    "wants_action": req.wants_action, **form,
                    "messages": [{"role": m.role, "content": t}
                                 for m, t in zip(req.messages, texts, strict=True)]},
                    ensure_ascii=False).encode()
                if len(body) > MAX_BYTES:
                    why = "TOO_LARGE"
            except Blocked as exc:
                why = str(exc)
            except Unclassifiable as exc:
                why = f"UNKNOWN:{exc}"
        request_id = str(uuid.uuid4())
        safe = lambda s: s if re.fullmatch(r"[\w./:-]{1,80}", s) and not scan(s) else "invalid"
        row = {
            "request_id": request_id, "task_id": req.task_id, "provider": safe(req.provider),
            "model": safe(req.model), "decision": "BLOCK" if why else "SEND",
            "labels": [why] if why else [], "placeholders": dict(masker.counts),
            "bytes_out": 0 if why else len(body),
            "masked_body": None if why else body.decode(),
            "content_hmac": hmac.new(self._key, body, hashlib.sha256).hexdigest()}
        try:
            saved = self.reserve(row)
        except Exception:
            saved = False
        if why or not saved:
            return {"error": "BLOCKED_LOCALLY", "detail": why or "AUDIT_NOT_SAVED"}
        for attempt in range(4):
            try:
                answer = provider.complete(
                    body, getattr(provider, "timeout", None) or self.timeout)
                break
            except ProviderError as exc:
                if exc.kind not in RETRYABLE or attempt == 3:
                    self.record(request_id, exc.kind)
                    return {"error": exc.kind}
                self.sleep(min(max(2 ** attempt, exc.wait or 0), MAX_WAIT))
        self.record(request_id, "OK")
        return self._parse(answer, masker)

    def _parse(self, answer: dict[str, Any], masker: Masker) -> dict[str, Any]:
        text = masker.restore(str(answer.get("text", "")))
        out = {"origin": "MODEL", "usage": answer.get("usage", {})}
        if not answer.get("wants_action"):
            return {**out, "text": text}
        try:
            return {**out, "action": Action.model_validate_json(text).model_dump(mode="json")}
        except ValidationError:
            return {"error": "BAD_OUTPUT"}
