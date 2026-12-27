"""Speech to text through an AI service that the person chose for it. Off until they switch it on.

Sound cannot be masked, so this is the one thing that leaves this computer as it is. It needs three
yeses each time: the person's choice here, the same choice in the core, and an audit row that the
core has saved. The sound is kept in memory until it is sent, and the words are not kept at all.
Rules: docs/MODEL_GATEWAY.md, section 9."""

import array
import base64
import binascii
import io
import math
import sys
import threading
import unicodedata
import uuid
import wave
from collections.abc import Callable
from typing import Any

from ..core.privacy.detectors import scan
from . import keys
from .connecting import Connecting
from .gateway import ProviderError

RATE, LONGEST = 16000, 30                          # sounds a second, seconds
QUIET = 100                                       # of 32,768: nobody spoke
WAIT = 60.0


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


class Hearing:
    def __init__(self, connecting: Connecting, chosen: dict[str, str] | None,
                 reserve: Callable[[dict[str, Any]], bool], record: Callable[[str, str], Any]):
        self.connecting, self.reserve, self.record = connecting, reserve, record
        self.chosen, self.sound, self.lock = chosen, bytearray(), threading.Lock()

    def calls(self) -> dict[str, Any]:
        return {"speech.models": self.models, "speech.use": self.use, "speech.off": self.off,
                "speech.hear": self.hear}

    def _provider(self, service: str, key: str | None):
        if self.connecting.gateway.local_only:
            raise ProviderError("LOCAL_ONLY")
        _, _, provider, account = self.connecting.provider(service, None, key)
        if not provider.hears:
            raise ProviderError("CANNOT_HEAR")
        return provider, account

    def models(self, service: str, key: str | None = None) -> dict[str, Any]:
        return self.connecting.attempt(
            lambda: {"models": self._provider(service, key)[0].hearing_models()})

    def use(self, service: str, model: str, key: str | None = None) -> dict[str, Any]:
        """Nothing is changed unless the service took a made tone. The key is saved only then."""
        def what():
            provider, account = self._provider(service, key)
            wanted = model.strip()
            if not wanted or len(wanted) > 200 or not wanted.isprintable() \
                    or any(h.kind == "API_KEY" for h in scan(wanted)):
                raise ProviderError("NO_MODEL_NAME")
            provider.hear(wanted, as_wav(tone()), WAIT)
            if account:
                keys.store().set_password(keys.SERVICE, account, key.strip())
            self.chosen = {"service": service, "model": wanted}
            return dict(self.chosen)
        return self.connecting.attempt(what)

    def off(self) -> dict[str, Any]:
        self.chosen = None
        with self.lock:
            self.sound.clear()
        return {}

    def hear(self, pcm: str, more: bool) -> dict[str, Any]:
        """The sound comes in pieces, because one message is limited."""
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
        return self.connecting.attempt(lambda: self._send(as_wav(whole), **chosen))

    def _send(self, sound: bytes, service: str, model: str) -> dict[str, Any]:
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
            text = provider.hear(model, sound, WAIT)
        except ProviderError as exc:
            self.record(request_id, exc.kind)
            raise
        self.record(request_id, "OK")
        text = " ".join("".join(c for c in unicodedata.normalize("NFC", text)
                                if c.isprintable() or c.isspace() or c in "\u200c\u200d"
                                ).split())[:1000]
        return {"text": text, "doubtful": False} if text else {"refused": "NOTHING_HEARD"}
