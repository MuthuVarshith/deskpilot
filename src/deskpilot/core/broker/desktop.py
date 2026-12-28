"""Mouse and keyboard tools. Rules: docs/SECURITY_MODEL.md, "Mouse and keyboard".

The model sees a numbered list of what is on the screen of one window, never a picture. It names
one element of the newest list. After every action the window is read again by another process.
"""

import re
from pathlib import Path, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, StringConstraints

from ..contract.models import Risk, Sensitivity, Strict
from ..learning.place import FIELDS
from ..privacy import on_screen
from ..privacy.detectors import Unclassifiable, has_secret
from ..privacy.on_screen import PRESSABLE
from ..verify.grade import Finding
from .tools import Context, Reader, Tool

App = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,30}$")]
Number = Annotated[int, Field(ge=1, le=100_000)]
Key = Literal[
    "Enter", "Tab", "Shift+Tab", "Esc", "Space", "Backspace", "Delete", "Up", "Down", "Left",
    "Right", "Home", "End", "PageUp", "PageDown", "F2", "F5", "Ctrl+A", "Ctrl+S", "Ctrl+Z",
    "Ctrl+N", "Ctrl+F", "Ctrl+Home", "Ctrl+End",
    *"0123456789+-*/.,=()%"]              # no Windows key, no Alt+Tab, and nothing that pastes

# Pressing one of these can lose or send something, so a person is asked first.
RISKY = re.compile(
    r"\b(send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|publish|post|share|"
    r"uninstall|install|replace|overwrite|discard|don.t save|reset|sign out|log ?out|shut ?down|"
    r"restart|transfer|permanently|empty|run|accept|agree|allow)\b", re.I)
AGREES = re.compile(r"^&?(ok|yes|yes to all|continue|confirm|next|finish)$", re.I)
SHOWN = ("n", "role", "name", "value", "state")

APPS: dict[str, dict[str, Any]] = {       # what DeskPilot may open, until the user adds more
    "notepad": {"start": "notepad.exe", "programs": ["notepad.exe"], "opens": "file"},
    "calculator": {"start": "calc.exe",
                   "programs": ["win32calc.exe", "calc.exe", "calculatorapp.exe",
                                "applicationframehost.exe"]},
    "explorer": {"start": "explorer.exe", "programs": ["explorer.exe"],
                 "class": "CabinetWClass", "opens": "folder"},
}
# These can run commands or change the system, so no setting can add them.
NEVER = {"cmd.exe", "powershell.exe", "pwsh.exe", "powershell_ise.exe", "windowsterminal.exe",
         "wt.exe", "conhost.exe", "openconsole.exe", "wscript.exe", "cscript.exe", "mshta.exe",
         "regedit.exe", "mmc.exe", "taskmgr.exe", "msconfig.exe", "bash.exe", "wsl.exe",
         "python.exe", "pythonw.exe", "node.exe", "rundll32.exe", "control.exe"}


