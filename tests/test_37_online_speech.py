"""Online speech: off until the person switches it on, and then only to the service they chose.
Every service is a stand-in on this computer. No real one is used."""

import base64
import json
from types import SimpleNamespace

import pytest

from deskpilot.config import settings
from deskpilot.core.main import Program
from deskpilot.core.talk import SAY
from deskpilot.model_gateway.gateway import ProviderError
from deskpilot.model_gateway.hearing import LONGEST, RATE, Hearing, as_wav, tone
from deskpilot.model_gateway.providers import PROVIDERS, google_mouths
from deskpilot.model_gateway.sound import Sound, from_wav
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
from tests.test_28_web_rules import HOST, FakeWeb, Tab, web
from tests.test_32_talk import CARD, small
from tests.test_33_talk_panel import VOICE as PRETEND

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
    assert len(own.seen) == 1 and hearing.outcomes == ["UNAVAILABLE 503"]       # sent once, not again


@pytest.mark.parametrize("args,why", [
    (("nvidia", "m", KEY), "CANNOT_HEAR"), (("ollama", "m"), "CANNOT_HEAR"),
    (("nothing", "m"), "BAD_ADDRESS"), (("openai", "m"), "NO_KEY"), (("openai", "a" * 201, KEY),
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
    p.talk = SimpleNamespace(switch_off=lambda: off.append(1), private_now=lambda: bool(waits),
                             give_out={"a": {"text": "Okay.", "lang": "en", "again": True}}.get)
    off, waits = [], []
    row = {"request_id": "r", "provider": "groq", "model": "w", "bytes_out": 9, "text": "secret"}
    assert p.sound_leaves(row) is False
    assert p.listen_online("groq", "w") == {} and settings(tmp_path)["online_speech"] == {
        "service": "groq", "model": "w"}
    assert p.sound_leaves(row) is True and p.sound_leaves({**row, "model": "x"}) is False
    [kept] = rows
    assert kept["masked_body"] is None and kept["labels"] == ["SOUND"] and "text" not in kept
    waits.append("a website wants a code")
    assert p.sound_leaves(row) is False and len(rows) == 1
    waits.clear()
    say = {"request_id": "s", "provider": "groq", "model": "v", "id": "a"}
    assert p.words_leave(say) is None               # no voice was chosen
    assert p.listen_online("groq", "w", "v") == {} and len(off) == 2       # a talk ends with it
    assert p.words_leave(say)["text"] == "Okay." and p.words_leave({**say, "id": "b"}) is None
    assert p.words_leave({**say, "model": "w"}) is None
    assert [r["labels"] for r in rows] == [["SOUND"], ["SPOKEN"]] and "Okay" not in str(rows)
    p.config = {"local_only": True}
    assert p.sound_leaves(row) is False and p.words_leave(say) is None and p.speech_online() is None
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


def wav(pcm=b"\x01\x00" * 2400, rate=24000, size=None):
    whole = bytearray(as_wav(pcm))
    whole[24:28] = rate.to_bytes(4, "little")
    whole[40:44] = (len(pcm) if size is None else size).to_bytes(4, "little")
    return bytes(whole)


SPEAKS = {"gemini": "te", "openrouter": "te", "groq": "en", "mistral": "hi", "together": "en"}


def test_each_service_speaks_in_its_own_form(service):  # noqa: F811
    p, lang = service.provider, SPEAKS.get(service.name)
    assert bool(p.voices) == bool(lang)
    if not lang:
        assert p.best_mouth() == ""
        with pytest.raises(ProviderError, match="CANNOT_SPEAK"):
            p.speak("m", "Hello", "en", 5)
        assert not service.seen
        return
    b64 = base64.b64encode(wav()).decode()
    service.script = [(200, {}, {
        "gemini": {"steps": [{"type": "model_output", "content": [{"type": "audio", "data": b64}]}]},
        "mistral": {"audio_data": b64}, "openrouter": b"\x01\x00" * 2400}.get(service.name, wav()))]
    sound = p.speak("voice-1", "నమస్కారం", lang, 5)
    assert sound.pcm == b"\x01\x00" * 2400 and sound.rate == 24000
    path, headers, body = service.seen[0]
    sent = json.loads(body)
    assert sent["model"] == "voice-1" and "నమస్కారం" in json.dumps(sent, ensure_ascii=False)
    assert KEY.encode() not in body and set(service.hosts) == {p.host}
    if service.name == "gemini":
        assert sent["store"] is False and path == "/v1beta/interactions"
    else:
        assert path.endswith("/audio/speech")
    if "" not in p.voices:
        with pytest.raises(ProviderError, match="CANNOT_SPEAK"):       # not in a wrong voice
            p.speak("voice-1", "ನಮಸ್ಕಾರ", "kn", 5)
        assert len(service.seen) == 1


def test_sound_with_a_wrong_length_or_too_much_of_it():
    assert from_wav(wav(size=0xFFFFFFFF)).rate == 24000               # sent while it was made
    for bad in (b"", b"ID3", wav()[:30], wav().replace(b"data", b"none"), wav(pcm=b"")):
        with pytest.raises(ProviderError, match="BAD_OUTPUT"):
            from_wav(bad)
    big = Sound(b"\x10\x00" * 500_000, 24000).small()
    assert big.rate == 12000 and big.pcm == b"\x10\x00" * 250_000


@pytest.mark.parametrize("found,ear", [
    (["whisper-1", "gpt-4o-transcribe", "gpt-transcribe", "gpt-live-transcribe"], "gpt-transcribe"),
    (["whisper-large-v3", "whisper-large-v3-turbo"], "whisper-large-v3-turbo"),
    (["gemini-3.5-flash", "gemini-3.10-flash", "gemini-3.8-flash-lite"], "gemini-3.10-flash"),
    (["voxtral-mini-transcribe-3-0", "voxtral-mini-transcribe-realtime-3-0"],
     "voxtral-mini-transcribe-3-0"), (["my-whisper-live", "my-whisper"], "my-whisper")])
def test_the_model_that_is_taken_if_none_is_named(own, monkeypatch, found, ear):  # noqa: F811
    monkeypatch.setattr(own.provider, "hearing_models", lambda: found)
    assert own.provider.best_ear() == ear


def test_the_newest_of_googles_voices():
    assert google_mouths(["gemini-3.9-flash-tts-preview", "gemini-2.5-pro-preview-tts",
                          "gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.5-flash"]) \
        == ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-3.9-flash-tts-preview",
            "gemini-2.5-pro-preview-tts"]
    assert google_mouths(["gemini-3.5-flash"]) == []


def test_a_speech_model_without_requests_is_passed_over(hearing, own, monkeypatch):  # noqa: F811
    """Models of the service: the first two are not open to this key, the third takes the tone."""
    monkeypatch.setattr(type(own.provider), "voices", {"en": "v"})
    monkeypatch.setattr(type(own.provider), "mouths", lambda self: ["one", "two"])
    listed = {"data": [{"id": n} for n in ("whisper-1", "whisper-large-v3", "gpt-transcribe")]}
    own.script = [(200, {}, listed), (429, {}, {}), (404, {}, {}), (200, {}, {"text": ""}),
                  (429, {}, {}), (200, {}, wav())]
    assert hearing.use("mine", "", KEY) == {"service": "mine", "model": "whisper-1", "voice": "two"}
    own.script = [(200, {}, listed), (429, {}, {}), (404, {}, {}), (503, {}, {})]
    assert hearing.use("mine", "", KEY) == {"refused": "RATE_LIMITED"}
    assert hearing.chosen["model"] == "whisper-1"                  # nothing was changed


def test_what_is_said_comes_from_the_core_and_is_sent_once(hearing, own, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(own.provider), "voices", {"en": "v"})
    monkeypatch.setattr(type(own.provider), "mouths", lambda self: ["mouth"])
    ready = {"a": {"text": "I opened it.", "lang": "en", "again": False},
             "ok": {"text": "Okay.", "lang": "en", "again": True},
             "key": {"text": f"The key is {KEY}", "lang": "en", "again": False},
             "te": {"text": "సరే.", "lang": "te", "again": True}}
    hearing.words = lambda row: hearing.rows.append(row) or ready.get(row["id"])
    assert hearing.say("a") == {"refused": "ONLINE_IS_OFF"} and not own.seen
    own.script = [(200, {}, {"data": [{"id": "whisper-1"}]}), (200, {}, {"text": ""}), (200, {}, wav())]
    assert hearing.use("mine", "", KEY) == {"service": "mine", "model": "whisper-1", "voice": "mouth"}
    assert not hearing.rows
    own.seen.clear()
    own.script = [(200, {}, wav()), (200, {}, wav()), (503, {}, {})]
    assert hearing.say("a")["rate"] == 24000 and own.sent["input"] == "I opened it."
    assert hearing.say("ok") == hearing.say("ok") and len(own.seen) == 2        # kept
    assert hearing.say("a") == {"refused": "UNAVAILABLE"} and len(own.seen) == 3
    assert hearing.say("te") == {"refused": "CANNOT_SPEAK"}
    assert hearing.say("key") == hearing.say("unknown") == {"refused": "HELD_BACK"}
    assert len(own.seen) == 3
    assert hearing.outcomes == ["OK", "OK", "KEPT", "UNAVAILABLE 503", "CANNOT_SPEAK", "HELD_BACK"]
    hearing.connecting.gateway.local_only = True
    assert hearing.say("a") == {"refused": "LOCAL_ONLY"}


def test_a_service_whose_voice_fails_still_listens(hearing, own, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(own.provider), "voices", {"en": "v"})
    monkeypatch.setattr(type(own.provider), "mouths", lambda self: ["mouth"])
    own.script = [(200, {}, {"text": ""}), (400, {}, {})]
    assert hearing.use("mine", "w", KEY) == {"service": "mine", "model": "w"}
    assert hearing.say("a") == {"refused": "CANNOT_SPEAK"}


def online(p):
    """The conversation through a service, on a computer without any speech model."""
    p.talk.switch_off()
    p.online, p.config = {"service": "gemini", "model": "ear", "voice": "mouth"}, {}
    for f in ("tokens.txt", "rasa/tokens.txt"):
        (p.data.parent / "speech" / f).unlink()
    assert p.talk.switch_on() == {}


def listen(p):
    out = []
    while x := p.talk.next():
        assert "pcm" not in x and x["online"] is True
        out.append(x)
    return out


def test_a_talk_without_any_speech_model_here(env):
    def body(core, e):
        p, _ = small(core, e)
        online(p)
        [hello] = listen(p)
        given = [p.talk.give_out(hello["id"]), p.talk.give_out(hello["id"])]
        noise = [p.talk.words(x, False) for x in ("", " . ", "Thank you.", "Thanks for watching!", 7)]
        p.talk.words(f"write {CARD} into notepad", False)
        said = listen(p)
        out = p.talk.give_out(said[-1]["id"])
        r = p.talk.words("open chrome", True)
        same = p.talk.heard("", False, r["id"])
        ok = listen(p)
        text = p.talk.words("write hello", True)
        p.talk.heard("", False, text["id"])
        starts = listen(p)[-1]
        old = p.talk.give_out(said[-1]["id"])
        view = p.view()["talk"]
        p.talk.switch_off()
        return {"given": given, "noise": noise, "said": said, "out": out, "r": r, "same": same,
                "ok": p.talk.give_out(ok[0]["id"]), "starts": starts, "old": old, "view": view,
                "off": p.talk.words("open chrome", False), "begun": len(p.begun)}
    r = env().run(body)
    assert r["given"] == [{"text": SAY["en"]["hello"], "lang": "en", "again": False}, None]
    assert r["noise"] == [{"refused": "NOTHING_HEARD"}] * 5
    assert CARD not in json.dumps([r["said"], r["out"], r["view"]])
    assert r["r"]["started"] is True and r["same"]["text"] == "open chrome" and r["begun"] == 1
    assert r["starts"]["starts"] is True and r["old"] is None and r["view"]["where"] == "ONLINE"
    assert r["off"] == {"refused": "TALK_IS_OFF"}


@pytest.mark.parametrize("laptop", [False, True])
def test_while_a_website_waits_nothing_that_is_said_leaves(env, laptop):
    """A sign-in code goes to no service. With speech on this computer it can still be said."""
    from deskpilot.core import main as module
    e, fake = env(), FakeWeb()
    row = {"request_id": "r", "provider": "gemini", "model": "ear", "bytes_out": 9}

    def body(core, e):
        rows = []                                 # here, because this runs in the core's process
        module.api.write_audit = lambda core, row: rows.append(row)
        fake.attach(core)
        web.register(core.registry, {})
        p, x = small(core, e)
        online(p)
        if laptop:
            for f in ("tokens.txt", "rasa/tokens.txt"):
                (p.data.parent / "speech" / f).write_text("x")
        t = Tab(core)
        p.current = t.task
        t("open", url=HOST + "/")
        fake.go("code")
        t("look")
        out = {"before": p.sound_leaves(row)}
        p.talk.words("four eight two nine", True)
        t("your_turn", what="CODE", element=t.n("OTP"), say=None)
        out |= {"while": p.sound_leaves(row), "words": p.talk.words("4 8 2 9 1 3", False),
                "where": p.view()["talk"]["where"]}
        out["asks"] = x.listen()[0] if laptop else " ".join(i["text"] for i in listen(p))
        if laptop:
            x.hear("four eight two nine one three")
            private = p.talk.queue[-1]
            p.talk.where = lambda: "ONLINE"       # answered on the screen now
            item = p.talk.next()
            out |= {"pcm": "pcm" in item, "aloud": x.said[-1],
                    "out": p.talk.give_out(private["id"]), "shown": item["text"]}
        return {**out, "rows": len(rows)}
    r = e.run(body)
    assert r["before"] is True and r["while"] is False and r["rows"] == 1
    assert r["words"] == {"refused": "HELD_BACK"}
    if not laptop:
        assert r["where"] == "SCREEN" and r["asks"].endswith(SAY["en"]["needs"])
        return
    assert r["where"] == "LAPTOP" and "wants the sign-in code" in r["asks"]
    assert r["pcm"] is True and r["out"] is None and "4, 8, 2" in r["aloud"]
    assert "4, 8" not in r["shown"]


@pytest.mark.parametrize("yes", ["y", "", "n"])
def test_the_setup_program_offers_it_first(tmp_path, monkeypatch, capsys, own, yes):  # noqa: F811
    from deskpilot import setup
    monkeypatch.setattr(setup, "home", lambda: tmp_path)
    monkeypatch.setattr(setup, "VOICE", "deskpilot.not_there")
    monkeypatch.setattr(setup, "make", lambda *a: own.provider)
    monkeypatch.setattr("builtins.input", lambda q: yes)
    (tmp_path / "config.json").write_text(json.dumps({"provider": "openai", "model": "m"}))
    own.script = [(200, {}, {"data": [{"id": "whisper-1"}]}), (200, {}, {"text": ""})]
    setup.voice()
    found = settings(tmp_path).get("online_speech")
    said = capsys.readouterr().out
    assert "cannot be masked" in said
    if yes == "y":
        assert found == {"service": "openai", "model": "whisper-1"} and "Windows speaks" in said
        setup.voice()
        assert "Online speech is on" in capsys.readouterr().out and len(own.seen) == 2
    else:
        assert found is None and not own.seen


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
    s.script = [(404, {}, "")]                       # no list there, so the name is typed
    page.get_by_role("button", name="Choose the model myself").click()
    page.get_by_label("Model", exact=True).fill("m")
    s.script = [(200, {}, "ready"), (200, {}, "x")]
    page.locator("form").get_by_role("button", name="Connect").click()
    page.get_by_text("Connected with m, but").wait_for()

    tick = page.get_by_label("Online speech, about 100 languages")
    assert not tick.is_checked()
    page.get_by_text("Off: your voice stays on this computer.").wait_for()
    if not page.get_by_label("Speech service").is_visible():       # open at once without a voice here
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
    page.get_by_text("Switch it off to keep your voice").wait_for()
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


def test_a_talk_online_in_the_window(desk):  # noqa: F811
    """The real way from the microphone to a service and back, with a stand-in for the service."""
    s = StandIn("chat", lambda connect: None)
    chosen = {"service": "mine", "model": "ear"}
    there = {"mine": {"address": f"http://127.0.0.1:{s.server.server_port}/v1"}}
    d = desk(agent="none", shape="full", settings={"services": there, "online_speech": chosen},
             change=lambda p: p.gateway_config.update(services=there, speech=chosen))
    page = d.page
    page.evaluate(PRETEND)

    def say(seconds, text, loud=.3):
        s.script = [(200, {}, {"text": text})] * 2
        page.evaluate(f"voice({loud})")
        page.wait_for_timeout(seconds * 1000)
        page.evaluate("voice(0)")

    page.get_by_role("button", name="Talk with DeskPilot").click()
    talk = page.get_by_label("Talk", exact=True)
    talk.get_by_text("Listening", exact=True).wait_for()
    talk.get_by_text("Online: your voice goes to http://127.0.0.1").wait_for()
    d.shot("talk-online")
    page.wait_for_timeout(2500)
    assert not s.seen                               # an open microphone alone sends nothing
    say(.6, "write a small poem")
    talk.get_by_text("You said: write a small poem").wait_for()
    assert len(s.seen) == 1 and b"RIFF" in s.seen[0][2]      # the pause was the whole sentence
    page.evaluate("""() => { window.spoken = [];
        deskpilot.talkSay = async (id) => { spoken.push(id); return { pcm: btoa("\\0".repeat(48000)),
          rate: 24000 }; }; }""")
    say(.6, "no")
    talk.get_by_text("Okay, I will not start.").wait_for()
    page.get_by_role("button", name="Make small").click()
    page.get_by_text("Voice goes to http://127.0.0.1").wait_for()
    page.evaluate("speechSynthesis.getVoices = () => []")      # no voice at all: it must be shown
    say(.6, "write a small poem")
    page.get_by_text("You said: write a small poem").wait_for()
    d.shot("talk-online-bar")
    say(.6, "no")
    page.get_by_text("Okay, I will not start.").wait_for()
    page.get_by_role("button", name="End the talk").click()
    n = len(s.seen)
    say(.6, "nobody hears this")
    page.wait_for_timeout(1500)
    assert len(s.seen) == n
    page.get_by_role("button", name="Full window").click()
    page.get_by_role("button", name="Settings").click()
    d.quit()
    s.server.shutdown()


def test_a_voice_button_without_a_voice_sets_it_up_there(desk):  # noqa: F811
    d = desk(agent="none", shape="full", voice=False)
    page = d.page
    page.evaluate(PRETEND)
    card = page.get_by_label("Set up voice", exact=True)
    page.get_by_role("button", name="Talk with DeskPilot").click()
    card.get_by_role("heading", name="Set up voice with Google Gemini").wait_for()
    d.shot("voice-key")
    on = card.get_by_role("button", name="Switch on and talk")
    assert on.is_disabled() and card.get_by_role("button", name="Get a key").is_visible()
    assert "cannot be masked" in card.inner_text() and not page.evaluate("tracks.length")
    card.get_by_label("Voice key").fill("short")
    on.click()
    card.get_by_role("alert").wait_for()            # said there, and the talk stays off
    assert not page.evaluate("tracks.length")
    card.get_by_role("button", name="Another service").click()
    page.get_by_label("Speech service").wait_for()                    # all the choices

    # A service whose key is saved: one press, and the talk begins.
    page.get_by_role("button", name="Work", exact=True).click()
    page.evaluate("""() => { window.used = []; const dp = deskpilot;
        dp.services = async () => [{ name: "groq", title: "Groq", page: "https://x.example",
          key: true, hears: true, speaks: ["en"] }];
        dp.useSpeech = async (...x) => { used.push(x); dp.talkOn = async () => ({}); return {}; }; }""")
    page.get_by_role("button", name="Talk with DeskPilot").click()
    card.get_by_role("heading", name="Use Groq for your voice too?").wait_for()
    d.shot("voice-saved")
    assert card.get_by_label("Voice key").count() == 0 and page.evaluate("used") == []
    on.click()
    page.get_by_role("button", name="End the talk").wait_for()
    assert page.evaluate("used") == [["groq", None, ""]] and card.count() == 0
    page.get_by_role("button", name="End the talk").click()

    page.get_by_role("button", name="Speak").click()                  # and before they speak
    card.get_by_role("button", name="Switch on", exact=True).wait_for()
    assert not page.evaluate("tracks.some((t) => t.readyState === 'live')")
    page.get_by_role("button", name="Settings").click()
    d.quit()
