"""A film of one run: one picture for each step, only of the windows DeskPilot itself opened.

Rules: docs/SECURITY_MODEL.md, "Recording a run". Each window is asked to draw itself, so another
program lying on top of it is never in the picture. The core says which places to cover, from a
reading of the same screen. A picture is kept only if the screen was the same before and after.
Nothing is written until the run has ended.
"""

import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

SIZE, BAR, MOST, STEP = (1280, 800), 44, 200, 1400        # pixels, pixels, pictures, ms
PAPER, INK, PINE, COVER = "#f3f4ef", "#22302b", "#1c6b50", "#22302b"
Grab = Callable[[dict[str, Any]], list[tuple[tuple[int, int], Image.Image]]]


def windows(req: dict[str, Any]) -> list[tuple[tuple[int, int], Image.Image]]:
    """Position and picture of each window of the application, back first."""
    import ctypes

    import win32gui
    import win32ui

    from .desktop import Desktop
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # real pixels
    out = []
    if not Desktop.owns(req):
        return out
    for h in reversed(Desktop.group(req)):
        x, y, right, bottom = win32gui.GetWindowRect(h)
        w, t = right - x, bottom - y
        if w < 1 or t < 1 or win32gui.IsIconic(h):
            continue
        source = win32gui.GetWindowDC(h)
        dc = win32ui.CreateDCFromHandle(source)
        memory, bitmap = dc.CreateCompatibleDC(), win32ui.CreateBitmap()
        try:
            bitmap.CreateCompatibleBitmap(dc, w, t)
            memory.SelectObject(bitmap)
            ok = ctypes.windll.user32.PrintWindow(h, memory.GetSafeHdc(), 2)   # draw all of it
            if ok:
                page = Image.frombuffer("RGB", (w, t), bitmap.GetBitmapBits(True), "raw", "BGRX",
                                        0, 1)
                box = visible(h) or (x, y, right, bottom)
                out.append((box[:2], page.crop((box[0] - x, box[1] - y, box[2] - x, box[3] - y))))
        finally:
            memory.DeleteDC()
            dc.DeleteDC()
            win32gui.ReleaseDC(h, source)
            win32gui.DeleteObject(bitmap.GetHandle())
    return out


def visible(h: int) -> tuple[int, int, int, int] | None:
    """The window without its invisible border for resizing, which would be drawn black."""
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    failed = ctypes.windll.dwmapi.DwmGetWindowAttribute(      # 9: the frame that can be seen
        wintypes.HWND(h), 9, ctypes.byref(r), ctypes.sizeof(r))
    return None if failed or r.right <= r.left or r.bottom <= r.top else (
        r.left, r.top, r.right, r.bottom)


class Film:
    def __init__(self, grab: Grab = windows) -> None:
        self.grab, self.waiting, self.kept = grab, None, []

    def shot(self, req: dict[str, Any]) -> dict[str, Any]:
        self.waiting = None
        try:
            found = self.grab(req) if len(self.kept) < MOST else []
        except Exception:                          # a window that closed just now, for example
            found = []
        if not found:
            return {"outcome": "NOT_SENT", "detail_code": "NO_PICTURE"}
        left = min(p[0] for p, _ in found)
        top = min(p[1] for p, _ in found)
        right = max(p[0] + i.width for p, i in found)
        low = max(p[1] + i.height for p, i in found)
        page = Image.new("RGB", (right - left, low - top), PAPER)
        for (x, y), picture in found:
            page.paste(picture, (x - left, y - top))
        d = ImageDraw.Draw(page)
        for x, y, w, h in req["hide"]:
            d.rectangle((x - left - 2, y - top - 2, x - left + w + 2, y - top + h + 2), fill=COVER)
        if m := req.get("mark"):
            x, y = m[0] + m[2] // 2 - left, m[1] + m[3] // 2 - top
            d.ellipse((x - 19, y - 19, x + 19, y + 19), outline=PINE, width=5)
        page.thumbnail((SIZE[0], SIZE[1] - BAR))
        out = Image.new("RGB", SIZE, PAPER)
        out.paste(page, ((SIZE[0] - page.width) // 2, (SIZE[1] - BAR - page.height) // 2))
        d = ImageDraw.Draw(out)
        d.rectangle((0, SIZE[1] - BAR, SIZE[0], SIZE[1]), fill=INK)
        d.text((16, SIZE[1] - BAR + 10), f"{len(self.kept) + 1}. {req['caption']}", fill=PAPER,
               font=ImageFont.load_default(20))
        self.waiting = out.quantize(128)
        return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}

    def keep(self, req: dict[str, Any]) -> dict[str, Any]:
        if req["keep"] and self.waiting:
            self.kept.append(self.waiting)
        self.waiting = None
        return {"outcome": "RESPONDED", "detail_code": "OK", "body": None}

    def save(self, req: dict[str, Any]) -> dict[str, Any]:
        pictures, self.kept, self.waiting = self.kept, [], None
        if not pictures:
            return {"outcome": "NOT_SENT", "detail_code": "NO_PICTURES"}
        folder = Path(req["folder"])
        path = folder / time.strftime("DeskPilot %Y-%m-%d %H.%M.%S.gif")
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            pictures[0].save(path, save_all=True, append_images=pictures[1:], loop=0,
                             duration=[STEP] * (len(pictures) - 1) + [3 * STEP])
        except OSError:                            # such as a full disk: no half film stays
            with suppress(OSError):
                path.unlink()
            return {"outcome": "NOT_SENT", "detail_code": "NOT_WRITTEN"}
        return {"outcome": "RESPONDED", "detail_code": "OK",
                "body": {"path": str(path), "pictures": len(pictures)}}
