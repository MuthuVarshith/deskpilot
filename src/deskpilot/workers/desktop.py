"""Mouse and keyboard driver for Windows. It reads windows through Microsoft UI Automation.

It touches only the window it is given, which DeskPilot opened itself. Before a click it checks
what is really under the pointer. It stops when the user moves the mouse or another window comes
to the front. It has no way to run a command.
"""

import ctypes
import ctypes.wintypes as wt
import hashlib
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import comtypes
import comtypes.client
import win32api
import win32con
import win32gui
import win32process

from ..core.learning.quick import SITES
from .pointer import Pointer

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

user32, kernel32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
MAX_ELEMENTS, MAX_VALUE, MAX_NAME = 250, 4000, 300
PACE = 0.03                                       # seconds between two letters
# Only an administrator can write there, so a program with a listed name is the real one.
SAFE = tuple(os.environ[v].lower().rstrip("\\") + "\\" for v in (
    "SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)") if os.environ.get(v))
MARK = 0x44504C54                                 # tells our own input from the user's
ROLES = {v: k[4:-13] for k, v in vars(U).items() if k.endswith("ControlTypeId")}
SKIP = {"ScrollBar", "Thumb", "Image", "Separator", "TitleBar"}
QUIET = {"Pane", "Group", "Custom", "Window", "MenuBar", "Tab", "List", "ToolBar", "AppBar",
         "StatusBar", "Header"}                   # worth showing only with a value
WINDOW_BUTTONS = {"Minimize", "Maximize", "Restore", "UpButton", "DownButton", "UpPageButton",
                  "DownPageButton", "System"}
KEYS = {"Enter": 0x0D, "Tab": 0x09, "Esc": 0x1B, "Space": 0x20, "Backspace": 0x08, "Delete": 0x2E,
        "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27, "Home": 0x24, "End": 0x23,
        "PageUp": 0x21, "PageDown": 0x22, "F2": 0x71, "F5": 0x74,
        **{c: ord(c) for c in "ASZNFT"}}
EXTENDED = {0x2E, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22}
PROPS = ("RuntimeId", "ControlType", "Name", "AutomationId", "BoundingRectangle", "IsEnabled",
         "IsOffscreen", "IsPassword", "HasKeyboardFocus", "ValueValue", "ToggleToggleState",
         "SelectionItemIsSelected", "ExpandCollapseExpandCollapseState")


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


NOT_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe")
BROWSER_NAME = re.compile(r" [-—–] (Google Chrome|Microsoft\W+Edge|Mozilla Firefox|Brave)$")
SALT = os.urandom(16)


def digest(text: str) -> str:
    """Tells whether two texts are the same, for as long as this process runs."""
    return hashlib.blake2b(text.encode("utf-8", "replace"), key=SALT, digest_size=8).hexdigest()


class NotSent(Exception):
    """Nothing has reached the application yet."""


class Interrupted(Exception):
    """Something may have reached the application."""


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("extra", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


class GuiThread(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND), ("focus", wt.HWND),
                ("capture", wt.HWND), ("menu", wt.HWND), ("moving", wt.HWND), ("caret", wt.HWND),
                ("where", wt.RECT)]


def send(*inputs: INPUT) -> None:
    a = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), a, ctypes.sizeof(INPUT)) != len(inputs):
        raise Interrupted("INPUT_REFUSED")


def mouse(flags: int) -> INPUT:
    return INPUT(type=0, mi=MOUSEINPUT(0, 0, 0, flags, 0, MARK))


def key(vk: int, up: bool = False) -> INPUT:
    return INPUT(type=1, ki=KEYBDINPUT(vk, 0, (2 if up else 0) | (1 if vk in EXTENDED else 0), 0,
                                       MARK))


def letter(unit: int, up: bool = False) -> INPUT:
    return INPUT(type=1, ki=KEYBDINPUT(0, unit, 4 | (2 if up else 0), 0, MARK))


