"""The client for one kind of outside tool: an MCP server that is a program on this computer.

It starts only the exact program that the user put in the settings, and only if the file is still
the same. No shell is used. Everything the server says is data. A call is sent once: this driver
never asks again by itself, because the first call may have worked.
"""

import json
from typing import Any

from anyio.from_thread import start_blocking_portal
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from ..core.contract.program import identity

CONNECT, LIMIT, PAGES = 10.0, 200_000, 10          # seconds, characters of a result, list pages


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


class ToolServers:
    def __init__(self) -> None:
        self.loop = start_blocking_portal()        # kept: it ends when nothing refers to it
        self.portal = self.loop.__enter__()
        self.open: dict[str, tuple[Any, Any]] = {}

    def _client(self, server: dict[str, Any]) -> Client:
        key = json.dumps(server, sort_keys=True)
        if key not in self.open:
            command = server["command"]
            how = self.portal.wrap_async_context_manager(Client(
                StdioServerParameters(command=command[0], args=command[1:]),
                read_timeout_seconds=CONNECT))
            self.open[key] = (how, how.__enter__())
        return self.open[key][1]

    def _drop(self, server: dict[str, Any]) -> None:
        how, _ = self.open.pop(json.dumps(server, sort_keys=True), (None, None))
        try:
            if how:
                how.__exit__(None, None, None)
        except BaseException:                      # it is being thrown away
            pass

    def _tools(self, server: dict[str, Any]) -> list[dict[str, Any]]:
        client, out, cursor = self._client(server), [], None
        for _ in range(PAGES):
            page = self.portal.call(lambda c=cursor: client.list_tools(cursor=c,
                                                                       cache_mode="bypass"))
            out += [{k: v for k, v in t.model_dump(mode="json", by_alias=True,
                                                   exclude_none=True).items()
                     if k in ("name", "title", "description", "inputSchema", "annotations")}
                    for t in page.tools]
            cursor = page.next_cursor
            if not cursor:
                break
        return out

    def tools(self, req: dict[str, Any]) -> dict[str, Any]:
        server = req["server"]
        try:
            if identity(server["command"]) != server:
                return done("NOT_SENT", "PROGRAM_CHANGED")
            return done("RESPONDED", "OK", body={"tools": self._tools(server)})
        except (OSError, ValueError):
            return done("NOT_SENT", "PROGRAM_NOT_FOUND")
        except BaseException:                      # a group of errors from the library
            self._drop(server)
            return done("NOT_SENT", "SERVER_DID_NOT_ANSWER")

    def call(self, req: dict[str, Any], may_send: Any) -> dict[str, Any]:
        """The definition is compared again here, on the same connection that is used."""
        now = self.tools(req)
        if now["outcome"] != "RESPONDED":
            return now
        if not any(t == req["definition"] for t in now["body"]["tools"]):
            return done("NOT_SENT", "MCP_CHANGED")
        if not may_send():
            return done("NOT_SENT", "STOPPED")
        client = self._client(req["server"])
        try:
            r = self.portal.call(lambda: client.session.call_tool(
                req["definition"]["name"], req["arguments"],
                read_timeout_seconds=req["timeout"], allow_input_required=True))
            body = r.model_dump(mode="json", by_alias=True, exclude_none=True)
        except BaseException:
            self._drop(req["server"])
            return done("UNKNOWN", "SERVER_DID_NOT_ANSWER")
        if body.get("resultType", "complete") != "complete":
            return done("UNKNOWN", "SERVER_ASKED_FOR_MORE")
        said = {"text": "\n".join(c["text"] for c in body.get("content", [])
                                  if c.get("type") == "text")}
        if len(said["text"]) > LIMIT:
            said["text"] = said["text"][:LIMIT] + " ... (shortened)"
        return done("RESPONDED", "SAID_ERROR" if body.get("isError") else "OK",
                    status=500 if body.get("isError") else 200, body=said)
