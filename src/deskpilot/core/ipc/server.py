"""Local server. Linux version uses a Unix socket; Windows will use pipe_windows.py."""

import logging
import os
import socket
import struct
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import framing
from .auth import AuthError, Role, Session, server_side

log = logging.getLogger("deskpilot.ipc")
MAX_CONNECTIONS = 8


class Server:
    """`methods` maps a role to the only calls it may make."""

    def __init__(self, path: Path, keys: dict[Role, bytes],
                 methods: dict[Role, dict[str, Callable[..., Any]]]):
        self.keys, self.methods, self.path = keys, methods, path
        self.refused = 0
        self.lock = threading.Lock()              # one request at a time reaches the core
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.sock = socket.socket(socket.AF_UNIX)
        old = os.umask(0o177)
        try:
            self.sock.bind(str(path))             # fails if something already claimed the name
        finally:
            os.umask(old)
        self.sock.listen(8)

    def serve_forever(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                conn.close()
                continue
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn: socket.socket) -> None:
        role = None
        try:
            conn.settimeout(5)
            uid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                      12))[1]
            if uid != os.getuid():
                raise AuthError("another user")
            role = server_side(conn, self.keys)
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
            conn.close()
            self.slots.release()

    def _handle(self, role: Role, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "session.renew":
            return {"result": True}
        f = self.methods.get(role, {}).get(method)
        if f is None:
            self.refused += 1
            log.warning("call refused role=%s method=%s", role, method[:40])
            return {"error": "NOT_ALLOWED"}
        try:
            with self.lock:
                return {"result": f(**params)}
        except (TypeError, ValidationError, KeyError, ValueError):
            return {"error": "BAD_REQUEST"}
        except Exception as exc:
            log.error("call failed method=%s error=%s", method, type(exc).__name__)
            return {"error": "INTERNAL"}

    def close(self) -> None:
        self.sock.close()
        self.path.unlink(missing_ok=True)


def connect(path: str | Path) -> socket.socket:
    s = socket.socket(socket.AF_UNIX)
    s.connect(str(path))
    return s
