"""Trust rules for MCP tools. Mirrors docs/MCP_TRUST_MODEL.md. The protocol itself is in
workers/tool_server.py; the older test server speaks plain HTTP."""

import hashlib
import json
from typing import Any
from urllib.parse import urlencode

import rfc8785
from pydantic import ConfigDict, create_model
from sqlalchemy import text

from ..broker.tools import Tool, http
from ..contract.models import Risk, Route, State
from ..contract.program import identity
from ..events import types as T
from ..events.types import E
from ..verify.grade import Finding

TYPES = {"string": str, "integer": int, "boolean": bool}


class NotAllowed(Exception):
    pass


def definition_hash(d: dict[str, Any]) -> str:
    return hashlib.sha256(rfc8785.dumps(d)).hexdigest()


def args_model(schema: dict[str, Any]):
    """Only flat objects with simple fields. Anything else is refused rather than guessed."""
    words = {"title", "description", "default"}             # they change nothing we rely on
    if schema.get("type") != "object" or set(schema) - words - {
            "$schema", "type", "properties", "required", "additionalProperties"}:
        raise NotAllowed("SCHEMA_NOT_SUPPORTED")
    fields = {}
    for name, p in schema.get("properties", {}).items():
        if p.get("type") not in TYPES or set(p) - {"type"} - words \
                or not name.isidentifier():
            raise NotAllowed("SCHEMA_NOT_SUPPORTED")
        required = name in schema.get("required", [])
        fields[name] = (TYPES[p["type"]] if required else TYPES[p["type"]] | None,
                        ... if required else None)
    return create_model("McpArgs", __config__=ConfigDict(strict=True, extra="forbid",
                                                         frozen=True), **fields)


