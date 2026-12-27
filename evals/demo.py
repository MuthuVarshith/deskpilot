"""The demo film and the pictures for README.md, on a Windows test machine with a desktop:

    python -X utf8 -m evals.demo SOUND.wav --out FOLDER

The real program is started as in evals/whole.py, and this program presses the panel's buttons in
the place of a person, slowly enough to read. The speech is a made voice, the bus site is invented,
the AI model is a real one at NVIDIA. Two things differ from normal use: the panel may be seen in
pictures (testlab/panel_window.py), and the invented site has colours.

screen.mp4 is the whole, uncut film without sound. said-*.wav is what DeskPilot's own panel played,
taken from that panel, and voice.wav is what its microphone heard. marks.json says what happened at
which second, also when a part failed. evals/demo_cut.py makes the short film from all of them.
"""

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import time
import uuid
import wave
from array import array
from pathlib import Path

from evals.whole import NotTested, Site, Whole, notepad_texts, until

SIZE = (1280, 720)


SUM, RESULT = "Open the calculator and work out 1234 times 56.", "69104"
EXAMPLE = "What is 47 plus 38 in Calculator?"      # one that DeskPilot's own window offers
QUICK = ('Open Notepad and write "Call Asha on Monday".', "What is 24 times 17?",
         "Put calculator on the right")
OTHERS = ("कैलकुलेटर खोलो", "నోట్‌ప్యాడ్ తెరువు", "ಕ್ಯಾಲ್ಕುಲೇಟರ್ ತೆರೆ")       # open Calculator, Notepad
SPOKEN = "good morning"                            # what the made voice wants in Notepad
# Remembers when the page opened the microphone and what it played. It changes nothing.
LISTEN = """() => { window.heard = { mic: 0, said: [] };
  const mic = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (x) => { const r = await mic(x);
    window.heard.mic = Date.now(); return r; };
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...x) {
    window.heard.said.push({ at: Date.now(), rate: this.buffer.sampleRate,
      sound: Array.from(this.buffer.getChannelData(0), (v) => Math.round(v * 32767)) });
    return start.apply(this, x); }; }"""

SAID_ALL = """(from) => { const s = window.heard.said.at(-1); return s && s.at > from
  && s.at + 1000 * s.sound.length / s.rate + 3000 < Date.now(); }"""


def serve(sound: str) -> int:
    from deskpilot import __main__ as program
    exe = program.shell_command()[0]
    program.shell_command = lambda: [
        exe, "-X", "utf8", "-m", "testlab.panel_window", "--shape=bar", "--pictures",
        "--use-fake-device-for-media-stream",
        "--disable-features=AudioServiceSandbox",  # it may not read our sound file otherwise
        f"--use-file-for-fake-audio-capture={sound}%noloop"]
    return program.main()


def smaller_screen() -> None:
    """So that the text in the film can be read."""
    import win32api
    import win32con
    mode = win32api.EnumDisplaySettings(None, win32con.ENUM_CURRENT_SETTINGS)
    mode.PelsWidth, mode.PelsHeight = SIZE
    mode.Fields = win32con.DM_PELSWIDTH | win32con.DM_PELSHEIGHT
    print("SCREEN", SIZE, "answer", win32api.ChangeDisplaySettings(mode, 0), flush=True)


def with_silence(sound: str, out: Path) -> float:
    """The person waits for the greeting before they speak."""
    with wave.open(sound) as r, wave.open(str(out), "wb") as w:
        w.setparams(r.getparams())
        second = b"\0" * r.getframerate() * r.getsampwidth() * r.getnchannels()
        w.writeframes(second * 8 + r.readframes(r.getnframes()) + second * 3)
        return r.getnframes() / r.getframerate()


def windows(show: int, wanted) -> None:
    import win32gui

    def each(h, _):
        if win32gui.IsWindowVisible(h) and wanted(win32gui.GetClassName(h),
                                                  win32gui.GetWindowText(h)):
            win32gui.ShowWindow(h, show)
    win32gui.EnumWindows(each, None)


