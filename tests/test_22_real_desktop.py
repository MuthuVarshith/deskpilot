"""W-8, first part: the desktop tools in the real Notepad, Calculator and File Explorer."""

import base64
import contextlib
import io
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("needs Windows", allow_module_level=True)

from deskpilot.agent_host.replay import Replay
from deskpilot.core.learning import quick
from deskpilot.core.main import Program
from testlab.harness import Env
from testlab.setup_core import register_desktop
from tests.test_17_planner import plan
from tests.test_21_desktop import Hand
from tests.test_26_desktop_again import CARD, NOTE, does, near, note, pictures


@pytest.fixture(autouse=True)
def tidy():
    yield
    close_all()


def close_all():
    import psutil
    for p in psutil.process_iter(["name"]):       # only what these tests opened on a test machine
        if (p.info["name"] or "").lower() in ("notepad.exe", "win32calc.exe",
                                                 "calculatorapp.exe"):
            with contextlib.suppress(psutil.NoSuchProcess):    # it may have closed by itself
                p.kill()


def run(lab, tmp_path, body):
    def inside(core, e):
        register_desktop(core)
        return body(Hand(core, e), core, e)
    return Env(lab, tmp_path.resolve()).run(inside)


NEW = {"1": "One", "2": "Two", "3": "Three", "4": "Four", "7": "Seven", "Multiply": "Multiply by"}


def find(r, name, role=None):
    assert isinstance(r.observation, dict) and "elements" in r.observation, r
    got = [e["n"] for e in r.observation["elements"]
           if e.get("name") in (name, NEW.get(name)) and role in (None, e["role"])]
    assert got, (name, r.observation)
    return got[0]


def test_calculator_by_mouse(lab, tmp_path):
    def body(do, core, e):
        r, times = do("open", app="calculator"), []
        assert r.state == "VERIFIED", r
        print(r.observation)
        for name in ("1", "2", "Multiply", "3", "4", "Equals"):
            begun = time.monotonic()
            r = do("click", app="calculator", element=find(r, name, "Button"))
            times.append(round(time.monotonic() - begun, 2))
            assert r.state == "VERIFIED", (name, r.state, r.detail)
        c = do("check", app="calculator", shows=["408"])
        print(c.detail, c.observation)
        return [c.state, do.finish(), times]
    state, outcome, times = run(lab, tmp_path, body)
    print("seconds for each click", times)
    assert (state, outcome) == ("VERIFIED", "COMPLETE")


def test_calculator_by_keyboard(lab, tmp_path):
    def body(do, core, e):
        do("open", app="calculator")
        r = do("press", app="calculator", keys=[*"12*34", "Enter"])
        c = do("check", app="calculator", shows=["408"])
        return [r.state, r.detail, c.state, do.finish()]
    assert run(lab, tmp_path, body) == ["VERIFIED", "", "VERIFIED", "COMPLETE"]


# Another program that has the keyboard and lets nobody else come to the front, as Windows does
# while the user's last click was there.
OTHER = """
import ctypes, faulthandler, time, win32api, win32con, win32gui
faulthandler.dump_traceback_later(20, exit=True)               # says where it waits, if it does
kind = win32gui.WNDCLASS()
kind.lpszClassName, kind.lpfnWndProc = "UsersWork", {}
win32gui.RegisterClass(kind)
h = win32gui.CreateWindow("UsersWork", "The user's work", win32con.WS_OVERLAPPEDWINDOW
                          | win32con.WS_VISIBLE, 0, 300, 300, 200, 0, 0, 0, None)
win32gui.SetWindowPos(h, win32con.HWND_TOPMOST, 0, 0, 0, 0, 3)
win32api.SetCursorPos((150, 400))                                       # the user's click
for what in (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP):
    win32api.mouse_event(what, 0, 0, 0, 0)
for _ in range(20):
    win32gui.PumpWaitingMessages()
    time.sleep(0.05)
win32gui.SetWindowPos(h, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, 3)
ok = win32gui.GetForegroundWindow() == h and ctypes.windll.user32.LockSetForegroundWindow(1)
print("ready" if ok else "no desktop", flush=True)
faulthandler.cancel_dump_traceback_later()
win32gui.PumpMessages()
"""


@pytest.mark.parametrize(("app", "keys", "shows"), [
    ("calculator", [*"12*34", "Enter"], "408"), ("notepad", ["4", "2", "Enter"], "42")])
