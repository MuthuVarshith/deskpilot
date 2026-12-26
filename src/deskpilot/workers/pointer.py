"""The ring and label that travel with the mouse while DeskPilot is using it.

The window lets every click through, never takes the keyboard, and disappears shortly after.
"""

import threading
import time

import win32api
import win32con
import win32gui

SIZE, RING, STAYS = (150, 66), 44, 1.5
CLEAR, PINE, WHITE = 0xFF00FF, win32api.RGB(23, 89, 74), win32api.RGB(255, 255, 255)


class Pointer(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.hwnd, self.ready, self.used = 0, threading.Event(), 0.0
        self.start()
        self.ready.wait(3)

    def run(self) -> None:
        kind = win32gui.WNDCLASS()
        kind.lpszClassName = "DeskPilotPointer"
        kind.lpfnWndProc = {win32con.WM_PAINT: self._paint, win32con.WM_TIMER: self._tidy}
        win32gui.RegisterClass(kind)
        ex = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOPMOST
              | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
        self.hwnd = win32gui.CreateWindowEx(ex, kind.lpszClassName, "", win32con.WS_POPUP, 0, 0,
                                            *SIZE, 0, 0, 0, None)
        win32gui.SetLayeredWindowAttributes(self.hwnd, CLEAR, 0, win32con.LWA_COLORKEY)
        import ctypes
        ctypes.windll.user32.SetTimer(self.hwnd, 1, 400, None)
        self.ready.set()
        win32gui.PumpMessages()

    def _tidy(self, hwnd, *_):
        if self.used and time.monotonic() - self.used > STAYS:
            self.used = 0.0
            win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
        return 0

    def _paint(self, hwnd, *_):
        dc, ps = win32gui.BeginPaint(hwnd)
        back = win32gui.CreateSolidBrush(CLEAR)    # this colour is see-through
        win32gui.FillRect(dc, (0, 0, *SIZE), back)
        pen = win32gui.CreatePen(win32con.PS_SOLID, 4, PINE)
        empty = win32gui.GetStockObject(win32con.NULL_BRUSH)
        old = [win32gui.SelectObject(dc, pen), win32gui.SelectObject(dc, empty)]
        win32gui.Ellipse(dc, 3, 3, RING - 3, RING - 3)
        fill = win32gui.CreateSolidBrush(PINE)
        win32gui.SelectObject(dc, fill)
        win32gui.RoundRect(dc, 40, 38, 146, 62, 14, 14)
        f = win32gui.LOGFONT()
        f.lfFaceName, f.lfHeight, f.lfWeight = "Segoe UI", -16, 600
        f.lfQuality = win32con.NONANTIALIASED_QUALITY
        font = win32gui.CreateFontIndirect(f)
        old.append(win32gui.SelectObject(dc, font))
        win32gui.SetTextColor(dc, WHITE)
        win32gui.SetBkMode(dc, win32con.TRANSPARENT)
        win32gui.DrawText(dc, "DeskPilot", -1, (40, 38, 146, 62), win32con.DT_CENTER
                          | win32con.DT_VCENTER | win32con.DT_SINGLELINE)
        for x in old:
            win32gui.SelectObject(dc, x)
        for x in (pen, fill, font, back):
            win32gui.DeleteObject(x)
        win32gui.EndPaint(hwnd, ps)
        return 0

    def at(self, x: int, y: int) -> None:
        if not self.hwnd:
            return                                 # the work goes on without the ring
        self.used = time.monotonic()
        win32gui.SetWindowPos(self.hwnd, win32con.HWND_TOPMOST, x - RING // 2, y - RING // 2, 0, 0,
                              win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
                              | win32con.SWP_SHOWWINDOW | win32con.SWP_ASYNCWINDOWPOS)
