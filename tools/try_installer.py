"""Windows test machine only: install DeskPilot from its installer, use it, and remove it.

    python tools/try_installer.py build/DeskPilot-Setup-0.1.0.exe

The installed program is started from its Start menu entries, as a person does, with no Python
setting and only Windows' own folder on PATH. It has no test switch: this program presses the
buttons through Microsoft UI Automation. The key is invented. The one that runs this must have no
DeskPilot of their own, so it refuses when it finds one.
"""

import contextlib
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

import comtypes.client
import psutil
import pywintypes
import win32con
import win32console
import win32event
import win32file
import win32gui
import win32process

from deskpilot.__main__ import settings
from deskpilot.model_gateway import keys
from deskpilot.setup import documents

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

LOCAL = Path(os.environ["LOCALAPPDATA"])
APP, DATA = LOCAL / "Programs/DeskPilot", LOCAL / "DeskPilot"
MENU = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/DeskPilot"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\DeskPilot_is1"
KEY = "nvapi-Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u"          # invented
QUIET = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
# Run by the installed Python: every module loads, and the installed Edge opens.
PARTS = """
import importlib, pkgutil, sys, deskpilot
found = [m.name for m in pkgutil.walk_packages(deskpilot.__path__, "deskpilot.")
         if m.name not in ("deskpilot.supervisor.supervisor", "deskpilot.supervisor.process_control")
         and "migrations" not in m.name]      # those two are only for Linux
for name in found: importlib.import_module(name)
from deskpilot.shell.window import webview
edge = webview().CoreWebView2Environment.GetAvailableBrowserVersionString()
print(sys.version.split()[0], len(found), "modules, Edge", edge, "from", sys.prefix, sys.path)
"""


def say(*what) -> None:
    print("--", *what, flush=True)


def until(f, limit: float, what: str):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if r := f():
            return r
        time.sleep(0.1)
    raise AssertionError(f"waited {limit} seconds for {what}")


# -- installing ---------------------------------------------------------------------


def without_admin(args: list[str], limit: int = 400) -> int:
    """Windows' own "normal user" level: the administrator group of this machine is switched off."""
    api, level, token = ctypes.WinDLL("advapi32"), ctypes.c_void_p(), ctypes.c_void_p()
    assert api.SaferCreateLevel(2, 0x20000, 1, ctypes.byref(level), None)
    assert api.SaferComputeTokenFromLevel(level, None, ctypes.byref(token), 0, None)
    process, thread, _, _ = win32process.CreateProcessAsUser(
        pywintypes.HANDLE(token.value), None, subprocess.list2cmdline(args), None, None, False, 0,
        None, None, win32process.STARTUPINFO())
    thread.Close()
    assert win32event.WaitForSingleObject(process, limit * 1000) == win32event.WAIT_OBJECT_0
    return win32process.GetExitCodeProcess(process)


def install(setup: str) -> int:
    begun = time.monotonic()
    log = Path(tempfile.mkdtemp()) / "setup.log"
    code = without_admin([setup, *QUIET, "/CURRENTUSER", f"/LOG={log}"])
    say(f"setup ended with {code} after {time.monotonic() - begun:.0f} seconds")
    if code:
        print(*log.read_text(errors="replace").splitlines()[-15:], sep="\n")
    return code


def registered() -> bool:
    try:
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL).Close()
        return True
    except FileNotFoundError:
        return False


def uninstall() -> None:
    subprocess.run([str(APP / "unins000.exe"), *QUIET], check=True, timeout=120)
    until(lambda: not APP.exists() and not MENU.exists() and not registered(), 90,
          f"the program to be gone; left: {list(APP.rglob('*'))[:20]}")


# -- the panel, as a person uses it ---------------------------------------------------


def family() -> list[psutil.Process]:
    found = []
    for p in psutil.process_iter(["exe"]):
        if (p.info["exe"] or "").lower() == str(APP / "python/pythonw.exe").lower():
            with contextlib.suppress(psutil.NoSuchProcess):    # it ended while it was looked at
                found += [p, *p.children(recursive=True)]
    return found


def windows(title: str, pids: set[int]) -> list[int]:
    found: list[int] = []

    def look(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) == title \
                and win32process.GetWindowThreadProcessId(h)[1] in pids:
            found.append(h)
    win32gui.EnumWindows(look, None)
    return found


