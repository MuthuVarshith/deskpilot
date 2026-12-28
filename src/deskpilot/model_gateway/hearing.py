"""Listening and speaking through an AI service that the person chose for it. Off until they switch
it on.

Sound cannot be masked, so this is the one thing that leaves this computer as it is. It needs three
yeses each time: the person's choice here, the same choice in the core, and an audit row that the
core has saved. The sound is kept in memory until it is sent, and the words are not kept at all.
What is to be spoken comes from the core, masked, and never from the panel.
Rules: docs/MODEL_GATEWAY.md, section 9."""

import array
import base64
import binascii
import io
import math
import sys
import threading
import time
import unicodedata
import uuid
import wave
from collections.abc import Callable
from typing import Any

from ..core.contract.models import Sensitivity
from ..core.privacy.detectors import scan
from . import keys
from .connecting import Connecting
from .gateway import ProviderError
from .picking import LONG_ENOUGH, TRIES
from .providers import HttpProvider

RATE, LONGEST = 16000, 30                          # sounds a second, seconds
QUIET = 100                                       # of 32,768: nobody spoke
WAIT = 60.0
SOON = 20.0                                       # in a conversation nobody waits longer


def as_wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def tone() -> bytes:
    """One second that no person made, to try a service with."""
    sound = array.array("h", (int(6000 * math.sin(i * 0.17)) for i in range(RATE)))
    if sys.byteorder == "big":
        sound.byteswap()
    return sound.tobytes()


def loudest(pcm: bytes) -> int:
    sound = array.array("h", pcm)
    if sys.byteorder == "big":
        sound.byteswap()
    return max(max(sound), -min(sound))


def try_ear(provider: HttpProvider) -> str:
    """The first suggested model that takes a made tone. One that is not open to this key or has
    no requests left is passed over. No sound of a person is used for this."""
    why, begun = ProviderError("NO_MODEL_NAME"), time.monotonic()
    for i, name in enumerate(provider.ears()[:TRIES]):
        if i and time.monotonic() - begun > LONG_ENOUGH:
            break
        try:
            provider.hear(name, as_wav(tone()), WAIT)
            return name
        except ProviderError as exc:
            why = exc if i == 0 else why
    raise why


def try_voice(provider: HttpProvider) -> str:
    """The model that speaks, if one does. Without it Windows speaks, or the text is shown."""
    try:
        found = provider.mouths()[:3]
    except ProviderError:
        return ""
    for name in found:
        try:
            provider.speak(name, "Hello.", "en", SOON)
            return name
        except ProviderError:
            pass
    return ""


