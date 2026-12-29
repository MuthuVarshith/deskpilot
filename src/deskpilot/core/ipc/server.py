"""Local server: a Unix socket on Linux, a named pipe on Windows. Never a network port."""

import logging
import os
import socket
import struct
import sys
import threading
from collections import Counter
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import framing
from .auth import AuthError, Client, Role, Session, server_side

log = logging.getLogger("deskpilot.ipc")
MAX_CONNECTIONS = 8
PROOF_LIMIT = 20                   # seconds; a program's first start on Windows can be slow


class Server:
    """`methods` maps a role to the only calls it may make."""

    def __init__(self, path: str | Path, keys: dict[Role, bytes],
                 methods: dict[Role, dict[str, Callable[..., Any]]],
                 lock: threading.Lock | None = None, connections: int = MAX_CONNECTIONS,
                 gone: Callable[[Role], None] = lambda role: None,
                 free: frozenset[str] = frozenset()):
        """`lock` is shared when two servers reach one core. `gone` runs when a proven client has no
        connection left. `free` names methods that take the lock themselves, and only for short."""
        self.free = free
        self.keys, self.methods, self.path = keys, methods, path
        self.closing = False
        self.refused = 0
        self.proven: Counter[Role] = Counter()    # clients that proved who they are
        self.gone = gone
        self.here: Counter[Role] = Counter()      # connections open now. A client that opens a new
        self.count = threading.Lock()             # one closes its old one after that
        self.lock = lock or threading.Lock()      # one request at a time reaches the core
        self.slots = threading.BoundedSemaphore(connections)
        if sys.platform == "win32":
            from . import pipe_windows
            self.pipes = pipe_windows.create_all(str(path), connections)
            return
        self.sock = socket.socket(socket.AF_UNIX)
        old = os.umask(0o177)
        try:
            self.sock.bind(str(path))             # fails if something already claimed the name
        finally:
            os.umask(old)
        self.sock.listen(8)

    def _serve_pipe(self, pipe) -> None:
        from . import pipe_windows as pw
        while not self.closing:
            try:
                pw.accept(pipe)
                self._client(pipe)
            except pw.pywintypes.error as exc:    # the client left at once
                log.warning("connection lost error=%s", exc.winerror)
            pw.disconnect(pipe)

    def serve_forever(self) -> None:
        if sys.platform == "win32":
            threads = [threading.Thread(target=self._serve_pipe, args=(p,), daemon=True)
                       for p in self.pipes]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            return
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                conn.close()
                continue
            threading.Thread(target=self._serve_socket, args=(conn,), daemon=True).start()

    def _serve_socket(self, conn: socket.socket) -> None:
        try:
            self._client(conn)
        finally:
            conn.close()
            self.slots.release()

    def _client(self, conn) -> None:
        role = None
        try:
            conn.settimeout(PROOF_LIMIT)
            if sys.platform != "win32":       # on Windows the pipe's access list does this
                uid = struct.unpack("3i", conn.getsockopt(
                    socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
                if uid != os.getuid():
                    raise AuthError("another user")
            role = server_side(conn, self.keys)
            with self.count:
                self.here[role] += 1
                self.proven[role] += 1
            conn.settimeout(None)
            session = Session(role, self.keys[role])
            while True:
                method, params = session.accept(framing.recv(conn))
                framing.send(conn, self._handle(role, method, params))
        except framing.Closed:
            pass
        except (AuthError, framing.BadMessage, TimeoutError, OSError) as exc:
            self.refused += 1
            log.warning("connection refused role=%s reason=%s", role, exc)
        finally:
            if role is not None:
                with self.count:
                    self.here[role] -= 1
                    last = not self.here[role]
                if last:
                    self.gone(role)

    def _handle(self, role: Role, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "session.renew":
            return {"result": True}
        f = self.methods.get(role, {}).get(method)
        if f is None:
            self.refused += 1
            log.warning("call refused role=%s method=%s", role, method[:40])
            return {"error": "NOT_ALLOWED"}
        try:
            with nullcontext() if method in self.free else self.lock:
                return {"result": f(**params)}
        except (TypeError, ValidationError, KeyError, ValueError):
            return {"error": "BAD_REQUEST"}
        except Exception as exc:
            log.error("call failed method=%s error=%s", method, type(exc).__name__)
            return {"error": "INTERNAL"}

    def close(self) -> None:
        self.closing = True
        if sys.platform == "win32":
            return                    # the pipes end with this process, so the name stays ours
        self.sock.close()
        Path(self.path).unlink(missing_ok=True)


def connect(path: str | Path):
    if sys.platform == "win32":
        from . import pipe_windows
        try:
            return pipe_windows.connect(str(path))
        except pipe_windows.pywintypes.error as exc:       # callers know only the usual errors
            raise OSError(exc.winerror, "no connection") from exc
    s = socket.socket(socket.AF_UNIX)
    s.connect(str(path))
    return s


def dial(path: str | Path, role: Role, key: bytes, limit: float | None = None) -> Client:
    """A client that opens its connection again when that is needed, see Client."""
    def new():
        sock = connect(path)
        sock.settimeout(limit)
        return sock
    return Client(new(), role, key, new)
