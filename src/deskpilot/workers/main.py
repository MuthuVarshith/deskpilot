"""Worker process: holds one driver, accepts requests only on the channel it was given."""

import hashlib
import http.client
import json
import os
import re
import signal
import socket
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..core.ipc import framing
from ..supervisor.control import Control


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


# -- drivers -------------------------------------------------------------------

def http_call(req: dict[str, Any]) -> dict[str, Any]:
    url = urlsplit(req["base_url"])
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=req["timeout"])
    try:
        conn.connect()
    except OSError:
        return done("NOT_SENT", "NO_CONNECTION")
    try:
        body = json.dumps(req["body"]) if req.get("body") is not None else None
        headers = {"Content-Type": "application/json", **req.get("headers", {})}
        conn.request(req["method"], url.path + req["path"], body, headers)
        r = conn.getresponse()
        raw = r.read(framing.MAX_MESSAGE // 2)
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return done("RESPONDED", f"HTTP_{r.status}", status=r.status, body=data)
    except TimeoutError:
        return done("UNKNOWN", "TIMEOUT")
    except (OSError, http.client.HTTPException):
        return done("UNKNOWN", "CONNECTION_LOST")
    finally:
        conn.close()


def inside(path: str, folders: list[str]) -> Path | None:
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts:
        return None
    real = p.resolve()
    return real if any(real.is_relative_to(Path(f).resolve()) for f in folders) else None


def read_table(req: dict[str, Any]) -> dict[str, Any]:
    from openpyxl import load_workbook
    path = inside(req["path"], req["folders"])
    if path is None:
        return done("NOT_SENT", "OUTSIDE_FOLDERS")
    try:
        if path.stat().st_size > 5_000_000:
            return done("NOT_SENT", "FILE_TOO_LARGE")
        raw = path.read_bytes()
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 50_000_000:
                return done("NOT_SENT", "FILE_TOO_LARGE")
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [["" if c is None else c if isinstance(c, (int, str)) else str(c) for c in r]
                for r in ws.iter_rows(values_only=True, max_row=5001)]
        wb.close()
    except Exception as exc:
        return done("NOT_SENT", type(exc).__name__)
    if len(rows) > 5000:
        return done("NOT_SENT", "TOO_MANY_ROWS")
    return done("RESPONDED", "OK", body={
        "sha256": hashlib.sha256(raw).hexdigest(), "sheet": ws.title, "rows": rows})


def write_report(req: dict[str, Any]) -> dict[str, Any]:
    path = inside(req["path"], req["folders"])
    if path is None:
        return done("NOT_SENT", "OUTSIDE_FOLDERS")
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(req["content"])
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        return done("UNKNOWN", "WRITE_ERROR")
    return done("RESPONDED", "OK")


def hash_file(req: dict[str, Any]) -> dict[str, Any]:
    path = inside(req["path"], req["folders"])
    if path is None:
        return done("NOT_SENT", "OUTSIDE_FOLDERS")
    try:
        return done("RESPONDED", "OK", body={
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    except FileNotFoundError:
        return done("RESPONDED", "MISSING", body={"sha256": None})
    except OSError:
        return done("UNKNOWN", "READ_ERROR")


def freeze(req: dict[str, Any]) -> dict[str, Any]:
    """Test driver: deadlock in native code while holding the interpreter lock.

    A sleep is not enough: a polite signal interrupts it, so the worker is not really stuck.
    """
    import ctypes
    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(-1)          # cannot be interrupted on Windows
    libc, mutex = ctypes.PyDLL(None), ctypes.create_string_buffer(64)
    libc.pthread_mutex_lock(mutex)
    libc.pthread_mutex_lock(mutex)
    return done("RESPONDED", "OK")


ACT = {"http": http_call, "read_table": read_table, "write_report": write_report}
READ = {"http": http_call, "read_table": read_table, "hash_file": hash_file}


# -- loop ------------------------------------------------------------------------

def serve(sock: socket.socket, kind: str, control_path: str, test_drivers: bool = False) -> None:
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    control = Control(Path(control_path))
    acting = kind.startswith("act")
    table = dict(ACT if acting else READ)

    def may_send(req):
        return not control.stopped and control.stop_number == req.get("stop_number")

    if kind.endswith("-browser"):              # its own process: no file or API driver in it
        from .browser import Browser
        web = Browser()
        table = {"browser_table": web.table, "browser_about": web.about}
        if acting:
            table["browser_submit"] = lambda r: web.submit(r, lambda: may_send(r))
    if kind.endswith("-desktop"):              # the only process with mouse and keyboard
        from .desktop import Desktop
        d = Desktop(acting)
        table = {"desktop_screen": d.screen, "desktop_exists": d.exists,
                 "desktop_front": d.front}
        if acting:
            table |= {f"desktop_{name}": lambda r, f=getattr(d, name): f(r, lambda: may_send(r))
                      for name in ("open", "click", "type", "press", "scroll", "place", "tab",
                                   "site")}
    if kind.endswith("-web"):                  # the person's own browser, in a tab of its own
        from .web import Web
        w = Web(acting)
        table = {"web_screen": w.screen}
        if acting:
            table |= {f"web_{name}": lambda r, f=getattr(w, name): f(r, lambda: may_send(r))
                      for name in ("open", "click", "type", "choose", "code", "back")}
    if kind.endswith("-mcp"):                  # its own process: only outside tools
        from .tool_server import ToolServers
        outside = ToolServers()
        table = {"mcp_tools": outside.tools}
        if acting:
            table["mcp_call"] = lambda r: outside.call(r, lambda: may_send(r))
    if kind == "read-voice":                   # hears, and can do nothing else
        from .voice import Ear
        table = {"hear": Ear().hear}
    if kind == "read-speak":                   # speaks, and can do nothing else
        from .speak import Mouth
        table = {"speak": Mouth().speak}
    if kind == "read-film":                    # pictures of a run, when the person asked for it
        from .film import Film
        f = Film()
        table = {"film_shot": f.shot, "film_keep": f.keep, "film_save": f.save}
    if test_drivers:
        table["freeze"] = freeze
    while True:
        try:
            req = framing.recv(sock)
        except (framing.Closed, framing.BadMessage):
            return
        driver = table.get(req.get("driver", ""))
        if driver is None:
            out = done("NOT_SENT", "UNKNOWN_DRIVER")
        elif not acting and req["driver"] == "http" and req.get("method") != "GET":
            out = done("NOT_SENT", "READER_CANNOT_WRITE")
        elif acting and not may_send(req):
            out = done("NOT_SENT", "STOPPED")
        else:
            out = driver(req)
        out["at"] = time.monotonic()
        out["id"] = req.get("id")
        try:
            framing.send(sock, out)
        except (framing.Closed, framing.BadMessage):
            return


SAFE_NAME = re.compile(r"^[a-z_-]+$")
