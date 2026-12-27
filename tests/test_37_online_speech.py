"""Online speech: off until the person switches it on, and then only to the service they chose.
Every service is a stand-in on this computer. No real one is used."""

import base64
import json
from types import SimpleNamespace

import pytest

from deskpilot.config import settings
from deskpilot.core.main import Program
from deskpilot.model_gateway.gateway import ProviderError
from deskpilot.model_gateway.hearing import LONGEST, RATE, Hearing, as_wav, tone
from deskpilot.model_gateway.providers import PROVIDERS
from tests.test_16_providers import (  # noqa: F401
    ADDRESS,
    KEY,
    StandIn,
    answer,
    connecting,
    own,
    service,
)
from tests.test_19_panel import MICROPHONE, browser_tool, desk  # noqa: F401

VOICE = base64.b64encode(tone()).decode()          # invented: a tone
HEARS = {"openai", "gemini", "openrouter", "groq", "mistral", "together"}


def words(name, text):
    return answer(name, text) if name == "gemini" else {"text": text}


@pytest.fixture
def hearing(connecting):  # noqa: F811
    connecting.services["mine"] = {"address": ADDRESS}
    h = Hearing(connecting, None, lambda row: h.rows.append(row) or h.yes,
                lambda i, o: h.outcomes.append(o))
    h.rows, h.outcomes, h.yes = [], [], True
    return h


def test_each_service_gets_the_sound_in_its_own_form(service):  # noqa: F811
    p, wav = service.provider, as_wav(tone())
    assert bool(p.hears) == (service.name in HEARS)
    if not p.hears:
        with pytest.raises(ProviderError, match="CANNOT_HEAR"):
            p.hear("m", wav, 5)
        assert not service.seen
        return
    service.script = [(200, {}, words(service.name, "నోట్‌ప్యాడ్ open"))]
    assert p.hear("speech-1", wav, 5) == "నోట్‌ప్యాడ్ open"
    path, headers, body = service.seen[0]
    assert sum(KEY in v for v in headers.values()) == 1 and KEY.encode() not in body
    assert set(service.hosts) == {p.host}
    if service.name == "gemini":
        sent = json.loads(body)
        assert sent["store"] is False and base64.b64decode(sent["input"][1]["data"]) == wav
        return
    assert path.endswith("/audio/transcriptions") and wav in body
    assert headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="model"\r\n\r\nspeech-1\r\n' in body
    assert (b'name="language"\r\n\r\nauto' in body) == (service.name == "together")


@pytest.mark.parametrize("bad", [b"no json", {"no": 1}, {"text": 7}, []])
def test_a_strange_answer_is_no_text(own, bad):  # noqa: F811
    own.script = [(200, {}, bad)]
    with pytest.raises(ProviderError, match="BAD_OUTPUT"):
        own.provider.hear("m", b"", 5)


@pytest.mark.parametrize("name,found,wanted", [
    ("openai", ["gpt-6", "gpt-transcribe", "whisper-1"], ["gpt-transcribe", "whisper-1"]),
    ("gemini", ["gemini-3.5-flash", "gemini-3.5-flash-tts", "embedding-2"], ["gemini-3.5-flash"])])
def test_only_models_for_speech_are_listed(name, found, wanted):
    s = StandIn(name)
    s.script = [(200, {}, {"data": [{"id": x} for x in found]} if name == "openai"
                 else {"models": [{"name": f"models/{x}"} for x in found]})]
    assert s.provider.hearing_models() == wanted
    s.server.shutdown()


def test_nothing_leaves_until_it_is_switched_on(hearing, own):  # noqa: F811
    assert hearing.hear(VOICE, False) == {"refused": "ONLINE_IS_OFF"}
    assert not own.seen and not hearing.rows and not hearing.sound