class Panel:
    def __init__(self) -> None:
        begun = time.monotonic()
        os.startfile(MENU / "DeskPilot.lnk")
        # The window is shown only after the shell and the core have proved themselves to each other.
        self.window = until(lambda: windows("DeskPilot", {p.pid for p in family()}), 60,
                            "the window")[0]
        say(f"the window is there after {time.monotonic() - begun:.1f} seconds")
        self.uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
        self.uia.AutoSetFocus = False

    def all(self) -> list:
        found = self.uia.ElementFromHandle(self.window).FindAll(
            U.TreeScope_Descendants, self.uia.CreateTrueCondition())
        return [found.GetElement(i) for i in range(found.Length)]

    def texts(self) -> list[str]:
        try:
            return [t for e in self.all() if (t := e.CurrentName)]
        except comtypes.COMError:                 # it changed while it was read
            return []

    def find(self, kind: int, name: str):
        def look():
            try:
                return next((e for e in self.all() if e.CurrentControlType == kind
                             and e.CurrentIsEnabled and e.CurrentName == name), None)
            except comtypes.COMError:
                return None
        try:
            return until(look, 20, name)
        except AssertionError:
            say("the panel shows", self.texts())
            raise

    def press(self, name: str) -> None:
        button = self.find(U.UIA_ButtonControlTypeId, name)
        if way := button.GetCurrentPattern(U.UIA_InvokePatternId):
            way.QueryInterface(U.IUIAutomationInvokePattern).Invoke()
        else:                                     # a button that opens a part of the panel
            button.GetCurrentPattern(U.UIA_ExpandCollapsePatternId).QueryInterface(
                U.IUIAutomationExpandCollapsePattern).Expand()

    def ask(self, text: str) -> None:
        if "Make small" not in self.texts():     # it opens as the full window
            self.press("Open DeskPilot")
        self.find(U.UIA_EditControlTypeId, "What should DeskPilot do?").GetCurrentPattern(
            U.UIA_ValuePatternId).QueryInterface(U.IUIAutomationValuePattern).SetValue(text)
        self.press("Start")

    def reads(self, *any_of: str, limit: float = 90) -> str:
        return until(lambda: next((t for t in self.texts() for x in any_of if x in t), None),
                     limit, f"one of {any_of}; it shows {self.texts()}")

    def quit(self) -> None:
        everyone = family()
        full = "Make small" in self.texts()
        name = "Quit DeskPilot" if full else "Quit"
        if name not in self.texts():              # it opens by itself when no model is connected
            self.press("Settings" if full else "Details")
        self.press(name)
        left = psutil.wait_procs(everyone, 20)[1]
        assert not left, left
        say("it quit, and none of its", len(everyone), "processes is left")


def check_processes() -> None:
    everyone = family()
    names = sorted(p.name() for p in everyone)
    say("running:", names)
    assert names.count("pythonw.exe") == 1 and names.count("python.exe") >= 3
    assert names.count("msedgewebview2.exe") >= 3
    libraries = set()
    for p in everyone:
        assert Path(p.exe()).is_relative_to(APP) or p.name() in (
            "conhost.exe", "msedgewebview2.exe"), p.exe()        # those two are parts of Windows
        if p.name().startswith("python"):
            libraries |= {m.path.lower() for m in p.memory_maps()}
    ours = [x for x in libraries if "sqlite3.dll" in x or "\\python3" in x]
    say("Python and SQLite in use:", sorted(ours))
    assert ours and all(x.startswith(str(APP).lower()) for x in ours)
    assert not any("--no-sandbox" in c or "--remote-debugging" in c
                   for p in everyone for c in p.cmdline())
    say(f"memory of all processes: {sum(p.memory_full_info().uss for p in everyone) / 1e6:.0f} MB")


def check_second_start() -> None:
    """It says in a window that it is running already, and changes nothing."""
    before = {p.pid for p in family()}
    os.startfile(MENU / "DeskPilot.lnk")
    box = until(lambda: windows("DeskPilot", {p.pid for p in family()} - before), 30, "the notice")
    texts: list[str] = []
    win32gui.EnumChildWindows(box[0], lambda h, _: texts.append(win32gui.GetWindowText(h)), None)
    win32gui.PostMessage(box[0], win32con.WM_CLOSE, 0, 0)
    assert "DeskPilot is already running" in texts, texts
    until(lambda: {p.pid for p in family()} <= before, 10, "the second copy to end")


# -- "Set up DeskPilot", in its own console window --------------------------------------


