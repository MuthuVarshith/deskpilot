"""One window with the page in it, drawn by Microsoft Edge WebView2, which is part of Windows.

It has three shapes: `full`, a normal window with everything in it; `panel`, a small one to write and
answer in; and `bar`, a thin strip that stays in sight while DeskPilot works in other programs. The
window is always the same one, so nothing in the page is lost when the shape changes.
"""

import ctypes
import json
import os
import sys
import threading
import time
import winreg
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pythoncom
import win32api
import win32con
import win32gui

from .bridge import HOST, PAGE

BIN = Path(__file__).parent / "bin"               # tools/get_webview.py
DIST = Path(__file__).parents[3] / "desktop" / "dist"
POST, CLOSE_ALL = win32con.WM_APP + 1, win32con.WM_APP + 2
FULL, SMALLEST = (1120, 760), (780, 560)          # in the page's own units
WIDEST, HIGHEST = 440, 620                        # of the small shapes
MARGIN = 16
START_LIMIT = 40.0                                # seconds; the core gives up after 45
NORMAL = win32con.WS_OVERLAPPEDWINDOW | win32con.WS_CLIPCHILDREN
SMALL = win32con.WS_POPUP | win32con.WS_CLIPCHILDREN
KEEP = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
HIDDEN_FROM_PICTURES = 0x11                       # WDA_EXCLUDEFROMCAPTURE
DARK, CORNERS, ROUND = 20, 33, 2                  # attributes of the Windows desktop manager

user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi


class MinMax(ctypes.Structure):
    _fields_ = [(n, ctypes.c_long * 2) for n in ("_", "max", "at", "smallest", "largest")]


def dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows"
                            r"\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def webview() -> Any:
    """Microsoft's own library for WebView2, through the .NET that is part of Windows."""
    from pythonnet import load
    load("netfx")
    import clr
    clr.AddReference("System.Drawing")
    clr.AddReference(str(BIN / "Microsoft.Web.WebView2.Core.dll"))
    import Microsoft.Web.WebView2.Core as W
    W.CoreWebView2Environment.SetLoaderDllFolderPath(str(BIN))
    return W


