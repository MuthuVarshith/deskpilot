"""One test through the whole of DeskPilot, on a Windows test machine with a desktop:

    python -X utf8 -m evals.whole SOUND.wav --model MODEL --out FOLDER

It starts the real program, `python -m deskpilot`, with its real panel, speech model, NVIDIA model
and drivers. The Telugu sentence in SOUND comes out of a pretend microphone. This program then
presses the panel's buttons as a person would. What really happened is read from Notepad's window,
the files and the database, not from DeskPilot's answer. Invented data only.

It prints one PART line for each part.
"""

import argparse
import base64
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
from array import array
from pathlib import Path

GREETING = "నమస్కారం"
PYTHON = [sys.executable, "-X", "utf8"]


def serve(sound: str) -> int:
    """The real start command. Only the panel gets a sound file for a microphone and a test port."""
    from deskpilot import __main__ as program
    command = program.shell_command()
    program.shell_command = lambda: [
        *command, "--remote-debugging-port=0", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={sound}%noloop"]
    return program.main()


def until(f, limit: float):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if r := f():
            return r
        time.sleep(0.1)
    raise AssertionError("waited too long")


def notepad_texts() -> list[str]:
    import win32con
    import win32gui
    out: list[str] = []

    def inner(h, _):
        if win32gui.GetClassName(h) in ("Edit", "RichEditD2DPT"):
            n = win32gui.SendMessage(h, win32con.WM_GETTEXTLENGTH, 0, 0) + 1
            buffer = array("H", [0] * n)
            got = win32gui.SendMessage(h, win32con.WM_GETTEXT, n, buffer.buffer_info()[0])
            out.append(buffer[:got].tobytes().decode("utf-16-le"))

    def each(h, _):
        if win32gui.GetClassName(h) == "Notepad":
            win32gui.EnumChildWindows(h, inner, None)
    win32gui.EnumWindows(each, None)
    return out


class Whole:
    def __init__(self, page, home: Path, docs: Path, seconds: float) -> None:
        self.page, self.home, self.docs, self.seconds = page, home, docs, seconds
        self.line = page.get_by_label("What should DeskPilot do?")
        self.results: list[dict] = []

    # -- helpers ------------------------------------------------------------------------

    def rows(self, sql: str) -> list[tuple]:
        c = sqlite3.connect(f"{(self.home / 'data' / 'deskpilot.db').as_uri()}?mode=ro", uri=True,
                            timeout=10)
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()

    def model_calls(self) -> int:
        return self.rows("SELECT count(*) FROM outbound_audit")[0][0]

    def button(self, name: str, **kw):
        return self.page.get_by_role("button", name=name, **kw)

    def open(self) -> None:
        until(lambda: self.button("DeskPilot").count() or self.button("Close").count(), 20)
        if not self.button("Close").count():
            self.button("DeskPilot").first.click()
        self.button("Close").wait_for()

    def ended(self, limit: float, yes: bool = False) -> str:
        """Wait for the end of the task. With `yes`, allow what is asked, as a person might."""
        def look():
            if yes and self.button("DeskPilot needs your answer").count():
                self.button("DeskPilot needs your answer").click()
                card = self.page.get_by_label("Needs your answer", exact=True)
                print("ASKED", card.inner_text().replace("\n", " | "), flush=True)
                card.get_by_role("button", name="Allow once").click()
                card.wait_for(state="detached")
                self.button("Close").click()
            r = self.rows("SELECT status FROM tasks ORDER BY rowid DESC LIMIT 1")[0][0]
            return r if r != "RUNNING" else None
        return until(look, limit)

    def part(self, name: str, f) -> bool:
        begun = time.monotonic()
        try:
            right, detail = f()
        except Exception as why:
            traceback.print_exc()
            right, detail = False, f"{type(why).__name__}: {str(why)[:200]}"
        r = {"part": name, "result": "PASSED" if right else "FAILED", "detail": detail,
             "seconds": round(time.monotonic() - begun, 1)}
        self.results.append(r)
        print("PART", json.dumps(r, ensure_ascii=False), flush=True)
        return right

    # -- the parts ----------------------------------------------------------------------

    def speak(self):
        self.open()
        self.button("Speak").click()
        self.button("Finish speaking").wait_for()
        time.sleep(self.seconds + 0.7)
        self.button("Finish speaking").click()
        heard = until(self.line.input_value, 60)
        started = self.rows("SELECT count(*) FROM tasks")[0][0]
        return GREETING in heard and not started, {"heard": heard, "tasks_started": started}

    def plan(self):
        self.page.get_by_label("Show me the plan first").check()
        self.page.get_by_label("Record this run").check()
        self.button("Start").click()
        self.button("DeskPilot needs your answer").click(timeout=90_000)
        card = self.page.get_by_label("Needs your answer", exact=True)
        steps = card.locator("li").all_inner_texts()
        before = notepad_texts()
        card.get_by_role("button", name="Start", exact=True).click()
        return bool(steps) and not before, {"plan": steps, "notepad_open_before_yes": len(before)}

    def work(self):
        says = self.ended(300)
        found, files = notepad_texts(), [x.name for x in self.docs.iterdir()]
        return says == "COMPLETE" and [x.strip() for x in found] == [GREETING] and not files, {
            "files_nobody_asked_for": files,
            "deskpilot_says": says, "in_notepad": found, "model_calls": self.model_calls(),
            "steps": self.rows("SELECT tool, state FROM operations ORDER BY rowid")}

    def film(self):
        folder = self.home / "recordings"         # it is still being written at first
        made = until(lambda: [x for x in folder.glob("*") if x.stat().st_size > 1000], 60)
        return len(made) == 1, {
            "film": made[0].name, "kb": made[0].stat().st_size // 1024}

    def again(self):
        tidy()
        before = self.model_calls()
        self.open()
        self.button("Save this task").click()
        self.page.get_by_text("Saved. You can run it again").wait_for()
        self.button("Saved").click()
        self.page.get_by_text("No AI model").click()
        self.button("Run").click()
        until(lambda: self.rows("SELECT count(*) FROM tasks")[0][0] == 2, 20)
        says, found = self.ended(90), notepad_texts()
        calls = self.model_calls() - before
        return says == "COMPLETE" and calls == 0 and [x.strip() for x in found] == [GREETING], {
            "deskpilot_says": says, "in_notepad": found, "model_calls": calls}

    def outside(self):
        notes = self.home / "notes.txt"
        self.open()
        self.button("Details").click()
        self.button("Allow Add note").click(timeout=30_000)
        self.button("Block Add note").wait_for()
        self.button("Details").click()
        self.line.fill('Use the notes tool to add the note "buy tea".')
        self.page.get_by_label("Show me the plan first").uncheck()
        self.button("Start").click()
        until(lambda: self.rows("SELECT count(*) FROM tasks")[0][0] == 3, 20)
        says = self.ended(180, yes=True)
        text = notes.read_text("utf-8") if notes.exists() else ""
        # Only the tool itself says that it worked, so "not sure" is the honest answer here.
        return text.strip() == "buy tea" and says != "COMPLETE", {
            "deskpilot_says": says, "in_the_notes": text}

    def end(self):
        self.open()
        if not self.button("Quit").count():
            self.button("Details").click()
        self.button("Quit").click()
        return True, {}


def tidy() -> None:
    import psutil
    for p in psutil.process_iter(["name"]):       # a throw-away test machine
        if (p.info["name"] or "").lower() == "notepad.exe":
            p.kill()
    time.sleep(0.5)


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("sound")
    a.add_argument("--serve", action="store_true")
    a.add_argument("--model", default="nvidia/nemotron-3.5-super-vl-120b-a12b")
    a.add_argument("--out", type=Path, default=Path("whole-out"))
    a.add_argument("--film", action="store_true", help="the whole screen, for Varshith Muthu")
    o = a.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if o.serve:
        return serve(o.sound)
    import wave

    import psutil
    from playwright.sync_api import sync_playwright

    from deskpilot.__main__ import home
    folder, docs = home(), o.out.resolve() / "documents"
    docs.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    server = Path(__file__).parents[1] / "testlab" / "notes_server.py"
    (folder / "config.json").write_text(json.dumps({
        "provider": "nvidia", "model": o.model, "allowed_providers": ["nvidia"],
        "folders": [str(docs)], "tool_servers": {"notes": {"command": [
            sys.executable, str(server), str(folder / "notes.txt"), "good"]}}}), "utf-8")
    with wave.open(o.sound) as w:
        seconds = w.getnframes() / w.getframerate()
    tidy()
    screen = None
    if o.film:
        from evals.desktop import Film
        screen = Film(o.out / "screen.mp4")
        screen.start()
    p = subprocess.Popen([*PYTHON, "-m", "evals.whole", o.sound, "--serve"])
    try:
        file = folder / "data" / "shell" / "DevToolsActivePort"
        until(file.exists, 60)
        port = int(file.read_text().splitlines()[0])
        with sync_playwright() as tool:
            c = tool.chromium.connect_over_cdp(f"http://127.0.0.1:{port}").contexts[0]
            page = c.pages[0] if c.pages else c.wait_for_event("page", timeout=15_000)
            page.get_by_role("button", name="Open DeskPilot").wait_for()
            t = Whole(page, folder, docs, seconds)
            ok = t.part("Telugu speech becomes text, and starts nothing", t.speak)
            if not ok and not t.line.input_value():         # the rest can still be tested
                t.line.fill("నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి")
            t.part("The plan is shown, and nothing starts before the yes", t.plan)
            t.part("The model does the task with mouse and keyboard", t.work)
            t.part("The run was recorded", t.film)
            t.part("The saved task repeats without a model", t.again)
            t.part("An outside tool, asked about first", t.outside)
            t.part("Quit", t.end)
        t.part("Everything has ended", lambda: (p.wait(30) == 0, {"exit": p.returncode}))
    finally:
        if screen:
            screen.stop.set()
            screen.join(120)
        if (folder / "recordings").exists():
            shutil.copytree(folder / "recordings", o.out / "recordings", dirs_exist_ok=True)
        if (log := folder / "data" / "stderr.log").exists():
            print(log.read_text("utf-8", "replace")[-3000:])
        if p.poll() is None:
            for x in [*psutil.Process(p.pid).children(recursive=True), p]:
                x.kill()
    (o.out / "whole.json").write_text(json.dumps(t.results, ensure_ascii=False, indent=1), "utf-8")
    for film in [*o.out.glob("*.mp4"), *(o.out / "recordings").glob("*.gif")]:
        data = base64.b64encode(film.read_bytes()).decode()  # the log is the only way out
        for i in range(0, len(data), 30_000):
            print("FILM", film.name.replace(" ", "_"), data[i:i + 30_000], flush=True)
    return any(r["result"] != "PASSED" for r in t.results)


if __name__ == "__main__":
    sys.exit(main())
