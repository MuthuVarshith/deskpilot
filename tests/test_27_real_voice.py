"""The real speech model in DeskPilot's own voice process: get it with setup_voice, then

    DESKPILOT_VOICE_TEST=FOLDER python -m pytest -s tests/test_27_real_voice.py

FOLDER holds made sentences from evals.say. The other sentences are public FLEURS recordings
(Google, CC BY 4.0), so they may be printed. Without the variable this is skipped: NOT TESTED.
"""

import base64
import json
import os
import sys
import time
from pathlib import Path

import pytest

from deskpilot.__main__ import home
from deskpilot.core.main import Program
from deskpilot.setup_voice import FILES, right
from evals.voice import LANGUAGES, distance, made, plain, samples

# Not a skip of the whole file: the core's own process imports it too, without this variable.
pytestmark = pytest.mark.skipif(not os.environ.get("DESKPILOT_VOICE_TEST"),
                                reason="needs the real speech model")

PIECE = 480_000                                   # as in the panel, bytes for each message
MOST_WRONG = {"en": 40, "te": 40, "kn": 40, "hi": 40}       # letters, in each hundred


def sentences():
    import numpy as np
    for lang, code in LANGUAGES.items():
        for text, pcm in samples(code, 3):
            yield lang, "FLEURS", text, pcm
    for name, rate, text, pcm in made(Path(os.environ["DESKPILOT_VOICE_TEST"])):
        at = np.arange(int(len(pcm) * 16000 / rate)) * rate / 16000
        yield name[:2], "made", text, np.interp(at, np.arange(len(pcm)), pcm)


def memory(pid):
    import psutil
    m = psutil.Process(pid).memory_info()
    if sys.platform == "win32":
        return m.peak_wset // 10**6
    status = Path(f"/proc/{pid}/status").read_text()
    return int(status.split("VmHWM:")[1].split()[0]) // 1000


def test_four_languages_through_the_real_process(env):
    folder, data = home() / "speech", home() / "data"
    assert all(right(folder / n, *f) for n, f in FILES.items())
    said = [(lang, kind, text, (pcm * 32767).clip(-32768, 32767).astype("<i2").tobytes())
            for lang, kind, text, pcm in sentences()]

    def body(core, e):
        p = Program.__new__(Program)
        p.core, p.data = core, data
        before, out = len(core.log.tasks), []
        for lang, kind, text, pcm in said:
            begun = time.monotonic()
            for i in range(0, len(pcm), PIECE):
                r = p.hear(base64.b64encode(pcm[i:i + PIECE]).decode(), i + PIECE < len(pcm))
            out.append([lang, kind, round(len(pcm) / 32000, 1),
                        round(time.monotonic() - begun, 2), text, r])
        with core.db.begin() as c:
            tables = [r[0] for r in c.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            rows = json.dumps([[str(x) for x in r] for t in tables
                               for r in c.exec_driver_sql(f'SELECT * FROM "{t}"')])
        heard = [r["text"] for *_, r in out if "text" in r]
        return [out, memory(core.pool.workers["read-voice"][0]), len(core.log.tasks) - before,
                sum(json.dumps(t) in rows or t in rows for t in heard)]
    out, mb, tasks, kept = env().run(body)
    wrong, letters = dict.fromkeys(LANGUAGES, 0), dict.fromkeys(LANGUAGES, 0)
    for lang, kind, seconds, took, text, r in out:
        print(f"\n{lang} {kind}: {seconds} s of sound, {took} s of work\n  said  {text}\n"
              f"  heard {r.get('text', r)}")
        if kind == "FLEURS":
            want = plain(text)
            wrong[lang] += distance(want, plain(r.get("text", "")))
            letters[lang] += len(want)
    print(f"\nfirst sentence {out[0][3]} s, second {out[1][3]} s, memory at most {mb} MB")
    assert (tasks, kept) == (0, 0)
    assert all(100 * wrong[x] / letters[x] <= MOST_WRONG[x] for x in LANGUAGES), (wrong, letters)


def test_what_each_length_of_silence_gives(monkeypatch):
    """For docs/VOICE.md: does listening again help the made sentences?"""
    from deskpilot.workers import voice
    hear = voice.sherpa(home() / "speech")
    for lang, kind, text, pcm in sentences():
        if kind == "made":
            print(f"\n{lang} said {text}")
            for quiet in voice.QUIET:
                monkeypatch.setattr(voice, "QUIET", (quiet,))
                heard = hear(pcm.astype("float32"))
                print(f"  {quiet} s: {heard}{'  <- other letters' * voice.other_letters(heard)}")
            monkeypatch.undo()