class Hearing:
    def __init__(self, connecting: Connecting, chosen: dict[str, str] | None,
                 reserve: Callable[[dict[str, Any]], bool], record: Callable[[str, str], Any],
                 words: Callable[[dict[str, Any]], Any] = lambda row: None):
        """`words`: the core saves an audit row and gives the text that may be spoken, or nothing."""
        self.connecting, self.reserve, self.record = connecting, reserve, record
        self.words = words
        self.chosen, self.sound, self.lock = chosen, bytearray(), threading.Lock()
        self.kept: dict[tuple[str, str, str], dict[str, Any]] = {}    # "Okay" and "Done" only

    def calls(self) -> dict[str, Any]:
        return {"speech.models": self.models, "speech.use": self.use, "speech.off": self.off,
                "speech.hear": self.hear, "speech.say": self.say}

    def _provider(self, service: str, key: str | None):
        if self.connecting.gateway.local_only:
            raise ProviderError("LOCAL_ONLY")
        _, _, provider, account = self.connecting.provider(service, None, key)
        if not provider.hears:
            raise ProviderError("CANNOT_HEAR")
        return provider, account

    def models(self, service: str, key: str | None = None) -> dict[str, Any]:
        return self.connecting.attempt(
            lambda: {"models": self._provider(service, key)[0].ears()})

    def use(self, service: str, model: str, key: str | None = None) -> dict[str, Any]:
        """Nothing is changed unless the service took a made tone. The key is saved only then."""
        def what():
            provider, account = self._provider(service, key)
            wanted = model.strip()
            if len(wanted) > 200 or not wanted.isprintable() \
                    or any(h.kind == "API_KEY" for h in scan(wanted)):
                raise ProviderError("NO_MODEL_NAME")
            if wanted:
                provider.hear(wanted, as_wav(tone()), WAIT)
            else:
                wanted = try_ear(provider)
            if account:
                keys.store().set_password(keys.SERVICE, account, key.strip())
            self.chosen = {"service": service, "model": wanted}
            if voice := try_voice(provider):
                self.chosen["voice"] = voice
            return dict(self.chosen)
        return self.connecting.attempt(what)

    def off(self) -> dict[str, Any]:
        self.chosen = None
        with self.lock:
            self.sound.clear()
        return {}

    def hear(self, pcm: str, more: bool, live: bool = False) -> dict[str, Any]:
        """The sound comes in pieces, because one message is limited. `live`: in a conversation."""
        with self.lock:
            try:
                if self.chosen is None:
                    raise ProviderError("ONLINE_IS_OFF")
                self.sound += base64.b64decode(pcm, validate=True)
                if len(self.sound) > 2 * RATE * LONGEST:
                    raise ProviderError("TOO_LONG")
            except (binascii.Error, ValueError, TypeError):
                self.sound.clear()
                return {"refused": "BAD_SOUND"}
            except ProviderError as exc:
                self.sound.clear()
                return {"refused": exc.kind}
            if more:
                return {}
            whole, chosen = bytes(self.sound), self.chosen
            self.sound.clear()
        if len(whole) % 2 or len(whole) < RATE // 2 or loudest(whole) < QUIET:
            return {"refused": "NOTHING_HEARD"}
        return self.connecting.attempt(lambda: self._send(
            as_wav(whole), chosen["service"], chosen["model"], SOON if live is True else WAIT))

    def _send(self, sound: bytes, service: str, model: str, wait: float) -> dict[str, Any]:
        provider, _ = self._provider(service, None)
        request_id = str(uuid.uuid4())
        try:
            saved = self.reserve({"request_id": request_id, "provider": service, "model": model,
                                  "bytes_out": len(sound)})
        except Exception:
            saved = False
        if saved is not True:
            raise ProviderError("HELD_BACK")
        try:                                       # once: the person can simply speak again
            text = provider.hear(model, sound, wait)
        except ProviderError as exc:
            self.record(request_id, exc.outcome)
            raise
        self.record(request_id, "OK")
        text = " ".join("".join(c for c in unicodedata.normalize("NFC", text)
                                if c.isprintable() or c.isspace() or c in "\u200c\u200d"
                                ).split())[:1000]
        return {"text": text, "doubtful": False} if text else {"refused": "NOTHING_HEARD"}

    def say(self, id: str) -> dict[str, Any]:
        """One sentence that the core has ready under this id, as sound."""
        def what():
            if not (chosen := self.chosen):
                raise ProviderError("ONLINE_IS_OFF")
            if not (model := chosen.get("voice")):
                raise ProviderError("CANNOT_SPEAK")
            service, request_id = chosen["service"], str(uuid.uuid4())
            provider, _ = self._provider(service, None)
            try:
                ready = self.words({"request_id": request_id, "provider": service, "model": model,
                                    "id": id})
            except Exception:
                ready = None
            if not ready:
                raise ProviderError("HELD_BACK")
            text, lang = ready["text"], ready["lang"]
            if found := self.kept.get((model, lang, text)):
                self.record(request_id, "KEPT")   # made before, so nothing is sent
                return found
            if any(h.sensitivity is Sensitivity.SECRET for h in scan(text)):
                self.record(request_id, "HELD_BACK")
                raise ProviderError("HELD_BACK")
            try:
                sound = provider.speak(model, text, lang, SOON).small()
            except ProviderError as exc:
                self.record(request_id, exc.outcome)
                raise
            self.record(request_id, "OK")
            out = {"pcm": base64.b64encode(sound.pcm).decode(), "rate": sound.rate}
            if ready["again"]:
                self.kept[model, lang, text] = out
            return out
        return self.connecting.attempt(what)
