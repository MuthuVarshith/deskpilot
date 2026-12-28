"""Step 2.5: the window, as the real program started by the supervisor.

The test drives the real page through a debugging port. Only the test lab opens that port.
"""

import functools
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import psutil
import pytest
from playwright.sync_api import Error as Closed
from playwright.sync_api import sync_playwright

from deskpilot.core import main as core
from deskpilot.core.main import Program
from evals.scenario import make_sheet, people_for
from testlab import launch
from testlab.setup_core import register

DESKTOP = Path(__file__).parents[1] / "desktop"
WINDOWS = sys.platform == "win32"
LIBRARY = DESKTOP.parent / "src" / "deskpilot" / "shell" / "bin" / "WebView2Loader.dll"
pytestmark = pytest.mark.skipif(
    not (DESKTOP / "dist" / "panel.html").exists() or (WINDOWS and not LIBRARY.exists()),
    reason="the panel is not built here")
# The real window on Windows. Linux has the same page and bridge in a browser without a screen.
PANEL = [sys.executable, "-X", "utf8", "-m", "testlab.panel_window",
         "--use-fake-device-for-media-stream"]               # a beeping microphone


@pytest.fixture(scope="module")
def browser_tool():
    with sync_playwright() as p:
        yield p


def hears(real):
    """In place of the speech model: the text says how much sound arrived."""
    import base64
    got = []

    def call(kind, req, timeout):
        if kind != "read-voice":
            return real(kind, req, timeout)
        got.append(base64.b64decode(req["pcm"]))
        if req["more"]:
            return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}
        sound = b"".join(got)
        got.clear()
        loud = max(abs(int.from_bytes(sound[i:i + 2], "little", signed=True))
                   for i in range(0, len(sound), 2))
        return {"outcome": "RESPONDED", "detail_code": "OK", "body": {
            "text": f"నోట్‌ప్యాడ్ {len(sound) // 32000} {loud > 1000}"}}
    return call


OPENER = re.compile("^(Open DeskPilot|DeskPilot (needs|is) )")     # its name says what is going on


