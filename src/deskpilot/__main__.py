"""Start DeskPilot: `python -m deskpilot`. The supervisor runs here and starts everything else.

Settings are in config.json in DeskPilot's own folder. They hold no key: keys are in Windows
Credential Manager. `python -m deskpilot.setup` asks for both.
"""

import sys
import traceback
from pathlib import Path

from .config import home, settings

DESKTOP = Path(__file__).parents[2] / "desktop"       # the installer keeps the same layout
LIBRARY = Path(__file__).parent / "shell" / "bin"     # tools/get_webview.py
RUNNING = "DeskPilotRunning"                          # the installer looks for this name


def shell_command() -> list[str]:
    exe = sys.executable
    if sys.platform == "win32":
        from .supervisor.windows_job import interpreter
        exe = interpreter()[0]
    return [exe, "-X", "utf8", "-m", "deskpilot.shell.main"]


def ready() -> bool:
    return (DESKTOP / "dist" / "panel.html").exists() and (
        sys.platform != "win32" or (LIBRARY / "WebView2Loader.dll").exists())


def only_one(data: Path):
    """Two copies would share one log and one Stop. The lock ends with this process."""
    f = open(data / "running.lock", "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("DeskPilot is already running") from None
    if sys.platform == "win32":
        import win32event
        return f, win32event.CreateMutex(None, False, RUNNING)
    return f


def main() -> int:
    folder = home()
    data = folder / "data"
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    held = only_one(data)                         # noqa: F841 - open until this process ends
    config, shell = settings(folder), shell_command()
    if not ready():
        raise SystemExit("The panel is not built. Run python tools/get_webview.py, and in desktop: "
                         "npm ci, then npm run build")
    if sys.platform == "win32":
        from .supervisor.windows import WindowsSupervisor
        return WindowsSupervisor(data, "deskpilot.core.main",
                                 {"data": str(data), "config": config},
                                 stderr=data / "stderr.log", panel=shell).run()
    from .core.main import Program
    from .supervisor.supervisor import Supervisor
    return Supervisor(data, lambda sup: Program(sup, data, config).run(), panel=shell).run()


def tell(text: str) -> None:
    import win32api
    win32api.MessageBox(0, text, "DeskPilot", 0x40)


def start() -> int:
    """From the Start menu there is no console, so a reason not to start is shown in a window."""
    if sys.stderr is not None:
        return main()
    data = home() / "data"
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(data / "stderr.log", "a", encoding="utf-8", buffering=1) as sys.stderr:
        try:
            code = main()
            if code:
                tell("DeskPilot has closed, because its window could not stay open. The reason may "
                     f"be in {data / 'stderr.log'}")
            return code
        except SystemExit as why:
            tell(str(why))
        except Exception:
            traceback.print_exc()
            tell(f"DeskPilot could not start. The reason is in {data / 'stderr.log'}")
    return 1


if __name__ == "__main__":
    sys.exit(start())
