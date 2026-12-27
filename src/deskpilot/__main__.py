"""Start DeskPilot: `python -m deskpilot`. The supervisor runs here and starts everything else.

Settings are in config.json in DeskPilot's own folder. They hold no key: keys are in Windows
Credential Manager. `python -m deskpilot.setup` asks for both.
"""

import json
import os
import sys
import traceback
from pathlib import Path

DESKTOP = Path(__file__).parents[2] / "desktop"       # the installer keeps the same layout
RUNNING = "DeskPilotRunning"                          # the installer looks for this name
KNOWN = {"provider", "model", "allowed_providers", "local_only", "folders", "apps", "desktop_apps",
         "tool_servers", "web", "services"}


def home() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "DeskPilot"
    return Path.home() / ".local" / "share" / "deskpilot"


def settings(folder: Path) -> dict:
    path = folder / "config.json"
    found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if unknown := set(found) - KNOWN:
        raise SystemExit(f"{path}: unknown settings {sorted(unknown)}")
    if ("provider" in found) != ("model" in found):
        raise SystemExit(f"{path}: give both provider and model, or neither")
    from .model_gateway.addresses import BUILT_IN, BadAddress, check
    try:
        check(services := found.get("services", {}))
    except BadAddress as why:
        raise SystemExit(f"{path}: {why}") from None
    if found.get("provider", "nvidia") not in (*BUILT_IN, *services):
        raise SystemExit(f"{path}: the provider {found['provider']!r} is not known. For a service "
                         "of your own, add its address under \"services\"")
    return found


def shell_command() -> list[str]:
    exe = "electron.exe" if sys.platform == "win32" else "electron"
    return [str(DESKTOP / "node_modules" / "electron" / "dist" / exe), str(DESKTOP)]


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
    if not Path(shell[0]).exists() or not (DESKTOP / "dist" / "main.js").exists():
        raise SystemExit("The panel is not built. In desktop: npm ci, then npm run build")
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
                tell("DeskPilot has closed, because its button could not stay open. The reason may "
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