class Running:
    """DeskPilot as a person sees it: a page to look at and press."""

    def __init__(self, e, tool, agent, script=None, settings=None, shell_start=None,
                 change=None, shape="bar"):
        self.e, self.settings = e, settings
        data, base, mode, docs = e.data, e.base, e.mode, str(e.docs)
        sink = str(data.parent / "sent.jsonl")

        def core_main(sup):
            if shell_start:
                core.SHELL_START = shell_start
            p = Program(sup, data, {"folders": [docs], **(settings or {})}, agent=agent,
                        gateway={"sink": sink, "script": script or []})
            register(p.core, base, mode)
            p.core.pool.call = hears(p.core.pool.call)
            if change:
                change(p)
            p.run()
            os._exit(0)
        shell = [*PANEL, *([f"--shape={shape}"] if shape else [])]
        begun = time.monotonic()
        self.supervisor, self.wait = launch.start(data, core_main, panel=shell)
        self.tool = tool
        self.find(data / "stderr.log")
        self.start_up = time.monotonic() - begun

    def again(self, script):
        """The same installation, started once more with another pretend model."""
        self._port_file().unlink(missing_ok=True)     # the old port
        return Running(self.e, self.tool, {"provider": "fake", "model": "fake-1"}, script,
                       self.settings)

    def find(self, log):
        """If the panel ended at its start, the core opens another one. The output then says so."""
        try:
            port = self.until(self._port, 30)
        except AssertionError:
            there = self.e.data / "shell"
            print("NO WINDOW:", log.read_text(errors="replace")[-3000:] if log.exists() else "",
                  sorted(str(x.relative_to(there)) for x in there.glob("*/*"))[:40])
            raise
        try:
            return self.look(port)
        except (AssertionError, Closed) as why:
            print("THE PANEL ENDED AT ITS START:", type(why).__name__,
                  log.read_text(errors="replace")[-1500:] if log.exists() else "")
            self.look(self.until(lambda: p if (p := self._port()) != port else None, 60))

    def look(self, port):
        self.port = port
        # The port opens before the window exists. Playwright sometimes never notices a window that
        # appears while it connects, so it connects only when the window is there.
        self.until(lambda: self._window(port), 30)
        self.browser = self.tool.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        self.page = self.browser.contexts[0].pages[0]
        self.page.get_by_role("button", name="Open DeskPilot").or_(
            self.page.get_by_role("heading", name="DeskPilot")).wait_for()

    @staticmethod
    def _window(port):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
                return any(x["type"] == "page" and x["url"].endswith("panel.html")
                           for x in json.load(r))
        except OSError:
            return False

    def shell_pid(self):
        return [p.pid for p in psutil.Process(self.supervisor).children(recursive=True)
                if p.status() != "zombie" and "testlab.panel_window" in p.cmdline()][-1]

    def shot(self, name):
        if folder := os.environ.get("DESKPILOT_SHOTS"):
            self.page.screenshot(path=f"{folder}/{name}.png")

    def _port_file(self):
        return self.e.data / "shell" / ("EBWebView" if WINDOWS else "") / "DevToolsActivePort"

    def _port(self):
        try:
            return int(self._port_file().read_text().splitlines()[0])
        except (OSError, IndexError, ValueError):
            return None

    @staticmethod
    def until(f, limit=15):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if r := f():
                return r
            time.sleep(0.05)
        raise AssertionError("waited too long")

    def open(self):
        self.page.get_by_role("button", name=OPENER).click()
        self.page.get_by_role("heading", name="DeskPilot").wait_for()

    def details(self):
        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_label("Details").wait_for()

    def ask(self, text="Add the people in the sheet to the CRM"):
        self.page.get_by_label("What should DeskPilot do?").fill(text)
        self.page.get_by_role("button", name="Start").click()

    def ask_open(self, text="Add the people in the sheet to the CRM"):
        """The panel gets out of the way when a task starts. Open it again."""
        self.open()
        self.ask(text)
        self.page.get_by_role("heading", name="DeskPilot").wait_for(state="detached")
        self.open()

    def quit(self):
        if not self.page.get_by_role("button", name="Quit").count():
            self.details()
        self.page.get_by_role("button", name="Quit").click()
        assert self.wait() == 0
        self.until(self._files_are_free)           # the window's browser parts end a moment later

    def _files_are_free(self):
        try:
            for f in (self.e.data / "shell").rglob("*"):
                if f.is_file():
                    f.read_bytes()
        except OSError:                            # still in use, or removed just now
            return False
        return True


@pytest.fixture
def desk(env, browser_tool):
    made = []

    def new(count=2, mode="M1", agent="", script=None, settings=None, shell_start=None,
            change=None, shape="bar", voice=True, **kw):
        e = env(mode, **kw)
        if voice:                                  # the models themselves are stand-ins (hears)
            for name in ("tokens.txt", "rasa/tokens.txt"):
                f = e.data.parent / "speech" / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("x")
        make_sheet(e.docs / "in.xlsx", people_for(1, count))
        what = {"sheet": str(e.docs / "in.xlsx"), "report": str(e.docs / "out.csv"),
                "send": agent == "send"}
        d = Running.__new__(Running)
        made.append(d)                             # also ended when its start goes wrong
        d.__init__(e, browser_tool, {
            "dies": {"test": 1}, "none": {}, "model": {"provider": "fake", "model": "fake-1"}
            }.get(agent, what), script, settings, shell_start, change, shape)
        return d
    yield new
    for d in made:
        try:
            os.kill(d.supervisor, 9)
        except (AttributeError, OSError):
            pass


def test_a_task_from_the_button_to_the_proof(desk):
    d = desk()
    d.until(lambda: d.page.evaluate("[innerWidth, innerHeight < 60]") == [340, True])
    print(json.dumps({"start_up_seconds": round(d.start_up, 2)}))
    assert d.start_up < 15                        # the target is 5 on a laptop
    d.open()
    d.until(lambda: d.page.evaluate("innerWidth") == 400)
    assert d.page.evaluate("innerHeight") < 110               # one line to write in
    d.shot("open")
    d.ask()
    d.page.get_by_role("heading", name="DeskPilot").wait_for(state="detached")
    d.page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
    d.until(lambda: d.page.evaluate("[innerWidth, innerHeight < 60]") == [340, True])
    d.shot("done")
    d.open()
    d.details()
    assert d.page.get_by_text("Proven (A)").count() >= 3
    d.shot("details")
    assert len(d.e.truth("SAVED", collection="customers")) == 2
    d.page.get_by_role("button", name="Close").click()
    d.until(lambda: d.page.evaluate("innerWidth") == 340)
    d.open()
    d.quit()