def test_keys_reach_a_window_behind_the_users_own(lab, tmp_path, app, keys, shows):
    """On 28 December 2026 a sum failed on a laptop: DeskPilot's own window had the keyboard, and
    Windows did not let the calculator come to the front."""
    opened, ready, others = tmp_path / "opened", tmp_path / "ready", []

    def wait_for(file):
        limit = time.monotonic() + 40
        while not file.exists():
            assert time.monotonic() < limit, file.name
            time.sleep(0.05)

    def the_user(_):                               # not started by DeskPilot, as in real life
        wait_for(opened)
        others.append(subprocess.Popen([sys.executable, "-c", OTHER], stdout=subprocess.PIPE,
                                       text=True))
        ready.write_text(others[0].stdout.readline().strip())

    def inside(core, e):
        register_desktop(core)
        do = Hand(core, e)
        do("open", app=app)
        opened.write_text("")
        wait_for(ready)
        r = do("press", app=app, keys=keys)
        c = do("check", app=app, shows=[shows], unsaved_is_fine=True)
        after = [(x["role"], x.get("name"), x.get("value")) for x in r.observation["elements"]
                 if x["role"] in ("Text", "Edit", "Document")]
        return [r.state, r.detail, c.state, do.finish()], after
    try:
        out, _ = Env(lab, tmp_path.resolve()).run(inside, during=the_user)
    finally:
        for p in others:
            p.kill()
    assert ready.read_text() == "ready"
    assert out[0] == ["VERIFIED", "", "VERIFIED", "COMPLETE"], out


def test_notepad_types_and_saves(lab, tmp_path):
    text = "Shopping list\nTea, 2 boxes\nCafé crème €3"

    def body(do, core, e):
        file = e.docs / "note.txt"
        file.write_text("", encoding="utf-8")
        r = do("open", app="notepad", path=str(file))
        assert r.state == "VERIFIED", r
        print(r.observation)
        a = do("type", app="notepad", element=find(r, "Text Editor"), text=text)
        if a.state != "VERIFIED":                  # was it lost, or only slow to show?
            time.sleep(2)
            later = do("look", app="notepad").observation
            print("LATER", [x for x in later["elements"] if x["role"] in ("Edit", "Document")])
        assert a.state == "VERIFIED", (a.state, a.detail, a.observation)
        b = do("press", app="notepad", keys=["Ctrl+S"])
        c = do("check", app="notepad", shows=["Tea, 2 boxes"])
        time.sleep(0.5)
        return [b.state, b.detail, c.state, do.finish(), file.read_text(encoding="utf-8")]
    out = run(lab, tmp_path, body)
    print(out)
    assert out[-1].replace("\r\n", "\n") == text and out[2:4] == ["VERIFIED", "COMPLETE"]


def test_save_as_only_in_the_users_folders(lab, tmp_path):
    def body(do, core, e):
        def starts(r, name, role):
            got = [x["n"] for x in r.observation["elements"]
                   if x["role"] == role and x.get("name", "").startswith(name)]
            assert got, (name, r.state, r.detail, r.observation)
            return got[0]
        r = do("open", app="notepad")
        r = do("type", app="notepad", element=find(r, "Text Editor"), text="Call Asha")
        r = do("click", app="notepad", element=find(r, "File", "MenuItem"))
        do("click", app="notepad", element=starts(r, "Save As", "MenuItem"))
        r = do("look", app="notepad")
        print(r.observation)
        out, outside = [], tmp_path / "outside.txt"
        early = do("click", app="notepad", element=starts(r, "Save", "Button"))
        out.append(early.detail)                   # "*.txt" is not a path
        for name in (e.docs / "note.bat", outside, e.docs / "note.txt"):
            r = do("type", app="notepad", element=starts(early, "File name", "Edit"),
                   text=str(name), replace=True)
            out.append(r.detail or r.state)
        r = do("click", app="notepad", element=starts(r, "Save", "Button"))
        c = do("check", app="notepad", shows=["Call Asha"])
        return [*out, r.state, c.state, sorted(x.name for x in e.docs.iterdir()), outside.exists()]
    no = "CHANGED:FULL_PATH_IN_YOUR_FOLDERS_ONLY"
    out = run(lab, tmp_path, body)
    print(out)
    assert out == [no, no, no, "VERIFIED", "VERIFIED", "VERIFIED", ["note.txt"], False]


