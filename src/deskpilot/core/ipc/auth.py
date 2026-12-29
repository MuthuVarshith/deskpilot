"""Mutual proof between local processes. Each role has its own key, so no role can claim another."""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from enum import StrEnum
from typing import Any

from . import framing

SESSION_SECONDS = 600
RENEW_AFTER = 240
TOO_LATE = 480                      # from here on a new connection, the old one may end any moment


class Role(StrEnum):
    SHELL = "SHELL"
    AGENT = "AGENT"
    GATEWAY = "GATEWAY"
    AGENT_TO_GATEWAY = "AGENT_TO_GATEWAY"
    SHELL_TO_GATEWAY = "SHELL_TO_GATEWAY"   # the panel, to connect an AI model
    CORE = "CORE"                       # core to supervisor, Windows only
    WORKER = "WORKER"                   # worker to core, Windows only


class AuthError(Exception):
    pass


def new_key() -> bytes:
    return secrets.token_bytes(32)


def role_key(launch_secret: bytes, role: Role) -> bytes:
    return hmac.new(launch_secret, b"role:" + role.value.encode(), hashlib.sha256).digest()


def _proof(key: bytes, side: str, role: str, a: str, b: str) -> str:
    return hmac.new(key, f"{side}|{role}|{a}|{b}".encode(), hashlib.sha256).hexdigest()


def server_side(sock, keys: dict[Role, bytes]) -> Role:
    hello = framing.recv(sock)
    try:
        role = Role(hello["role"])
        nonce, key = str(hello["nonce"]), keys[role]
        if len(nonce) != 64:
            raise ValueError
    except (KeyError, ValueError, TypeError) as exc:
        raise AuthError("bad hello") from exc
    mine = secrets.token_hex(32)
    framing.send(sock, {"nonce": mine, "proof": _proof(key, "server", role, nonce, mine)})
    answer = framing.recv(sock).get("proof")
    if not isinstance(answer, str) or not hmac.compare_digest(
            answer.encode(), _proof(key, "client", role, mine, nonce).encode()):
        raise AuthError("wrong proof")
    framing.send(sock, {"ok": True, "seconds": SESSION_SECONDS})
    return role


class Client:
    """Client end of an authenticated channel. `again` opens a new connection to the same server.
    It is used when nothing was sent for too long, for example because the computer slept, or
    after an error. Both sides then prove themselves anew. A call that may have arrived is never
    sent a second time: its error goes to the caller."""

    def __init__(self, sock, role: Role, key: bytes, again: Callable[[], Any] | None = None):
        self.role, self.key, self.again = role, key, again
        self._prove(sock)

    def _prove(self, sock) -> None:
        role, key, begun = self.role, self.key, time.monotonic()
        nonce = secrets.token_hex(32)
        framing.send(sock, {"role": role.value, "nonce": nonce})
        r = framing.recv(sock)
        want = _proof(key, "server", role, nonce, str(r.get("nonce")))
        if not hmac.compare_digest(str(r.get("proof")).encode(), want.encode()):
            raise AuthError("the other side is not DeskPilot")
        framing.send(sock, {"proof": _proof(key, "client", role, r["nonce"], nonce)})
        if framing.recv(sock).get("ok") is not True:
            raise AuthError("refused")
        self.sock, self.n, self.renewed, self.broken = sock, 0, begun, False

    def _ready(self) -> None:
        """Before anything is sent. A session that has ended cannot be renewed, by design."""
        idle = time.monotonic() - self.renewed
        if not self.broken and RENEW_AFTER < idle and (idle < TOO_LATE or not self.again):
            try:
                self.renew()
            except (framing.Closed, OSError):
                if not self.again:
                    raise
        if self.again and (self.broken or idle >= TOO_LATE):
            old, new = self.sock, self.again()
            try:
                self._prove(new)
                self.renew()               # its answer shows that the server counts this one
            except BaseException:
                new.close()
                raise
            old.close()                    # after the new one, so the server never sees us leave

    def call(self, method: str, **params: Any) -> Any:
        if method != "session.renew":
            self._ready()
        self.n += 1
        try:
            framing.send(self.sock, {"n": self.n, "method": method, "params": params})
            r = framing.recv(self.sock)
        except BaseException:              # an answer that comes late would be taken for the next
            self.broken = True
            raise
        if "error" in r:
            raise PermissionError(r["error"])
        return r.get("result")

    def renew(self) -> None:
        stamp, begun = secrets.token_hex(16), time.monotonic()
        self.call("session.renew", stamp=stamp,
                  proof=_proof(self.key, "renew", self.role, stamp, str(self.n + 1)))
        self.renewed = begun


class Session:
    """Server end: counter, expiry and renewal for one connection."""

    def __init__(self, role: Role, key: bytes, clock: Callable[[], float] | None = None):
        self.role, self.key, self.clock, self.n = role, key, clock or time.monotonic, 0
        self.expires = self.clock() + SESSION_SECONDS

    def accept(self, msg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        n, method, params = msg.get("n"), msg.get("method"), msg.get("params")
        if set(msg) != {"n", "method", "params"} or type(n) is not int \
                or not isinstance(method, str) or not isinstance(params, dict):
            raise AuthError("bad message")
        if n != self.n + 1:
            raise AuthError("replayed or missing message")
        self.n = n
        if self.clock() >= self.expires:
            raise AuthError("session expired")
        if method == "session.renew":
            want = _proof(self.key, "renew", self.role, str(params.get("stamp")), str(n))
            if not hmac.compare_digest(str(params.get("proof")).encode(), want.encode()):
                raise AuthError("bad renewal")
            self.expires = self.clock() + SESSION_SECONDS
        return method, params