def chrome(shown: bool) -> None:
    """The person's browser, on the screen or in the taskbar. Its window can come late."""
    import win32con
    import win32gui
    found = []

    def one(kind, title):
        return kind == "Chrome_WidgetWin_1" and "Chrome" in title

    def each(h, _):
        if win32gui.IsWindowVisible(h) and one(win32gui.GetClassName(h),
                                               win32gui.GetWindowText(h)):
            found.append(bool(win32gui.IsIconic(h)))

    def right():
        windows(win32con.SW_RESTORE if shown else win32con.SW_MINIMIZE, one)
        time.sleep(0.5)
        found.clear()
        win32gui.EnumWindows(each, None)
        return found and all(x is not shown for x in found)
    until(right, 20)


def tidy() -> None:
    from evals.desktop import tidy as all_programs
    all_programs()


class Screen:
    """The whole screen with its mouse pointer, by ffmpeg, in parts that can be played alone."""

    def __init__(self, path: Path) -> None:
        import imageio_ffmpeg
        self.path = path
        self.p = subprocess.Popen(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "warning", "-y", "-f", "gdigrab",
             "-framerate", "15", "-i", "desktop", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "22", "-pix_fmt", "yuv420p", "-g", "30", "-movflags",
             "+frag_keyframe+empty_moov+default_base_moof", str(path)], stdin=subprocess.PIPE)
        until(lambda: path.exists() and path.stat().st_size > 0, 20)
        self.begun = time.time()

    def now(self) -> float:
        return round(time.time() - self.begun, 2)

    def end(self) -> None:
        self.p.communicate(b"q", timeout=60)