def test_explorer_opens_a_folder(lab, tmp_path):
    def body(do, core, e):
        (e.docs / "Invoices").mkdir()
        (e.docs / "Invoices" / "march.txt").write_text("x")
        r = do("open", app="explorer", path=str(e.docs))
        assert r.state == "VERIFIED", r
        print(r.observation)
        r = do("click", app="explorer", element=find(r, "Invoices", "ListItem"), double=True)
        print(r.state, r.detail, r.observation)
        c = do("check", app="explorer", shows=["march"])
        return [r.state, c.state, do.finish()]
    assert run(lab, tmp_path, body) == ["VERIFIED", "VERIFIED", "COMPLETE"]


def test_a_window_in_the_way_is_noticed_and_raised(lab, tmp_path):
    def body(do, core, e):
        r = do("open", app="calculator")
        n = do("open", app="notepad")              # now in front, and partly over it
        assert n.state == "VERIFIED", n
        r = do("look", app="calculator")
        r = do("click", app="calculator", element=find(r, "7", "Button"))
        c = do("check", app="calculator", shows=["7"])
        return [r.state, r.detail, c.state]
    assert run(lab, tmp_path, body) == ["VERIFIED", "", "VERIFIED"]


def test_the_users_hand_wins(lab, tmp_path):
    """Someone moves the mouse while DeskPilot is on its way to a button."""
    def body(do, core, e):
        import threading

        import win32api
        r = do("open", app="calculator")
        seven = find(r, "7", "Button")
        win32api.SetCursorPos((5, 5))
        stop = threading.Event()

        def shake():
            i = 0
            while not stop.is_set():
                i += 1
                win32api.SetCursorPos((600 + 40 * (i % 2), 600))
                time.sleep(0.005)
        t = threading.Thread(target=shake)
        t.start()
        r = do("click", app="calculator", element=seven)
        stop.set()
        t.join()
        return [r.state, r.detail]
    assert run(lab, tmp_path, body) == ["FAILED", "USER_MOVED_THE_MOUSE"]


def test_stop_ends_typing_and_leaves_notepad_open(lab, tmp_path):
    e = Env(lab, tmp_path.resolve())

    def inside(core, e):
        register_desktop(core)
        do = Hand(core, e)
        r = do("open", app="notepad")
        r = do("type", app="notepad", element=find(r, "Text Editor"), text="one two three " * 107)
        return f"{r.state} {r.detail}"

    def during(supervisor):
        time.sleep(8)
        try:
            e.stop()
        except Exception as exc:                  # show below why it ended early
            return repr(exc)
    state, problem = e.run(inside, during=during)
    if state == "FAILED USER_MOVED_THE_MOUSE":    # a machine that has just started moves it itself
        print("the pointer moved by itself, nothing was typed; once more")
        close_all()
        (tmp_path / "again").mkdir()
        e = Env(lab, (tmp_path / "again").resolve())
        state, problem = e.run(inside, during=during)
    assert not problem, (state, problem)
    import psutil
    print(state)
    assert state.split()[0] in ("UNCERTAIN", "CANCELLED", "FAILED")
    assert any((p.info["name"] or "").lower() == "notepad.exe"
               for p in psutil.process_iter(["name"]))


# -- a saved task, and the film of a run ----------------------------------------------------

def timed(f):
    begun = time.monotonic()
    return f(), round(time.monotonic() - begun, 1)


def do_once(core, e, request, think):
    """The model is invented and answers at once, so its time is not in the measurement."""
    e.task = core.create_task(request)
    r, seconds = timed(lambda: plan(core, e, think))
    assert r["outcome"] == "COMPLETE", (r["states"], r["why"])
    saved = core.learning.save(e.task, "Mine")
    close_all()
    time.sleep(1)
    return saved, seconds


def repeat(core, e, saved, values, film=False):
    w, asked = core.learning.prepare(saved["saved_id"], values), []
    e.task = core.create_task(w["request"], saved_id=saved["saved_id"])
    if film:
        core.filming[e.task] = True
    r, seconds = timed(lambda: plan(
        core, e, None, replay=Replay(core.vault(e.task).mask_all(w["steps"])),
        may_use_model=lambda why: asked.append(why) or False))
    return {**r, "asked": asked, "seconds": seconds, "film": saved_film(core, e)}


