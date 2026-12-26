"""W-8, first part: the desktop tools in the real Notepad, Calculator and File Explorer."""

import sys
import time

import pytest

if sys.platform != "win32":
    pytest.skip("needs Windows", allow_module_level=True)

from testlab.harness import Env
from testlab.setup_core import register_desktop
from tests.test_21_desktop import Hand


@pytest.fixture(autouse=True)
def tidy():
    yield
    import psutil
    for p in psutil.process_iter(["name"]):       # only what these tests opened on a test machine
        if (p.info["name"] or "").lower() in ("notepad.exe", "win32calc.exe",
                                                 "calculatorapp.exe"):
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
    assert not problem, (state, problem)
    import psutil
    print(state)
    assert state.split()[0] in ("UNCERTAIN", "CANCELLED", "FAILED")
    assert any((p.info["name"] or "").lower() == "notepad.exe"
               for p in psutil.process_iter(["name"]))
