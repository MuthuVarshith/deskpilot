"""Commands for the window in front, such as "scroll down". Rules: docs/SECURITY_MODEL.md, section 8.

These are the only tools that touch a window DeskPilot did not open. So the person's own sentence
decides, not the agent: the core refuses each of them unless the whole request of the task is
exactly this command. Nothing of such a window is shown to a model, logged or kept.
"""

from typing import Any, Literal

from ..contract.models import Risk, Strict
from ..learning import quick
from ..verify.grade import Finding
from .tools import Context, Reader, Tool

BROWSERS = ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"]


class Scroll(Strict):
    to: Literal["down", "up"]
    little: bool = False


class Window(Strict):
    do: Literal["minimize", "maximize", "restore", "left", "right"]
    app: str = ""                                  # "": the window in front


class Tab(Strict):
    do: Literal["new", "next", "previous"]


class Start(Strict):
    app: str


class Site(Strict):
    site: str


def only_the_persons_command(name: str):
    def refuse(a: Any, ctx: Context) -> str | None:
        made = quick.steps(ctx.web.request, list(quick.DESKTOP)) or []
        same = any(s["action"] == name and type(a)(**s["arguments"]) == a for s in made)
        return None if same else "NOT_YOUR_OWN_COMMAND"
    return refuse


def look(reader: Reader, **req: Any) -> dict[str, Any] | None:
    r = reader({"driver": "desktop_front", "programs": None, "hwnd": None, "marks": False,
                "word": "", "timeout": 10.0, **req})
    return r["body"] if r["outcome"] == "RESPONDED" else None


def before(**req: Any):
    """Which window is meant is decided once, just before sending."""
    def check(a: Any, ctx: Context, reader: Reader) -> str | None:
        programs = quick.PROGRAMS.get(a.app) if getattr(a, "app", "") else None
        if isinstance(a, Tab):
            programs = BROWSERS
        ctx.screens.front = look(reader, programs=programs, **req)
        if ctx.screens.front is None:
            return "NO_SUCH_WINDOW"
        return None
    return check


def on(ctx: Context, driver: str, **kw: Any) -> dict[str, Any]:
    f = ctx.screens.front
    return {"driver": f"desktop_{driver}", "hwnd": f["hwnd"], "pid": f["pid"], "timeout": 10.0, **kw}


def again(ctx: Context, reader: Reader, **req: Any) -> dict[str, Any] | None:
    """The same window once more. A digest means something only within one reading process."""
    old = ctx.screens.front
    now = look(reader, hwnd=old["hwnd"], **req)
    return now if now and (now["reader"], now["pid"]) == (old["reader"], old["pid"]) else None


def proof(key: str, right: bool | None, detail: str = "NOTHING_CHANGED") -> Finding:
    return Finding(False, detail="WINDOW_NOT_READ") if right is None else Finding(
        True, [{key: right}], authoritative=False, detail="" if right else detail)


def scrolled(old: dict[str, Any], now: dict[str, Any], down: bool) -> bool:
    """The scroll bar moved that way, or most of the texts that are still there did."""
    way = 1 if down else -1
    bars = [(b - a) * way for a, b in zip(old["bars"], now["bars"], strict=False)]
    if len(old["bars"]) == len(now["bars"]) and any(x > 0 for x in bars):
        return True
    there = dict(map(tuple, now["marks"]))
    moves = [(top - there[name]) * way for name, top in old["marks"] if name in there]
    return sum(x > 0 for x in moves) >= 2 and sum(x > 0 for x in moves) > sum(x < 0 for x in moves)


def scroll_back(a: Scroll, ctx: Context, oid, reader: Reader, body) -> Finding:
    old = ctx.screens.front
    now = again(ctx, reader, marks=True)
    return proof("moved", None if now is None else scrolled(old, now, a.to == "down"))


def is_half(rect: list[int], area: list[int], side: str) -> bool:
    x, y, w, h = area
    want = [x + (w // 2 if side == "right" else 0), y, w // 2, h]
    return all(abs(a - b) <= 24 for a, b in zip(rect, want, strict=True))


def window_back(a: Window, ctx: Context, oid, reader: Reader, body) -> Finding:
    now = again(ctx, reader)
    if now is None:
        return proof("done", None)
    if a.do in ("left", "right"):
        return proof("done", now["state"] == "normal" and is_half(now["rect"], now["area"], a.do))
    return proof("done", now["state"] == {"minimize": "minimized", "maximize": "maximized",
                                          "restore": "normal"}[a.do])


def tab_back(a: Tab, ctx: Context, oid, reader: Reader, body) -> Finding:
    old = ctx.screens.front
    now = again(ctx, reader)
    return proof("changed", None if now is None else now["title"] != old["title"])


def start_back(a: Start, ctx: Context, oid, reader: Reader, body) -> Finding:
    if not (isinstance(body, dict) and "hwnd" in body):
        return Finding(False, detail="NO_NEW_WINDOW")
    now = look(reader, hwnd=body["hwnd"])
    return proof("open", None if now is None else now["program"] in quick.PROGRAMS[a.app])


def site_back(a: Site, ctx: Context, oid, reader: Reader, body) -> Finding:
    """The browser in front names the site now, and it is not the same page as before."""
    old = ctx.screens.front
    now = look(reader, programs=BROWSERS, word=quick.SITES[a.site][1])
    new = now is not None and (old is None or old["reader"] == now["reader"] and (
        old["hwnd"], old["title"]) != (now["hwnd"], now["title"]))
    return proof("shown", None if now is None else now["has_word"] and new)


def site_before(a: Site, ctx: Context, reader: Reader) -> None:
    ctx.screens.front = look(reader, programs=BROWSERS)       # there may be no browser yet


def front_tools() -> list[Tool]:
    def tool(name, args, request, effect, back, check, undo):
        name = f"command.{name}"
        return Tool(name, "1", "desktop", "UPDATE", "window", args,
                    lambda a: a.model_dump(mode="json"), "TASK", Risk.MEDIUM, "B", undo, "desktop",
                    request=request, effect=lambda a: {effect: True}, read_back=back,
                    precheck=check, max_grade="B", refuse=only_the_persons_command(name),
                    after=lambda a, c, reader: {"window": "Not shown: DeskPilot did not open it."})
    return [
        tool("scroll", Scroll, lambda a, c: on(c, "scroll", notches=(2 if a.little else 6) * (
            -1 if a.to == "down" else 1)), "moved", scroll_back, before(marks=True),
             "It can be scrolled back"),
        tool("window", Window, lambda a, c: on(c, "place", do=a.do), "done", window_back, before(),
             "The window can be put back"),
        tool("tab", Tab, lambda a, c: on(c, "tab", do=a.do), "changed", tab_back, before(),
             "A tab can be closed"),
        tool("start", Start, lambda a, c: {
            "driver": "desktop_open", "start": quick.PROGRAMS[a.app][0],
            "programs": quick.PROGRAMS[a.app], "class": "", "path": "", "timeout": 28.0},
             "open", start_back, lambda *a: None, "The window can be closed"),
        tool("site", Site, lambda a, c: {
            "driver": "desktop_site", "url": quick.SITES[a.site][0], "timeout": 10.0},
             "shown", site_back, site_before, "The tab can be closed"),
    ]
