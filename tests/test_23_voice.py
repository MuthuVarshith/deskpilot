"""V-2 and V-3: the person's voice becomes text on this computer, and starts nothing by itself."""

import base64
import json

import pytest

from deskpilot.core.main import Program
from deskpilot.workers.voice import (
    LONGEST, QUIET, RATE, Ear, heard_well, other_letters, pieces)

np = pytest.importorskip("numpy")


def tone(seconds, loud=0.3):
    t = np.arange(int(seconds * RATE)) / RATE
    return (np.sin(t * 440 * 6.283) * loud * 32767).astype("<i2").tobytes()


def b64(x):
    return base64.b64encode(x).decode()


@pytest.fixture
def ear(tmp_path):
    (tmp_path / "tokens.txt").write_text("a 1")
    heard = []

    def load(folder):
        return lambda sound, spoken: heard.append(len(sound)) or "  నోట్‌ప్యాడ్\n తెరువు "
    e = Ear(load)
    e.heard = heard
    e.ask = lambda pcm, more=False, folder=tmp_path: e.hear(
        {"pcm": b64(pcm), "more": more, "folder": str(folder)})
    return e


def test_pieces_are_heard_as_one_and_then_forgotten(ear):
    a, b = tone(1), tone(0.5)
    assert ear.ask(a, more=True)["body"] is None and not ear.heard
    r = ear.ask(b)
    assert r["body"] == {"text": "నోట్‌ప్యాడ్ తెరువు", "doubtful": False}
    assert ear.heard == [int(1.5 * RATE)]
    assert not ear.sound
    ear.ask(b)
    assert ear.heard[-1] == int(0.5 * RATE)


@pytest.mark.parametrize(("pcm", "why"), [
    (tone(LONGEST + 1), "TOO_LONG"), (tone(1, 0.0), "NOTHING_HEARD"), (tone(0.1), "NOTHING_HEARD"),
    (tone(1) + b"x", "NOTHING_HEARD")])
def test_what_cannot_be_heard_is_said_so(ear, pcm, why):
    assert ear.ask(pcm)["detail_code"] == why and not ear.heard and not ear.sound


def test_the_model_is_loaded_before_the_first_words(ear, tmp_path):
    loads = []
    ear.load = lambda folder: loads.append(folder) or (lambda sound, spoken: "hello")
    ear.sound += b"xx"                             # the first part of a longer sentence
    assert ear.hear({"load": True, "folder": str(tmp_path)})["outcome"] == "RESPONDED"
    assert loads == [tmp_path] and ear.sound == b"xx" and not ear.heard
    ear.sound.clear()
    assert ear.ask(tone(1))["body"]["text"] == "hello" and len(loads) == 1
    ear.program, ear.load = None, lambda folder: 1 / 0
    assert ear.hear({"load": True, "folder": "x"})["detail_code"] == "SPEECH_PROGRAM_FAILED"


def test_bad_sound_and_a_missing_model(ear, tmp_path):
    assert ear.hear({"pcm": "%%", "folder": "x"})["detail_code"] == "BAD_SOUND"
    assert ear.ask(tone(1), folder=tmp_path / "none")["detail_code"] == "NO_SPEECH_MODEL"


def test_an_error_never_repeats_what_was_said(ear):
    def broken(folder):
        raise RuntimeError("my password is hunter2")
    r = Ear(broken).hear({"pcm": b64(tone(1)), "folder": str(ear_folder(ear))})
    assert r == {"outcome": "NOT_SENT", "detail_code": "SPEECH_PROGRAM_FAILED"}


def ear_folder(ear):
    from pathlib import Path
    from tempfile import mkdtemp
    d = Path(mkdtemp())
    (d / "tokens.txt").write_text("a 1")
    return d


def test_hearing_starts_nothing_and_leaves_no_trace(env):
    """The real process and channel, without a speech model on this machine."""
    e = env()
    said = b64(tone(1))

    def body(core, e):
        p = Program.__new__(Program)
        p.core, p.data = core, e.data
        before = len(core.log.tasks)
        first = p.hear(said, False)
        bad = p.hear(7, False)
        hands = core.pool.call("read-voice", {"driver": "http", "method": "GET"}, 5)
        with core.db.begin() as c:
            tables = [r[0] for r in c.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            rows = json.dumps([[str(x) for x in r] for t in tables
                               for r in c.exec_driver_sql(f'SELECT * FROM "{t}"')])
        return [first, bad, hands["detail_code"], len(core.log.tasks) - before,
                said[:60] in rows]
    assert e.run(body) == [{"refused": "NO_SPEECH_MODEL"}, {"refused": "BAD_SOUND"},
                           "UNKNOWN_DRIVER", 0, False]


def test_letters_of_another_language_mean_listen_again():
    assert not any(map(other_letters, (
        "notepad తెరిచి నమస్కారం అని రాయి", "नोटपैड खोलो।", "ನೋಟ್‌ಪ್ಯಾಡ್ ತೆರೆ", "café 12:30 ₹500")))
    wrong, right = "notepyard தெரு నమస్కారం", "notepad తెరిచి నమస్కారం"       # really heard so once
    assert other_letters(wrong)
    asked = []

    def model(answers):
        asked.clear()
        return lambda quiet: asked.append(quiet) or answers[len(asked) - 1]
    assert heard_well(model([right])) == right and asked == [QUIET[0]]
    assert heard_well(model([wrong, right])) == right and asked == [*QUIET[:2]]
    assert heard_well(model([wrong, wrong + " x", wrong + " y"])) == wrong and len(asked) == 3


def test_long_speech_is_cut_where_it_is_quiet():
    talk = np.concatenate([tone_f(9), np.zeros(RATE, np.float32), tone_f(10)])
    parts = pieces(talk)
    assert len(parts) == 2 and 9 < len(parts[0]) / RATE - 1 < 10          # a second is silence
    assert sum(len(p) - RATE for p in parts) == len(talk)                 # nothing is lost
    assert np.array_equal(np.concatenate([p[RATE // 2:-RATE // 2] for p in parts]), talk)
    assert len(pieces(tone_f(3))) == 1


def tone_f(seconds):
    return np.frombuffer(tone(seconds), "<i2").astype(np.float32) / 32768


def test_in_a_conversation_only_a_voice_is_written_down(tmp_path):
    (tmp_path / "tokens.txt").write_text("a 1")
    answers, checks = [], []

    def load_check(folder):
        checks.append(folder)

        def check(sound):
            if answers[0] is None:
                raise RuntimeError
            return answers[0]
        return check
    ear = Ear(lambda folder: lambda sound, spoken: "hello", load_check)

    def ask(**kw):
        r = ear.hear({"pcm": b64(tone(1)), "folder": str(tmp_path), **kw})
        return r.get("body", {}).get("text", r["detail_code"])
    answers[:] = [False]
    assert ask(live=True) == "hello" and not checks           # no detector here: as before
    (tmp_path / "silero_vad.onnx").write_bytes(b"x")
    assert ask(live=True) == "NOTHING_HEARD" and not ear.sound
    assert ask() == "hello"                                   # the button's way is unchanged
    answers[:] = [True]
    assert ask(live=True) == "hello" and len(checks) == 1
    answers[:] = [None]
    assert ask(live=True) == "hello"                          # a broken check loses no words
