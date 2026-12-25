"""Length-prefixed JSON messages with a hard size limit."""

import json
import select
import socket
import struct
from typing import Any

MAX_MESSAGE = 1_000_000


class BadMessage(Exception):
    pass


class Closed(Exception):
    pass


def encode(msg: dict[str, Any]) -> bytes:
    data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_MESSAGE:
        raise BadMessage("too large")
    return struct.pack(">I", len(data)) + data


def send(sock: socket.socket, msg: dict[str, Any], fds: list[int] | None = None) -> None:
    data = encode(msg)
    try:
        if fds:
            socket.send_fds(sock, [data[:4]], fds)
            sock.sendall(data[4:])
        else:
            sock.sendall(data)
    except (BrokenPipeError, ConnectionResetError) as exc:
        raise Closed from exc


def _exactly(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        try:
            part = sock.recv(n - len(buf))
        except ConnectionResetError as exc:
            raise Closed from exc
        if not part:
            raise Closed
        buf += part
    return bytes(buf)


def decode(data: bytes) -> dict[str, Any]:
    try:
        msg = json.loads(data)
    except ValueError as exc:
        raise BadMessage("not JSON") from exc
    if not isinstance(msg, dict):
        raise BadMessage("not an object")
    return msg


def recv(sock: socket.socket) -> dict[str, Any]:
    n = struct.unpack(">I", _exactly(sock, 4))[0]
    if n > MAX_MESSAGE:
        raise BadMessage("too large")
    return decode(_exactly(sock, n))


def readable(sock) -> bool:
    if isinstance(sock, socket.socket):
        return bool(select.select([sock], [], [], 0)[0])
    return sock.readable()


def recv_with_fd(sock: socket.socket) -> tuple[dict[str, Any], int | None]:
    if not isinstance(sock, socket.socket):       # a Windows pipe carries no descriptors
        return recv(sock), None
    head, fds, _, _ = socket.recv_fds(sock, 4, 1)
    if not head:
        raise Closed
    head += _exactly(sock, 4 - len(head)) if len(head) < 4 else b""
    n = struct.unpack(">I", head)[0]
    if n > MAX_MESSAGE:
        raise BadMessage("too large")
    return decode(_exactly(sock, n)), (fds[0] if fds else None)