def saved_film(core, e):
    program = SimpleNamespace(
        core=core, data=e.data, films={}, leaning=set(),
        talk=SimpleNamespace(ended=lambda *a: None))
    Program.finished(program, e.task)
    return program.films.get(e.task)


def show_in_log(name, path, which=-1):
    """One picture, small, so that it can be looked at from the log. Invented data only."""
    if folder := os.environ.get("DESKPILOT_SHOTS"):
        Path(folder).mkdir(exist_ok=True)
        shutil.copy(path, Path(folder) / f"{name}.gif")
    small, out = pictures(path)[which], io.BytesIO()
    small.thumbnail((640, 640))
    small.save(out, "JPEG", quality=60)
    data = base64.b64encode(out.getvalue()).decode()
    print(f"\nPICTURE-START {name}")
    for i in range(0, len(data), 160):
        print("PICTURE", data[i:i + 160])


def test_a_note_is_written_again_without_a_model_and_filmed(lab, tmp_path):
    def body(do, core, e):
        files = [e.docs / "notes.txt", e.docs / "list.txt"]
        files[0].write_text("Shopping", encoding="utf-8")
        files[1].write_text("Trip\r\nTent", encoding="utf-8", newline="")
        saved, one = do_once(core, e, NOTE, note(e))
        r = repeat(core, e, saved, ["list.txt", "Café, 2 maps"], film=True)
        close_all()
        time.sleep(1)
        plain = repeat(core, e, saved, ["notes.txt", "Milk"])
        return saved, one, r, plain, [f.read_text(encoding="utf-8") for f in files]
    saved, one, r, plain, texts = run(lab, tmp_path, body)
    print("\nNOTEPAD first", one, "s, repeat", plain["seconds"], "s, repeat with film",
          r["seconds"], "s", r["states"], r["asked"], plain["states"], plain["asked"], texts)
    assert saved["without_model"]
    for x in (r, plain):
        assert (x["outcome"], x["bodies"], x["asked"]) == ("COMPLETE", [], [])
    assert texts == ["Shopping\nMilk\nMilk", "Trip\nTent\nCafé, 2 maps"]
    shots = pictures(r["film"])
    print("FILM", len(shots), shots[0].size, Path(r["film"]).stat().st_size, "bytes")
    show_in_log("notepad", r["film"], 1)             # typing, with the ring at the place
    assert len(shots) == 4 and {p.size for p in shots} == {(1280, 800)}
    assert plain["film"] is None


def test_a_sum_repeats_and_an_unknown_result_is_handed_over(lab, tmp_path):
    def body(do, core, e):
        saved, one = do_once(core, e, "What is 12*34?", does(
            ("open", {"app": "calculator"}),
            ("press", {"app": "calculator", "keys": [*"12*34", "Enter"]}),
            ("check", {"app": "calculator", "shows": ["408"]})))
        same = repeat(core, e, saved, ["12*34"])
        close_all()
        time.sleep(1)
        other = repeat(core, e, saved, ["56*78"])
        s = core.screens[e.task].last["calculator"]
        return saved, one, same, other, [e["name"] + " " + e["value"] for e in s["elements"]]
    saved, one, same, other, seen = run(lab, tmp_path, body)
    print("\nCALCULATOR first", one, "s, repeat", same["seconds"], "s", same["states"],
          same["asked"], other["states"], other["asked"])
    assert (same["outcome"], same["asked"]) == ("COMPLETE", [])
    assert [x[1] for x in other["states"]] == ["VERIFIED", "VERIFIED"]
    assert (other["outcome"], other["asked"]) == ("PARTIAL", ["NEEDS_A_DECISION"])
    assert "4368" in " ".join(seen).replace(",", ""), seen


def lies_over(rect):
    """A pink window of another program, on top of everything. Returns how to look at the screen
    there, and how to remove it."""
    import subprocess

    from PIL import ImageGrab
    x, y, w, h = rect
    p = subprocess.Popen([sys.executable, "-c", (
        "import tkinter as t; r = t.Tk(); r.overrideredirect(True);"
        "r.attributes('-topmost', True); r.configure(bg='#ff00ff');"
        f"r.geometry('{w}x{h}+{x}+{y}'); r.mainloop()")])

    def seen():
        return ImageGrab.grab().convert("RGB").getpixel((x + 20, y + 20))
    end = time.monotonic() + 20                    # starting Python can be slow there
    while seen() != (255, 0, 255) and time.monotonic() < end:
        time.sleep(0.2)
    return seen, p.kill