def test_it_opens_as_a_full_window_and_gets_small(desk):
    """Everything is seen at once and larger. While it works, only a bar is in the way."""
    d = desk(agent="model", shape="", script=[
        adds("Asha Rao", "asha@one.example"), says("finish"), "KEY_REFUSED"])
    page = d.page
    width = lambda: page.evaluate("innerWidth")  # noqa: E731
    page.get_by_role("navigation", name="Main").wait_for()
    assert width() > 760 and page.get_by_text("What should I do?").count() == 1
    d.shot("full-first")
    page.get_by_role("button", name="What is 47 plus 38 in Calculator?").click()       # an example
    assert page.get_by_label("What should DeskPilot do?").input_value().startswith("What is 47")
    d.ask('Add the customer "Asha Rao" with asha@one.example from "Blue Sky"')
    d.until(lambda: width() == 340)                               # out of the way by itself
    page.get_by_text("Done, every action proven").wait_for(timeout=30_000)

    page.get_by_role("button", name="Full window").click()
    page.get_by_label("Steps").get_by_text("Proven (A)").wait_for()
    d.until(lambda: width() > 760)
    d.shot("full-done")
    d.ask("Tidy up")
    d.until(lambda: width() == 340)
    page.get_by_text("This could not be done").wait_for(timeout=30_000)
    page.get_by_role("button", name="Full window").click()        # and why, in one sentence
    page.get_by_text("The service refused the key.").wait_for()
    earlier = page.get_by_label("Earlier")
    assert "Asha Rao" in earlier.inner_text() and "1 of 1 proven" in earlier.inner_text()
    d.shot("full-why")
    for place in ("Saved tasks", "Planned", "Settings"):
        page.get_by_role("button", name=place).click()
        page.get_by_role("heading", name=place).wait_for()
        d.shot(f"full-{place.split()[0].lower()}")
    page.get_by_role("button", name="Make small").click()
    d.until(lambda: width() == 340)
    d.open()
    page.get_by_text("The service refused the key.").wait_for()
    page.get_by_role("button", name="Full window").click()
    page.get_by_role("button", name="Settings").click()
    page.get_by_role("button", name="Quit DeskPilot").click()
    assert d.wait() == 0


MICROPHONE = """async () => { try { (await navigator.mediaDevices.getUserMedia({audio: true}))
    .getTracks().forEach(t => t.stop()); return "open" } catch (e) { return e.name } }"""


def test_speaking_fills_the_line_and_starts_nothing(desk):
    d = desk()
    d.open()
    assert d.page.evaluate(MICROPHONE) == "NotAllowedError"       # not pressed: no microphone
    d.page.get_by_role("button", name="Speak").click()
    done = d.page.get_by_role("button", name="Finish speaking")
    done.wait_for()
    d.shot("listening")
    time.sleep(2.4)
    done.click()
    line = d.page.get_by_label("What should DeskPilot do?")
    text = d.until(line.input_value)
    assert text in ("నోట్‌ప్యాడ్ 2 True", "నోట్‌ప్యాడ్ 3 True"), text
    d.page.get_by_role("button", name="Speak").wait_for()
    assert d.page.evaluate(MICROPHONE) == "NotAllowedError"       # and closed again
    time.sleep(1)
    assert d.page.get_by_text("Ready").count() == 1               # no task was started
    d.quit()


def says(action, arguments=None, expected=None):
    """What a pretend model answers."""
    return {"text": json.dumps({"action": action, "arguments": arguments or {}, "reason": "test",
                                "expected_effect": expected or {}}), "wants_action": True}


def adds(name, email):
    return says("crm.create_customer", {"name": name, "email": email, "company": "Blue Sky"},
                {"email": email})


