"""The core's side of the worker channels. Workers are started and ended by the supervisor."""

import socket
import sys
import time
from pathlib import Path
from typing import Any

from ...supervisor.control import Control
from ..ipc import framing

WORKER_START = 20.0


class SupervisorLost(Exception):
    pass


class WorkerNotStarted(Exception):
    pass


def supervisor_channel(cfg: dict[str, Any]):
    """Windows: the core's private channel to the supervisor that started it."""
    from ..ipc import pipe_windows as pw
    from ..ipc.auth import Client, Role
    sock = pw.connect(cfg["supervisor"])
    Client(sock, Role.CORE, bytes.fromhex(cfg["supervisor_key"]))
    return sock


class WorkerPool:
    def __init__(self, sup: socket.socket, control_path: Path):
        self.sup = sup
        self.control = Control(control_path)
        self.workers: dict[str, tuple[int, socket.socket]] = {}
        self.stops: list[dict[str, Any]] = []
        self.terminated: list[dict[str, Any]] = []

    def _ask(self, msg: dict[str, Any]) -> tuple[dict[str, Any], int | None]:
        try:
            framing.send(self.sup, msg)
            while True:
                reply, fd = framing.recv_with_fd(self.sup)
                if reply.get("event") == "stop":
                    self.stops.append(reply)
                    continue
                return reply, fd
        except (framing.Closed, OSError) as exc:
            raise SupervisorLost from exc

    def poll_stops(self) -> list[dict[str, Any]]:
        try:
            while framing.readable(self.sup):
                self.stops.append(framing.recv_with_fd(self.sup)[0])
        except (framing.Closed, OSError) as exc:
            raise SupervisorLost from exc
        out, self.stops = self.stops, []
        return out

    def clear_stop(self) -> None:
        self._ask({"cmd": "clear_stop"})

    def start_process(self, module: str, config: dict[str, Any]) -> int:
        """Secrets travel through the child's standard input, never its command line."""
        return self._ask({"cmd": "start_process", "module": module, "config": config})[0]["pid"]

    def start_shell(self, config: dict[str, Any]) -> int | None:
        """The button and panel. The supervisor knows the program; the core cannot choose one.
        An earlier one is ended first, so there is never a second button."""
        return self._ask({"cmd": "start_shell", "config": config})[0].get("pid")

    def shell_alive(self) -> bool:
        return self._ask({"cmd": "shell_alive"})[0].get("alive") is True

    def stop_door(self) -> dict[str, Any]:
        """Where the shell presses Stop, and the shortcut that is in force, if any."""
        r = self._ask({"cmd": "stop_door"})[0]
        return {"stop": r["address"], "shortcut": r["shortcut"]}

    def _worker(self, kind: str) -> tuple[int, socket.socket]:
        if kind not in self.workers and sys.platform == "win32":
            self.workers[kind] = self._windows_worker(kind)
        if kind not in self.workers:
            reply, fd = self._ask({"cmd": "start_worker", "kind": kind})
            if fd is None:
                raise SupervisorLost
            self.workers[kind] = (reply["worker"], socket.socket(fileno=fd))
        return self.workers[kind]

    def _windows_worker(self, kind: str) -> tuple[int, Any]:
        """The core makes a private pipe, and the supervisor gives its name and key to the worker."""
        from ..ipc import pipe_windows as pw
        from ..ipc.auth import AuthError, Role, new_key, server_side
        name, key, stop = pw.new_name(), new_key(), self.control.stop_number
        pipe = pw.create(name)
        reply, _ = self._ask({"cmd": "start_worker", "kind": kind, "pipe": name,
                              "key": key.hex()})
        if reply.get("reply") != "started":
            raise SupervisorLost
        limit = time.monotonic() + WORKER_START
        try:
            while True:
                try:
                    pw.accept(pipe, 0.1)
                    break
                except TimeoutError:              # a new Stop may have ended it already
                    if self.control.stop_number != stop or time.monotonic() > limit:
                        raise
            if pw.client_pid(pipe) != reply["worker"]:
                raise AuthError("not the worker the supervisor started")
            pipe.settimeout(WORKER_START)
            server_side(pipe, {Role.WORKER: key})
        except (OSError, framing.Closed, framing.BadMessage, AuthError) as exc:
            pipe.close()
            self._ask({"cmd": "end_worker", "worker": reply["worker"]})
            raise WorkerNotStarted from exc
        return reply["worker"], pipe

    def call(self, kind: str, req: dict[str, Any], timeout: float) -> dict[str, Any]:
        """One request to one worker. A worker that does not answer in time is ended."""
        for attempt in (1, 2):
            try:
                pid, sock = self._worker(kind)
            except WorkerNotStarted:
                if attempt == 1:                    # nothing was sent, so trying again is safe
                    continue
                return {"outcome": "NOT_SENT", "detail_code": "NO_WORKER"}
            sock.settimeout(timeout)
            try:
                framing.send(sock, {**req, "id": time.monotonic_ns()})
                break
            except (framing.Closed, OSError):
                self.drop(kind, "DIED_IDLE")        # it never received this request
                if attempt == 2:
                    return {"outcome": "NOT_SENT", "detail_code": "NO_WORKER"}
        try:
            return framing.recv(sock)
        except TimeoutError:
            self.drop(kind, "TIMEOUT", end=True)
            return {"outcome": "UNKNOWN", "detail_code": "WORKER_TIMEOUT"}
        except (framing.Closed, framing.BadMessage, OSError):
            self.drop(kind, "DIED", end=True)
            return {"outcome": "UNKNOWN", "detail_code": "WORKER_DIED"}

    def drop(self, kind: str, reason: str, end: bool = False) -> None:
        pid, sock = self.workers.pop(kind)
        sock.close()
        how = self._ask({"cmd": "end_worker", "worker": pid})[0].get("how") if end else "GONE"
        self.terminated.append({"kind": kind, "reason": reason, "how": how or "GONE"})