def test_a_film_shows_only_its_own_window_and_covers_a_card_number(lab, tmp_path):
    def body(do, core, e):
        from deskpilot.workers.film import visible
        out = {}
        for name, text in (("plain", "Hello\n" * 9), ("card", f"Rent\n{CARD}\n")):
            file = e.docs / f"{name}.txt"
            file.write_text(text, encoding="utf-8")
            do.task = e.task = core.create_task("Look at it")
            r = do("open", app="notepad", path=str(file))
            assert r.state == "VERIFIED", r
            screens = core.screens[e.task]
            x, y, right, low = visible(screens.windows["notepad"]["hwnd"])
            field = next(x for x in screens.last["notepad"]["elements"]
                         if x["n"] == find(r, "Text Editor"))["rect"]
            fx, fy, fw, fh = field
            pink = [fx + fw // 4, fy + fh // 4, fw // 2, fh // 2]
            seen, remove = lies_over(pink)
            core.filming[e.task] = True
            before = seen()
            do("look", app="notepad")
            after = seen()
            remove()
            out[name] = {"film": saved_film(core, e), "window": [x, y, right - x, low - y],
                         "field": field, "on_screen": [before, after]}
            close_all()
            time.sleep(1)
        return out
    out = run(lab, tmp_path, body)
    print("\n", out)
    for name, o in out.items():
        assert o["on_screen"] == [[255, 0, 255]] * 2, "the pink window was not on top"
        page, = pictures(o["film"])
        show_in_log(name, o["film"])
        x, y, w, h = o["window"]
        scale = min(1, 1280 / w, 756 / h)
        left, top = (1280 - w * scale) / 2, (756 - h * scale) / 2
        fx, fy, fw, fh = o["field"]
        box = [round(v) for v in (left + (fx - x) * scale, top + (fy - y) * scale,
                                  left + (fx - x + fw) * scale, top + (fy - y + fh) * scale)]
        inner = page.crop(box)
        colours = inner.getcolors(1 << 24)
        edge = page.crop((round(left) + 2, box[1], round(left) + 5, box[3])).getcolors(1 << 24)
        assert not any(max(c) < 16 for _, c in edge), edge        # no black border
        assert not any(near(c, (255, 0, 255)) for _, c in page.getcolors(1 << 24))
        cover = sum(n for n, c in colours if near(c, (0x22, 0x30, 0x2b)))
        share = cover / (inner.width * inner.height)
        print(name, "covered share of the text field", round(share, 4), "field", box)
        assert share > 0.99 if name == "card" else share < 0.2
        if name == "plain":                        # it was really drawn, not left black or empty
            white = sum(n for n, c in colours if min(c) > 235) / (inner.width * inner.height)
            assert white > 0.7, white


def test_text_of_last_time_stays_as_it_is(lab, tmp_path):
    """The newer Notepad opens with what was in it. An exact command then takes a new tab."""
    kept = Path(os.environ["LOCALAPPDATA"], "Packages", "Microsoft.WindowsNotepad_8wekyb3d8bbwe",
                "LocalState", "TabState")

    def body(do, core, e):
        import win32con
        import win32gui
        r = do("open", app="notepad")
        do("type", app="notepad", element=find(r, "Text Editor"), text="An older draft")
        h = core._screens(do.task).windows["notepad"]["hwnd"]
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        end = time.monotonic() + 8
        while win32gui.IsWindow(h) and win32gui.IsWindowVisible(h):
            if time.monotonic() > end:
                return "this Notepad asks what to do with the text"
            time.sleep(0.2)
        core.complete(do.task, True)
        line = 'Open Notepad and write "Milk"'
        e.task = core.create_task(line)
        r = plan(core, e, None, quick=quick.steps(line, core.desktop_apps()))
        seen = [[x["name"], x.get("value", "")] for x in core._screens(e.task).last["notepad"][
            "elements"] if x["role"] in ("TabItem", "Edit", "Document")]
        return [r["outcome"], r["why"], r["states"], seen]
    try:
        out = run(lab, tmp_path, body)
        print(out)
        if isinstance(out, str):
            pytest.skip("NOT TESTED: " + out)
        assert out[0] == "COMPLETE"
    finally:
        close_all()
        shutil.rmtree(kept, ignore_errors=True)
