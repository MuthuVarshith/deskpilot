"""Checks for the optional local HTTP mode. Off by default; nothing in Phase 1 starts it."""

import hmac
import logging

log = logging.getLogger("deskpilot.ipc")
MAX_BODY = 1_000_000


class HttpGuard:
    """ASGI wrapper: loopback, exact Host and Origin, token header, JSON only, size limit."""

    def __init__(self, app, port: int, token: str, origins: frozenset[str] = frozenset()):
        if len(token) < 32:
            raise ValueError("token too short")
        self.app, self.token, self.origins = app, token.encode(), origins
        self.hosts = {f"127.0.0.1:{port}".encode(), f"localhost:{port}".encode(),
                      f"[::1]:{port}".encode()}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        status = self.check(scope)
        if status is None and scope["type"] == "http":
            return await self.app(scope, self.limited(receive), send)
        log.warning("http refused status=%s", status)
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": status or 400, "headers": []})
            await send({"type": "http.response.body", "body": b""})
        else:
            await send({"type": "websocket.close", "code": 1008})

    def check(self, scope) -> int | None:
        if scope["type"] != "http":
            return 403
        pairs = scope["headers"]
        names = [k.lower() for k, _ in pairs]
        head = {k.lower(): v for k, v in pairs}
        if (scope.get("client") or ("",))[0] not in ("127.0.0.1", "::1"):
            return 403
        if names.count(b"host") != 1 or head[b"host"].lower() not in self.hosts:
            return 421
        if b"origin" in head and head[b"origin"].decode("latin1") not in self.origins:
            return 403
        if scope["method"] not in ("GET", "POST"):
            return 405
        if names.count(b"x-deskpilot-token") != 1 or not hmac.compare_digest(
                head[b"x-deskpilot-token"], self.token):
            return 401
        if scope["method"] == "POST":
            if head.get(b"content-type", b"").split(b";")[0].strip() != b"application/json":
                return 415
            size = head.get(b"content-length", b"")
            if not size.isdigit() or int(size) > MAX_BODY:
                return 413
        return None

    @staticmethod
    def limited(receive):
        total = 0

        async def inner():
            nonlocal total
            msg = await receive()
            total += len(msg.get("body", b""))
            if total > MAX_BODY:
                return {"type": "http.disconnect"}
            return msg
        return inner