def set_up() -> None:
    os.startfile(MENU / "Set up DeskPilot.lnk")
    program = until(lambda: next((p for p in psutil.process_iter(["exe", "cmdline"]) if
                                  "deskpilot.setup" in (p.info["cmdline"] or [])), None),
                    30, "the setup program")
    with contextlib.suppress(pywintypes.error):   # this program may have no console
        win32console.FreeConsole()

    def attached() -> bool:                       # it may have started, but not have its window yet
        with contextlib.suppress(pywintypes.error):
            win32console.AttachConsole(program.pid)
            return True
        return False
    until(attached, 20, "its console window")

    def console(name: str):
        return win32console.PyConsoleScreenBufferType(win32file.CreateFile(
            name, win32con.GENERIC_READ | win32con.GENERIC_WRITE,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE, None, win32con.OPEN_EXISTING,
            0, None))
    keyboard, screen = console("CONIN$"), console("CONOUT$")

    def shown() -> str:
        size = screen.GetConsoleScreenBufferInfo()
        width, last = size["Size"].X, size["CursorPosition"].Y
        return "\n".join(screen.ReadConsoleOutputCharacter(
            width, win32console.PyCOORDType(0, y)).rstrip() for y in range(last + 1))

    def write(text: str) -> None:
        for c in text:
            r = win32console.PyINPUT_RECORDType(win32console.KEY_EVENT)
            r.KeyDown, r.RepeatCount, r.Char = True, 1, c
            r.VirtualKeyCode = 13 if c == "\r" else 0
            keyboard.WriteConsoleInput([r])

    until(lambda: "Enter for nvidia" in shown(), 30, "the question for the service")
    write("\r")
    until(lambda: "(not shown)" in shown(), 30, "the question for the key")
    write("no key\r")                             # a mistake, then the key
    until(lambda: shown().count("(not shown)") == 2, 10, "the question again")
    write(KEY + "\r")
    until(lambda: "or Enter for nvidia/" in shown(), 60, "the question for the model")
    write("\r")
    until(lambda: "(y/n)" in shown() or "Press Enter to close" in shown(), 150, "the end")
    if "(y/n)" in shown():
        write("n\r")
        until(lambda: "Press Enter to close" in shown(), 20, "the end")
    text = shown()
    write("\r")
    program.wait(15)
    win32console.FreeConsole()
    print(text, flush=True)
    assert KEY not in text and "The key is saved." in text and "Saved: nvidia/" in text and "does not look like a key" in text


def check_set_up() -> None:
    config = settings(DATA)
    say("settings:", config)
    assert keys.read("nvidia") == KEY
    assert config["provider"] == "nvidia" and config["allowed_providers"] == ["nvidia"]
    assert config["folders"] == [str(documents() / "DeskPilot")]
    assert Path(config["folders"][0]).is_dir()


def key_in_files() -> list[Path]:
    return [f for f in DATA.rglob("*") if f.is_file() and f.name != "running.lock"
            and KEY.encode() in f.read_bytes()]


def main() -> None:
    setup = str(Path(sys.argv[1]).resolve())
    if APP.exists() or DATA.exists() or keys.store().get_password(keys.SERVICE, "nvidia"):
        sys.exit("DeskPilot is already on this computer. This test would change it.")
    for name in [n for n in os.environ if n.upper().startswith("PYTHON")]:
        del os.environ[name]
    os.environ["PATH"] = rf"{os.environ['SYSTEMROOT']}\System32;{os.environ['SYSTEMROOT']}"

    assert install(setup) == 0 and registered()
    say("Start menu:", sorted(p.stem for p in MENU.iterdir()))
    assert {"DeskPilot", "Set up DeskPilot"} <= {p.stem for p in MENU.iterdir()}
    say(f"size: {sum(f.stat().st_size for f in APP.rglob('*') if f.is_file()) / 1e6:.0f} MB")
    parts = subprocess.run([str(APP / "python/python.exe"), "-X", "utf8", "-c", PARTS],
                           capture_output=True, text=True, timeout=120)
    say("parts:", parts.stdout, parts.stderr)
    assert parts.returncode == 0

    panel = Panel()                               # before any setting exists
    time.sleep(5)
    check_processes()
    check_second_start()
    assert install(setup) != 0                    # refused while it runs
    panel.ask("Write hello into a file")
    say("without a model it says:", panel.reads("No AI model"))
    panel.quit()

    set_up()
    check_set_up()
    assert install(setup) == 0                    # an update
    check_set_up()

    panel = Panel()
    panel.ask("Write hello into a file")          # the invented key is refused by the service
    time.sleep(2)
    panel.press("Open DeskPilot")
    say("with an invented key it says:", panel.reads(
        "could not be done", "This failed", "Only partly done", "Not sure"))
    panel.quit()
    print((DATA / "data/stderr.log").read_text(errors="replace")[-3000:])
    assert not key_in_files()

    uninstall()
    check_set_up()
    assert (DATA / "data").is_dir()
    keys.store().delete_password(keys.SERVICE, "nvidia")
    say("installed, used, updated and removed; the user's data and key stayed")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        log = DATA / "data/stderr.log"
        print("stderr.log:", log.read_text(errors="replace")[-3000:] if log.exists() else "none")
        raise
