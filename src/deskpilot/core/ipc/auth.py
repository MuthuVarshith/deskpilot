"""Mutual proof between local processes. Each role has its own key, so no role can claim another."""

import hashlib
import hmac
import secrets
import time
from enum import StrEnum
from typing import Any

from . import framing

SESSION_SECONDS = 600
RENEW_AFTER = 240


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
    """Client end of an authenticated channel."""

    def __init__(self, sock, role: Role, key: bytes):
        self.sock, self.role, self.key, self.n = sock, role, key, 0
        nonce = secrets.token_hex(32)
        framing.send(sock, {"role": role.value, "nonce": nonce})
        r = framing.recv(sock)
        want = _proof(key, "server", role, nonce, str(r.get("nonce")))
        if not hmac.compare_digest(str(r.get("proof")).encode(), want.encode()):
            raise AuthError("the other side is not DeskPilot")
        framing.send(sock, {"proof": _proof(key, "client", role, r["nonce"], nonce)})
        if framing.recv(sock).get("ok") is not True:
            raise AuthError("refused")
        self.renewed = time.monotonic()

    def call(self, method: str, **params: Any) -> Any:
        if method != "session.renew" and time.monotonic() - self.renewed > RENEW_AFTER:
            self.renew()
        self.n += 1
        framing.send(self.sock, {"n": self.n, "method": method, "params": params})
        r = framing.recv(self.sock)
        if "error" in r:
            raise PermissionError(r["error"])
        return r.get("result")

    def renew(self) -> None:
        stamp = secrets.token_hex(16)
        self.call("session.renew", stamp=stamp,
                  proof=_proof(self.key, "renew", self.role, stamp, str(self.n + 1)))
        self.renewed = time.monotonic()


class Session:
    """Server end: counter, expiry and renewal for one connection."""

    def __init__(self, role: Role, key: bytes, clock=time.monotonic):
        self.role, self.key, self.clock, self.n = role, key, clock, 0
        self.expires = clock() + SESSION_SECONDS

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