class Trust:
    def __init__(self, core):
        self.core, self.db = core, core.db
        core.mcp = self
        self.tools: dict[str, tuple[str, str]] = {}      # registered name -> server, tool

    # -- servers -------------------------------------------------------------

    def approve_server(self, server: str, base_url: str, instance: str) -> None:
        """Called for a server the user added. Its tools all start switched off."""
        identity = {"app": f"mcp:{server}", "instance": instance}
        with self.db.begin() as c:
            c.execute(text("INSERT INTO mcp_servers(server_id, identity, status, approved_at) "
                           "VALUES (:s, :i, 'APPROVED', :t) ON CONFLICT(server_id) DO UPDATE "
                           "SET identity = :i, status = 'APPROVED', approved_at = :t"),
                      {"s": server, "i": json.dumps(identity),
                       "t": self.core.clock().isoformat()})
        self.core.registry.register(f"mcp:{server}", identity, "1", {Route.API: {
            "status": "CONFIRMED", "best_grade": "C", "detail": {
                "base_url": base_url, "timeout_ms": 1000, "settle_ms": 0,
                "idempotency": False, "search_reliable": False}}})
        self.sync(server)

    def approve_program(self, server: str, command: list[str]) -> str:
        """A server that is a program on this computer. The user named it in the settings."""
        try:
            who = identity(command)
        except (OSError, ValueError):
            return "PROGRAM_NOT_FOUND"
        old = self.core.registry.identity(f"mcp:{server}")
        changed = old is not None and old != who
        with self.db.begin() as c:
            c.execute(text("INSERT INTO mcp_servers(server_id, identity, status, approved_at) "
                           "VALUES (:s, :i, 'APPROVED', :t) ON CONFLICT(server_id) DO UPDATE "
                           "SET identity = :i, status = 'APPROVED', approved_at = :t"),
                      {"s": server, "i": json.dumps(who), "t": self.core.clock().isoformat()})
            if changed:                            # another program: every tool is reviewed again
                c.execute(text("UPDATE mcp_tool_snapshots SET status = 'BLOCKED' WHERE "
                               "server_id = :s"), {"s": server})
        self.core.registry.register(f"mcp:{server}", who, "1", {Route.API: {
            "status": "CONFIRMED", "best_grade": "C", "detail": {
                "server": who, "timeout_ms": 30_000, "settle_ms": 0, "idempotency": False,
                "search_reliable": False}}})
        for name, definition in self._allowed(server):       # allowed before the last restart
            self._add(server, name, definition, Risk.HIGH, False, "SEND")
        return "CHANGED" if changed else "OK"

    def _allowed(self, server: str) -> list[tuple[str, dict[str, Any]]]:
        with self.db.begin() as c:
            return [(r[0], json.loads(r[1])) for r in c.execute(text(
                "SELECT tool_name, definition FROM mcp_tool_snapshots WHERE server_id = :s AND "
                "status = 'ALLOWED'"), {"s": server})]

    def block(self, server: str, name: str) -> None:
        with self.db.begin() as c:
            c.execute(text("UPDATE mcp_tool_snapshots SET status = 'BLOCKED' WHERE "
                           "server_id = :s AND tool_name = :n"), {"s": server, "n": name})
        self._cancel_waiting({f"mcp.{server}.{name}"}, "MCP_CHANGED")

    def shown(self, server: str) -> dict[str, Any]:
        """For the person: every tool the program offers now, and what they decided about it."""
        live = self._live(server, self._read)
        if live is None:
            return {"server": server, "problem": "NO_ANSWER", "tools": []}
        status, tools = self.sync(server), []
        for name, d in live.items():
            try:
                args_model(d.get("inputSchema", {}))
                usable = name.replace("-", "_").isidentifier()
            except NotAllowed:
                usable = False
            tools.append({"name": name, "says": str(d.get("description", ""))[:300],
                          "hash": definition_hash(d), "usable": usable,
                          "allowed": status.get(name) == "ALLOWED"
                          and f"mcp.{server}.{name}" in self.tools})
        return {"server": server, "problem": "", "tools": tools}

    def _status(self, server: str) -> str | None:
        with self.db.begin() as c:
            return c.execute(text("SELECT status FROM mcp_servers WHERE server_id = :s"),
                             {"s": server}).scalar()

    def _live(self, server: str, reader) -> dict[str, dict[str, Any]] | None:
        detail = self.core.registry.routes(f"mcp:{server}")[Route.API]["detail"]
        r = reader({"driver": "mcp_tools", "server": detail["server"], "timeout": 25.0}
                   if "server" in detail else
                   {"driver": "http", "method": "GET", "path": "/tools", "timeout": 2.0,
                    "base_url": detail["base_url"]})
        try:
            return {t["name"]: t for t in r["body"]["tools"]}
        except (KeyError, TypeError):
            return None

    def _read(self, req):
        kind = "read-mcp" if req["driver"].startswith("mcp_") else "read-app"
        r = self.core.pool.call(kind, req, req["timeout"] + 1.0)
        if r["outcome"] != "RESPONDED" and req["driver"] == "mcp_tools":
            # Asking which tools there are changes nothing. The program may have ended meanwhile.
            r = self.core.pool.call(kind, req, req["timeout"] + 1.0)
        return r

    def sync(self, server: str) -> dict[str, str]:
        """Save new definitions. New and changed tools are UNREVIEWED; others keep their status."""
        live = self._live(server, self._read) or {}
        out = {}
        with self.db.begin() as c:
            for name, d in live.items():
                c.execute(text(
                    "INSERT INTO mcp_tool_snapshots(server_id, tool_name, schema_hash, "
                    "definition, status) VALUES (:s, :n, :h, :d, 'UNREVIEWED') "
                    "ON CONFLICT DO NOTHING"),
                    {"s": server, "n": name, "h": definition_hash(d), "d": json.dumps(d)})
                out[name] = c.execute(text(
                    "SELECT status FROM mcp_tool_snapshots WHERE server_id = :s AND "
                    "tool_name = :n AND schema_hash = :h"),
                    {"s": server, "n": name, "h": definition_hash(d)}).scalar()
        return out

    # -- tools ---------------------------------------------------------------

    def review(self, server: str, name: str, schema_hash: str, *, kind: str, risk: Risk,
               trusted_read: bool = False) -> str:
        """The user allows one exact definition. Kind and risk are ours, not the server's."""
        with self.db.begin() as c:
            row = c.execute(text(
                "SELECT definition FROM mcp_tool_snapshots WHERE server_id = :s AND "
                "tool_name = :n AND schema_hash = :h"),
                {"s": server, "n": name, "h": schema_hash}).scalar()
        if row is None:
            raise NotAllowed("UNKNOWN_DEFINITION")
        d = json.loads(row)
        args_model(d.get("inputSchema", {}))
        if kind == "READ":
            raise NotAllowed("READ_TOOLS_ARE_CHECKED_LIKE_WRITES")
        with self.db.begin() as c:
            c.execute(text("UPDATE mcp_tool_snapshots SET status = 'BLOCKED' WHERE "
                           "server_id = :s AND tool_name = :n"), {"s": server, "n": name})
            c.execute(text("UPDATE mcp_tool_snapshots SET status = 'ALLOWED', risk = :r WHERE "
                           "server_id = :s AND tool_name = :n AND schema_hash = :h"),
                      {"s": server, "n": name, "h": schema_hash, "r": risk.value})
        return self._add(server, name, d, risk, trusted_read, kind)

    def _add(self, server: str, name: str, d: dict[str, Any], risk: Risk, trusted_read: bool,
             kind: str) -> str:
        full, model = f"mcp.{server}.{name}", args_model(d.get("inputSchema", {}))
        program = "server" in self.core.registry.routes(f"mcp:{server}")[Route.API]["detail"]

        def send(a, c):
            if not program:
                return http(c, "POST", f"/call/{name}", a.model_dump())
            return {"driver": "mcp_call", "server": c.profile["server"], "definition": d,
                    "arguments": a.model_dump(exclude_none=True), "timeout": 30.0}

        def read_back(a, ctx, oid, reader, body):
            if not trusted_read:
                return Finding(True, [a.model_dump()], authoritative=False, complete=False,
                               detail="ONLY_THE_SERVER_SAYS_SO")
            r = reader(http(ctx, "GET", f"/read/{name}?{urlencode(a.model_dump())}"))
            if r["outcome"] != "RESPONDED" or r.get("status") != 200:
                return Finding(False, detail=r["detail_code"])
            return Finding(True, r["body"]["items"], authoritative=False)

        tool = Tool(full, definition_hash(d)[:12], f"mcp:{server}", kind, "mcp", model,
                    lambda a: a.model_dump(), "TASK", risk, "B" if trusted_read else "C",
                    "Unknown; this is an outside tool", "mcp" if program else "app",
                    request=send, about=str(d.get("description", ""))[:300],
                    effect=lambda a: a.model_dump(), read_back=read_back,
                    max_grade="B" if trusted_read else "C")
        self.core.tools.tools.pop(full, None)
        self.core.tools.add(tool)
        self.tools[full] = (server, name)
        return full

    def blocked(self, tool_name: str, live=None) -> str | None:
        """Checked when proposed, and again with a live read immediately before sending."""
        if not tool_name.startswith("mcp."):
            return None
        if tool_name not in self.tools:
            return "MCP_NOT_REVIEWED"
        server, name = self.tools[tool_name]
        if self._status(server) != "APPROVED":
            return "MCP_REVOKED"
        with self.db.begin() as c:
            allowed = c.execute(text(
                "SELECT schema_hash FROM mcp_tool_snapshots WHERE server_id = :s AND "
                "tool_name = :n AND status = 'ALLOWED'"), {"s": server, "n": name}).scalar()
        if allowed is None:
            return "MCP_NOT_REVIEWED"
        if live is not None:
            tools = self._live(server, live)
            if tools is None:
                return "MCP_UNAVAILABLE"
            if name not in tools or definition_hash(tools[name]) != allowed:
                self._block(server, name)
                return "MCP_CHANGED"
        return None

    def _block(self, server: str, name: str) -> None:
        with self.db.begin() as c:
            c.execute(text("UPDATE mcp_tool_snapshots SET status = 'BLOCKED' WHERE "
                           "server_id = :s AND tool_name = :n"), {"s": server, "n": name})
        self._cancel_waiting({f"mcp.{server}.{name}"}, "MCP_CHANGED")
        self.sync(server)

    def revoke(self, server: str) -> None:
        with self.db.begin() as c:
            c.execute(text("UPDATE mcp_servers SET status = 'REVOKED' WHERE server_id = :s"),
                      {"s": server})
        self._cancel_waiting({n for n, (s, _) in self.tools.items() if s == server},
                             "MCP_REVOKED")

    def _cancel_waiting(self, names: set[str], why: str) -> None:
        for t in list(self.core.log.tasks.values()):
            for op in list(t.operations.values()):
                if op.tool in names and op.state is State.AWAITING_APPROVAL:
                    self.core.log.append(t.task_id,
                        (E.SECURITY_VIOLATION, op.operation_id, T.Note(detail={"rule": why})),
                        (E.ACTION_CANCELLED, op.operation_id,
                         T.Cancelled(reason="CHANGED", detail=why)))
