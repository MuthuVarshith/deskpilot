"""Starts first, owns Stop and every worker. Does not depend on the core or on asyncio."""

import json
import os
import selectors
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ..core.ipc import framing
from ..workers.main import SAFE_NAME, serve
from . import process_control as pc
from .control import Control

GRACE = 0.3
MODULES = ("deskpilot.agent_host.main", "deskpilot.model_gateway.main")
KEEP_ENV = ("PATH", "PYTHONPATH", "LANG", "SYSTEMROOT")    # no keys reach a child this way


class Supervisor:
    """`core_main(sock)` runs in a child. The core asks for everything else it needs."""

    def __init__(self, data_dir: Path, core_main: Callable[[socket.socket], None],
                 test_drivers: bool = False):
        self.dir = data_dir
        self.core_main = core_main
        self.test_drivers = test_drivers
        self.workers: dict[int, str] = {}
        self.processes: list[subprocess.Popen] = []

    def run(self) -> int:
        """Blocks until the core exits. Returns the core's exit code."""
        self.control = Control(self.dir / "control.bin", writable=True)
        self.control.new_launch()
        wake_r, wake_w = socket.socketpair()
        wake_r.setblocking(False)
        wake_w.setblocking(False)
        signal.set_wakeup_fd(wake_w.fileno())
        signal.signal(signal.SIGUSR1, lambda *_: None)      # Stop, in this Linux version
        signal.signal(signal.SIGCHLD, lambda *_: None)
        signal.signal(signal.SIGTERM, lambda *_: None)
        ours, theirs = socket.socketpair()

        def core():
            ours.close()
            self.core_main(theirs)

        core_pid = pc.start(core)
        theirs.close()
        sel = selectors.DefaultSelector()
        sel.register(wake_r, selectors.EVENT_READ, "signal")
        sel.register(ours, selectors.EVENT_READ, "core")
        code, quitting = None, False
        try:
            while code is None and not quitting:
                for key, _ in sel.select(1.0):
                    if key.data == "signal":
                        signals = wake_r.recv(64)
                        if signal.SIGUSR1 in signals:
                            self.stop(ours)
                        quitting = signal.SIGTERM in signals
                    else:
                        try:
                            self.handle(ours, framing.recv(ours))
                        except (framing.Closed, framing.BadMessage):
                            sel.unregister(ours)
                code = pc.poll(core_pid)
        finally:
            left = [core_pid] if code is None else []
            pc.end([*self.workers, *(p.pid for p in self.processes), *left], 0.1)
        return code if code is not None else 0

    def handle(self, core: socket.socket, msg: dict) -> None:
        match msg.get("cmd"):
            case "start_worker" if SAFE_NAME.match(msg.get("kind", "")):
                a, b = socket.socketpair()
                path = str(self.dir / "control.bin")

                def child():
                    a.close()
                    core.close()
                    serve(b, msg["kind"], path, self.test_drivers)

                pid = pc.start(child)
                b.close()
                self.workers[pid] = msg["kind"]
                framing.send(core, {"reply": "started", "worker": pid}, [a.fileno()])
                a.close()
            case "end_worker":
                pid = msg.get("worker")
                how = pc.end([pid], 0.02).get(pid) if self.workers.pop(pid, None) else "GONE"
                framing.send(core, {"reply": "ended", "how": how})
            case "start_process" if msg.get("module") in MODULES:
                child = subprocess.Popen(
                    [sys.executable, "-m", msg["module"]], stdin=subprocess.PIPE,
                    env={k: v for k, v in os.environ.items() if k in KEEP_ENV},
                    preexec_fn=pc.die_with_parent)
                child.stdin.write((json.dumps(msg["config"]) + "\n").encode())
                child.stdin.close()
                self.processes.append(child)
                framing.send(core, {"reply": "started", "pid": child.pid})
            case "clear_stop":
                self.control.clear()
                framing.send(core, {"reply": "cleared"})
            case _:
                framing.send(core, {"reply": "refused"})

    def stop(self, core: socket.socket) -> None:
        received = time.monotonic()
        number = self.control.stop()                # nothing new can be sent from here
        blocked = time.monotonic()
        result = pc.end(list(self.workers), GRACE)
        self.workers.clear()
        self.release_input()
        report = {"event": "stop", "number": number, "received": received,
                  "blocked": blocked, "ended": time.monotonic(),
                  "workers": {str(k): v for k, v in result.items()}}
        with open(self.dir / "stop.jsonl", "a") as f:
            f.write(json.dumps(report) + "\n")
        try:
            framing.send(core, report)
        except (framing.Closed, OSError):
            pass

    def release_input(self) -> None:
        """Windows: release every key and button DeskPilot pressed. No desktop driver yet."""


def request_stop(supervisor_pid: int) -> None:
    if sys.platform == "win32":
        from . import windows
        windows.request_stop(supervisor_pid)
    else:
        os.kill(supervisor_pid, signal.SIGUSR1)