def test_on_heard_and_off_again(hearing, own):  # noqa: F811
    own.script = [(401, {}, {"error": KEY}), (200, {}, {"text": ""}),
                  (200, {}, {"text": " open\n the\u0007 door "})]
    assert hearing.use("mine", "w", KEY) == {"refused": "KEY_REFUSED"}
    assert hearing.chosen is None and not hearing.connecting.vault
    assert hearing.use("mine", "w", KEY) == {"service": "mine", "model": "w"}
    assert hearing.connecting.vault == {"mine@ai.example": KEY}
    assert not hearing.rows                         # the made tone is nobody's voice
    half = len(tone()) // 2
    first, second = (base64.b64encode(x).decode() for x in (tone()[:half], tone()[half:]))
    assert hearing.hear(first, True) == {} and len(own.seen) == 2
    assert hearing.hear(second, False) == {"text": "open the door", "doubtful": False}
    assert as_wav(tone()) in own.seen[-1][2]
    [row] = hearing.rows
    assert set(row) == {"request_id", "provider", "model", "bytes_out"} and hearing.outcomes == ["OK"]
    hearing.off()
    assert hearing.hear(VOICE, False) == {"refused": "ONLINE_IS_OFF"} and len(own.seen) == 3
    assert not hearing.connecting.gateway.allowed   # it was never allowed to get tasks


def test_what_stops_the_sound(hearing, own):  # noqa: F811
    own.script = [(200, {}, {"text": ""})]
    hearing.use("mine", "w", KEY)
    own.seen.clear()
    quiet = base64.b64encode(bytes(2 * RATE)).decode()
    for pcm, why in ((quiet, "NOTHING_HEARD"), ("AAAA", "NOTHING_HEARD"), ("", "NOTHING_HEARD"),
                     ("?", "BAD_SOUND"), (7, "BAD_SOUND"),
                     (base64.b64encode(bytes(2 * RATE * LONGEST + 2)).decode(), "TOO_LONG")):
        assert hearing.hear(pcm, False) == {"refused": why} and not hearing.sound
    hearing.yes = False                             # the core could not save the row, or said no
    assert hearing.hear(VOICE, False) == {"refused": "HELD_BACK"}
    hearing.yes = True
    hearing.connecting.gateway.local_only = True
    assert hearing.hear(VOICE, False) == {"refused": "LOCAL_ONLY"}
    assert not own.seen
    hearing.connecting.gateway.local_only = False
    own.script = [(503, {}, {"error": KEY})]
    assert hearing.hear(VOICE, False) == {"refused": "UNAVAILABLE"}
    assert len(own.seen) == 1 and hearing.outcomes == ["UNAVAILABLE"]       # sent once, not again


@pytest.mark.parametrize("args,why", [
    (("nvidia", "m", KEY), "CANNOT_HEAR"), (("ollama", "m"), "CANNOT_HEAR"),
    (("nothing", "m"), "BAD_ADDRESS"), (("openai", "m"), "NO_KEY"), (("openai", " ", KEY),
    "NO_MODEL_NAME"), (("openai", KEY, KEY), "NO_MODEL_NAME"), (("openai", "a\nb", KEY),
                                                                "NO_MODEL_NAME")])
def test_what_cannot_be_switched_on(hearing, own, args, why):  # noqa: F811
    assert hearing.use(*args) == {"refused": why}
    assert hearing.chosen is None and not own.seen and not hearing.connecting.vault


def test_the_core_has_its_own_say(tmp_path, monkeypatch):
    """The gateway asks the core before each sound. The core keeps the person's choice too."""
    from deskpilot.core import main as module
    rows = []
    monkeypatch.setattr(module.api, "write_audit", lambda core, row: rows.append(row))
    p = Program.__new__(Program)
    p.core, p.config, p.data = SimpleNamespace(), {}, tmp_path / "data"
    row = {"request_id": "r", "provider": "groq", "model": "w", "bytes_out": 9, "text": "secret"}
    assert p.sound_leaves(row) is False
    assert p.listen_online("groq", "w") == {} and settings(tmp_path)["online_speech"] == {
        "service": "groq", "model": "w"}
    assert p.sound_leaves(row) is True and p.sound_leaves({**row, "model": "x"}) is False
    [kept] = rows
    assert kept["masked_body"] is None and kept["labels"] == ["SOUND"] and "text" not in kept
    p.config = {"local_only": True}
    assert p.sound_leaves(row) is False
    p.config = {}
    assert p.listen_online("nobody", "w") == {"refused": "NOT_SAVED"}
    (tmp_path / "config.json").write_text("{broken")
    monkeypatch.setattr(module, "settings", lambda f: (_ for _ in ()).throw(OSError()))
    assert p.listen_online() == {"refused": "NOT_SAVED"} and p.sound_leaves(row) is False


