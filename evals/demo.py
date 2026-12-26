"""The demo film and the pictures for README.md, on a Windows test machine with a desktop:

    python -X utf8 -m evals.demo SOUND.wav --out FOLDER

The real program is started as in evals/whole.py, and this program presses the panel's buttons in
the place of a person, slowly enough to read. The speech is a made voice, the bus site is invented,
the AI model is a real one at NVIDIA. Two things differ from normal use: the panel may be seen in
pictures (testlab/show_panel.js), and the invented site has colours.

screen.mp4 is the whole, uncut film. marks.json says what happened at which second, also when a part
failed; evals/demo_cut.py makes the short film from both.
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
from pathlib import Path

from evals.whole import Site, Whole, tidy, until

SIZE = (1280, 720)
SHOW = Path(__file__).parents[1] / "testlab" / "show_panel.js"


def serve(sound: str) -> int:
    from deskpilot import __main__ as program
    exe, desktop = program.shell_command()
    program.shell_command = lambda: [
        exe, "-r", str(SHOW), desktop, "--remote-debugging-port=0",
        "--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={sound}%noloop"]
    return program.main()


def smaller_screen() -> None:
    """So that the text in the film can be read."""
    import win32api
    import win32con
    mode = win32api.EnumDisplaySettings(None, win32con.ENUM_CURRENT_SETTINGS)
    mode.PelsWidth, mode.PelsHeight = SIZE
    mode.Fields = win32con.DM_PELSWIDTH | win32con.DM_PELSHEIGHT
    print("SCREEN", SIZE, "answer", win32api.ChangeDisplaySettings(mode, 0), flush=True)


def windows(show: int, wanted) -> None:
    import win32gui

    def each(h, _):
        if win32gui.IsWindowVisible(h) and wanted(win32gui.GetClassName(h), win32gui.GetWindowText(h)):
            win32gui.ShowWindow(h, show)
    win32gui.EnumWindows(each, None)


def chrome(shown: bool) -> None:
    import win32con
    windows(win32con.SW_RESTORE if shown else win32con.SW_MINIMIZE,
            lambda kind, title: kind == "Chrome_WidgetWin_1" and "Chrome" in title)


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
        self.begun = time.monotonic()

    def now(self) -> float:
        return round(time.monotonic() - self.begun, 2)

    def end(self) -> None:
        self.p.communicate(b"q", timeout=60)


class Demo(Whole):
    def __init__(self, page, home, docs, seconds, tool, site, screen, out) -> None:
        super().__init__(page, home, docs, seconds, tool, site)
        self.screen, self.out, self.marks = screen, out, []
        self.lens = page.context.new_cdp_session(page)

    def mark(self, what: str, **more) -> None:
        self.marks.append({"at": self.screen.now(), "what": what, **more})
        print("MARK", json.dumps(self.marks[-1], ensure_ascii=False), flush=True)

    def picture(self, name: str) -> None:
        """The panel alone, drawn by itself at three times its size, on nothing."""
        self.mark("picture", name=name)
        box = self.page.locator("main").bounding_box()
        assert box
        self.lens.send("Emulation.setDefaultBackgroundColorOverride",
                       {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        try:
            r = self.lens.send("Page.captureScreenshot", {
                "format": "png", "clip": {**box, "scale": 3}})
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

    # -- the parts ----------------------------------------------------------------------

    def speak(self):
        right, detail = super().speak()
        time.sleep(2)
        self.picture("panel-heard")
        return right, detail

    def plan(self):
        self.page.get_by_label("Show me the plan first").check()
        self.first = self.line.input_value()
        time.sleep(1)
        self.button("Start").click()
        self.mark("model")
        self.button("DeskPilot needs your answer").click(timeout=90_000)
        self.card.wait_for()
        self.mark("shown")
        time.sleep(3)
        self.picture("panel-plan")
        steps = self.card.locator("li").all_inner_texts()
        self.card.get_by_role("button", name="Start", exact=True).click()
        self.closed()
        return bool(steps), {"plan": steps}

    def proof(self) -> None:
        """What the panel says at the end, with every step."""
        self.open()
        time.sleep(1)
        self.button("Details").click()
        time.sleep(3)
        self.picture("panel-proof")
        self.button("Details").click()

    def work(self):
        r = super().work()
        self.mark("done")
        time.sleep(1.5)
        self.proof()
        return r

    def again(self):
        r = super().again()
        self.mark("done")
        time.sleep(2)
        self.open()
        time.sleep(2)
        self.picture("panel-again")
        self.close()
        return r

    def book(self, number: int = 1):
        chrome(True)
        r = super().book(number)
        self.mark("done")
        time.sleep(2)
        self.proof()
        self.close()
        return r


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
    with wave.open(o.sound) as w:
        seconds = w.getnframes() / w.getframerate()
    t = None
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "evals.demo", o.sound, "--serve"],
                         creationflags=subprocess.CREATE_NO_WINDOW)
    screen = None
    try:
        file = folder / "data" / "shell" / "DevToolsActivePort"
        until(file.exists, 60)
        port = int(file.read_text().splitlines()[0])
        with sync_playwright() as tool:
            c = tool.chromium.connect_over_cdp(f"http://127.0.0.1:{port}").contexts[0]
            page = c.pages[0] if c.pages else c.wait_for_event("page", timeout=15_000)
            page.get_by_role("button", name="Open DeskPilot").wait_for()
            screen = Screen(out / "screen.mp4")
            t = Demo(page, folder, docs, seconds, tool, site, screen, out)
            time.sleep(2)
            t.part("speak", t.speak)
            t.part("plan", t.plan)
            t.part("work", t.work)
            t.part("again", t.again)
            tidy()
            t.part("book", t.book)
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
        for file in [*out.glob("*.mp4"), *out.glob("*.png"), *out.glob("*.json")]:
            send(file)                             # the log is the only way out
    return any(r["result"] != "PASSED" for r in t.results)


if __name__ == "__main__":
    sys.exit(main())