class Window:
    def __init__(self, data: str, arguments: str = "", pictures: bool = False) -> None:
        # WebView2 also takes switches from the environment. Nobody else may add some here.
        for name in [n for n in os.environ if n.upper().startswith("WEBVIEW2_")]:
            del os.environ[name]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))        # sharp on every screen
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DeskPilot")
        pythoncom.CoInitialize()
        self.data, self.arguments, self.pictures = data, arguments, pictures
        self.waiting: deque[Callable[[], None]] = deque()
        self.view = self.controller = None
        self.form, self.listening = "", False
        self.wanted = (300, 52)                   # what the page asked for in a small shape
        self.corner: tuple[int, int] | None = None          # bottom right, where the person put it
        self.big: Any = None                      # the place of the full window
        kind = win32gui.WNDCLASS()
        kind.lpszClassName, kind.hInstance = "DeskPilot", win32api.GetModuleHandle(None)
        kind.hCursor = win32gui.LoadCursor(0, win32con.IDC_ARROW)
        # Both are kept: Windows loses them when Python forgets them.
        self.brush = kind.hbrBackground = win32gui.CreateSolidBrush(
            win32api.RGB(26, 31, 29) if dark() else win32api.RGB(251, 251, 249))
        if (icon := BIN.parent / "deskpilot.ico").exists():
            self.icon = kind.hIcon = win32gui.LoadImage(0, str(icon), win32con.IMAGE_ICON, 0, 0,
                                                        win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
        kind.lpfnWndProc = {
            POST: self._work, CLOSE_ALL: lambda *_: win32gui.PostQuitMessage(1) or 0,
            win32con.WM_SIZE: self._sized, win32con.WM_MOVE: self._moved,
            win32con.WM_CLOSE: self._shrink, win32con.WM_SYSCOMMAND: self._command,
            win32con.WM_SETFOCUS: self._focused, win32con.WM_GETMINMAXINFO: self._limits,
            0x02E0: self._other_screen, win32con.WM_DESTROY: self._gone}
        win32gui.RegisterClass(kind)
        self.hwnd = win32gui.CreateWindowEx(
            win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE, "DeskPilot", "DeskPilot", SMALL,
            0, 0, 300, 52, 0, 0, kind.hInstance, None)
        if not pictures and not user32.SetWindowDisplayAffinity(self.hwnd, HIDDEN_FROM_PICTURES):
            print("the window cannot be kept out of pictures", file=sys.stderr, flush=True)
        self._look(DARK, int(dark()))
        self._look(CORNERS, ROUND)

    def _look(self, what: int, value: int) -> None:
        v = ctypes.c_int(value)                   # an older Windows does not know all of them
        dwm.DwmSetWindowAttribute(self.hwnd, what, ctypes.byref(v), 4)

    # -- opening ---------------------------------------------------------------------------

    def _await(self, task: Any) -> Any:
        """WebView2 answers through this thread's messages."""
        end = time.monotonic() + START_LIMIT
        while not task.IsCompleted:
            if time.monotonic() > end:
                raise TimeoutError("WebView2")
            win32gui.PumpWaitingMessages()
            win32api.Sleep(5)
        return task.GetAwaiter().GetResult()

    def open(self, hear: Callable[[str], None], show: Callable[[str], None], shape: str) -> None:
        W = webview()
        from System import IntPtr
        from System.Drawing import ColorTranslator
        self.show = show
        # All five are given. With fewer, Python picks a constructor that is not for us.
        options = W.CoreWebView2EnvironmentOptions(self.arguments or None, None, None, False, None)
        environment = self._await(W.CoreWebView2Environment.CreateAsync(None, self.data, options))
        self.controller = c = self._await(
            environment.CreateCoreWebView2ControllerAsync(IntPtr(self.hwnd)))
        c.DefaultBackgroundColor = ColorTranslator.FromHtml("#1a1f1d" if dark() else "#fbfbf9")
        c.AllowExternalDrop = False
        self.view = v = c.CoreWebView2
        s = v.Settings
        for name in ("AreDevToolsEnabled", "AreDefaultContextMenusEnabled", "AreHostObjectsAllowed",
                     "AreDefaultScriptDialogsEnabled", "AreBrowserAcceleratorKeysEnabled",
                     "IsBuiltInErrorPageEnabled", "IsGeneralAutofillEnabled",
                     "IsPasswordAutosaveEnabled", "IsPinchZoomEnabled", "IsStatusBarEnabled",
                     "IsSwipeNavigationEnabled", "IsZoomControlEnabled",
                     "IsReputationCheckingRequired"):
            setattr(s, name, False)
        s.IsNonClientRegionSupportEnabled = True              # the bar can be moved by its mark

        def heard(_, e: Any) -> None:
            if e.Source == PAGE:
                hear(e.TryGetWebMessageAsString())

        def asked(_, e: Any) -> None:
            """Only sound, only for our own page, and only while the person has the microphone on.
            Never remembered, so every time is asked here again."""
            ok = self.listening and v.Source == PAGE \
                and e.PermissionKind == W.CoreWebView2PermissionKind.Microphone
            e.State = getattr(W.CoreWebView2PermissionState, "Allow" if ok else "Deny")
            e.SavesInProfile = False
            e.Handled = True

        def stay(_, e: Any) -> None:
            if e.Uri != PAGE:
                e.Cancel = True

        def refuse(name: str) -> Callable[[Any, Any], None]:
            return lambda _, e: setattr(e, name, True)

        def ended(_, e: Any) -> None:             # the supervisor opens a new one
            print("the page ended:", str(e.ProcessFailedKind), file=sys.stderr, flush=True)
            if e.ProcessFailedKind in (W.CoreWebView2ProcessFailedKind.BrowserProcessExited,
                                       W.CoreWebView2ProcessFailedKind.RenderProcessExited,
                                       W.CoreWebView2ProcessFailedKind.RenderProcessUnresponsive):
                win32gui.PostMessage(self.hwnd, CLOSE_ALL, 0, 0)
        v.WebMessageReceived += heard
        v.PermissionRequested += asked
        v.NavigationStarting += stay
        v.FrameNavigationStarting += refuse("Cancel")
        v.NewWindowRequested += refuse("Handled")
        v.DownloadStarting += refuse("Cancel")
        v.ProcessFailed += ended
        v.SetVirtualHostNameToFolderMapping(     # nothing is asked from any network for this name
            HOST, str(DIST), W.CoreWebView2HostResourceAccessKind.DenyCors)
        loaded = threading.Event()
        v.NavigationCompleted += lambda *_: loaded.set()
        self._fit()
        v.Navigate(PAGE)
        end = time.monotonic() + START_LIMIT
        while not loaded.is_set():
            if time.monotonic() > end:
                raise TimeoutError("the page")
            win32gui.PumpWaitingMessages()
            win32api.Sleep(5)
        self._shape(shape)

    def run(self) -> None:
        code = win32gui.PumpMessages()
        os._exit(code or 0)

    # -- from any thread -----------------------------------------------------------------------

    def _later(self, f: Callable[[], None]) -> None:
        self.waiting.append(f)
        win32gui.PostMessage(self.hwnd, POST, 0, 0)

    def post(self, message: dict[str, Any]) -> None:
        self._later(lambda: self.view.PostWebMessageAsJson(json.dumps(message)))

    def shape(self, name: str) -> None:
        self._later(lambda: self._shape(name))

    def size(self, width: int, height: int) -> None:
        def f() -> None:
            self.wanted = (min(max(width, 60), WIDEST), min(max(height, 40), HIGHEST))
            if self.form != "full":
                self._place()
        self._later(f)

    def microphone(self, allowed: bool) -> None:
        self.listening = allowed

    # -- the shapes ------------------------------------------------------------------------------

    def _scale(self) -> float:
        return (user32.GetDpiForWindow(self.hwnd) or 96) / 96

    def _area(self) -> tuple[int, int, int, int]:
        screen = win32api.MonitorFromWindow(self.hwnd, win32con.MONITOR_DEFAULTTONEAREST) \
            if self.form else win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        return win32api.GetMonitorInfo(screen)["Work"]

    def _place(self) -> None:
        """A small shape is as large as what it shows. Its bottom right corner stays."""
        left, top, right, bottom = self._area()
        w, h = (round(x * self._scale()) for x in self.wanted)
        margin = round(MARGIN * self._scale())
        x, y = self.corner or (right - margin, bottom - margin)
        x = min(max(x - w, left), max(right - w, left))
        y = min(max(y - h, top), max(bottom - h, top))
        self.placing = True
        win32gui.SetWindowPos(self.hwnd, win32con.HWND_TOPMOST, x, y, w, h,
                              win32con.SWP_NOACTIVATE)
        self.placing = False

    def _shape(self, name: str) -> None:
        if name == self.form:
            return
        before, area = self.form, self._area()
        if before == "full":
            self.big = win32gui.GetWindowPlacement(self.hwnd)
        if "full" in (name, before) or not before:
            win32gui.ShowWindow(self.hwnd, win32con.SW_HIDE)       # or the taskbar keeps its entry
        full = name == "full"
        extra = win32con.WS_EX_APPWINDOW if full else \
            win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_TOPMOST
        if name == "bar":
            extra |= win32con.WS_EX_NOACTIVATE    # it never takes the keyboard from other work
        self.form = name
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_STYLE, NORMAL if full else SMALL)
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE, extra)
        win32gui.SetWindowPos(self.hwnd, win32con.HWND_NOTOPMOST if full else win32con.HWND_TOPMOST,
                              0, 0, 0, 0, KEEP | win32con.SWP_FRAMECHANGED)
        if full:
            if self.big:
                win32gui.SetWindowPlacement(self.hwnd, self.big)
            else:
                left, top, right, bottom = area
                w = min(round(FULL[0] * self._scale()), right - left)
                h = min(round(FULL[1] * self._scale()), bottom - top)
                win32gui.SetWindowPos(self.hwnd, 0, left + (right - left - w) // 2,
                                      top + (bottom - top - h) // 2, w, h,
                                      win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
                win32gui.ShowWindow(self.hwnd, win32con.SW_SHOW)
        else:
            self._place()
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOWNOACTIVATE)
        self._fit()
        if name != "bar":                         # only at the start and after a person's own click
            try:
                win32gui.SetForegroundWindow(self.hwnd)
            except win32gui.error:
                pass                              # Windows keeps another program in front
            self._focused()

    def _fit(self) -> None:
        if self.controller is not None:
            from System.Drawing import Rectangle
            _, _, w, h = win32gui.GetClientRect(self.hwnd)
            self.controller.Bounds = Rectangle(0, 0, w, h)
            self.controller.IsVisible = True

    # -- what Windows says -----------------------------------------------------------------------

    def _work(self, *_: Any) -> int:
        while self.waiting:
            self.waiting.popleft()()
        return 0

    def _sized(self, hwnd: int, message: int, w: int, l: int) -> int:
        if w != win32con.SIZE_MINIMIZED:
            self._fit()
        return 0

    placing = False

    def _moved(self, *_: Any) -> int:
        if self.controller is not None:
            self.controller.NotifyParentWindowPositionChanged()
            if self.form in ("panel", "bar") and not self.placing:
                self.corner = win32gui.GetWindowRect(self.hwnd)[2:]
        return 0

    def _shrink(self, *_: Any) -> int:
        """Closing or minimising makes it small. A planned task still starts, and Stop stays in
        sight. Quit is in the window itself."""
        self.show("bar")
        return 0

    def _command(self, hwnd: int, message: int, w: int, l: int) -> int:
        if w & 0xFFF0 == win32con.SC_MINIMIZE:
            return self._shrink()
        return win32gui.DefWindowProc(hwnd, message, w, l)

    def _focused(self, *_: Any) -> int:
        if self.controller is not None and self.form != "bar":
            from Microsoft.Web.WebView2.Core import CoreWebView2MoveFocusReason
            self.controller.MoveFocus(CoreWebView2MoveFocusReason.Programmatic)
        return 0

    def _limits(self, hwnd: int, message: int, w: int, l: int) -> int:
        if getattr(self, "form", "") == "full":
            m = ctypes.cast(l, ctypes.POINTER(MinMax)).contents
            m.smallest[0], m.smallest[1] = (round(x * self._scale()) for x in SMALLEST)
            return 0
        return win32gui.DefWindowProc(hwnd, message, w, l)

    def _other_screen(self, hwnd: int, message: int, w: int, l: int) -> int:
        if self.form == "full":
            left, top, right, bottom = (ctypes.c_long * 4).from_address(l)
            win32gui.SetWindowPos(hwnd, 0, left, top, right - left, bottom - top,
                                  win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        elif self.form and not self.placing:
            self._place()
        return 0

    @staticmethod
    def _gone(*_: Any) -> int:
        win32gui.PostQuitMessage(0)
        return 0
