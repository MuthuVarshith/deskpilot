"""DeskPilot's own voice: every word is spoken by a model that knows its letters, one answer fits
into one message, and nothing that was said is repeated in an error or kept."""

import base64

import pytest

from deskpilot.core.ipc.framing import MAX_MESSAGE
from deskpilot.workers.speak import LOWER_RATE, MARKER, RATE, Mouth, parts

np = pytest.importorskip("numpy")
NOTE, WRITE = "నోట్‌ప్యాడ్", "ನಮಸ್ಕಾರ"


@pytest.fixture
def mouth(tmp_path):
    for m in MARKER.values():
        (tmp_path / m).parent.mkdir(exist_ok=True)
        (tmp_path / m).write_text("x")
    loaded, said = [], []

    def load(folder, model):
        loaded.append(model)
        rate = {"supertonic": 44100, "rasa": 22050}[model]

        def say(text, lang):
            said.append((lang, text))
            t = np.arange(int(rate * seconds[0])) / rate
            tone = np.sin(t * 440 * 6.283) * {"supertonic": 0.9, "rasa": 0.02}[model]
            quiet = np.zeros(rate, np.float32)
            return np.concatenate([quiet, tone, quiet]).tolist(), rate
        return say
    seconds = [1.0]
    m = Mouth(load)
    m.loaded, m.said, m.seconds = loaded, said, seconds
    m.ask = lambda text, lang="en", folder=tmp_path: m.speak(
        {"text": text, "lang": lang, "folder": str(folder)})
    return m


def sound(r):
    return np.frombuffer(base64.b64decode(r["body"]["pcm"]), "<i2").astype(np.float32) / 32768


def test_each_part_goes_to_the_voice_that_can_read_it():
    assert parts(f"{NOTE} తెరిచాను.", "te") == [("te", f"{NOTE} తెరిచాను.")]
    assert parts("Notepad లో 12 రాశాను", "te") == [
        ("en", "Notepad"), ("te", "లో"), ("en", "12"), ("te", "రాశాను")]
    assert parts("ಮೊತ್ತ ೧೨", "kn") == [("kn", "ಮೊತ್ತ"), ("en", "12")]
    assert parts("मैं 12 और ७ जोड़ रहा हूँ।", "hi") == [("hi", "मैं 12 और 7 जोड़ रहा हूँ।")]
    assert parts("(నమస్కారం)", "en")[0][0] == "te"
    assert parts("report-12.txt is ready", "en") == [("en", "report-12.txt is ready")]
    assert parts(" ... !", "en") == []


def test_two_voices_in_one_sentence_fit_together(mouth):
    r = mouth.ask("Notepad తెరిచాను", "te")
    x, rate = sound(r), r["body"]["rate"]
    assert (r["outcome"], rate, mouth.loaded) == ("RESPONDED", RATE, ["supertonic", "rasa"])
    assert 2.1 < len(x) / rate < 2.5                      # the silence of the models is short now
    tenth = rate // 10
    first, second = x[tenth:6 * tenth], x[-6 * tenth:-tenth]        # one was 45 times as loud
    assert abs(np.sqrt((first ** 2).mean()) / np.sqrt((second ** 2).mean()) - 1) < 0.1
    crossings = np.count_nonzero(np.diff(np.signbit(first))) / 0.5
    assert abs(crossings - 880) < 10                      # still the same tone at the new rate


def test_a_model_is_loaded_when_first_needed_and_once(mouth):
    mouth.ask("hello")
    mouth.ask("नमस्ते", "hi")
    assert mouth.loaded == ["supertonic"]
    mouth.ask(WRITE, "kn")
    mouth.ask(NOTE, "te")
    assert mouth.loaded == ["supertonic", "rasa"]
    assert mouth.said == [("en", "hello"), ("hi", "नमस्ते"), ("kn", WRITE), ("te", NOTE.replace("\u200c", ""))]


def test_a_long_answer_still_fits_into_one_message(mouth):
    mouth.seconds[0] = 13.7
    r = mouth.ask("long")
    assert r["body"]["rate"] == RATE and len(r["body"]["pcm"]) < MAX_MESSAGE - 1000
    mouth.seconds[0] = 20.0
    r = mouth.ask("longer")
    assert r["body"]["rate"] == LOWER_RATE and len(r["body"]["pcm"]) < MAX_MESSAGE - 1000
    assert 19.9 < len(sound(r)) / LOWER_RATE < 20.2       # nothing is cut off
    mouth.seconds[0] = 30.0
    assert mouth.ask("much too long")["detail_code"] == "TOO_LONG"


@pytest.mark.parametrize(("text", "lang"), [
    ("", "en"), ("?!", "en"), ("x" * 161, "en"), ("hello", "fr"), (7, "en"), ("hello", None)])
def test_what_cannot_be_spoken_is_said_so(mouth, text, lang):
    assert mouth.ask(text, lang) == {"outcome": "NOT_SENT", "detail_code": "BAD_TEXT"}
    assert not mouth.said


def test_a_missing_model_and_an_error_that_does_not_repeat_the_text(mouth, tmp_path):
    assert mouth.ask("hello", folder=tmp_path / "none")["detail_code"] == "NO_VOICE_MODEL"

    def broken(folder, model):
        raise RuntimeError("my password is hunter2")
    m = Mouth(broken)
    assert m.speak({"text": "hello", "lang": "en", "folder": str(tmp_path)}) == {
        "outcome": "NOT_SENT", "detail_code": "SPEECH_PROGRAM_FAILED"}
    silent = Mouth(lambda folder, model: lambda text, lang: ([0.0] * 9000, RATE))
    assert silent.speak({"text": "hello", "lang": "en", "folder": str(tmp_path)})[
        "detail_code"] == "SPEECH_PROGRAM_FAILED"         # never a success without any sound


def test_the_voice_process_can_only_speak(env):
    def body(core, e):
        ask = core.pool.call
        return [ask("read-speak", {"driver": d, "method": "GET", "text": "hello", "lang": "en",
                                   "folder": str(e.data)}, 10)["detail_code"]
                for d in ("speak", "http", "hear")]
    assert env().run(body) == ["NO_VOICE_MODEL", "UNKNOWN_DRIVER", "UNKNOWN_DRIVER"]


