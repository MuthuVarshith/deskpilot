"""One test through the whole of DeskPilot, on a Windows test machine with a desktop:

    python -X utf8 -m evals.whole SOUND.wav --model MODEL --out FOLDER

It starts the real program, `python -m deskpilot`, with its real panel, speech model, NVIDIA model
and drivers. The Telugu sentence in SOUND comes out of a pretend microphone. This program then
presses the panel's buttons as a person would. What really happened is read from Notepad's window,
the files and the database, not from DeskPilot's answer. Invented data only.

It prints one PART line for each part. A part that fails is ended as a person would end it, so that
it does not spoil the next one. A part that needs the result of a failed one is NOT TESTED.
"""

import argparse
import contextlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from array import array
from datetime import datetime, timedelta
from pathlib import Path

GREETING = "నమస్కారం"
PYTHON = [sys.executable, "-X", "utf8"]


def serve(sound: str) -> int:
    """The real start command. Only the panel gets a sound file for a microphone and a test port."""
    from deskpilot import __main__ as program
    exe = program.shell_command()[0]
    program.shell_command = lambda: [
        exe, "-X", "utf8", "-m", "testlab.panel_window", "--shape=bar",
        "--use-fake-device-for-media-stream",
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


class Site:
    """The invented bus site and a Chrome that stands for the person's own. What the site saw is
    written outside every folder that DeskPilot knows."""

    def __init__(self, folder: Path, shown: bool = False) -> None:
        from testlab.chrome import Chrome
        from testlab.server import Lab
        folder.mkdir(parents=True)
        self.seen = folder / "seen.jsonl"
        self.seen.touch()
        self.chrome, self.lab = Chrome(folder / "chrome", shown=shown), Lab()
        self.base = self.lab.world(id=uuid.uuid4().hex, mode="M3", truth=str(self.seen), bus={})

    def truth(self, event: str) -> list[dict]:
        rows = map(json.loads, self.seen.read_text("utf-8").splitlines())
        return [r for r in rows if r["event"] == event]

    def persons_part(self, tool) -> None:
        """What the person does in the tab: the CAPTCHA, or their number for a sign-in code.
        DeskPilot never does the first."""
        b = tool.chromium.connect_over_cdp(
            "remote-debugging://chrome?userDataDir=" + self.chrome.user_data)
        try:
            page = next(x for x in b.contexts[0].pages if x.url.endswith(("/phone", "/check")))
            if "/bus/phone" in page.url:
                page.get_by_label("Mobile number").fill("5550100")
                page.get_by_role("button", name="Send code").click()
            else:
                page.get_by_label("I'm not a robot").check()
        finally:
            b.close()

    def close(self) -> None:
        self.chrome.close()
        self.lab.close()


class NotTested(Exception):
    """This part needs something that an earlier part did not leave behind."""


class Whole:
    def __init__(self, page, home: Path, docs: Path, seconds: float, tool=None, site=None) -> None:
        self.page, self.home, self.docs, self.seconds = page, home, docs, seconds
        self.tool, self.site = tool, site
        self.line = page.get_by_label("What should DeskPilot do?")
        self.card = page.get_by_label("Needs your answer", exact=True)
        self.results: list[dict] = []
        self.first = ""                            # the first task, as it was started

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

    def closed(self) -> None:
        """The panel needs a moment to close. Until then its buttons are still there."""
        self.button("Close").wait_for(state="detached")

    def close(self) -> None:
        self.button("Close").click()
        self.closed()

    def tasks(self) -> int:
        return self.rows("SELECT count(*) FROM tasks")[0][0]

    def status(self) -> str:
        return next((r for r, in self.rows(
            "SELECT status FROM tasks ORDER BY rowid DESC LIMIT 1")), "")

    def asked(self) -> str:
        return next(iter(self.card.all_inner_texts()), "")

    def words(self) -> str:
        """What the panel shows now, to understand a failure."""
        try:
            return self.page.locator("body").inner_text(timeout=2000)[:3000]
        except Exception as why:
            return type(why).__name__

    def ready(self) -> None:
        """An open and empty panel. If the part before left a task behind, it is stopped and
        named here. The result of that part stays what it was."""
        self.open()
        if self.status() == "RUNNING":
            print("LEFT BEHIND, now stopped:", self.asked().replace("\n", " | ") or "still working",
                  flush=True)
            self.button("Stop", exact=True).click()
            until(lambda: self.status() != "RUNNING", 150)
            self.button("Clear Stop").click()
        elif self.button("Clear Stop").count():
            self.button("Clear Stop").click()
        self.button("Clear Stop").wait_for(state="detached")
        self.close()                               # closed, it forgets what was typed and ticked
        self.open()
        self.line.wait_for()

    def start(self, request: str) -> None:
        before = self.tasks()
        self.line.fill(request)
        self.page.get_by_label("Show me the plan first").uncheck()
        self.button("Start", exact=True).click()
        until(lambda: self.tasks() > before, 20)
        self.closed()

    def allow_notes(self) -> None:
        self.button("Details").click()
        self.button("Add note").wait_for()
        if self.button("Allow Add note").count():
            self.button("Allow Add note").click()
        self.button("Block Add note").wait_for()
        self.button("Details").click()

    def answer(self) -> bool:
        """As the person: the code from their phone, the CAPTCHA in the tab, or a yes. Says if the
        panel stays open after it. Only the yes to a plan or to the model closes it."""
        card = self.card
        for yes in ("Start", "Use the model"):
            if (b := card.get_by_role("button", name=yes, exact=True)).count():
                b.click(timeout=5000)
                self.closed()
                return False
        if (code := card.get_by_label("Sign-in code")).count():
            code.fill(self.site.truth("CODE_SENT")[-1]["code"])
            card.get_by_role("button", name="Send code").click(timeout=5000)
        elif (done := card.get_by_role("button", name="I’ve done it")).count():
            self.site.persons_part(self.tool)
            done.click(timeout=5000)
        else:
            card.get_by_role("button", name="Allow once").click(timeout=5000)
        return True

    def ended(self, limit: float, yes: bool = False) -> str:
        """Wait for the end of the task. With `yes`, allow what is asked, as a person might."""
        def look():
            if yes and (self.button("DeskPilot needs your answer").count() or self.card.count()):
                if not self.card.count():          # a planned task can find the panel still open
                    try:
                        self.button("DeskPilot needs your answer").click(timeout=2000)
                        self.card.wait_for(timeout=5000)
                    except Exception:              # it was already answered: look again
                        if self.button("Close").count() and not self.card.count():
                            self.close()
                        return None
                stays = True
                while asked := self.asked():           # the next question can follow at once
                    print("ASKED", asked.replace("\n", " | "), flush=True)
                    try:
                        stays = self.answer()
                    except Exception:          # an answered question can stay for a moment more
                        if self.asked() == asked:
                            raise
                        stays = True
                    until(lambda a=asked: self.asked() != a, 30)
                if stays:                          # out of the way of the mouse
                    self.close()
            r = self.status()
            return r if r != "RUNNING" else None
        return until(look, limit)

    def part(self, name: str, f) -> bool:
        begun = time.monotonic()
        try:
            right, detail = f()
            result = "PASSED" if right else "FAILED"
        except NotTested as why:
            result, detail = "NOT TESTED", str(why)
        except Exception as why:
            traceback.print_exc()
            print("PANEL", json.dumps(self.words(), ensure_ascii=False), flush=True)
            result, detail = "FAILED", f"{type(why).__name__}: {str(why)[:200]}"
        r = {"part": name, "result": result, "detail": detail,
             "seconds": round(time.monotonic() - begun, 1)}
        self.results.append(r)
        print("PART", json.dumps(r, ensure_ascii=False), flush=True)
        return result == "PASSED"

    # -- the parts ----------------------------------------------------------------------

    def speak(self):
        self.open()
        self.button("Speak").click()
        self.button("Finish speaking").wait_for()
        time.sleep(self.seconds + 0.7)
        self.button("Finish speaking").click()
        heard = until(self.line.input_value, 60)
        started = self.tasks()
        return GREETING in heard and not started, {"heard": heard, "tasks_started": started}

    def plan(self):
        self.page.get_by_label("Show me the plan first").check()
        self.page.get_by_label("Record this run").check()
        self.first = self.line.input_value()
        self.button("Start").click()
        self.button("DeskPilot needs your answer").click(timeout=90_000)
        self.card.wait_for()
        steps = self.card.locator("li").all_inner_texts()
        before = notepad_texts()
        self.card.get_by_role("button", name="Start", exact=True).click()
        self.closed()
        return bool(steps) and not before, {"plan": steps, "notepad_open_before_yes": len(before)}

    def work(self):
        says = self.ended(300)
        found, files = notepad_texts(), [x.name for x in self.docs.iterdir()]
        return says == "COMPLETE" and [x.strip() for x in found] == [GREETING] and not files, {
            "files_nobody_asked_for": files,
            "deskpilot_says": says, "in_notepad": found, "model_calls": self.model_calls(),
            "steps": self.rows("SELECT tool, state FROM operations ORDER BY rowid"),
            "not_done_because": [x for x, in self.rows(
                "SELECT json_extract(payload, '$.detail') FROM events WHERE event_type IN "
                "('ACTION_CANCELLED', 'ACTION_FAILED', 'ACTION_UNCERTAIN') ORDER BY position")]}

    def film(self):
        if not self.rows("SELECT 1 FROM operations WHERE tool = 'desktop.open' AND "
                         "state = 'VERIFIED'"):
            raise NotTested("the task opened no window, so there was nothing to record")
        folder = self.home / "recordings"         # it is still being written at first
        made = until(lambda: [x for x in folder.glob("*") if x.stat().st_size > 1000], 60)
        return len(made) == 1, {
            "film": made[0].name, "kb": made[0].stat().st_size // 1024}

    def again(self):
        """It was saved by itself. The person types the same words again."""
        if self.status() != "COMPLETE":
            raise NotTested("the first task was not done, and only a proven task is saved")
        tidy()
        before, tasks = self.model_calls(), self.tasks()
        self.ready()
        self.page.get_by_text("Saved. Next time I repeat").wait_for()
        self.line.fill(self.first)
        self.page.get_by_label("Show me the plan first").uncheck()
        self.button("Start").click()
        until(lambda: self.tasks() > tasks, 20)
        self.closed()
        says, found = self.ended(90), notepad_texts()
        calls = self.model_calls() - before
        return says == "COMPLETE" and calls == 0 and [x.strip() for x in found] == [GREETING], {
            "deskpilot_says": says, "in_notepad": found, "model_calls": calls}

    def outside(self):
        notes = self.home / "notes.txt"
        self.ready()
        self.allow_notes()
        self.start('Use the notes tool to add the note "buy tea".')
        says = self.ended(180, yes=True)
        text = notes.read_text("utf-8") if notes.exists() else ""
        # Only the tool itself says that it worked, so "not sure" is the honest answer here.
        return text.strip() == "buy tea" and says != "COMPLETE", {
            "deskpilot_says": says, "in_the_notes": text}

    def book(self, number: int = 1):
        """Filled in up to the payment, and not a step further."""
        tidy()                                     # so that a film shows the page
        calls = self.model_calls()
        self.ready()
        self.start(
            f"Open {self.site.base}/bus/home and book the Night Star bus from Hyderabad to "
            "Bengaluru on 2027-01-15 for Asha Rao, age 34, female, phone 5550100. Stop before the "
            "payment.")
        says = self.ended(300, yes=True)
        who = [r["passenger"] for r in self.site.truth("PASSENGER")]
        trip = [[r["bus"], r["origin"], r["to"], r["date"]] for r in self.site.truth("PASSENGER")]
        sent = self.site.truth("CODE_SENT")
        kept = [name for name, in self.rows("SELECT name FROM sqlite_master WHERE type = 'table'")
                if sent and any(sent[-1]["code"] in str(r) for r in self.rows(
                    f'SELECT * FROM "{name}"'))]
        paid = len(self.site.truth("PAID"))
        return says == "COMPLETE" and not paid and not kept and len(who) == number and trip[-1:] == [
            ["b2", "Hyderabad", "Bengaluru", "2027-01-15"]] and who[-1]["name"] == "Asha Rao", {
            "deskpilot_says": says, "passenger": who, "trip": trip, "paid": paid,
            "code_kept_in": kept, "model_calls": self.model_calls() - calls,
            "steps": self.rows("SELECT tool, state FROM operations WHERE task_id = (SELECT task_id "
                               "FROM operations ORDER BY rowid DESC LIMIT 1) ORDER BY rowid"),
            "not_done_because": [x for x, in self.rows(
                "SELECT json_extract(payload, '$.detail') FROM events WHERE event_type IN "
                "('ACTION_CANCELLED', 'ACTION_FAILED', 'ACTION_UNCERTAIN') AND task_id = (SELECT "
                "task_id FROM operations ORDER BY rowid DESC LIMIT 1) ORDER BY position")],
            "steps_saved": [r for r in self.rows(
                "SELECT version, json_array_length(steps) FROM saved_tasks WHERE request LIKE "
                "'%/bus/home%'")]}

    def book_again(self):
        """The same words again: from its saved steps, as far as they go."""
        if self.status() != "COMPLETE":
            raise NotTested("the first booking was not done, and only a proven task is saved")
        first = self.results[-1]["detail"]
        right, detail = self.book(2)
        return right and detail["model_calls"] < first["model_calls"], detail

    def later(self):
        """A task starts by itself at its time."""
        notes = self.home / "notes.txt"
        self.ready()
        self.allow_notes()
        before = self.tasks()
        self.line.fill('Use the notes tool to add the note "on time".')
        self.page.get_by_label("At a set time").check()
        at = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
        if (at - datetime.now()).total_seconds() < 15:
            at += timedelta(minutes=1)
        self.page.get_by_label("Date and time").fill(at.strftime("%Y-%m-%dT%H:%M"))
        self.button("Plan", exact=True).click()
        self.page.get_by_text("Planned. You can see it under Saved").wait_for()
        early = self.tasks() - before
        until(lambda: self.tasks() > before, 150)
        begun = datetime.now()
        says = self.ended(180, yes=True)
        text = notes.read_text("utf-8") if notes.exists() else ""
        late = (begun - at).total_seconds()
        return not early and -1 <= late < 60 and "on time" in text, {
            "deskpilot_says": says, "in_the_notes": text, "seconds_after_its_time": round(late)}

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
            with contextlib.suppress(psutil.NoSuchProcess):    # it may have closed by itself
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
    from evals.film import send
    folder, docs = home(), o.out.resolve() / "documents"
    docs.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    server = Path(__file__).parents[1] / "testlab" / "notes_server.py"
    site = Site(Path(tempfile.mkdtemp()) / "site", o.film)
    (folder / "config.json").write_text(json.dumps({
        "provider": "nvidia", "model": o.model, "allowed_providers": ["nvidia"],
        "folders": [str(docs)],
        "web": {"browser": site.chrome.browser, "local_sites": ["127.0.0.1"]}, "tool_servers": {"notes": {"command": [
            sys.executable, str(server), str(folder / "notes.txt"), "good"]}}}), "utf-8")
    with wave.open(o.sound) as w:
        seconds = w.getnframes() / w.getframerate()
    tidy()
    screen = None
    if o.film:
        from evals.film import Film
        screen = Film(o.out / "screen.mp4")
        screen.start()
    # The whole path: the browser that reads the file works in another folder than we do.
    p = subprocess.Popen([*PYTHON, "-m", "evals.whole", str(Path(o.sound).resolve()), "--serve"])
    try:
        file = folder / "data" / "shell" / "EBWebView" / "DevToolsActivePort"
        until(file.exists, 60)
        port = int(file.read_text().splitlines()[0])
        with sync_playwright() as tool:
            c = tool.chromium.connect_over_cdp(f"http://127.0.0.1:{port}").contexts[0]
            page = c.pages[0] if c.pages else c.wait_for_event("page", timeout=15_000)
            page.get_by_role("button", name="Open DeskPilot").wait_for()
            t = Whole(page, folder, docs, seconds, tool, site)
            ok = t.part("Telugu speech becomes text, and starts nothing", t.speak)
            if not ok and not t.line.input_value():         # the rest can still be tested
                t.line.fill("నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి")
            t.part("The plan is shown, and nothing starts before the yes", t.plan)
            t.part("The model does the task with mouse and keyboard", t.work)
            t.part("The run was recorded", t.film)
            t.part("The same task, typed again, repeats without a model", t.again)
            t.part("An outside tool, asked about first", t.outside)
            t.part("A booking on an invented site, up to the payment", t.book)
            t.part("The same booking again, from its saved steps", t.book_again)
            t.part("A planned task starts at its time", t.later)
            t.part("Quit", t.end)
        t.part("Everything has ended", lambda: (p.wait(30) == 0, {"exit": p.returncode}))
    finally:
        site.close()
        if screen:
            print(screen.end(120), flush=True)
        if (folder / "recordings").exists():
            shutil.copytree(folder / "recordings", o.out / "recordings", dirs_exist_ok=True)
        if (log := folder / "data" / "stderr.log").exists():
            print(log.read_text("utf-8", "replace")[-3000:])
        if p.poll() is None:
            for x in [*psutil.Process(p.pid).children(recursive=True), p]:
                x.kill()
    (o.out / "whole.json").write_text(json.dumps(t.results, ensure_ascii=False, indent=1), "utf-8")
    for film in [*o.out.glob("*.mp4"), *(o.out / "recordings").glob("*.gif")]:
        send(film)                                 # the log is the only way out
    return any(r["result"] != "PASSED" for r in t.results)


if __name__ == "__main__":
    sys.exit(main())