def allowed(apps: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    for name, a in apps.items():
        for exe in (a["start"], *a["programs"]):
            if PureWindowsPath(exe).name.lower() in NEVER:
                raise ValueError(f"{name}: DeskPilot may not control {exe}")
    return apps


class Open(Strict):
    app: App
    path: Annotated[str, StringConstraints(max_length=300)] = ""


class Look(Strict):
    app: App


class Click(Strict):
    app: App
    screen: Number
    element: Number
    double: bool = False


class TypeText(Strict):
    app: App
    screen: Number
    element: Number
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    replace: bool = False
    new_line: bool = False


def joined(keys: Any) -> Any:
    """Models often write ["Ctrl", "S"] for ["Ctrl+S"]. A lone Ctrl or Shift means nothing else."""
    if not isinstance(keys, (list, tuple)) or not all(isinstance(k, str) for k in keys):
        return keys
    out: list[str] = []
    for k in keys:
        if out and out[-1] in ("Ctrl", "Shift"):
            out[-1] += "+" + (k.upper() if len(k) == 1 else k)
        else:
            out.append(k)
    return tuple(out)


class Press(Strict):
    app: App
    screen: Number
    keys: Annotated[tuple[Key, ...], BeforeValidator(joined), Field(min_length=1, max_length=40)]


class Check(Strict):
    app: App
    shows: Annotated[tuple[Annotated[str, StringConstraints(min_length=1, max_length=2000)], ...],
                     Field(min_length=1, max_length=10)]
    unsaved_is_fine: bool = False


# -- what is known about the windows of one task ------------------------------------------

class Screens:
    """Lives in memory only. After a restart DeskPilot no longer owns any window."""

    def __init__(self) -> None:
        self.count = 0
        self.windows: dict[str, dict[str, Any]] = {}      # app: hwnd and pid
        self.last: dict[str, dict[str, Any]] = {}         # app: the newest screen, unmasked
        self.shown: dict[str, dict[str, Any]] = {}        # app: the same as the agent saw it
        self.first: dict[str, list[str]] = {}             # app: every text on its first screen
        self.front: dict[str, Any] | None = None          # front.py: a window we did not open

    def add(self, app: str, body: dict[str, Any]) -> dict[str, Any]:
        self.count += 1
        s = {"screen": self.count, "app": app, "title": body["title"],
             "elements": body["elements"]}
        self.last[app] = s
        self.first.setdefault(app, texts(s))
        return s


def for_model(s: dict[str, Any], vault: Any) -> dict[str, Any]:
    """Without what is empty, and without positions and internal numbers. Values that only their
    place gives away, such as a PIN, are hidden here; the rest is masked with all other text."""
    s = on_screen.for_model(s, vault.known, lambda text: vault.placeholder("FIELD", text))
    return {**s, "elements": [{k: e[k] for k in SHOWN if e.get(k)} for e in s["elements"]]}


def plain(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def texts(s: dict[str, Any]) -> list[str]:
    return [s["title"], *(plain(t) for e in s["elements"] for t in (e["name"], e["value"]) if t)]


def look_of(s: dict[str, Any]) -> tuple:
    return s["title"], tuple(tuple(map(str, (e[k] for k in SHOWN))) for e in s["elements"])


def calm(s: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """Without the mark of the element that has the keyboard, if only one of the two screens has
    one: then the window was only behind another one in between. Inside a window the mark counts,
    because keys go where it is."""
    marked = ["focused" in e["state"] for e in s["elements"]]
    if any(marked) == any("focused" in e["state"] for e in other["elements"]):
        return s
    return {**s, "elements": [{**e, "state": [x for x in e["state"] if x != "focused"]}
                              for e in s["elements"]]}


def element(s: dict[str, Any], n: int) -> dict[str, Any] | None:
    return next((e for e in s["elements"] if e["n"] == n), None)


CUT_NAME, CUT_VALUE, CUT_LIST = 300, 4000, 250    # where the driver cuts what it reads


def to_cover(s: dict[str, Any], known: frozenset[str]) -> list[list[int]] | None:
    """Places a film must not show: password fields and everything with a secret in it. None: no
    picture at all, because something on the screen could not be checked."""
    unlisted = s.get("unlisted", [])               # names that are drawn but not worth listing
    if max(len(s["elements"]), len(unlisted)) >= CUT_LIST or has_secret(s["title"], known):
        return None
    all_ = [*s["elements"], *unlisted]
    try:
        placed = on_screen.by_place(s, known)
    except Unclassifiable:
        return None
    hide = [e["rect"] for e in all_ if "password" in e["state"]
            or len(e["name"]) >= CUT_NAME or len(e["value"]) >= CUT_VALUE
            or e in placed or on_screen.alone(e, known)]
    return [list(r) for r in dict.fromkeys(tuple(r) for r in hide)]


# -- when a person must be asked ----------------------------------------------------------

def cautions(a: Any, ctx: Context) -> tuple[str, ...]:
    s = ctx.screens.last.get(a.app)
    if s is None or s["screen"] != a.screen:
        return ()                                  # the check before sending refuses it
    risky_text = any(RISKY.search(t) for e in s["elements"] if e["role"] == "Text"
                     for t in (e["name"],)) or RISKY.search(s["title"]) is not None
    if isinstance(a, Press):
        if a.app == "explorer" and {"Enter", "Delete"} & set(a.keys):
            return ("OPENS_OR_DELETES_A_FILE",)
        risky = any(RISKY.search(e["name"]) or risky_text and AGREES.match(e["name"])
                    for e in s["elements"] if e["role"] == "Button")
        return ("MAY_NOT_BE_UNDONE",) if risky and {"Enter", "Space"} & set(a.keys) else ()
    e = element(s, a.element)
    if e is None or isinstance(a, TypeText):
        return ()
    if e["role"] in PRESSABLE:
        if not e["name"].strip():
            return ("NO_NAME",)
        if RISKY.search(e["name"]) or risky_text and AGREES.match(e["name"]):
            return ("MAY_NOT_BE_UNDONE",)
    if a.app == "explorer" and a.double and e["role"] == "ListItem" and not is_folder(s, e):
        return ("OPENS_OR_DELETES_A_FILE",)        # it could be a program
    return ()


def is_folder(s: dict[str, Any], e: dict[str, Any]) -> bool:
    after = s["elements"][s["elements"].index(e) + 1:][:6]
    for x in after:
        if x["role"] == "ListItem":
            return False
        if x["auto"] == "System.ItemTypeText":
            return x["value"] == "File folder"
    return False


# -- the window in which an application asks for a file ---------------------------------------

TEXT_FILES = (".txt", ".csv", ".md", ".log")
FILE_NAME = {"FileNameControlHost", "1001", "1148"}   # its field in every language of Windows
SAVE_OR_OPEN = "1"                                # and its button


def file_field(s: dict[str, Any]) -> dict[str, Any] | None:
    found = [e for e in s["elements"] if e["role"] in ("Edit", "ComboBox") and (
        e["auto"] in FILE_NAME or e["name"].lower().startswith("file name"))]
    return next((e for e in found if e["role"] == "Edit"), found[0] if found else None)


def may_use_file(name: str, folders: list[str]) -> bool:
    """Only a full path of a text file inside the user's folders. Otherwise an application would
    open or save what the file tools may not, such as DeskPilot's own settings."""
    if re.search(r'["%*?<>|]|[ .]$|:.*:|[\\/]{2}', name) or not name.lower().endswith(TEXT_FILES):
        return False
    p = Path(name)
    return p.is_absolute() and any(p.resolve().is_relative_to(Path(f).resolve()) for f in folders)


def file_dialog(a: Any, s: dict[str, Any], ctx: Context) -> str | None:
    if a.app == "explorer" or (field := file_field(s)) is None:
        return None
    e = element(s, a.element) if hasattr(a, "element") else None
    if isinstance(a, TypeText):
        ours = e is not None and (e["auto"] in FILE_NAME or e["name"] == field["name"])
        name = a.text if a.replace else e["value"] + a.text if e else ""
        return "FULL_PATH_IN_YOUR_FOLDERS_ONLY" if ours and not may_use_file(
            name, ctx.folders) else None
    uses = {"Enter", "Space"} & set(a.keys) if isinstance(a, Press) else e is not None and (
        e["auto"] == SAVE_OR_OPEN and e["role"] in PRESSABLE
        or a.double and e["role"] not in FIELDS)
    return "FULL_PATH_IN_YOUR_FOLDERS_ONLY" if uses and not may_use_file(
        field["value"], ctx.folders) else None


# -- checks before sending ----------------------------------------------------------------

def screen_request(ctx: Context, app: str) -> dict[str, Any]:
    return {"driver": "desktop_screen", **ctx.screens.windows[app], "timeout": 10.0}


def read_screen(ctx: Context, reader: Reader, app: str) -> dict[str, Any] | None:
    if app not in ctx.screens.windows:
        return None
    r = reader(screen_request(ctx, app))
    return r["body"] if r["outcome"] == "RESPONDED" else None


def still_the_same(a: Any, ctx: Context, reader: Reader) -> str | None:
    s = ctx.screens.last.get(a.app)
    if s is None or a.app not in ctx.screens.windows:
        return "OPEN_THE_APP_FIRST"
    if s["screen"] != a.screen:
        return "OLD_SCREEN"
    n = getattr(a, "element", None)
    e = element(s, n) if n else None
    if n and e is None:
        return "NO_SUCH_ELEMENT"
    if e:
        if "disabled" in e["state"]:
            return "ELEMENT_IS_DISABLED"
        if isinstance(a, TypeText):
            if "password" in e["state"]:
                return "PASSWORD_FIELD"
            if e["role"] not in FIELDS:
                return "NOT_A_TEXT_FIELD"
            if a.app == "explorer" and e["name"] == "Address Bar":
                return "ADDRESS_BAR"               # it can start programs
    now = read_screen(ctx, reader, a.app)
    if now is None:
        return "WINDOW_IS_GONE"
    if refused := file_dialog(a, s, ctx) or file_dialog(a, now, ctx):
        return refused
    s, now = calm(s, now), calm(now, s)
    e = element(s, n) if n else None
    if look_of(now) == look_of(s):
        return None
    if cautions(a, ctx) or e is None or now["title"] != s["title"]:
        return "SCREEN_CHANGED"
    same = [x for x in now["elements"] if x["id"] == e["id"]]
    return None if same and all(same[0][k] == e[k] for k in ("role", "name", "value", "state",
                                                             "rect")) else "SCREEN_CHANGED"


# -- requests and independent checks --------------------------------------------------------

def target(a: Any, ctx: Context) -> dict[str, Any]:
    e = element(ctx.screens.last[a.app], a.element)
    return {**ctx.screens.windows[a.app], "role": e["role"], "name": e["name"],
            "auto": e["auto"], "rect": e["rect"]}


def open_request(a: Open, ctx: Context) -> dict[str, Any]:
    known = ctx.profile["apps"][a.app]
    return {"driver": "desktop_open", "start": known["start"], "programs": known["programs"],
            "class": known.get("class", ""), "path": a.path, "timeout": 28.0}


def open_check(a: Open, ctx: Context, reader: Reader) -> str | None:
    known = ctx.profile["apps"].get(a.app)
    if known is None:
        return "APP_NOT_ALLOWED"
    if a.path and "opens" not in known:
        return "APP_TAKES_NO_PATH"
    if a.path and known["opens"] == "file" and not a.path.lower().endswith(TEXT_FILES):
        return "NOT_A_TEXT_FILE"
    return None


def open_back(a: Open, ctx: Context, oid, reader: Reader, body) -> Finding:
    if isinstance(body, dict) and "hwnd" in body:
        ctx.screens.windows[a.app] = {"hwnd": body["hwnd"], "pid": body["pid"]}
        ctx.screens.first.pop(a.app, None)
    s = read_screen(ctx, reader, a.app) if body else None
    if s is None:
        return Finding(False, detail="NO_NEW_WINDOW")
    return Finding(True, [{"open": s["program"] in ctx.profile["apps"][a.app]["programs"]}],
                   authoritative=False)


def changed_back(a: Any, ctx: Context, oid, reader: Reader, body) -> Finding:
    """Grade B proves only this: right after it, the application itself looked different."""
    now, before = read_screen(ctx, reader, a.app), ctx.screens.last[a.app]
    if now is None:                                # closing the window is a visible effect too
        gone = reader({"driver": "desktop_exists", **ctx.screens.windows[a.app]})
        if gone["outcome"] == "RESPONDED" and gone["body"]["exists"] is False:
            return Finding(True, [{"changed": True}], authoritative=False, detail="WINDOW_CLOSED")
        return Finding(False, detail="SCREEN_NOT_READ")
    if isinstance(a, Press):                       # to come to the front is no effect of the keys
        now, before = calm(now, before), calm(before, now)
    different = look_of(now) != look_of(before)
    return Finding(True, [{"changed": different}], authoritative=False,
                   detail="" if different else "NOTHING_CHANGED")


def typed(a: TypeText, old: str) -> str:
    """The keys to send. With new_line, DeskPilot works out whether a line break is needed: a model
    cannot see the end of a field well, and an extra empty line is a wrong result."""
    text, old = plain(a.text), plain(old)
    if not a.new_line or a.replace:
        return text
    text = text.lstrip("\n")
    return "\n" + text if old and not old.endswith("\n") else text


def typed_back(a: TypeText, ctx: Context, oid, reader: Reader, body) -> Finding:
    now, before = read_screen(ctx, reader, a.app), ctx.screens.last[a.app]
    if now is None:
        return Finding(False, detail="SCREEN_NOT_READ")
    e = element(before, a.element)
    found = [x for x in now["elements"] if x["id"] == e["id"]]
    if not found:
        return Finding(False, detail="FIELD_IS_GONE")
    have, old, want = plain(found[0]["value"]), plain(e["value"]), typed(a, e["value"])
    right = have == (want if a.replace else old + want) or (
        not a.replace and not a.new_line and have == old.rstrip("\n") + want)
    # The same line can stand there from before. That is no proof that it was added now.
    return Finding(True, [{"text": a.text if right else have if have != a.text else None}],
                   authoritative=False,
                   detail="" if right else "NOTHING_CHANGED" if have == old else "OTHER_TEXT")


def look_back(a: Look, ctx: Context, oid, reader: Reader, body) -> Finding:
    if body is None:
        return Finding(True, [], detail="RESULT_LOST")
    now = read_screen(ctx, reader, a.app)
    if now is None:
        return Finding(False, detail="SCREEN_NOT_READ")
    return Finding(True, [{"same": look_of(now) == look_of(body)}], authoritative=False)


def check_back(a: Check, ctx: Context, oid, reader: Reader, body) -> Finding:
    now = read_screen(ctx, reader, a.app)
    if now is None:
        return Finding(False, detail="SCREEN_NOT_READ")
    def count(t: str, where: list[str]) -> int:
        t = plain(t).strip()                       # 5 is not shown by 15 or 5.2
        whole = (r"(?<!\d)(?<!\d[.,])" if t[:1].isdigit() else "") + re.escape(t) \
            + (r"(?!\d|[.,]\d)" if t[-1:].isdigit() else "")
        return sum(len(re.findall(whole, h)) for h in where)
    if now["title"].startswith("*") and not a.unsaved_is_fine:      # how Notepad marks it
        return Finding(True, [{"shows": False}], detail="CHANGES_ARE_NOT_SAVED")
    here, first = texts(now), ctx.screens.first.get(a.app, [])
    if not all(count(t, here) for t in a.shows):
        return Finding(True, [{"shows": False}], detail="NOT_SHOWN")
    if all(count(t, here) <= count(t, first) for t in a.shows):    # a calculator has a button 7
        return Finding(True, [{"shows": False}], detail="WAS_THERE_BEFORE")
    return Finding(True, [{"shows": True}])


def app_is_open(a: Any, ctx: Context, reader: Reader) -> str | None:
    return None if a.app in ctx.screens.windows else "OPEN_THE_APP_FIRST"


def show(a: Any, ctx: Context) -> dict[str, Any]:
    """What a person is asked about: names from the screen instead of numbers."""
    s = ctx.screens.last.get(a.app)
    out = {"window": s["title"] if s else a.app}
    if e := element(s, a.element) if s and hasattr(a, "element") else None:
        out["element"] = e["name"] or f"a {e['role']} without a name"
    if isinstance(a, Press):
        out["keys"] = " ".join(a.keys)
    if isinstance(a, TypeText):
        out["text"] = a.text
    return out


def register(registry: Any, apps: dict[str, dict[str, Any]] | None = None) -> None:
    from ..contract.models import Route
    registry.register("desktop", {"kind": "local"}, "1", {Route.UI_AUTOMATION: {
        "status": "CONFIRMED", "best_grade": "B", "detail": {
            "apps": allowed({**APPS, **(apps or {})}), "timeout_ms": 10_000, "settle_ms": 1000,
            "search_reliable": True}}})


def desktop_tools() -> list[Tool]:
    def tool(name, args, kind, request, effect, back, check, undo, **kw):
        return Tool(f"desktop.{name}", "1", "desktop", kind, "window", args,
                    lambda a: a.model_dump(mode="json"), "TASK",
                    Risk.LOW if kind == "READ" else Risk.MEDIUM, "B", undo, "desktop",
                    request=request, effect=effect, read_back=back, precheck=check,
                    max_grade="B", show=show, **kw)
    changed = lambda a: {"changed": True}
    return [
        tool("open", Open, "UPDATE", open_request, lambda a: {"open": True}, open_back,
             open_check, "The window can be closed", paths=lambda a: [a.path] if a.path else []),
        tool("look", Look, "READ", lambda a, c: screen_request(c, a.app),
             lambda a: {"same": True}, look_back, app_is_open, "Nothing is changed"),
        tool("click", Click, "UPDATE", lambda a, c: {
            "driver": "desktop_click", **target(a, c), "double": a.double, "timeout": 15.0},
             changed, changed_back, still_the_same, "It depends on the button",
             cautions=cautions),
        tool("type", TypeText, "UPDATE", lambda a, c: {
            "driver": "desktop_type", **target(a, c), "text": typed(
                a, element(c.screens.last[a.app], a.element)["value"]),
            "replace": a.replace, "timeout": 15.0 + 0.08 * len(a.text)},
             lambda a: {"text": a.text}, typed_back, still_the_same,
             "The text can be removed again", cautions=cautions),
        tool("press", Press, "UPDATE", lambda a, c: {
            "driver": "desktop_press", **c.screens.windows[a.app], "keys": list(a.keys),
            "timeout": 20.0}, changed, changed_back, still_the_same, "It depends on the key",
             cautions=cautions),
        tool("check", Check, "READ", lambda a, c: screen_request(c, a.app),
             lambda a: {"shows": True}, check_back, app_is_open, "Nothing is changed"),
    ]
