"""Speech to text, on this computer only. A process of its own, without any other driver.

The sound comes in pieces, because one message is limited. It is kept in memory until the words are
known and then forgotten. It is never written to a file, the log or the database.
"""

import base64
import binascii
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

RATE, LONGEST = 16000, 30                          # sounds a second, seconds
Hear = Callable[[Any], str]


def sherpa(folder: Path) -> Hear:
    """The speech program sherpa-onnx with the model that the installer or the user put there."""
    import sherpa_onnx
    r = sherpa_onnx.OfflineRecognizer.from_omnilingual_asr_ctc(
        model=str(next(folder.glob("*.onnx"))), tokens=str(folder / "tokens.txt"), num_threads=2)

    def hear(sound) -> str:
        s = r.create_stream()
        s.accept_waveform(RATE, sound)
        r.decode_stream(s)
        return s.result.text
    return hear


class Ear:
    def __init__(self, load: Callable[[Path], Hear] = sherpa) -> None:
        self.load, self.program, self.sound = load, None, bytearray()

    def hear(self, req: dict[str, Any]) -> dict[str, Any]:
        def done(outcome, code, **kw):
            self.sound.clear()
            return {"outcome": outcome, "detail_code": code, **kw}
        try:
            self.sound += base64.b64decode(req["pcm"], validate=True)
        except (binascii.Error, ValueError, TypeError):
            return done("NOT_SENT", "BAD_SOUND")
        if len(self.sound) > 2 * RATE * LONGEST:
            return done("NOT_SENT", "TOO_LONG")
        if req.get("more"):
            return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}
        if len(self.sound) % 2 or len(self.sound) < RATE // 2:           # under a quarter second
            return done("NOT_SENT", "NOTHING_HEARD")
        folder = Path(req["folder"])
        if not (folder / "tokens.txt").exists():
            return done("NOT_SENT", "NO_SPEECH_MODEL")
        import numpy as np
        sound = np.frombuffer(bytes(self.sound), "<i2").astype(np.float32) / 32768
        if float(np.abs(sound).max()) < 0.003:
            return done("NOT_SENT", "NOTHING_HEARD")
        try:
            if self.program is None:
                self.program = self.load(folder)
            text = self.program(sound)
        except Exception:                          # its words could repeat what was said
            return done("NOT_SENT", "SPEECH_PROGRAM_FAILED")
        text = " ".join("".join(c for c in unicodedata.normalize("NFC", str(text))
                                if c.isprintable() or c in "\u200c\u200d").split())[:1000]
        return done("RESPONDED", "OK", body={"text": text}) if text \
            else done("NOT_SENT", "NOTHING_HEARD")