def test_plan_save_repeat_without_a_model_and_correct(desk):
    """The whole learning cycle, as a person does it in the panel."""
    d = desk(agent="model", script=[
        says("plan", {"steps": ["Add Asha Rao to the CRM", "Check that she is saved"]}),
        adds("Asha Rao", "asha@one.example"), says("finish"),
        adds("Meena Das", "meena@three.example"), says("finish")])
    asked = lambda: len((d.e.data.parent / "sent.jsonl").read_text().splitlines())  # noqa: E731
    page = d.page
    d.open()
    line = page.get_by_label("What should DeskPilot do?")
    line.fill('Add the customer "Asha Rao" with asha@one.example from "Blue Sky"')
    page.get_by_label("Show me the plan first").check()
    d.shot("options")
    page.get_by_role("button", name="Start").click()
    page.get_by_role("button", name="DeskPilot needs your answer").wait_for()
    assert d.e.truth("SAVED", collection="customers") == []           # nothing before the yes
    page.get_by_role("button", name="DeskPilot needs your answer").click()
    page.get_by_text("Start with this plan?").wait_for()
    d.shot("plan")
    page.get_by_role("button", name="Start", exact=True).click()
    page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
    before = asked()
    d.open()                                                      # it was saved by itself
    page.get_by_text("Saved. Next time I repeat these steps without the AI model.").wait_for()
    assert not page.get_by_role("button", name="Save this task").count()

    page.get_by_role("button", name="Saved").click()              # again, with other words
    page.get_by_text("No AI model").click()
    for i, x in enumerate(("Ravi Iyer", "Red Hill", "ravi@two.example"), 1):
        page.get_by_label(f"Value {i}").fill(x)
    d.shot("saved")
    page.get_by_role("button", name="Run").click()
    d.until(lambda: len(d.e.truth("SAVED", collection="customers")) == 2)
    page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
    assert asked() == before                                      # no model was asked
    assert {x["record"]["email"] for x in d.e.truth("SAVED", collection="customers")} == {
        "asha@one.example", "ravi@two.example"}

    d.open()                                                      # and a correction
    page.get_by_role("button", name="Correct it").click()
    page.get_by_label("What should it do differently next time?").fill("Use capital letters")
    page.get_by_role("button", name="Remember").click()
    page.get_by_text("It will do that next time").wait_for()
    page.get_by_role("button", name="Saved").click()
    page.get_by_text("Uses the AI model").wait_for()
    d.shot("taught")
    d.quit()


def test_the_same_task_typed_again_forgotten_and_switched_off(desk, monkeypatch):
    # A repeat is faster than a look at it. The core of a test on Windows is a program of its own,
    # so it cannot be slowed down from here, and the line in between is looked at on Linux only.
    real = Program.start_agent

    def later(self, *a):
        def begin():
            with self.lock:
                real(self, *a)
        threading.Timer(2.5, begin).start()
    monkeypatch.setattr(Program, "start_agent", later)
    ask = 'Add the customer "{}" with {} from "Blue Sky"'
    d = desk(agent="model", script=[
        adds("Asha Rao", "asha@one.example"), says("finish"),
        adds("Meena Das", "meena@three.example"), says("finish"),
        adds("Kiran Sen", "kiran@four.example"), says("finish")])
    asked = lambda: len((d.e.data.parent / "sent.jsonl").read_text().splitlines())  # noqa: E731
    page, saved = d.page, "Saved. Next time I repeat these steps without the AI model."

    def task(name, email, customers, during=""):
        d.ask(ask.format(name, email))
        page.get_by_role("heading", name="DeskPilot").wait_for(state="detached")
        if during and os.name != "nt":             # the person looks while it works
            d.open()
            page.get_by_text(during).wait_for()
            page.get_by_role("button", name="Close").click()
            page.get_by_role("heading", name="DeskPilot").wait_for(state="detached")
        d.until(lambda: len(d.e.truth("SAVED", collection="customers")) == customers, 30)
        page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
        d.open()
    d.open()
    task("Asha Rao", "asha@one.example", 1)
    page.get_by_text(saved).wait_for()
    d.until(lambda: page.evaluate("innerWidth") == 400)
    d.shot("saved-by-itself")
    before = asked()
    task("Ravi Iyer", "ravi@two.example", 2, "Repeating steps I learned")    # no model
    assert asked() == before and not page.get_by_text(saved).count()
    assert not page.get_by_role("button", name="Save this task").count()

    page.get_by_role("button", name="Saved").click()              # forgotten in the list
    page.get_by_text("No AI model").click()
    page.get_by_role("button", name="Forget").click()
    page.get_by_text("No AI model").wait_for(state="detached")
    task("Meena Das", "meena@three.example", 3)
    assert asked() > before
    page.get_by_role("button", name="Forget these steps").click()       # or right away
    page.get_by_text("Forgotten.").wait_for()
    page.get_by_text(saved).wait_for(state="detached")

    d.details()
    switch = page.get_by_label("Save finished tasks and use them again")
    assert switch.is_checked()
    if sys.platform != "win32":                                   # there is no shortcut here
        page.get_by_text("The keys for Stop are used by another program").wait_for()
    d.shot("switch")
    switch.uncheck()
    d.until(lambda: not page.evaluate("""() => new Promise(done => window.deskpilot.onView(
        v => done(v.saves_by_itself)))"""))
    page.get_by_role("button", name="Details").click()
    task("Kiran Sen", "kiran@four.example", 4)
    page.get_by_role("button", name="Save this task").wait_for()
    assert not page.get_by_text(saved).count()
    d.quit()


