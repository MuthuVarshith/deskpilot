"""The supervisor for Windows. Same rules as supervisor.py, with Job Objects and named pipes.

Started with one line of JSON on standard input:
{"data": folder, "core_module": name, "core_config": {...}, "test_drivers": false}
"""

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any

import win32con
import win32event
import win32gui
import win32process

from ..core.ipc import framing
from ..core.ipc import pipe_windows as pw
from ..core.ipc.auth import AuthError, Role, new_key, server_side
from ..workers.main import SAFE_NAME
from .control import Control
from .windows_job import Job, ended, interpreter

MODULES = ("deskpilot.agent_host.main", "deskpilot.model_gateway.main")
START_LIMIT = 30.0
STOP_KEYS = win32con.MOD_CONTROL | win32con.MOD_ALT | 0x4000      # 0x4000: not while held


def stop_event_name(supervisor_pid: int) -> str:
    return rf"Local\deskpilot-stop-{supervisor_pid}"


def request_stop(supervisor_pid: int) -> None:
    h = win32event.OpenEvent(win32event.EVENT_MODIFY_STATE, False,
                             stop_event_name(supervisor_pid))
    win32event.SetEvent(h)
    h.Close()


class WindowsSupervisor:
    def __init__(self, data_dir: Path, core_module: str, core_config: dict[str, Any],
                 test_drivers: bool = False, stderr: Path | None = None,
                 panel: list[str] | None = None):
        self.panel = panel
        self.dir, self.core_module, self.core_config = data_dir, core_module, core_config
        self.test_drivers, self.stderr = test_drivers, stderr
        self.workers: dict[int, tuple[Any, Job]] = {}
        self.others: list[tuple[Any, Job]] = []
        self.shell: tuple[Any, Job] | None = None

    def python(self, module: str) -> list[str]:
        return [interpreter()[0], "-X", "utf8", "-m", module]

    def run(self) -> int:
        """Blocks until the core exits. Returns the core's exit code."""
        self.control = Control(self.dir / "control.bin", writable=True)
        self.control.new_launch()
        self.outer = Job()                    # ends everything if this process dies
        stop = win32event.CreateEvent(
            pw.security_attributes(win32event.EVENT_ALL_ACCESS), False, False,
            stop_event_name(os.getpid()))
        self.stop_address = pw.new_name()
        threading.Thread(target=self.stop_door, args=(stop,), daemon=True).start()
        self.shortcut = None
        if self.panel:                            # the test lab must not take the user's keys
            tried = threading.Event()
            threading.Thread(target=self.watch_shortcut, args=(stop, tried), daemon=True).start()
            tried.wait(5)
        name, key = pw.new_name(), new_key()
        pipe = pw.create(name)
        core_job = Job()
        core, core_pid = core_job.start(self.python(self.core_module), self.outer,
                                 {"supervisor": name, "supervisor_key": key.hex(),
                                  **self.core_config}, self.stderr)
        arrived, inbox = win32event.CreateEvent(None, False, False, None), queue.SimpleQueue()

        def reader():
            """Only passes messages on, so Stop never waits behind one."""
            try:
                pw.accept(pipe, START_LIMIT)
                if pw.client_pid(pipe) != core_pid:
                    raise AuthError("not the core this supervisor started")
                pipe.settimeout(START_LIMIT)
                server_side(pipe, {Role.CORE: key})
                pipe.settimeout(None)
                while True:
                    inbox.put(framing.recv(pipe))
                    win32event.SetEvent(arrived)
            except Exception:                 # closed, or never proved itself
                inbox.put(None)
                win32event.SetEvent(arrived)

        threading.Thread(target=reader, daemon=True).start()
        try:
            while True:
                which = win32event.WaitForMultipleObjects([stop, core, arrived], False,
                                                          win32event.INFINITE)
                if which == win32event.WAIT_OBJECT_0:
                    self.stop(pipe)
                elif which == win32event.WAIT_OBJECT_0 + 1:
                    return win32process.GetExitCodeProcess(core)
                while not inbox.empty():
                    msg = inbox.get()
                    if msg is None:           # no trusted core any more
                        if not ended(core, 2000):
                            return 1
                        break
                    self.handle(pipe, msg)
        finally:
            self.outer.end()
            for process, _ in [*self.workers.values(), *self.others, (core, core_job)]:
                ended(process, 2000)              # their files are closed when this returns

    def stop_door(self, stop) -> None:
        """To connect is to press Stop. It works while the core is busy or frozen."""
        door = pw.create(self.stop_address, node=True)
        while True:
            try:
                pw.accept(door)
            except pw.pywintypes.error:
                pass                              # it left at once, which still means Stop
            win32event.SetEvent(stop)
            pw.disconnect(door)

    def watch_shortcut(self, stop, tried: threading.Event) -> None:
        """Here and not in the shell, so it works when the panel is frozen or gone."""
        try:
            win32gui.RegisterHotKey(None, 1, STOP_KEYS, win32con.VK_BACK)
            self.shortcut = "Ctrl+Alt+Backspace"
        except pw.pywintypes.error:
            return                                # another program has it; the panel shows none
        finally:
            tried.set()
        while win32gui.GetMessage(None, 0, 0)[0] > 0:
            win32event.SetEvent(stop)

    def reply(self, pipe, msg: dict[str, Any]) -> None:
        try:
            framing.send(pipe, msg)
        except (framing.Closed, OSError):
            pass

    def handle(self, pipe, msg: dict[str, Any]) -> None:
        match msg.get("cmd"):
            case "start_worker" if SAFE_NAME.match(msg.get("kind", "")):
                job = Job()
                process, pid = job.start(self.python("deskpilot.workers.entry_windows"),
                                         self.outer, {
                    "pipe": msg["pipe"], "key": msg["key"], "kind": msg["kind"],
                    "control": str(self.dir / "control.bin"),
                    "test_drivers": self.test_drivers}, self.stderr)
                self.workers[pid] = (process, job)
                self.reply(pipe, {"reply": "started", "worker": pid})
            case "end_worker":
                found = self.workers.pop(msg.get("worker"), None)
                self.reply(pipe, {"reply": "ended", "how": self.end(*found) if found else "GONE"})
            case "start_process" if msg.get("module") in MODULES:
                job = Job()
                process, pid = job.start(self.python(msg["module"]), self.outer, msg["config"],
                                   self.stderr)
                self.others.append((process, job))
                self.reply(pipe, {"reply": "started", "pid": pid})
            case "start_shell" if self.panel:
                if self.shell:
                    self.others.remove(self.shell)
                    self.end(*self.shell)
                job = Job()
                process, pid = job.start(self.panel, self.outer, msg["config"], self.stderr)
                self.shell = (process, job)
                self.others.append(self.shell)
                self.reply(pipe, {"reply": "started", "pid": pid})
            case "shell_alive":
                self.reply(pipe, {"reply": "shell", "alive": bool(
                    self.shell and not ended(self.shell[0], 0))})
            case "stop_door":
                self.reply(pipe, {"reply": "door", "address": self.stop_address,
                                  "shortcut": self.shortcut})
            case "clear_stop":
                self.control.clear()
                self.reply(pipe, {"reply": "cleared"})
            case _:
                self.reply(pipe, {"reply": "refused"})

    @staticmethod
    def end(process, job: Job) -> str:
        gone = ended(process, 0)
        job.end()
        ended(process, 2000)
        job.close()
        return "STOPPED" if gone else "ENDED"

    def stop(self, pipe) -> None:
        received = time.monotonic()
        number = self.control.stop()                # nothing new can be sent from here
        blocked = time.monotonic()
        for _, job in self.workers.values():
            job.end()                               # all at once, then wait for each
        result = {pid: self.end(*w) for pid, w in self.workers.items()}
        self.workers.clear()
        report = {"event": "stop", "number": number, "received": received, "blocked": blocked,
                  "ended": time.monotonic(), "workers": {str(k): "ENDED" for k in result}}
        with open(self.dir / "stop.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(report) + "\n")
        self.reply(pipe, report)


def main() -> None:
    cfg = json.loads(sys.stdin.readline())
    sys.exit(WindowsSupervisor(
        Path(cfg["data"]), cfg["core_module"], cfg["core_config"],
        cfg.get("test_drivers", False),
        Path(cfg["stderr"]) if cfg.get("stderr") else None, cfg.get("panel")).run())


if __name__ == "__main__":
    main()
