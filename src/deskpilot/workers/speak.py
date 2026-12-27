"""Text to speech, on this computer only. A process of its own, without any other driver.

Two models share the work (docs/VOICE.md): one speaks English and Hindi, the other nine more Indian
languages. Neither knows the other's letters, and an unknown letter would be left out silently. So a
sentence is cut where its letters change, and each part is spoken by the model that can read it.
Neither the text nor the sound is written to a file, the log or the database.
"""

import base64
import os
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..languages import ALL, of_letter
from ..setup_voice import use_program

LANGUAGES = tuple(ALL)
LONGEST_TEXT = 160
RATE, LOWER_RATE = 24000, 16000                   # sounds a second; one message is limited
MOST_SOUNDS = 14 * RATE                           # in one answer, about 900 KB as text
SMALLEST_SOUND = 1e-3                             # below this the model gave only silence
LOUDNESS, LOUDEST = 0.07, 0.95
GAP, PAUSE = 0.05, 0.22                           # seconds between two parts, after a comma
MARKER = {"supertonic": "supertonic/tts.json", "rasa": "rasa/tokens.txt"}
# The women's voices of the second model (TEL_F and so on), in the style of a conversation.
SPEAKER, STYLE = {"te": 19, "kn": 8, "ta": 18, "ml": 11, "mr": 12, "bn": 2, "pa": 15, "as": 0,
                  "ne": 14}, 4
Say = Callable[[str, str], tuple[Any, int]]       # (text, language) gives (sound, sounds a second)


class NoModel(Exception):
    pass


def language_of(c: str, lang: str = "") -> str | None:
    """The language whose voice can read this character. None: a sign that goes with its neighbour.
    `lang` decides between two languages with the same letters."""
    if c in "\u0964\u0965":
        return None
    if c.isascii() and c.isalnum() or c.isalpha() and c < "\u0250":
        return "en"
    found = [k for k in of_letter(c) if k != "en"]
    return lang if lang in found else found[0] if found else None


def parts(text: str, lang: str) -> list[tuple[str, str]]:
    """Cut where the letters change: [("te", "నోట్"), ("en", "Notepad"), ...]. Numbers are
    read in English, as people in India often do; only the Hindi voice reads its own."""
    out: list[list[str]] = []
    for c in text:
        if c.isdecimal():
            c = str(unicodedata.digit(c))
            wanted = "hi" if lang == "hi" and (not out or out[-1][0] != "en") else "en"
        else:
            wanted = language_of(c, lang)
        if out and wanted in (None, out[-1][0]):
            out[-1][1] += c
        elif out and not any(map(str.isalnum, out[-1][1])):      # only signs so far
            out[-1] = [wanted or lang, out[-1][1] + c]
        else:
            out.append([wanted or lang, c])
    return [(who, t.strip()) for who, t in out if any(map(str.isalnum, t))]