def test_an_outside_tool_is_allowed_in_the_panel_and_asked_about(desk, tmp_path):
    server = Path(__file__).parents[1] / "testlab" / "notes_server.py"
    notes = tmp_path / "notes.txt"
    d = desk(agent="model", settings={"tool_servers": {"notes": {
        "command": [sys.executable, str(server), str(notes), "good"]}}}, script=[
        says("mcp.notes.add_note", {"text": "buy tea"}), says("finish")])
    d.open()
    d.details()
    d.page.get_by_text("Cannot be used yet").wait_for()           # its input is too complicated
    d.page.get_by_role("button", name="Allow Add note").click()
    d.page.get_by_role("button", name="Block Add note").wait_for()
    d.shot("tools")
    d.page.get_by_role("button", name="Details").click()
    d.ask("Write down that I must buy tea")
    d.page.get_by_role("button", name="DeskPilot needs your answer").click()
    card = d.page.get_by_label("Needs your answer", exact=True)
    card.wait_for()
    assert "buy tea" in card.inner_text() and not notes.exists()
    d.shot("tool-asks")
    card.get_by_role("button", name="Allow once").click()
    d.page.get_by_text("Not sure. Check the application").wait_for()      # only the tool says so
    assert notes.read_text() == "buy tea\n"
    d.quit()


def test_a_plan_that_is_not_wanted_starts_nothing(desk):
    d = desk(agent="model", script=[says("plan", {"steps": ["Delete everything"]})])
    d.open()
    d.page.get_by_label("What should DeskPilot do?").fill("Tidy up")
    d.page.get_by_label("Show me the plan first").check()
    d.page.get_by_role("button", name="Start").click()
    d.page.get_by_role("button", name="DeskPilot needs your answer").click()
    d.page.get_by_role("button", name="Don’t start").click()
    d.page.get_by_text("Stopped, as you said").wait_for()
    assert d.e.truth("SAVED", collection="customers") == []
    d.quit()


def test_nothing_is_sent_until_the_person_allows_it(desk):
    d = desk(agent="send")
    d.ask_open()
    card = d.page.get_by_label("Needs your answer")
    card.wait_for(timeout=30_000)
    allow = card.get_by_role("button", name="Allow once")
    assert allow.is_disabled()                    # a click meant for elsewhere cannot allow it
    for text in ("p1.0@shop1.example", "A sent email cannot be recalled"):
        assert text in card.inner_text()
    d.shot("ask")
    assert not d.e.truth("ATTEMPT", collection="sent")
    allow.click()                                 # waits until it can be pressed
    d.until(lambda: "p1.1@shop1.example" in card.inner_text(), 30)
    card.get_by_role("button", name="Don’t allow").click()
    d.page.get_by_text("Only partly done").wait_for(timeout=30_000)
    assert [x["record"]["to"] for x in d.e.truth("SAVED", collection="sent")] \
        == ["p1.0@shop1.example"]
    d.shot("partial")
    d.quit()


def test_stop_from_the_panel_and_back(desk):
    d = desk(agent="send")
    d.ask_open()
    d.page.get_by_label("Needs your answer").wait_for(timeout=30_000)
    d.page.get_by_role("button", name="Stop", exact=True).click()
    d.page.get_by_role("heading", name="Stopped").wait_for()
    d.until(lambda: not d.page.get_by_label("Needs your answer").count())
    assert not d.e.truth("ATTEMPT", collection="sent")
    d.shot("stopped")
    d.page.get_by_role("button", name="Clear Stop").click()
    d.until(lambda: not d.page.get_by_role("heading", name="Stopped").count())
    d.quit()


