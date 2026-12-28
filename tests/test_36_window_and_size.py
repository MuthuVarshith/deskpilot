"""What came with the smaller DeskPilot: the calls of its window, the speech program that is fetched
only with the voices, and the languages. The window itself is in tests/windows/test_window.py."""

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from deskpilot import languages, setup_voice
from deskpilot.config import settings
from deskpilot.core.talk import MEANS
from deskpilot.shell.bridge import MAX_MESSAGE, Bridge
from deskpilot.workers.speak import SPEAKER, parts

ROOT = Path(__file__).parents[1]


class Stand:
    """In place of the window. It remembers what it was told."""

    def __init__(self):
        self.told = []

    def __getattr__(self, name):
        return lambda *a: self.told.append((name, *a))


@pytest.fixture
def bridge(monkeypatch):
    asked = []
    monkeypatch.setattr(Bridge, "client", staticmethod(lambda *a: None))
    b = Bridge({"core": "", "key": "", "stop": "nowhere"}, Stand(), leave=lambda code: None)
    monkeypatch.setattr(b, "ask", lambda method, **kw: asked.append((method, kw)) or {"ok": 1})
    b.asked = asked

    def hear(**m):
        b.hear(json.dumps(m))
        b.line.submit(lambda: None).result(5)
    b.say = hear
    return b


def test_a_page_for_a_key_is_opened_by_the_name_of_the_service(bridge, monkeypatch):
    from deskpilot.shell import bridge as module, outside
    opened = []
    monkeypatch.setattr(module, "open_page", lambda page: opened.append(page) or True)
    monkeypatch.setattr(bridge, "gateway", lambda method: [
        {"name": "gemini", "page": "https://aistudio.google.com/apikey"}, {"name": "x", "page": ""}])
    assert bridge.key_page("gemini") is True and opened == ["https://aistudio.google.com/apikey"]
    assert not bridge.key_page("https://evil.example") and not bridge.key_page(None)
    assert len(opened) == 1
    assert not outside.open_page("") and not outside.open_page("file:///C:/x.exe")


def test_the_page_can_only_call_what_is_listed(bridge):
    for name in ("ask", "lost", "leave", "__init__", "stop.clear", "approval.decide", "eval", ""):
        bridge.say(id=1, name=name, args=[])
    for raw in ("", "[]", "7", '{"name": "quit"}', '{"name": ["quit"], "args": []}',
                '{"name": "quit", "args": []}', '{"name": "quit", "args": [], "id": "1"}',
                json.dumps({"id": 1, "name": "quit", "args": [], "x": "a" * MAX_MESSAGE})):
        bridge.hear(raw)
    bridge.say(name="shape", args=["huge"])
    bridge.say(name="size", args=["1", 2])
    assert not bridge.asked and not bridge.window.told
    bridge.say(id=3, name="decide", args=["a", "f", "yes"])       # only a real true is a yes
    assert bridge.asked == [("approval.decide", {"approval_id": "a", "fingerprint": "f",
                                                 "approve": False})]
    assert bridge.window.told == [("post", {"id": 3, "result": {"ok": 1}})]
    bridge.say(id=4, name="start", args=["x", False, False])      # the new state comes first
    assert [list(m)[0] for _, m in bridge.window.told[1:]] == ["event", "id"]


def test_the_page_and_the_bridge_know_the_same_calls(bridge):
    page = set(re.findall(r'(\w+): ask\("(\w+)"\)', (ROOT / "desktop/src/bridge.ts").read_text()))
    assert all(a == b for a, b in page) and {a for a, _ in page} == set(bridge.calls)


def test_an_error_does_not_repeat_what_was_typed(bridge, monkeypatch):
    def broken(method, **kw):
        raise ValueError(kw["request"])
    monkeypatch.setattr(bridge, "ask", broken)
    bridge.say(id=1, name="start", args=["my password is hunter2", False, False])
    bridge.say(id=2, name="start", args=[])                       # too few
    assert bridge.window.told == [("post", {"id": 1, "error": "ValueError"}),
                                  ("post", {"id": 2, "error": "TypeError"})]


def test_the_microphone_is_refused_again(bridge):
    bridge.listen("yes")
    bridge.listen(True)
    bridge.listen(False)
    assert bridge.window.told == [("microphone", False), ("microphone", True),
                                  ("microphone", False)]


