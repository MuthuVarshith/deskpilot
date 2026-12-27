"""The window alone on real Windows: the page loads, talks with us, and takes its three shapes."""

import json
import subprocess
import sys

import pytest

from deskpilot.__main__ import ready

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not ready(),
                                reason="needs Windows and the built panel")

PROGRAM = """
import faulthandler, json, os, sys, threading, time, win32con, win32gui
faulthandler.dump_traceback_later(50, exit=True)
from deskpilot.shell.window import Window
seen, w = [], Window(sys.argv[1])
def note():
    done = threading.Event()
    def look():
        l, t, r, b = win32gui.GetWindowRect(w.hwnd)
        style = win32gui.GetWindowLong(w.hwnd, win32con.GWL_EXSTYLE)
        seen.append([w.form, r - l, b - t, bool(win32gui.IsWindowVisible(w.hwnd)),
                     bool(style & win32con.WS_EX_TOPMOST), bool(style & win32con.WS_EX_NOACTIVATE)])
        done.set()
    w._later(look)
    done.wait(5)
heard = []
def hear(raw):
    m = json.loads(raw)
    heard.append(m["name"])
    if m["name"] == "size":
        w.size(*m["args"])
    if heard[-1] == "ready":
        threading.Thread(target=go, daemon=True).start()
def go():
    while not w.form: time.sleep(.05)
    note()
    for name in ("bar", "panel", "full"):
        w.post({"event": "shape", "value": name})
        w.shape(name)
        time.sleep(1)
        note()
    win32gui.SendMessage(w.hwnd, win32con.WM_CLOSE, 0, 0)
    time.sleep(.5)
    print(json.dumps([seen, heard, closed]), flush=True)
    os._exit(0)
closed = []
w.open(hear, closed.append, "full")
print("open", file=sys.stderr, flush=True)
w.run()
"""


def test_the_window_opens_and_changes_its_shape(tmp_path):
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", PROGRAM, str(tmp_path)],
                       capture_output=True, text=True, timeout=90)
    print(r.stdout, r.stderr)
    assert r.returncode == 0, r.stderr[-3000:]
    (first, bar, panel, full), heard, closed = json.loads(r.stdout)
    assert first[0] == "full" and first[1] > 700 and first[3] and not first[4]
    assert bar[0] == "bar" and bar[2] < 100 and bar[3:] == [True, True, True]
    assert panel[0] == "panel" and panel[4] and not panel[5] and panel[2] > bar[2]
    assert full == first and "ready" in heard and "size" in heard
    assert closed == ["bar"]                       # closing only makes it small
