import sys, time, os, winreg
import pytest
from tests.test_35_commands_windows import chrome, titles, close_browsers
def test_look(tmp_path):
    from deskpilot.workers.desktop import Desktop
    import inspect
    from deskpilot.workers import main as wm, desktop as D
    print(inspect.signature(Desktop.__init__))
    try: d = Desktop()
    except TypeError: d = Desktop.__new__(Desktop); raise
    close_browsers(); chrome(tmp_path)
    from types import SimpleNamespace as N
    d.ring = N(at=lambda *a: None)
    q = {"programs": None, "hwnd": None, "marks": False, "word": "", "tabs": True}
    print("FIRST", d.front({**q, "tabs": False, "marks": True})["body"]["bars"])
    print("FRONT", d.front(q))
    h = d.front(q)["body"]["hwnd"]
    t0 = time.monotonic()
    for i in range(2):
        b, m = d._marks(h); print("MARKS", round(time.monotonic()-t0,2), b, len(m)); time.sleep(.5)
    def go(n):
        r = d.scroll({"hwnd": h, "pid": d.front(q)["body"]["pid"], "notches": n}, lambda: True)
        time.sleep(.3); print("SCROLL", r, d._marks(h)[0], [x[1] for x in d._marks(h)[1]][:6])
    go(-6); go(-6)
    close_browsers()
    for k in ("http", "https"):
        try: print("ASSOC", winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\{k}\UserChoice"), "ProgId"))
        except OSError as e: print("ASSOC", k, e)
    t0 = time.monotonic(); print("SITE", d.site({"url": "https://www.wikipedia.org/"}, lambda: True), time.monotonic()-t0)
    import psutil
    print("PROCS", sorted({p.info["name"] for p in psutil.process_iter(["name"]) if p.info["name"]}))
    print("TITLES", titles())