def pointer() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def program_of(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        size, name = wt.DWORD(1024), ctypes.create_unicode_buffer(1024)
        ok = kernel32.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
        return name.value if ok else ""
    finally:
        kernel32.CloseHandle(h)


class Desktop:
    def __init__(self, acting: bool = False) -> None:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))       # real pixels
        self.uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
        self.uia.AutoSetFocus = False
        self.uia.ConnectionTimeout = self.uia.TransactionTimeout = 5000
        self.cache = self.uia.CreateCacheRequest()
        self.ids = {p: getattr(U, f"UIA_{p}PropertyId") for p in PROPS}
        for i in self.ids.values():
            self.cache.AddProperty(i)
        self.ring = Pointer() if acting else None
        self.awake: set[int] = set()              # browser windows that list their page already

    # -- windows -------------------------------------------------------------------

    @staticmethod
    def owns(req: dict[str, Any]) -> bool:
        h = req["hwnd"]
        return bool(win32gui.IsWindow(h)) \
            and win32process.GetWindowThreadProcessId(h)[1] == req["pid"]

    @staticmethod
    def group(req: dict[str, Any]) -> list[int]:
        """The window, its dialogs and its open menus, front first. A window that a dialog blocks
        is left out."""
        main, found = req["hwnd"], []
        thread = win32process.GetWindowThreadProcessId(main)[0]

        def each(h, _):
            if not win32gui.IsWindowVisible(h) or not win32gui.IsWindowEnabled(h):
                return
            menu = win32gui.GetClassName(h) == "#32768" \
                and win32process.GetWindowThreadProcessId(h)[0] == thread
            if menu or h == main or user32.GetAncestor(h, 3) == main:     # GA_ROOTOWNER
                found.append(h)
        win32gui.EnumWindows(each, None)
        return found

    def exists(self, req: dict[str, Any]) -> dict[str, Any]:
        return done("RESPONDED", "OK", body={"exists": self.owns(req)})

    # -- reading ------------------------------------------------------------------------

    def _elements(self, hwnd: int):
        root = self.uia.ElementFromHandle(hwnd)
        return root.FindAllBuildCache(U.TreeScope_Subtree, self.uia.ControlViewCondition,
                                      self.cache)

    def _read(self, req: dict[str, Any]) -> dict[str, Any]:
        windows, out, unlisted, seen = self.group(req), [], [], set()
        for h in windows:
            all_ = self._elements(h)
            for i in range(all_.Length):
                el = all_.GetElement(i)
                p = {k: el.GetCachedPropertyValue(v) for k, v in self.ids.items()}
                e = self._describe(el, p)
                if not e:
                    if (x := self._unlisted(p)) and len(unlisted) < MAX_ELEMENTS:
                        unlisted.append(x)
                    continue
                same = (e["role"], e["name"], e["auto"], *e["rect"])
                if same in seen:                  # an open menu is listed by its owner too
                    continue
                seen.add(same)
                if len(out) < MAX_ELEMENTS:
                    out.append({"n": len(out) + 1, **e})
        return {"title": " / ".join(win32gui.GetWindowText(h) or "Menu" for h in windows),
                "program": Path(program_of(req["pid"])).name.lower(), "elements": out,
                "unlisted": unlisted}

    @staticmethod
    def _unlisted(p: dict[str, Any]) -> dict[str, Any] | None:
        """Drawn, but not worth showing to the model, such as the title of a group. A film must
        know of it, because a secret could be there too."""
        r = [int(x) for x in p["BoundingRectangle"]]
        if p["IsOffscreen"] or r[2] < 1 or r[3] < 1 or not (p["Name"] or p["IsPassword"]):
            return None
        secret = bool(p["IsPassword"])
        return {"role": ROLES.get(p["ControlType"], "Custom"), "name": (p["Name"] or "")[:MAX_NAME],
                "value": "" if secret else str(p["ValueValue"] or "")[:MAX_VALUE],
                "state": ["password"] if secret else [], "rect": r}

    @staticmethod
    def _describe(el, p: dict[str, Any]) -> dict[str, Any] | None:
        role, name = ROLES.get(p["ControlType"], "Custom"), (p["Name"] or "")[:MAX_NAME]
        auto = p["AutomationId"] or ""
        if role in SKIP or p["IsOffscreen"] or name in WINDOW_BUTTONS or auto in WINDOW_BUTTONS:
            return None
        state = []
        if not p["IsEnabled"]:
            state.append("disabled")
        if p["IsPassword"]:
            state.append("password")
        if p["HasKeyboardFocus"]:
            state.append("focused")
        if p["ToggleToggleState"] == 1:
            state.append("on")
        if p["SelectionItemIsSelected"] is True:
            state.append("selected")
        if p["ExpandCollapseExpandCollapseState"] == 1:
            state.append("expanded")
        value = "" if p["IsPassword"] else p["ValueValue"] or ""
        if not value and role in ("Document", "Edit") and not p["IsPassword"]:
            value = Desktop._text(el)
        if value == name:
            value = ""
        if role in QUIET and not value or not (name or value or role in ("Button", "Edit",
                                                                         "Document")):
            return None
        r = p["BoundingRectangle"]                # left, top, width, height
        if r[2] < 1 or r[3] < 1:
            return None
        return {"id": list(p["RuntimeId"]), "role": role, "name": name, "auto": auto,
                "value": str(value)[:MAX_VALUE], "state": state, "rect": [int(x) for x in r]}

    @staticmethod
    def _text(el) -> str:
        try:
            pattern = el.GetCurrentPattern(U.UIA_TextPatternId)
            return pattern.QueryInterface(U.IUIAutomationTextPattern).DocumentRange.GetText(
                MAX_VALUE) if pattern else ""
        except (comtypes.COMError, ValueError):
            return ""

    def screen(self, req: dict[str, Any]) -> dict[str, Any]:
        """Read until two readings in a row agree, so a window that is still drawing is not used."""
        end, last = time.monotonic() + 4, None
        while True:
            if not self.owns(req):
                return done("UNKNOWN", "WINDOW_IS_GONE")
            try:
                now = self._read(req)
            except comtypes.COMError:             # an element vanished while it was read
                now = None
            if now is not None and now == last:
                return done("RESPONDED", "OK", body=now)
            if time.monotonic() > end:
                return done("RESPONDED", "MOVING", body=now) if now else \
                    done("UNKNOWN", "SCREEN_NOT_READ")
            last = now
            time.sleep(0.12)

    # -- the window in front, for a command such as "scroll down" -------------------------

    def front(self, req: dict[str, Any]) -> dict[str, Any]:
        """The first window from the front that a person would mean. Its texts leave this process
        only as digests, good for one comparison."""
        found: list[int] = []

        def each(h, _):
            if found or not win32gui.IsWindowVisible(h) or not (t := win32gui.GetWindowText(h)):
                return
            cloaked = wt.DWORD()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
            if cloaked.value or t == "DeskPilot" or win32gui.GetClassName(h) in NOT_WINDOWS \
                    or win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                return
            if req["programs"] is None and win32gui.IsIconic(h):
                return
            if req["programs"] is None or self._program(h) in req["programs"]:
                found.append(h)
        if req["hwnd"]:
            found = [req["hwnd"]] if win32gui.IsWindow(req["hwnd"]) else []
        else:
            win32gui.EnumWindows(each, None)
        if not found:
            return done("UNKNOWN", "NO_WINDOW")
        try:
            return done("RESPONDED", "OK", body=self._about(found[0], req))
        except (comtypes.COMError, win32gui.error):
            return done("UNKNOWN", "WINDOW_IS_GONE")

    @staticmethod
    def _program(h: int) -> str:
        """Newer Windows applications stand in a frame that belongs to one program for all."""
        name = Path(program_of(win32process.GetWindowThreadProcessId(h)[1])).name.lower()
        if name == "applicationframehost.exe" \
                and (inside := win32gui.FindWindowEx(h, 0, "Windows.UI.Core.CoreWindow", None)):
            pid = win32process.GetWindowThreadProcessId(inside)[1]
            return Path(program_of(pid)).name.lower()
        return name

    def _tabs(self, h: int) -> list[list[Any]]:
        """The tabs of a browser, and which one is in front. A page can draw tabs too, so what lies
        inside the page does not count. Without their names."""
        cache = self.uia.CreateCacheRequest()
        selected = U.UIA_SelectionItemIsSelectedPropertyId
        for i in (*self.ids.values(), selected):
            cache.AddProperty(i)
        root = self.uia.ElementFromHandle(h)

        def all_of(kind: int) -> list[Any]:
            found = root.FindAllBuildCache(U.TreeScope_Subtree, self.uia.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, kind), cache)
            return [found.GetElement(i) for i in range(min(found.Length, 1000))]
        end = time.monotonic() + 3                 # a new window has none for a moment
        while True:
            pages = [e.CachedBoundingRectangle for e in all_of(U.UIA_DocumentControlTypeId)]
            out = []
            for e in all_of(U.UIA_TabItemControlTypeId):
                r = e.CachedBoundingRectangle
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                if not any(p.left <= x < p.right and p.top <= y < p.bottom for p in pages):
                    out.append([str(tuple(e.GetRuntimeId())),
                                bool(e.GetCachedPropertyValue(selected))])
            if out or time.monotonic() > end:
                return out
            time.sleep(0.2)

    def _about(self, h: int, req: dict[str, Any]) -> dict[str, Any]:
        title = BROWSER_NAME.sub("", win32gui.GetWindowText(h))
        r = wt.RECT()                             # what is drawn, without the invisible border
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r))
        x, y, x2, y2 = win32api.GetMonitorInfo(win32api.MonitorFromWindow(h, 2))["Work"]
        bars, marks = self._marks(h) if req["marks"] else ([], [])
        if req["marks"] and h not in self.awake and self._program(h) in BROWSERS:
            end, before = time.monotonic() + 4, None         # it lists its page only once it is asked
            while time.monotonic() < end and not (bars and before == (len(bars), len(marks))):
                before = len(bars), len(marks)
                time.sleep(0.3)
                bars, marks = self._marks(h)
            self.awake.add(h)
        return {"hwnd": h, "pid": win32process.GetWindowThreadProcessId(h)[1],
                "program": self._program(h), "title": digest(title), "reader": digest(""),
                "has_word": bool(req["word"]) and req["word"].lower() in title.lower(),
                "state": "minimized" if win32gui.IsIconic(h) else "maximized"
                if user32.IsZoomed(h) else "normal",
                "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top],
                "area": [x, y, x2 - x, y2 - y], "bars": bars, "marks": marks,
                "tabs": self._tabs(h) if req.get("tabs") else []}

    def _marks(self, h: int) -> tuple[list[list[float]], list[list[Any]]]:
        """Where each scroll bar stands and how long it is, and how high each text that is there only once."""
        cache = self.uia.CreateCacheRequest()
        for i in (*self.ids.values(), U.UIA_ScrollVerticalScrollPercentPropertyId,
                  U.UIA_ScrollVerticalViewSizePropertyId, U.UIA_RangeValueMaximumPropertyId,
                  U.UIA_RangeValueValuePropertyId, U.UIA_OrientationPropertyId):
            cache.AddProperty(i)
        all_ = self.uia.ElementFromHandle(h).FindAllBuildCache(
            U.TreeScope_Subtree, self.uia.ControlViewCondition, cache)
        bars, tops = [], {}
        for i in range(min(all_.Length, 3000)):
            el = all_.GetElement(i)
            role = ROLES.get(el.CachedControlType)
            at = el.GetCachedPropertyValue(U.UIA_ScrollVerticalScrollPercentPropertyId)
            size = el.GetCachedPropertyValue(U.UIA_ScrollVerticalViewSizePropertyId)
            if role == "ScrollBar" and el.GetCachedPropertyValue(U.UIA_OrientationPropertyId) == 2:
                at = el.GetCachedPropertyValue(U.UIA_RangeValueValuePropertyId)
                size = el.GetCachedPropertyValue(U.UIA_RangeValueMaximumPropertyId)
            if isinstance(at, (int, float)) and (at > 0 or role == "ScrollBar"
                                                 or role in ("Document", "List", "Pane") and at == 0):
                bars.append([round(float(x or 0), 3) for x in (at, size)])
            name = el.CachedName or ""
            if name and role in ("Text", "Hyperlink", "ListItem", "Button", "DataItem"):
                tops.setdefault(digest(name), []).append(int(el.CachedBoundingRectangle.top))
        return bars, [[k, v[0]] for k, v in tops.items() if len(v) == 1][:400]

    def scroll(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """The wheel, with the pointer over the middle of the window."""
        def what():
            if not self.owns(req):
                raise NotSent("WINDOW_IS_GONE")
            r = win32gui.GetWindowRect(req["hwnd"])
            x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            self._move(x, y, may_send)
            under = win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), win32con.GA_ROOT)
            if under != req["hwnd"]:
                raise NotSent("SOMETHING_COVERS_IT")
            for i in range(abs(req["notches"])):
                if not may_send() or pointer() != (x, y):
                    raise (Interrupted if i else NotSent)("STOPPED")
                turn = 120 if req["notches"] > 0 else -120
                send(INPUT(type=0, mi=MOUSEINPUT(0, 0, turn & 0xFFFFFFFF, 0x0800, 0, MARK)))
                time.sleep(0.04)
            time.sleep(0.25)                      # many pages glide
        return self._act(what)

    def place(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def what():
            h = req["hwnd"]
            if not self.owns(req):
                raise NotSent("WINDOW_IS_GONE")
            if not may_send():
                raise NotSent("STOPPED")
            if req["do"] in ("minimize", "maximize", "restore"):
                user32.ShowWindowAsync(h, {"minimize": 6, "maximize": 3, "restore": 9}[req["do"]])
                return
            user32.ShowWindowAsync(h, 9)
            time.sleep(0.3)
            outer, seen = win32gui.GetWindowRect(h), self._about(h, {"marks": False, "word": ""})
            (x, y, w, tall), (l, t, sw, sh) = seen["area"], seen["rect"]
            left, top = l - outer[0], t - outer[1]           # the invisible border on each side
            right, bottom = outer[2] - l - sw, outer[3] - t - sh
            x += w // 2 if req["do"] == "right" else 0
            win32gui.SetWindowPos(h, 0, x - left, y - top, w // 2 + left + right,
                                  tall + top + bottom, win32con.SWP_NOZORDER
                                  | win32con.SWP_NOACTIVATE | win32con.SWP_ASYNCWINDOWPOS)
        return self._act(what)

    def tab(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        keys = {"new": "Ctrl+T", "next": "Ctrl+Tab", "previous": "Ctrl+Shift+Tab"}[req["do"]]
        return self.press({**req, "keys": [keys]}, may_send)

    def site(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """Only an address from the fixed list, in the person's own standard browser."""
        if req["url"] not in {url for url, _ in SITES.values()}:
            return done("NOT_SENT", "NOT_ON_THE_LIST")
        import pythoncom
        if not may_send():
            return done("NOT_SENT", "STOPPED")
        try:
            self._shell().ShellExecute(req["url"], "", "", "open", 1)
        except (pythoncom.com_error, AttributeError):
            return done("UNKNOWN", "START_FAILED")
        word = next(w for url, w in SITES.values() if url == req["url"])
        end = time.monotonic() + 12                # until the page has its name
        while time.monotonic() < end and not self.front({
                "programs": BROWSERS, "hwnd": None, "marks": False, "word": word}).get(
                "body", {}).get("has_word"):
            time.sleep(0.2)
        return done("RESPONDED", "OK", body={"sent": True})

    # -- opening ---------------------------------------------------------------------------

    @staticmethod
    def _shell():
        import pythoncom
        import win32com.client
        windows = win32com.client.Dispatch("{9BA05972-F6A8-11CF-A442-00A0C90A8F39}")
        empty = win32com.client.VARIANT(pythoncom.VT_EMPTY, None)
        return windows.FindWindowSW(0, empty, 8, 0, 1).Document.Application

    def open(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """Windows Explorer starts the program, so it is the user's and outlives this worker."""
        import pythoncom

        def ours() -> dict[int, int]:
            found = {}

            def each(h, _):
                if not win32gui.IsWindowVisible(h) or not win32gui.GetWindowText(h):
                    return
                kind = win32gui.GetClassName(h)
                if req["class"] and kind != req["class"]:
                    return
                if kind == "Windows.UI.Core.CoreWindow":     # it moves into its frame in a moment
                    return
                pid = win32process.GetWindowThreadProcessId(h)[1]
                exe = Path(program_of(pid))
                if exe.name.lower() in req["programs"] and str(exe).lower().startswith(SAFE):
                    found[h] = pid
            win32gui.EnumWindows(each, None)
            return found
        path = req["path"]
        if path and not Path(path).exists():
            return done("NOT_SENT", "PATH_NOT_FOUND")
        before = ours()
        try:
            shell = self._shell()
        except (pythoncom.com_error, AttributeError):
            return done("NOT_SENT", "NO_DESKTOP")
        if not may_send():
            return done("NOT_SENT", "STOPPED")
        try:
            shell.ShellExecute(req["start"], f'"{path}"' if path else "", "", "open", 1)
        except pythoncom.com_error:
            return done("UNKNOWN", "START_FAILED")
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if new := [(h, p) for h, p in ours().items() if h not in before]:
                self.raise_(new[0][0])
                self._drawn({"hwnd": new[0][0], "pid": new[0][1]})
                return done("RESPONDED", "OK", body={"hwnd": new[0][0], "pid": new[0][1]})
            time.sleep(0.1)
        return done("UNKNOWN", "NO_NEW_WINDOW")

    def _drawn(self, req: dict[str, Any]) -> None:
        """Newer applications, such as the Windows 11 calculator, show an empty frame at first."""
        end = time.monotonic() + 8
        while time.monotonic() < end:
            try:
                if len(self._read(req)["elements"]) > 1:            # the Close button is one
                    return
            except comtypes.COMError:
                pass
            time.sleep(0.2)

    # -- acting --------------------------------------------------------------------------------

    @staticmethod
    def raise_(hwnd: int) -> None:
        """In front of other windows, without taking the keyboard."""
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        for where in (win32con.HWND_TOPMOST, win32con.HWND_NOTOPMOST):
            win32gui.SetWindowPos(hwnd, where, 0, 0, 0, 0, flags)

    def _find(self, req: dict[str, Any]):
        """The element that the reading process described. Internal numbers differ between
        processes, so role, name and place must match. The front one is taken if two are
        in the same place, such as an open menu."""
        found = []
        for h in self.group(req):
            all_ = self._elements(h)
            for i in range(all_.Length):
                el = all_.GetElement(i)
                rect = el.GetCachedPropertyValue(self.ids["BoundingRectangle"])
                if ROLES.get(el.CachedControlType) == req["role"] \
                        and (el.CachedName or "")[:MAX_NAME] == req["name"] \
                        and (el.CachedAutomationId or "") == req["auto"] \
                        and [int(x) for x in rect] == req["rect"]:
                    found.append((el, h))
        if not found:
            raise NotSent("ELEMENT_IS_GONE")
        return found[0]

    def _is(self, el, wanted: list[int], req: dict[str, Any]) -> bool:
        """Is this the wanted element, or a part of it?"""
        def same(r) -> bool:
            return [r.left, r.top, r.right - r.left, r.bottom - r.top] == req["rect"]
        walk = self.uia.ControlViewWalker
        for _ in range(15):
            if not el:
                return False
            if list(el.GetRuntimeId()) == wanted or same(el.CurrentBoundingRectangle) \
                    and ROLES.get(el.CurrentControlType) == req["role"] \
                    and (el.CurrentName or "")[:MAX_NAME] == req["name"]:
                return True
            el = walk.GetParentElement(el)
        return False

    def _point(self, el) -> tuple[int, int]:
        r = el.CurrentBoundingRectangle
        x = (r.left + r.right) // 2
        if ROLES.get(el.CurrentControlType) in ("ListItem", "TreeItem", "DataItem"):
            x = min(x, r.left + 40)               # the name, not the empty end of the row
        return x, (r.top + r.bottom) // 2

    def _move(self, x: int, y: int, may_send: Callable[[], bool]) -> None:
        """The pointer travels where the user can follow it. The user's own hand always wins."""
        x0, y0 = pointer()
        steps = max(8, min(45, int(((x - x0) ** 2 + (y - y0) ** 2) ** 0.5 / 18)))
        last = (x0, y0)
        for i in range(1, steps + 1):
            if not may_send():
                raise NotSent("STOPPED")
            here = pointer()
            if abs(here[0] - last[0]) > 3 or abs(here[1] - last[1]) > 3:
                raise NotSent("USER_MOVED_THE_MOUSE")
            t = i / steps
            t = t * t * (3 - 2 * t)
            user32.SetCursorPos(round(x0 + (x - x0) * t), round(y0 + (y - y0) * t))
            last = pointer()
            self.ring.at(*last)
            time.sleep(0.012)

    def _click(self, req: dict[str, Any], may_send, double: bool = False) -> list[int]:
        """Returns this process's own number for the element."""
        el, window = self._find(req)
        own = list(el.GetRuntimeId())
        self.raise_(window)
        x, y = self._point(el)
        self._move(x, y, may_send)
        time.sleep(0.08)
        under = self.uia.ElementFromPoint(wt.POINT(x, y))
        if not self._is(under, own, req):
            raise NotSent("SOMETHING_COVERS_IT")
        if pointer() != (x, y):
            raise NotSent("USER_MOVED_THE_MOUSE")
        if not may_send():
            raise NotSent("STOPPED")
        for _ in range(2 if double else 1):
            send(mouse(win32con.MOUSEEVENTF_LEFTDOWN), mouse(win32con.MOUSEEVENTF_LEFTUP))
            time.sleep(0.05)
        return own

    @staticmethod
    def _is_title_bar(hwnd: int, x: int, y: int) -> bool:
        """Does the window itself say that this point only moves it? A tab or button says no."""
        under = user32.WindowFromPoint(wt.POINT(x, y))
        if not under or user32.GetAncestor(under, 2) != hwnd:            # GA_ROOT
            return False
        where = (y & 0xFFFF) << 16 | x & 0xFFFF
        for h in dict.fromkeys((under, hwnd)):
            answer = ctypes.c_size_t()
            if not user32.SendMessageTimeoutW(h, win32con.WM_NCHITTEST, 0, where,
                                              win32con.SMTO_ABORTIFHUNG, 200, ctypes.byref(answer)):
                return False
            if ctypes.c_int(answer.value & 0xFFFFFFFF).value != win32con.HTTRANSPARENT:
                return answer.value == win32con.HTCAPTION
        return False

    def _title_bar(self, hwnd: int) -> tuple[int, int] | None:
        left, top, right, _ = win32gui.GetWindowRect(hwnd)
        for y in range(top + 10, top + 50, 8):
            for part in (0.5, 0.6, 0.7, 0.4, 0.8, 0.3):
                x = round(left + (right - left) * part)
                if self._is_title_bar(hwnd, x, y):
                    return x, y
        return None

    def _click_at(self, x: int, y: int, hwnd: int, may_send) -> None:
        self._move(x, y, may_send)
        time.sleep(0.08)
        if pointer() != (x, y):
            raise NotSent("USER_MOVED_THE_MOUSE")
        if not self._is_title_bar(hwnd, x, y):
            raise NotSent("SOMETHING_COVERS_IT")
        if not may_send():
            raise NotSent("STOPPED")
        send(mouse(win32con.MOUSEEVENTF_LEFTDOWN), mouse(win32con.MOUSEEVENTF_LEFTUP))

    def _in_front(self, req: dict[str, Any]) -> bool:
        return win32gui.GetForegroundWindow() in self.group(req)

    @staticmethod
    def _wait_for_keyboard() -> None:
        """A window that has just come to the front may not take keys yet: the first would be lost."""
        info, limit = GuiThread(), time.monotonic() + 1.0
        info.size = ctypes.sizeof(info)
        while time.monotonic() < limit:
            # 0 is the thread of the window in front. GUI_INMOVESIZE: its title bar is still held.
            if user32.GetGUIThreadInfo(0, ctypes.byref(info)) and info.focus \
                    and not info.flags & 0x02:
                return
            time.sleep(0.03)

    def _press(self, req: dict[str, Any], keys: list[str], may_send) -> None:
        for i, k in enumerate(keys):
            if not may_send() or not self._in_front(req):
                raise (Interrupted if i else NotSent)(
                    "STOPPED" if not may_send() else "ANOTHER_WINDOW_IS_IN_FRONT")
            *mods, name = k.split("+") if len(k) > 1 else [k]
            held = [{"Ctrl": 0x11, "Shift": 0x10}[m] for m in mods]
            if name in KEYS and (mods or len(name) > 1):
                strokes = [key(KEYS[name]), key(KEYS[name], True)]
            else:
                strokes = [letter(ord(name)), letter(ord(name), True)]
            self.ring.at(*pointer())
            send(*(key(h) for h in held), *strokes, *(key(h, True) for h in reversed(held)))
            time.sleep(0.06)

    def _act(self, what: Callable[[], None]) -> dict[str, Any]:
        try:
            what()
            return done("RESPONDED", "OK", body={"sent": True})
        except NotSent as exc:
            return done("NOT_SENT", str(exc))
        except Interrupted as exc:
            return done("UNKNOWN", str(exc))
        except comtypes.COMError:
            return done("UNKNOWN", "WINDOWS_ERROR")

    def click(self, req: dict[str, Any], may_send) -> dict[str, Any]:
        return self._act(lambda: self._click(req, may_send, req["double"]))

    def type(self, req: dict[str, Any], may_send) -> dict[str, Any]:
        def what():
            own = self._click(req, may_send)      # the field gets the keyboard as with a person
            time.sleep(0.1)
            focused = self.uia.GetFocusedElement()
            if not self._is(focused, own, req):
                raise NotSent("FIELD_HAS_NO_FOCUS")
            if focused.CurrentIsPassword:
                raise NotSent("PASSWORD_FIELD")
            r = focused.CurrentBoundingRectangle
            if "\n" in req["text"] and r.bottom - r.top < 60:
                raise NotSent("ONE_LINE_FIELD")   # there, Enter would send the form
            self._press(req, ["Ctrl+A"] if req["replace"] else ["Ctrl+End"], may_send)
            for ch in req["text"]:
                if not may_send():
                    raise Interrupted("STOPPED")
                if not self._in_front(req):
                    raise Interrupted("ANOTHER_WINDOW_IS_IN_FRONT")
                if ch == "\n":
                    send(key(0x0D), key(0x0D, True))
                else:
                    data = ch.encode("utf-16-le")
                    for i in range(0, len(data), 2):
                        unit = int.from_bytes(data[i:i + 2], "little")
                        send(letter(unit), letter(unit, True))
                self.ring.at(*pointer())
                time.sleep(PACE)
            time.sleep(0.1)
        return self._act(what)

    def press(self, req: dict[str, Any], may_send) -> dict[str, Any]:
        def what():
            if not self._in_front(req):
                front = self.group(req)
                if not front:
                    raise NotSent("WINDOW_IS_GONE")
                self.raise_(front[0])
                user32.SetForegroundWindow(front[0])
                time.sleep(0.15)
                # Windows refuses that while the user's last click was in another program, such
                # as DeskPilot's own window. A click on the title bar works then, as with a person.
                if not self._in_front(req) and (spot := self._title_bar(front[0])):
                    self._click_at(*spot, front[0], may_send)
                    time.sleep(0.15)
                self._wait_for_keyboard()
            self._press(req, req["keys"], may_send)
        return self._act(what)