@pytest.mark.parametrize("bad", [True, {}, {"service": "groq"}, {"service": "gone", "model": "m"},
                                 {"service": "groq", "model": ""},
                                 {"service": "groq", "model": "m", "key": KEY}])
def test_a_wrong_setting_is_refused(tmp_path, bad):
    (tmp_path / "config.json").write_text(json.dumps({"online_speech": bad}))
    with pytest.raises(SystemExit) as why:
        settings(tmp_path)
    assert KEY not in str(why.value)


def test_which_services_can_hear():
    assert {n for n, p in PROVIDERS.items() if p.hears} == HEARS


def test_switched_on_used_and_switched_off_in_the_window(desk):  # noqa: F811
    s = StandIn("chat", lambda connect: None)
    address = f"http://127.0.0.1:{s.server.server_port}/v1"
    d = desk(agent="none", shape="full")
    page, config = d.page, d.e.data.parent / "config.json"
    page.get_by_role("button", name="Settings").click()
    page.get_by_label("Service", exact=True).select_option(label="Another service, by its address")
    page.get_by_label("Address").fill(address)
    page.get_by_label("Model", exact=True).fill("m")
    s.script = [(200, {}, "ready"), (200, {}, "x")]
    page.locator("form").get_by_role("button", name="Connect").click()
    page.get_by_text("Connected, but").wait_for()

    tick = page.get_by_label("Online speech, about 100 languages")
    assert not tick.is_checked()
    page.get_by_text("Off: your voice stays on this computer.").wait_for()
    tick.click()
    assert not tick.is_checked()                    # it is on only when the service has answered
    page.get_by_label("Speech service").select_option(label=address)
    s.script = [(200, {}, {"data": [{"id": "chat-1"}, {"id": "whisper-x"}]})]
    page.get_by_label("Online speech", exact=True).get_by_role("button", name="Show models").click()
    d.until(lambda: page.get_by_label("Speech model", exact=True).input_value() == "whisper-x")
    d.shot("online-form")
    s.script = [(500, {}, {})]
    page.get_by_role("button", name="Switch on").click()
    page.get_by_text("It could not be reached").wait_for()
    assert "online_speech" not in json.loads(config.read_text())
    s.script = [(200, {}, {"text": ""})]
    page.get_by_role("button", name="Switch on").click()
    page.get_by_text("The microphone button sends your voice to").wait_for()
    assert tick.is_checked()
    assert json.loads(config.read_text())["online_speech"]["model"] == "whisper-x"
    d.shot("online-on")

    def speak():
        page.get_by_role("button", name="Speak").click()
        page.get_by_role("button", name="Finish speaking").wait_for()
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Finish speaking").click()

    page.get_by_role("button", name="Work", exact=True).click()
    before, line = len(s.seen), page.get_by_label("What should DeskPilot do?")
    s.script = [(200, {}, {"text": "öffne den Rechner"})]
    speak()
    assert d.until(line.input_value) == "öffne den Rechner" and len(s.seen) == before + 1
    assert b"RIFF" in s.seen[-1][2] and page.evaluate(MICROPHONE) == "NotAllowedError"

    page.get_by_role("button", name="Settings").click()
    tick.click()
    page.get_by_text("Off: your voice stays on this computer.").wait_for()
    assert "online_speech" not in json.loads(config.read_text())
    page.get_by_role("button", name="Work", exact=True).click()
    line.fill("")
    speak()
    assert "నోట్‌ప్యాడ్" in d.until(line.input_value)            # by the model on this computer
    assert len(s.seen) == before + 1                 # nothing more left
    page.get_by_role("button", name="Settings").click()
    d.quit()
    s.server.shutdown()
