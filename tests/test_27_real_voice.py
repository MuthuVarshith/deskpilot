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
from deskpilot.setup_voice import CONVERSATION, FILES, right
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


def test_its_own_voice_is_understood(env):
    """DeskPilot speaks each line of evals/spoken_sentences.tsv in its real voice process, and then
    hears itself, also with the check for a voice. The sound is kept in FOLDER/spoken to listen to.
    This measures both models together. Whether it sounds pleasant, only a person can say."""
    import wave

    import numpy as np
    folder = home() / "speech"
    lines = [x.split("\t") for x in Path("evals/spoken_sentences.tsv").read_text(
        "utf-8").splitlines()]
    assert all(right(folder / m.folder / n, *f) for m in CONVERSATION for n, f in m.files.items())
    out = Path(os.environ["DESKPILOT_VOICE_TEST"]).resolve() / "spoken"
    out.mkdir(exist_ok=True)

    def body(core, e):
        p = Program.__new__(Program)
        p.core, p.data = core, home() / "data"
        got = []
        for lang, text in lines:
            begun = time.monotonic()
            r = core.pool.call("read-speak", {"driver": "speak", "text": text, "lang": lang,
                                              "folder": str(folder)}, 60)
            took = round(time.monotonic() - begun, 2)
            if "body" not in r:
                got.append([took, None, r["detail_code"], r["detail_code"]])
                continue
            x = np.frombuffer(base64.b64decode(r["body"]["pcm"]), "<i2")
            at = np.arange(int(len(x) * 16000 / r["body"]["rate"])) * r["body"]["rate"] / 16000
            pcm = np.interp(at, np.arange(len(x)), x).astype("<i2").tobytes()
            for live in (False, True):
                for i in range(0, len(pcm), PIECE):
                    h = core.pool.call("read-voice", {
                        "driver": "hear", "pcm": base64.b64encode(pcm[i:i + PIECE]).decode(),
                        "more": i + PIECE < len(pcm), "live": live, "folder": str(folder)}, 60)
                heard = (h.get("body") or {}).get("text", h["detail_code"])
                got.append([took, r["body"], heard]) if not live else got[-1].append(heard)
        return got, memory(core.pool.workers["read-speak"][0])
    got, mb = env().run(body)
    wrong, letters = dict.fromkeys(LANGUAGES, 0), dict.fromkeys(LANGUAGES, 0)
    for i, ((lang, text), (took, r, heard, live)) in enumerate(zip(lines, got, strict=True)):
        seconds = 0
        if r:
            pcm = base64.b64decode(r["pcm"])
            seconds = round(len(pcm) / 2 / r["rate"], 1)
            with wave.open(str(out / f"{i:02}-{lang}.wav"), "wb") as w:
                w.setparams((1, 2, r["rate"], 0, "NONE", ""))
                w.writeframes(pcm)
        print(f"\n{lang}: {seconds} s of sound, {took} s of work\n  said  {text}\n  heard {heard}")
        wrong[lang] += distance(plain(text), plain(heard))
        letters[lang] += len(plain(text))
        assert live == heard                      # the check for a voice loses no sentence
    print("wrong letters in each hundred:",
          {x: round(100 * wrong[x] / letters[x]) for x in LANGUAGES}, f"memory at most {mb} MB")
    assert all(r for _, r, *_ in got)
    assert all(100 * wrong[x] / letters[x] <= MOST_WRONG[x] for x in LANGUAGES), (wrong, letters)
