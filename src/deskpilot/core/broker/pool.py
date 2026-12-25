"""The core's side of the worker channels. Workers are started and ended by the supervisor."""

import socket
import time
from pathlib import Path
from typing import Any

from ...supervisor.control import Control
from ..ipc import framing


class SupervisorLost(Exception):
    pass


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
        self.sup.setblocking(False)
        try:
            while self.sup.recv(1, socket.MSG_PEEK):
                self.sup.setblocking(True)
                msg, _ = framing.recv_with_fd(self.sup)
                self.stops.append(msg)
                self.sup.setblocking(False)
            raise SupervisorLost
        except BlockingIOError:
            pass
        finally:
            self.sup.setblocking(True)
        out, self.stops = self.stops, []
        return out

    def clear_stop(self) -> None:
        self._ask({"cmd": "clear_stop"})

    def start_process(self, module: str, config: dict[str, Any]) -> int:
        """Secrets travel through the child's standard input, never its command line."""
        return self._ask({"cmd": "start_process", "module": module, "config": config})[0]["pid"]

    def _worker(self, kind: str) -> tuple[int, socket.socket]:
        if kind not in self.workers:
            reply, fd = self._ask({"cmd": "start_worker", "kind": kind})
            if fd is None:
                raise SupervisorLost
            self.workers[kind] = (reply["worker"], socket.socket(fileno=fd))
        return self.workers[kind]

    def call(self, kind: str, req: dict[str, Any], timeout: float) -> dict[str, Any]:
        """One request to one worker. A worker that does not answer in time is ended."""
        for attempt in (1, 2):
            pid, sock = self._worker(kind)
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
