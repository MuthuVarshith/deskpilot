"""Exact commands such as "scroll down", without a model, in real windows DeskPilot did not open."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("needs Windows", allow_module_level=True)

import win32gui

from deskpilot.core.learning import quick
from testlab.harness import Env
from testlab.setup_core import register_desktop
from tests.test_17_planner import plan
from tests.test_22_real_desktop import close_all

CHROME = Path(os.environ["PROGRAMFILES"], "Google/Chrome/Application/chrome.exe")

EDGE = Path(os.environ["PROGRAMFILES(X86)"], "Microsoft/Edge/Application/msedge.exe")


@pytest.fixture(autouse=True)
def tidy():
    close_browsers()
    yield
    close_all()
    close_browsers()


def close_browsers():
    import psutil
    for p in psutil.process_iter(["name"]):        # on a test machine nobody else uses one
        if (p.info["name"] or "").lower() in ("chrome.exe", "msedge.exe", "msedgewebview2.exe"):
            try:
                p.kill()
            except psutil.Error:
                pass


def run(lab, tmp_path, *lines):
    def inside(core, e):
        register_desktop(core)
        core.complete(e.task, True)
        out = []
        for line in lines:
            e.task = core.create_task(line)
            begun = time.monotonic()
            made = quick.steps(line, core.desktop_apps())
            assert made, line
            r = plan(core, e, None, quick=made)
            ops = core.log.tasks[e.task].operations.values()
            out.append((r["outcome"], [(o.tool, o.state.value, o.detail) for o in ops],
                        round(time.monotonic() - begun, 2), len(r["bodies"])))
            if r["outcome"] != "COMPLETE":         # what was there instead
                out[-1] += (titles(),)
        return out
    out = Env(lab, tmp_path.resolve()).run(inside)
    for line, x in zip(lines, out, strict=True):
        print(ascii(line), *x)
    return out


def titles():
    found = []
    win32gui.EnumWindows(lambda h, _: found.append((ascii(win32gui.GetWindowText(h)), win32gui.GetClassName(
        h))) if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) else None, None)
    return found


def shown(part, seconds=20.0):
    """Waits for a window whose title holds this."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = []
        win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                             and part in win32gui.GetWindowText(h) else None, None)
        if found:
            time.sleep(1.5)
            return found[0]
        time.sleep(0.2)
    raise AssertionError(f"no window {part}")


def chrome(tmp_path, *more):
    page = tmp_path / "long.html"
    page.write_text("<title>Invented long page</title>" + "".join(
        f"<p>Line {i} of an invented page</p>" for i in range(300)), encoding="utf-8")
    subprocess.Popen([CHROME, f"--user-data-dir={tmp_path / 'profile'}", "--no-first-run",
                      "--no-default-browser-check", *more, page.as_uri()])
    return shown("Invented long page")


def start_edge(tmp_path):
    page = tmp_path / "edge.html"
    page.write_text("<title>Invented first page</title>Hello", encoding="utf-8")
    subprocess.Popen([EDGE, "--no-first-run", "--no-default-browser-check", page.as_uri()])
    shown("Invented first page", 40.0)


def all_done(out):
    assert [x[0] for x in out] == ["COMPLETE"] * len(out), out
    assert [x[3] for x in out] == [0] * len(out)   # no model


def test_notepad_scrolls_and_moves(lab, tmp_path):
    file = tmp_path / "long.txt"
    file.write_text("\n".join(f"Line {i}" for i in range(500)), encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(file)])
    shown("long")
    all_done(run(lab, tmp_path, "Scroll down", "Scroll up a little", "Maximize this window",
                 "Move Notepad to the left", "Move Notepad to the right", "Minimize this window"))


def test_the_end_of_a_text_is_no_success(lab, tmp_path):
    file = tmp_path / "short.txt"
    file.write_text("One line", encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(file)])
    shown("short")
    out = run(lab, tmp_path, "Scroll down")
    assert out[0][0] != "COMPLETE", out


def test_chrome_scrolls_and_gets_tabs(lab, tmp_path):
    chrome(tmp_path)
    all_done(run(lab, tmp_path, "Scroll down", "Scroll up", "Open a new tab", "Next tab",
                 "Maximize Chrome", "Minimize Chrome"))


@pytest.mark.parametrize("line", ["Open Chrome", "क्रोम खोलो"])
def test_chrome_opens(lab, tmp_path, line):
    all_done(run(lab, tmp_path, line))


def test_chrome_opens_although_it_runs_already(lab, tmp_path):
    out = run(lab, tmp_path, "Open Chrome", "Open Chrome")
    all_done(out)


def test_a_known_website_opens(lab, tmp_path):
    """Edge is the standard browser on this machine. It has to be open already: started for the
    first time by an address, it showed no window here within 12 seconds."""
    start_edge(tmp_path)
    all_done(run(lab, tmp_path, "Open Wikipedia", "Open GitHub"))


def test_notepad_is_written_in_without_a_model(lab, tmp_path):
    all_done(run(lab, tmp_path, "Open Notepad", "What is 12 * 34?",
                 "Minimize Calculator", "Restore Calculator"))


def test_deskpilots_own_panel_is_never_the_window_in_front(lab, tmp_path):
    file = tmp_path / "long.txt"
    file.write_text("\n".join(f"Line {i}" for i in range(500)), encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(file)])
    shown("long")
    panel = subprocess.Popen([sys.executable, "-c", (
        "import tkinter as t; w = t.Tk(); w.title('DeskPilot'); w.geometry('200x80+0+0'); "
        "w.attributes('-topmost', True); w.focus_force(); w.mainloop()")])
    try:
        shown("DeskPilot")
        # This machine has a console window of its own, so Notepad is brought to the front first.
        all_done(run(lab, tmp_path, "Maximize Notepad", "Scroll down", "Minimize this window"))
    finally:
        panel.kill()