def resample(sound: Any, old: int, new: int) -> Any:
    import numpy as np
    if old == new or not len(sound):
        return sound
    size, waves = round(len(sound) * new / old), np.fft.rfft(sound)
    keep = np.zeros(size // 2 + 1, waves.dtype)
    n = min(len(keep), len(waves))
    keep[:n] = waves[:n]                          # what the lower rate cannot hold is left out
    return (np.fft.irfft(keep, size) * (size / len(sound))).astype(np.float32)


def even(sound: Any, rate: int) -> Any:
    """Without the silence around it, at DeskPilot's rate and always equally loud, so that two
    voices in one sentence fit together."""
    import numpy as np
    sound = np.asarray(sound, np.float32)
    top = float(np.abs(sound).max()) if len(sound) else 0.0
    if not top >= SMALLEST_SOUND:
        raise ValueError("silence")
    loud = np.flatnonzero(np.abs(sound) > top * 0.01)
    edge = rate // 16                             # a soft first sound, such as “p”, is quiet
    sound = resample(sound[max(0, loud[0] - edge):loud[-1] + edge], rate, RATE)
    sound = sound * (LOUDNESS / float(np.sqrt((sound ** 2).mean())))
    top = float(np.abs(sound).max())
    return sound * (LOUDEST / top) if top > LOUDEST else sound


def sherpa(folder: Path, model: str) -> Say:
    """The speech program sherpa-onnx with the models from setup_voice."""
    import sherpa_onnx as s
    threads = max(1, min(4, (os.cpu_count() or 2) - 1))     # the person waits for the sound
    if model == "supertonic":
        d = folder / "supertonic"
        config = s.OfflineTtsModelConfig(num_threads=threads, supertonic=(
            s.OfflineTtsSupertonicModelConfig(
                **{x: str(d / f"{x}.int8.onnx") for x in (
                    "duration_predictor", "text_encoder", "vector_estimator", "vocoder")},
                tts_json=str(d / "tts.json"), unicode_indexer=str(d / "unicode_indexer.bin"),
                voice_style=str(d / "voice.bin"))))
    else:
        d = folder / "rasa"
        config = s.OfflineTtsModelConfig(num_threads=threads, vits=s.OfflineTtsVitsModelConfig(
            model=str(d / "model.onnx"), tokens=str(d / "tokens.txt")))
    program = s.OfflineTts(s.OfflineTtsConfig(model=config))

    def say(text: str, lang: str):
        g = s.GenerationConfig()
        if model == "supertonic":
            g.num_steps, g.extra = 5, {"lang": lang}
        else:
            text = re.sub(r"[.?!।]+", ",", text).strip(" ,")       # it adds noise at a full stop
            g.sid, g.extra = SPEAKER[lang], {"emotion_id": str(STYLE)}
        a = program.generate(text, g)
        return a.samples, a.sample_rate
    return say


class Mouth:
    def __init__(self, load: Callable[[Path, str], Say] = sherpa) -> None:
        self.load, self.voices = load, {}

    def voice(self, folder: Path, lang: str) -> Say:
        if not ALL[lang].voice:
            raise NoModel
        model = "rasa" if lang in SPEAKER else "supertonic"
        if model not in self.voices:
            if not (folder / MARKER[model]).exists():
                raise NoModel
            self.voices[model] = self.load(folder, model)
        return self.voices[model]

    def speak(self, req: dict[str, Any]) -> dict[str, Any]:
        def no(code):
            return {"outcome": "NOT_SENT", "detail_code": code}
        text, lang = req.get("text"), req.get("lang")
        if not isinstance(text, str) or lang not in LANGUAGES or len(text) > LONGEST_TEXT:
            return no("BAD_TEXT")
        text = "".join(" " if c.isspace() else c for c in unicodedata.normalize("NFC", text)
                       if c.isprintable() or c.isspace())
        todo = parts(" ".join(text.split()), lang)
        if not todo:
            return no("BAD_TEXT")
        folder, sound = Path(req["folder"]), []
        if not use_program(folder):
            return no("NO_VOICE_MODEL")
        try:
            import numpy as np
            for i, (who, words) in enumerate(todo):
                sound.append(even(*self.voice(folder, who)(words, who)))
                if i < len(todo) - 1:
                    rest = PAUSE if words[-1] in ",;:.?!।" else GAP
                    sound.append(np.zeros(int(rest * RATE), np.float32))
            whole, rate = np.concatenate(sound), RATE
            if len(whole) > MOST_SOUNDS:          # less fine, but nothing is left out
                whole, rate = resample(whole, RATE, LOWER_RATE), LOWER_RATE
            if len(whole) > MOST_SOUNDS:
                return no("TOO_LONG")
            pcm = (whole.clip(-1, 1) * 32767).astype("<i2").tobytes()
        except NoModel:
            return no("NO_VOICE_MODEL")
        except Exception:                         # its words could repeat what should be said
            return no("SPEECH_PROGRAM_FAILED")
        return {"outcome": "RESPONDED", "detail_code": "OK",
                "body": {"pcm": base64.b64encode(pcm).decode(), "rate": rate}}
