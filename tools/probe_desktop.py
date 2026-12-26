"""Look at a real Windows desktop: what do ordinary applications report, and do clicks arrive?

Prints facts only. It opens Notepad, Calculator and File Explorer, and changes nothing else.
"""

import base64
import ctypes
import io
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import comtypes.client
import win32api
import win32con
import win32gui

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

ctypes.windll.shcore.SetProcessDpiAwareness(2)
uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
PATTERNS = {"invoke": U.UIA_InvokePatternId, "value": U.UIA_ValuePatternId,
            "text": U.UIA_TextPatternId, "select": U.UIA_SelectionItemPatternId,
            "expand": U.UIA_ExpandCollapsePatternId, "toggle": U.UIA_TogglePatternId}
ROLES = {v: k[4:-13] for k, v in vars(U).items() if k.endswith("ControlTypeId")}


def windows():
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                         and win32gui.GetWindowText(h) else None, None)
    return found


def show(el, depth=0, left=None):
    left = left if left is not None else [90]
    walk = uia.ControlViewWalker
    c = walk.GetFirstChildElement(el)
    while c and left[0] > 0 and depth < 9:
        left[0] -= 1
        r = c.CurrentBoundingRectangle
        has = [k for k, p in PATTERNS.items() if c.GetCurrentPattern(p)]
        print("  " * depth, ROLES.get(c.CurrentControlType), repr(c.CurrentName)[:60],
              "id=" + repr(c.CurrentAutomationId), has,
              (r.left, r.top, r.right - r.left, r.bottom - r.top), "" if c.CurrentIsEnabled
              else "DISABLED")
        show(c, depth + 1, left)
        c = walk.GetNextSiblingElement(c)


def picture(name):
    from PIL import ImageGrab
    im = ImageGrab.grab()
    print("SCREEN", name, im.size, flush=True)
    im.thumbnail((900, 900))
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=55)
    print("PICTURE", name, base64.b64encode(b.getvalue()).decode(), flush=True)


def opened(command, known):
    subprocess.Popen(command)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if new := [h for h in windows() if h not in known]:
            time.sleep(2)
            return [h for h in windows() if h not in known] or new
        time.sleep(0.1)
    return []


print(sys.getwindowsversion(), "session", ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
print("open windows:", [win32gui.GetWindowText(h) for h in windows()])
docs = Path(tempfile.mkdtemp())
(docs / "first.txt").write_text("Hello")
hwnd = {}
for app, command in (("notepad", ["notepad.exe"]), ("calc", ["calc.exe"]),
                     ("explorer", ["explorer.exe", str(docs)])):
    new = opened(command, windows())
    print("\n==", app, [(win32gui.GetWindowText(h), win32gui.GetClassName(h)) for h in new])
    if new:
        hwnd[app] = new[0]
        begun = time.monotonic()
        show(uia.ElementFromHandle(new[0]))
        print("tree took", round(time.monotonic() - begun, 2), "s")
        if app == "calc":                         # the new one draws its buttons later
            time.sleep(6)
            print("-- calc again")
            show(uia.ElementFromHandle(new[0]))
picture("all")

if "notepad" in hwnd:                                     # one real click and real typing
    h = hwnd["notepad"]
    x0, y0, x1, y1 = win32gui.GetWindowRect(h)
    print("foreground before", win32gui.GetForegroundWindow() == h)
    win32gui.SetWindowPos(h, win32con.HWND_TOP, 0, 0, 0, 0, win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
    x, y = (x0 + x1) // 2, (y0 + y1) // 2
    ctypes.windll.user32.SetCursorPos(x, y)
    print("pointer went there", win32api.GetCursorPos() == (x, y))
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(0.5)
    print("foreground after the click", win32gui.GetForegroundWindow() == h,
          win32gui.GetWindowText(win32gui.GetForegroundWindow()))
    for ch in "HI":
        win32api.keybd_event(ord(ch), 0, 0, 0)
        win32api.keybd_event(ord(ch), 0, win32con.KEYEVENTF_KEYUP, 0)
    time.sleep(0.5)
    el = uia.GetFocusedElement()
    v = el.GetCurrentPattern(U.UIA_ValuePatternId)
    print("focused", ROLES.get(el.CurrentControlType), repr(el.CurrentName), "value",
          repr(v.QueryInterface(U.IUIAutomationValuePattern).CurrentValue) if v else None)
    picture("typed")


def our_driver():
    """The same steps DeskPilot takes, called directly, with times and full errors."""
    import platform
    import traceback

    from deskpilot.core.broker.desktop import APPS
    from deskpilot.workers import desktop
    print("\n== our driver", platform.machine(), sys.version, "safe", desktop.SAFE)
    for name, app in APPS.items():
        begun = time.monotonic()
        try:
            d = desktop.Desktop(acting=True)
            print(name, "ready", round(time.monotonic() - begun, 2))
            r = d.open({"start": app["start"], "programs": app["programs"],
                        "class": app.get("class", ""),
                        "path": str(docs) if name == "explorer" else None}, lambda: True)
            print(name, "open", round(time.monotonic() - begun, 2), r)
            print("in front", win32gui.GetWindowText(win32gui.GetForegroundWindow()))
            for h in windows():
                pid = desktop.win32process.GetWindowThreadProcessId(h)[1]
                print("   ", win32gui.GetClassName(h), repr(win32gui.GetWindowText(h)),
                      win32gui.GetWindowRect(h),
                      desktop.program_of(pid))
            if r.get("body"):
                for _ in range(2):
                    begun = time.monotonic()
                    s = desktop.Desktop().screen(r["body"])
                    print(name, "screen", round(time.monotonic() - begun, 2), str(s)[:1500])
                    time.sleep(3)
        except Exception:
            traceback.print_exc(file=sys.stdout)


our_driver()