# -- the speech program ----------------------------------------------------------------

def test_the_fetched_speech_program_is_the_tested_one():
    lock = (ROOT / "requirements.lock").read_text()
    for name, (_, _, sha256) in setup_voice.WHEELS.items():
        package, version = name.split("-")[:2]
        block = lock.split(f"\n{package.replace('_', '-')}=={version} ")[1].split("\n    # ")[0]
        assert f"sha256:{sha256}" in block, name
    runtime = (ROOT / "requirements-runtime.lock").read_text()
    assert not re.search(r"^(numpy|sherpa|playwright)", runtime, re.M)


def test_the_speech_program_is_complete_or_not_there(monkeypatch, tmp_path):
    monkeypatch.setattr(setup_voice.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(setup_voice, "TRIES", 1)
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        for name in ("part/__init__.py", "part/tests/big.py", "part/x.pyi", "../out.py"):
            z.writestr(name, "x = 1")
    data = held.getvalue()
    (tmp_path / "web").mkdir()
    (tmp_path / "web/part.whl").write_bytes(data)
    place, folder = (tmp_path / "web").as_uri(), tmp_path / "speech"
    wrong = {"part.whl": (".", len(data), "0" * 64)}
    with pytest.raises(setup_voice.NotFetched):
        setup_voice.get_program(folder, lambda _: None, place, wrong)
    assert not setup_voice.has_program(folder)
    (folder / "program-0").mkdir()                                # from an older DeskPilot
    good = {"part.whl": (".", len(data), hashlib.sha256(data).hexdigest())}
    assert setup_voice.get_program(folder, lambda _: None, place, good)
    there = folder / setup_voice.PROGRAM
    assert [x.name for x in folder.iterdir()] == [there.name]
    assert (there / "part/__init__.py").exists() and not (there / "part/tests").exists()
    assert not (tmp_path / "out.py").exists() and not (tmp_path / "speech/out.py").exists()
    assert not setup_voice.get_program(folder, lambda _: None, place, good)      # once


# -- the languages ---------------------------------------------------------------------

HELLO = {"en": "open the file", "hi": "फ़ाइल खोलो", "te": "ఫైల్ తెరువు", "kn": "ಫೈಲ್ ತೆರೆ",
         "ta": "கோப்பைத் திற", "ml": "ഫയൽ തുറക്കൂ", "mr": "फाइल उघडा", "bn": "ফাইল খোলো",
         "gu": "ફાઇલ ખોલો", "pa": "ਫਾਈਲ ਖੋਲ੍ਹੋ", "or": "ଫାଇଲ୍ ଖୋଲ", "as": "ফাইল খোলক আৰু চাওক",
         "ne": "फाइल खोल्नुहोस्"}


@pytest.mark.parametrize("lang", languages.ALL)
def test_each_language_is_known_and_the_others_are_a_mistake(lang):
    text = HELLO[lang]
    assert languages.language(text, languages.ALL) == lang
    assert not languages.other_letters(f"{text} Notepad 12", (lang,))
    if lang not in languages.USUAL and lang not in ("mr", "ne"):          # those have Hindi letters
        assert languages.other_letters(text)
    assert parts(text, lang) == [(lang, text)]
    assert (lang in SPEAKER or lang in ("en", "hi")) == languages.ALL[lang].voice


def test_stop_is_understood_in_every_language():
    first = {languages.language(w, languages.ALL) for w, what in MEANS.items() if what == "STOP"}
    assert first >= set(languages.ALL) - {"mr", "ne", "as"}       # the same letters as another one
    assert {MEANS[w] for w in ("थांबा", "रोक्नुहोस्", "ৰখাওক")} == {"STOP"}


def test_the_languages_are_kept(tmp_path):
    from deskpilot.core.main import Program
    p = Program.__new__(Program)
    p.data = tmp_path / "data"
    assert p.speak_languages(["ta", "en"]) == {} and p.spoken == ("en", "ta")
    assert settings(tmp_path) == {"languages": ["en", "ta"]}
    for bad in ([], ["xx"], "en", None, [1]):
        assert p.speak_languages(bad) == {"refused": "NO_LANGUAGE"}
    assert p.spoken == ("en", "ta")
    (tmp_path / "config.json").write_text('{"languages": ["klingon"]}')
    with pytest.raises(SystemExit):
        settings(tmp_path)