class Demo(Whole):
    def __init__(self, page, home, docs, seconds, tool, site, screen, out) -> None:
        super().__init__(page, home, docs, seconds, tool, site)
        self.screen, self.out, self.marks = screen, out, []
        self.lens = page.context.new_cdp_session(page)
        page.evaluate(LISTEN)

    def mark(self, what: str, **more) -> None:
        self.marks.append({"at": self.screen.now(), "what": what, **more})
        print("MARK", json.dumps(self.marks[-1], ensure_ascii=False), flush=True)

    def picture(self, name: str) -> None:
        """The panel alone, drawn by itself larger than it is, on nothing."""
        self.mark("picture", name=name)
        box = self.page.locator("#root > *").first.bounding_box()
        assert box
        self.lens.send("Emulation.setDefaultBackgroundColorOverride",
                       {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        try:
            r = self.lens.send("Page.captureScreenshot", {
                "format": "png", "clip": {**box, "scale": 3 if box["width"] < 500 else 2}})
        finally:
            self.lens.send("Emulation.setDefaultBackgroundColorOverride")
        (self.out / f"{name}.png").write_bytes(base64.b64decode(r["data"]))

    def part(self, name, f) -> bool:
        self.mark("begin", part=name)
        ok = super().part(name, f)
        self.mark("end", part=name, result=self.results[-1]["result"])
        time.sleep(1)
        return ok

    def answer(self) -> bool:
        asked = self.asked().split("\n")[0]
        self.mark("asked", text=asked)
        time.sleep(2.5)                            # time to read it, as a person needs
        if "robot" in self.asked() or self.button("I’ve done it").count():
            self.picture("panel-your-turn")
        return super().answer()

    def large(self) -> None:
        self.button("Full window").click()
        self.page.get_by_role("navigation", name="Main").wait_for()

    def small(self) -> None:
        self.button("Make small").click()
        self.button("Full window").wait_for()

    # -- the parts ----------------------------------------------------------------------

    def window(self):
        """The full window: an example is pressed, it makes itself small, and shows the proof."""
        from evals.desktop import shown
        self.large()
        time.sleep(3)
        self.picture("window-first")
        self.button(EXAMPLE).click()
        time.sleep(1.5)
        before = self.tasks()
        self.button("Start", exact=True).click()
        until(lambda: self.tasks() > before, 20)
        self.mark("started")
        says, right = self.ended(300), shown("85")(self.docs)
        self.mark("done")
        time.sleep(2)
        self.large()
        time.sleep(3)
        self.picture("window-done")
        self.mark("settings")
        self.button("Settings").click()
        time.sleep(3)
        self.picture("window-settings")
        self.button("Work", exact=True).click()
        time.sleep(1)
        self.small()
        return says == "COMPLETE" and right, {
            "deskpilot_says": says, "right_sum_in_calculator": right}

    def talk(self):
        """One spoken sentence: read back, done, and answered aloud."""
        self.open()
        before = self.tasks()
        self.button("Talk with DeskPilot").click()
        said = self.page.get_by_label("Talk", exact=True).locator("p")

        def read_back():
            who = [x.split(":")[0] for x in said.all_inner_texts()]
            return "You" in who and "DeskPilot" in who[who.index("You"):]
        until(read_back, 60)
        self.mark("read back")
        self.picture("panel-talk")
        until(lambda: self.tasks() > before, 60)
        self.mark("started")
        says, found = self.ended(300), notepad_texts()
        self.mark("done")
        ended = time.time() - 3
        self.open()
        # Its answer has begun after the work, and every sound has come to its end.
        until(lambda: self.page.evaluate(SAID_ALL, ended * 1000), 90)
        lines = said.all_inner_texts()
        self.picture("panel-answer")
        self.button("End the talk").click()
        return says == "COMPLETE" and [x.strip(" .\r\n").lower() for x in found] == [SPOKEN], {
            "deskpilot_says": says, "in_notepad": found, "talk": lines}

    def sum_shown(self) -> bool:
        from evals.desktop import shown
        return shown(RESULT)(self.docs)

    def command(self, words: str) -> list:
        self.ready()
        self.line.press_sequentially(words, delay=45)
        self.page.get_by_label("Show me the plan first").uncheck()
        time.sleep(0.5)
        before, begun = self.tasks(), time.monotonic()
        self.button("Start", exact=True).click()
        until(lambda: self.tasks() > before, 20)
        says = self.ended(60)
        took = round(time.monotonic() - begun, 1)
        time.sleep(1.5)
        return [words, says, took]

    def others(self):
        """The same without a model in Hindi, Telugu and Kannada."""
        from evals.desktop import windows as shown
        calls, took, opened = self.model_calls(), [], []
        for i, words in enumerate(OTHERS):
            tidy()
            took.append(self.command(words))
            kinds = {kind for _, kind, _ in shown()}
            opened.append(("Notepad" if i == 1 else "CalcFrame") in kinds)
            self.open()
            time.sleep(1)
            self.close()
        calls = self.model_calls() - calls
        return not calls and all(opened) and all(x[1] == "COMPLETE" for x in took), {
            "seconds": took, "model_calls": calls, "really_opened": opened}

    def quick(self):
        """Three short commands, and what the computer shows after them."""
        import win32api
        import win32gui

        from evals.desktop import shown
        calls = self.model_calls()
        took = [self.command(words) for words in QUICK]
        left = win32gui.GetWindowRect(win32gui.FindWindow("CalcFrame", None))[0]
        found, right = notepad_texts(), shown("408")(self.docs)
        calls = self.model_calls() - calls
        moved = left >= win32api.GetSystemMetrics(0) // 2 - 20
        return not calls and right and moved and [x.strip() for x in found] == [
            "Call Asha on Monday"] and all(x[1] == "COMPLETE" for x in took), {
            "seconds": took, "model_calls": calls, "in_notepad": found,
            "right_sum_in_calculator": right, "calculator_on_the_right": moved}

    def plan(self):
        calls = self.model_calls()
        self.ready()
        self.line.press_sequentially(SUM, delay=45)
        self.page.get_by_label("Show me the plan first").check()
        time.sleep(1)
        self.button("Start", exact=True).click()
        self.mark("model")
        self.button("DeskPilot needs your answer").click(timeout=90_000)
        self.card.wait_for()
        self.mark("shown")
        time.sleep(3)
        self.picture("panel-plan")
        steps, early = self.card.locator("li").all_inner_texts(), self.sum_shown()
        self.card.get_by_role("button", name="Start", exact=True).click()
        self.closed()
        self.mark("yes")
        says, right = self.ended(300), self.sum_shown()
        self.mark("done")
        time.sleep(1.5)
        self.proof("work")
        return bool(steps) and not early and says == "COMPLETE" and right, {
            "plan": steps, "deskpilot_says": says, "right_sum_in_calculator": right,
            "model_calls": self.model_calls() - calls}

    def proof(self, of: str) -> None:
        """What the full window says at the end, with every step."""
        self.large()
        time.sleep(4)
        self.picture(f"window-proof-{of}")
        self.small()

    def again(self):
        """The same words again: from the saved steps."""
        if self.status() != "COMPLETE":
            raise NotTested("only a proven task is saved")
        tidy()
        calls = self.model_calls()
        self.ready()
        self.line.press_sequentially(SUM, delay=45)
        self.page.get_by_label("Show me the plan first").uncheck()
        before = self.tasks()
        self.button("Start", exact=True).click()
        until(lambda: self.tasks() > before, 20)
        self.closed()
        says, right, calls = self.ended(90), self.sum_shown(), self.model_calls() - calls
        self.mark("done")
        time.sleep(2)
        self.open()
        time.sleep(2)
        self.picture("panel-again")
        self.close()
        return says == "COMPLETE" and right and not calls, {
            "deskpilot_says": says, "right_sum_in_calculator": right, "model_calls": calls}

    def book(self, number: int = 1):
        chrome(True)
        r = super().book(number)
        self.mark("done")
        time.sleep(2)
        self.proof("book")
        return r

    def sounds(self) -> None:
        got = self.page.evaluate("() => window.heard")
        if got["mic"]:
            self.marks.append({"at": round(got["mic"] / 1000 - self.screen.begun, 2),
                               "what": "sound", "file": "voice.wav"})
        for i, x in enumerate(got["said"]):
            name = f"said-{i}.wav"
            with wave.open(str(self.out / name), "wb") as w:
                w.setparams((1, 2, x["rate"], 0, "NONE", ""))
                w.writeframes(array("h", x["sound"]).tobytes())
            self.marks.append({"at": round(x["at"] / 1000 - self.screen.begun, 2),
                               "what": "sound", "file": name})


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("sound")
    a.add_argument("--serve", action="store_true")
    a.add_argument("--model", default="nvidia/nemotron-3.5-super-vl-120b-a12b")
    a.add_argument("--out", type=Path, default=Path("demo-out"))
    o = a.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if o.serve:
        return serve(o.sound)
    import psutil
    import win32con
    from playwright.sync_api import sync_playwright

    from deskpilot.__main__ import home
    from evals.film import send
    out, folder, docs = o.out.resolve(), home(), o.out.resolve() / "documents"
    docs.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    tidy()
    smaller_screen()
    windows(win32con.SW_MINIMIZE, lambda kind, title: kind in (
        "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"))
    site = Site(Path(tempfile.mkdtemp()) / "site", True)
    site.base = site.lab.world(id=uuid.uuid4().hex, mode="M3", truth=str(site.seen),
                               bus={"styled": True})
    chrome(False)
    (folder / "config.json").write_text(json.dumps({
        "provider": "nvidia", "model": o.model, "allowed_providers": ["nvidia"],
        "folders": [str(docs)],
        "web": {"browser": site.chrome.browser, "local_sites": ["127.0.0.1"]}}), "utf-8")
    voice = out / "voice.wav"
    seconds = with_silence(o.sound, voice)
    t = None
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "evals.demo", str(voice), "--serve"],
                         creationflags=subprocess.CREATE_NO_WINDOW)
    screen = None
    try:
        file = folder / "data" / "shell" / "EBWebView" / "DevToolsActivePort"
        until(file.exists, 60)
        port = int(file.read_text().splitlines()[0])
        with sync_playwright() as tool:
            c = tool.chromium.connect_over_cdp(f"http://127.0.0.1:{port}").contexts[0]
            page = c.pages[0] if c.pages else c.wait_for_event("page", timeout=15_000)
            page.get_by_role("button", name="Open DeskPilot").wait_for()
            screen = Screen(out / "screen.mp4")
            t = Demo(page, folder, docs, seconds, tool, site, screen, out)
            time.sleep(2)
            t.part("window", t.window)
            tidy()
            t.part("talk", t.talk)
            tidy()
            t.part("quick", t.quick)
            t.part("others", t.others)
            tidy()
            t.part("plan", t.plan)
            t.part("again", t.again)
            tidy()
            t.part("book", t.book)
            t.sounds()
            t.part("quit", t.end)
            time.sleep(1)
    finally:
        if screen:
            screen.end()
        site.close()
        if (log := folder / "data" / "stderr.log").exists():
            print(log.read_text("utf-8", "replace")[-3000:])
        for x in [*psutil.Process(p.pid).children(recursive=True), p] if p.poll() is None else []:
            x.kill()
        if t:
            (out / "marks.json").write_text(json.dumps(
                {"marks": t.marks, "results": t.results}, ensure_ascii=False, indent=1), "utf-8")
        for file in sorted(x for x in out.iterdir() if x.is_file()):
            send(file)                             # the log is the only way out
    return any(r["result"] != "PASSED" for r in t.results)


if __name__ == "__main__":
    sys.exit(main())