def test_the_page_has_no_power_of_its_own(desk):
    d = desk()
    assert d.page.evaluate("[typeof require, typeof process, typeof module]") == ["undefined"] * 3
    names = d.page.evaluate("Object.keys(window.deskpilot).sort()")
    assert names == ["allowTool", "blockTool", "checkAgain", "clearStop", "decide", "forget",
                     "giveCode", "goOn", "hear", "hearOnline", "keyPage", "listen", "models", "noSpeech", "onShape",
                     "onView",
                     "planTask", "quit",
                     "runNow", "runSaved", "save", "saveByItself", "services", "setShape", "setSize",
                     "speakLanguages", "speechModels", "start", "stop", "talkGo", "talkHeard", "talkNext", "talkOff", "talkOn",
                     "talkOnline", "talkPause", "talkSay",
                     "teach",
                     "tools", "unplan", "unteach", "useModel", "useSpeech"]
    assert d.page.evaluate(
        "fetch('http://127.0.0.1:1/').then(() => 'ok', e => e.name)") == "TypeError"
    assert d.page.evaluate("""() => { const s = document.createElement('script');
        s.textContent = 'window.bad = 1'; document.body.append(s); return window.bad }""") is None
    here = d.page.url
    d.page.evaluate("location.href = 'https://example.com/'")
    time.sleep(0.5)
    assert d.page.url == here
    if WINDOWS:                                   # only the real window answers this
        assert d.page.evaluate("window.open('https://example.com/')") is None
    d.page.evaluate("void setTimeout(window.deskpilot.quit, 50)")   # the tool still waits for that page change
    assert d.wait() == 0


def test_a_dead_panel_comes_back_and_a_dead_agent_is_not_success(desk):
    d = desk(agent="dies")
    d.ask_open()
    d.page.get_by_text("This could not be done").wait_for(timeout=45_000)
    old = d.port
    psutil.Process(d.shell_pid()).kill()
    d.until(lambda: d._port() not in (None, old), 20)
    d.look(d._port())
    d.open()
    d.page.get_by_text("This could not be done").wait_for()      # it asked the core again
    d.quit()


@pytest.mark.parametrize("how", ["ends", "hangs"])
def test_a_panel_that_never_connected_is_started_again(desk, tmp_path, monkeypatch, how):
    """Seen on Windows at the very first start. The core had not met this panel yet, so nothing told
    it that the panel was gone."""
    once = tmp_path / "once"
    code = (f"import os,sys,time\nfirst = not os.path.exists({str(once)!r})\n"
            f"open({str(once)!r}, 'a').write('x')\n"
            f"if first: {'sys.exit(1)' if how == 'ends' else 'time.sleep(600)'}\n"
            f"import subprocess\nsys.exit(subprocess.call([sys.executable, *sys.argv[1:]],"
            f" stdin=sys.stdin))\n")
    (tmp_path / "panel.py").write_text(code)
    monkeypatch.setattr(launch, "start", functools.partial(started_with, launch.start, [
        sys.executable, str(tmp_path / "panel.py")]))
    d = desk(agent="none", shell_start=3.0)
    d.open()
    assert once.read_text() == "xx"
    d.quit()


def started_with(start, program, data, main, panel):
    return start(data, main, panel=[*program, *panel[1:]])


def test_hostile_text_is_only_text(desk):
    d = desk()
    d.ask_open("<img src=x onerror=\"window.bad=1\"><b>hello</b>")
    d.details()
    d.page.get_by_text("<b>hello</b>").wait_for()
    assert d.page.evaluate("window.bad") is None and not d.page.locator("main img").count()
    d.page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
    d.quit()


