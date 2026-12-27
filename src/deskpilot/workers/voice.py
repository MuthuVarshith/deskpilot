"""Speech to text, on this computer only. A process of its own, without any other driver.

The sound comes in pieces, because one message is limited. It is kept in memory until the words are
known and then forgotten. It is never written to a file, the log or the database.
"""

import base64
import binascii
import os
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..setup_voice import use_program

RATE, LONGEST = 16000, 30                          # sounds a second, seconds
PART = 12                                         # seconds given to the model at once, at most
LESS_SILENT = 1.0                                 # against words that are left out
QUIET = (0.5, 0.25, 1.0)                          # seconds of silence around a part; see heard_well
DETECTOR = "silero_vad.onnx"                      # finds out whether anybody speaks
Hear = Callable[[Any], str]


def other_letters(text: str) -> bool:
    """Letters that none of the four languages uses, such as Tamil ones: a sure sign of a mistake."""
    return any(unicodedata.category(c)[0] in "LM" and not (
        c < "\u0250" or "\u0300" <= c < "\u0370" or "\u0900" <= c < "\u0980"
        or "\u0c00" <= c < "\u0d00") for c in text)


def heard_well(hear_with: Callable[[float], str]) -> str:
    """Listens again, with another length of silence around the same sound, when the letters show a
    mistake. The words are still only the model's. If no try is better, the first one counts."""
    tries: list[str] = []
    for quiet in QUIET:
        tries.append(hear_with(quiet))
        if not other_letters(tries[-1]):
            return tries[-1]
    return tries[0]


def pieces(sound: Any, silence: float = QUIET[0]) -> list[Any]:
    """Long speech in parts, cut where it is quietest: the model leaves out whole sentences when it
    gets much more than PART seconds at once. Each part gets silence around it;
    without that, short Telugu sentences came out in the letters of another language."""
    import numpy as np
    quiet, step, parts = np.zeros(int(RATE * silence), np.float32), RATE // 5, []
    while len(sound) > PART * RATE:
        window = sound[PART * RATE // 2:PART * RATE]
        loud = [float(np.abs(window[i:i + step]).mean())
                for i in range(0, len(window) - step + 1, step // 4)]
        cut = PART * RATE // 2 + loud.index(min(loud)) * (step // 4) + step // 2
        parts.append(sound[:cut])
        sound = sound[cut:]
    return [np.concatenate([quiet, x, quiet]) for x in (*parts, sound)]


def sherpa(folder: Path) -> Hear:
    """The speech program sherpa-onnx with the model from setup_voice (docs/VOICE.md). The words
    come as the model writes them: small letters, no full stops, English words in English letters.
    Nothing is corrected here, because a guess could change what was asked."""
    import sherpa_onnx
    r = sherpa_onnx.OfflineRecognizer.from_transducer(
        **{x: str(folder / f"{x}.int8.onnx") for x in ("encoder", "decoder", "joiner")},
        tokens=str(folder / "tokens.txt"), model_type="nemo_transducer", feature_dim=128,
        blank_penalty=LESS_SILENT, num_threads=max(1, min(4, (os.cpu_count() or 2) // 2)))

    def once(part) -> str:
        s = r.create_stream()
        s.accept_waveform(RATE, part)
        r.decode_stream(s)
        return s.result.text

    def hear(sound) -> str:
        return " ".join(heard_well(lambda quiet, i=i: once(pieces(sound, quiet)[i]))
                        for i in range(len(pieces(sound))))
    return hear


def silero(folder: Path) -> Callable[[Any], bool]:
    """Is there a voice in the sound? Without this, a cough or a closing door in a conversation
    would be written down as some word."""
    import numpy as np
    import sherpa_onnx as s
    config = s.VadModelConfig(silero_vad=s.SileroVadModelConfig(
        model=str(folder / DETECTOR), min_silence_duration=0.25, min_speech_duration=0.1),
        sample_rate=RATE)
    if not config.validate():
        raise ValueError(DETECTOR)
    detector, step = s.VoiceActivityDetector(config, LONGEST + 5), 512

    def voice_in(sound) -> bool:
        detector.reset()
        sound = np.concatenate([sound, np.zeros(RATE // 2, np.float32)])
        for i in range(0, len(sound) - step + 1, step):
            detector.accept_waveform(sound[i:i + step])
        detector.flush()
        found = not detector.empty()
        while not detector.empty():               # it keeps the sound otherwise
            detector.pop()
        return found
    return voice_in


class Ear:
    def __init__(self, load: Callable[[Path], Hear] = sherpa,
                 load_check: Callable[[Path], Callable[[Any], bool]] = silero) -> None:
        self.load, self.program, self.sound = load, None, bytearray()
        self.load_check, self.check = load_check, None

    def voice_in(self, sound: Any, folder: Path) -> bool:
        """If the check is missing or broken, everything is written down, as without it."""
        if not (folder / DETECTOR).exists():
            return True
        try:
            self.check = self.check or self.load_check(folder)
            return self.check(sound)
        except Exception:
            return True

    def hear(self, req: dict[str, Any]) -> dict[str, Any]:
        def done(outcome, code, **kw):
            self.sound.clear()
            return {"outcome": outcome, "detail_code": code, **kw}
        folder = Path(req["folder"])
        if not use_program(folder):
            return done("NOT_SENT", "NO_SPEECH_MODEL")
        if req.get("load") is True:               # so that the first sentence need not wait for it
            try:
                self.program = self.program or self.load(folder)
            except Exception:
                return {"outcome": "NOT_SENT", "detail_code": "SPEECH_PROGRAM_FAILED"}
            return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}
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
        if not (folder / "tokens.txt").exists():
            return done("NOT_SENT", "NO_SPEECH_MODEL")
        import numpy as np
        sound = np.frombuffer(bytes(self.sound), "<i2").astype(np.float32) / 32768
        if float(np.abs(sound).max()) < 0.003:
            return done("NOT_SENT", "NOTHING_HEARD")
        if req.get("live") is True and not self.voice_in(sound, folder):
            return done("NOT_SENT", "NOTHING_HEARD")
        try:
            if self.program is None:
                self.program = self.load(folder)
            text = self.program(sound)
        except Exception:                          # its words could repeat what was said
            return done("NOT_SENT", "SPEECH_PROGRAM_FAILED")
        text = " ".join("".join(c for c in unicodedata.normalize("NFC", str(text))
                                if c.isprintable() or c in "\u200c\u200d").split())[:1000]
        return done("RESPONDED", "OK", body={
            "text": text, "doubtful": other_letters(text)}) if text \
            else done("NOT_SENT", "NOTHING_HEARD")
