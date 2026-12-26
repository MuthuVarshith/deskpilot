"""Temporary: which settings leave out the fewest words? Also noise and long speech."""
import sys
from pathlib import Path

import numpy as np

from deskpilot.workers import voice
from evals.voice import LANGUAGES, distance, made, plain, samples

d = Path(sys.argv[1])
heard = {k: list(samples(c, 30)) for k, c in LANGUAGES.items()}
rng = np.random.default_rng(1)


def joined(v, n=4):
    out, text, pcm = [], "", np.zeros(0, np.float32)
    for t, p in v:
        if len(pcm) + len(p) > 28 * 16000:
            out.append((text, pcm))
            text, pcm = "", np.zeros(0, np.float32)
        text, pcm = f"{text} {t}", np.concatenate([pcm, p])
    return out[:n]


def noisy(v, db):
    for t, p in v:
        n = rng.normal(0, 1, len(p)).astype(np.float32)
        yield t, p + n * np.sqrt((p ** 2).mean() / 10 ** (db / 10))


def score(name, make, sets):
    hear = make(d)
    for kind, change in sets.items():
        for lang, v in heard.items():
            w = [0, 0, 0, 0]
            for text, pcm in change(v):
                a, b = plain(text), plain(hear(pcm))
                w = [x + y for x, y in zip(w, (distance(a.split(), b.split()), len(a.split()),
                                              distance(a, b), len(a)))]
            print("TRY", name, kind, lang, "words", round(100 * w[0] / w[1], 1), "letters",
                  round(100 * w[2] / w[3], 1), flush=True)
    for stem, rate, text, pcm in made(Path(sys.argv[2])):
        at = np.arange(int(len(pcm) * 16000 / rate)) * rate / 16000
        said = np.interp(at, np.arange(len(pcm)), pcm).astype(np.float32)
        print("SAID", name, stem, "|", text, "|", hear(said), flush=True)


both = {"one": lambda v: v, "long": joined}
for part, less in ((99, 1.0), (12, 0.0), (12, 1.0), (12, 2.0), (8, 1.0)):
    voice.PART, voice.LESS_SILENT = part, less
    score(f"part{part} less{less}", voice.sherpa, both)
voice.PART, voice.LESS_SILENT = 12, 1.0
score("noise", voice.sherpa, {"10dB": lambda v: noisy(v, 10), "20dB": lambda v: noisy(v, 20)})