@pytest.mark.skipif(not WINDOWS, reason="W-5 is about Windows")
def test_w5_the_button_leaves_the_users_window_alone(desk):
    """It never takes focus until clicked, is kept out of screenshots, and Stop has a shortcut."""
    import ctypes

    import win32api
    import win32con
    import win32gui
    import win32process

    kind = win32gui.WNDCLASS()
    kind.lpszClassName, kind.lpfnWndProc = "UsersWork", win32gui.DefWindowProc
    win32gui.RegisterClass(kind)
    mine = win32gui.CreateWindow("UsersWork", "The user's work", win32con.WS_OVERLAPPEDWINDOW
                                 | win32con.WS_VISIBLE, 50, 50, 400, 300, 0, 0, 0, None)
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)      # Windows then lets us come to the front
    win32gui.SetForegroundWindow(mine)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
    win32gui.PumpWaitingMessages()
    assert win32gui.GetForegroundWindow() == mine, "this machine has no usable desktop"

    d = desk(agent="send")
    pid, found = d.shell_pid(), []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                         and win32process.GetWindowThreadProcessId(h)[1] == pid else None, None)
    assert len(found) == 1
    button = found[0]
    style = win32gui.GetWindowLong(button, win32con.GWL_EXSTYLE)
    assert style & win32con.WS_EX_NOACTIVATE and style & win32con.WS_EX_TOPMOST
    hidden = ctypes.c_uint32()
    assert ctypes.windll.user32.GetWindowDisplayAffinity(button, ctypes.byref(hidden))
    assert hidden.value == 0x11                   # WDA_EXCLUDEFROMCAPTURE
    # A task runs and an approval arrives while the person works in another window.
    d.page.evaluate("window.deskpilot.start('Add the people in the sheet to the CRM', false, false)")
    d.page.get_by_label("DeskPilot needs your answer").wait_for(timeout=45_000)
    win32gui.PumpWaitingMessages()
    assert win32gui.GetForegroundWindow() == mine
    assert not d.e.truth("ATTEMPT", collection="sent")
    for up in (0, win32con.KEYEVENTF_KEYUP):
        for key in (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_BACK):
            win32api.keybd_event(key, 0, up, 0)
    d.page.get_by_label("DeskPilot is stopped").wait_for(timeout=10_000)
    d.open()
    d.details()
    d.page.get_by_text("Stop: Ctrl+Alt+Backspace").wait_for()
    d.quit()
    win32gui.DestroyWindow(mine)


@pytest.mark.skipif(not WINDOWS, reason="the real window is for Windows")
def test_the_real_start_command(tmp_path):
    e = {**os.environ, "LOCALAPPDATA": str(tmp_path)}
    begun = time.monotonic()
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "deskpilot"], env=e)

    def ready():
        family = [c for c in psutil.Process(p.pid).children(recursive=True)
                  if c.name() == "msedgewebview2.exe"]
        lines = [" ".join(c.cmdline()) for c in family]
        return lines if any("--type=renderer" in x for x in lines) else None
    lines = Running.until(ready, 30)
    print(json.dumps({"start_command_seconds": round(time.monotonic() - begun, 2)}))
    assert not any("--no-sandbox" in x or "--remote-debugging" in x for x in lines)
    again = subprocess.run([sys.executable, "-X", "utf8", "-m", "deskpilot"], env=e,
                           capture_output=True, text=True, timeout=30)
    assert again.returncode and "already running" in again.stderr
    everyone = psutil.Process(p.pid).children(recursive=True)
    psutil.Process(p.pid).kill()
    p.wait()
    assert not psutil.wait_procs(everyone, 10)[1]        # all of it ends with the supervisor


@pytest.mark.parametrize("bad", [{"api_key": "x"}, {"provider": "nvidia"}])
def test_wrong_settings_are_refused(tmp_path, bad):
    from deskpilot.__main__ import settings
    (tmp_path / "config.json").write_text(json.dumps(bad))
    with pytest.raises(SystemExit):
        settings(tmp_path)


def test_it_says_why_it_stopped(desk):
    d = desk(agent="model", script=[says("files.read_table", {"path": "/not/yours.xlsx"}),
                                    says("give_up")])
    d.open()
    d.ask("Read the list")
    d.page.get_by_text("This could not be done").wait_for(timeout=45_000)
    d.open()
    d.page.get_by_text("The AI model did not see how to go on.").wait_for()
    d.shot("why")
    d.quit()


def test_a_new_task_needs_a_model(desk):
    d = desk(agent="none")
    d.open()
    d.ask()
    d.page.get_by_text("No AI model is connected yet").wait_for()
    d.page.get_by_label("Service").wait_for()             # and here is the place to do it
    d.quit()


def test_any_model_can_be_connected_in_the_panel(desk):
    """An invented service on this computer. Linux has no safe place for a key, so there the key is
    refused after the model has answered, and nothing is changed."""
    from tests.test_16_providers import ACTION, KEY, StandIn
    service = StandIn("chat", lambda connect: None)
    address = f"http://127.0.0.1:{service.server.server_port}/v1"
    account = f"127-0-0-1-{service.server.server_port}@127.0.0.1:{service.server.server_port}"
    models = json.dumps({"data": [{"id": n} for n in (
        *(f"maker/model-{i}" for i in range(9)), "maker/deep-research-1", "maker/tts-2")]}).encode()
    d = desk(agent="none")
    page, config = d.page, d.e.data.parent / "config.json"
    before = config.read_text() if config.exists() else None
    d.open()
    d.details()
    page.get_by_label("Service").select_option(label="Another service, by its address")
    page.get_by_label("Address").fill("http://ai.example/v1")          # not https
    page.get_by_role("button", name="Choose the model myself").click()
    page.get_by_text("Write the address like").wait_for()
    page.get_by_label("Address").fill(address)
    page.get_by_label("Key").fill(KEY)
    service.script = [(200, {}, models)]
    page.get_by_role("button", name="Show models").click()
    listed = page.get_by_label("Models", exact=True).get_by_role("button")
    page.get_by_role("button", name="maker/model-7").wait_for()
    assert listed.count() == 9                             # only what can do this work
    page.get_by_text("Also show 2 made for other work").click()
    page.get_by_role("button", name="maker/tts-2").wait_for()
    page.get_by_label("Model", exact=True).fill("MODEL-7")
    assert listed.count() == 1
    page.get_by_role("button", name="maker/model-7").click()
    d.shot("connect")

    connect = page.locator("form").get_by_role("button", name="Connect")
    service.script = [(401, {}, {"error": KEY})]
    connect.click()
    page.get_by_text("The service refused the key.").wait_for()
    service.script = [(200, {}, "ready"), (200, {}, ACTION)]
    connect.click()
    if WINDOWS:
        from deskpilot.model_gateway import keys
        try:
            page.get_by_text("Connected. The next task uses maker/model-7.").wait_for()
            assert keys.read(account) == KEY and page.get_by_label("Key").input_value() == ""
        finally:
            keys.store().delete_password(keys.SERVICE, account)
    else:
        page.get_by_text("could not be saved in Windows Credential Manager").wait_for()
        assert (config.read_text() if config.exists() else None) == before
    assert all(h["Authorization"] == f"Bearer {KEY}" for _, h, _ in service.seen)

    page.get_by_label("Key").fill("")                      # a program here needs no key
    if WINDOWS:                                            # connected, so the form is as at first
        page.get_by_role("button", name="Choose the model myself").wait_for()
        service.script = [(200, {}, models)]
        page.get_by_role("button", name="Choose the model myself").click()
        page.get_by_role("button", name="maker/model-7").click()
    service.script = [(200, {}, "ready"), (200, {}, ACTION)]
    connect.click()
    page.get_by_text("Connected. The next task uses maker/model-7.").wait_for()
    assert "Authorization" not in service.seen[-1][1]
    saved = json.loads(config.read_text())
    assert (saved["provider"], saved["model"]) == (account.split("@")[0], "maker/model-7")
    assert saved["services"] == {saved["provider"]: {"address": address}}
    d.shot("connected")

    # With several unknown names DeskPilot does not guess. It opens the list.
    service.script = [(200, {}, models), (200, {}, models)]
    connect.click()
    page.get_by_text("Choose a model, or type its exact name.").wait_for()
    listed.nth(8).wait_for()
    assert listed.count() == 9
    page.get_by_role("button", name="Let DeskPilot choose the model").click()

    service.script = [(200, {}, adds("Asha Rao", "asha@one.example")["text"]),
                      (200, {}, says("finish")["text"])]
    d.ask('Add the customer "Asha Rao" with asha@one.example from "Blue Sky"')
    page.get_by_text("Done, every action proven").wait_for(timeout=30_000)
    assert service.sent["model"] == "maker/model-7"
    d.open()
    d.quit()
    service.server.shutdown()
    held = [f for f in d.e.data.parent.rglob("*") if f.is_file() and KEY.encode() in f.read_bytes()]
    assert not held
