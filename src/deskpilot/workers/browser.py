"""Browser driver for registered applications: a hidden Edge of its own, never the person's.

It follows a fixed form description from the capability registry. It never runs code from a model or
a page, and it guesses nothing: a label or button that is missing, doubled or covered means nothing
is sent. It speaks the same protocol as web.py, but through a pipe that only this process holds, so
no other program can reach this browser.
"""

import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from .web import READY, UNDER, Lost, Said
from .web import Browser as Connection

MAX_ROWS = 1000
START = 30.0                                      # seconds for the browser to answer at first
FOLDER, DAY = "deskpilot-browser-", 86400
STEADY = 0.1                                      # between two looks at a page

# Sites cannot be reached by these ways, which the check of every request does not see.
NO_SIDE_DOORS = """for (const x of ['WebSocket', 'WebSocketStream', 'WebTransport',
  'RTCPeerConnection', 'webkitRTCPeerConnection']) try {
    Object.defineProperty(globalThis, x, {value: undefined, writable: false}); } catch (e) {}"""
SEEN = """const seen = (e) => { const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible'; };
  const tidy = (s) => (s || '').replace(/\\s+/g, ' ').trim();"""
LABELLED = f"""(name) => {{ {SEEN}
  const called = (e) => [tidy(e.getAttribute('aria-label')),
    tidy((e.getAttribute('aria-labelledby') || '').split(/\\s+/).map(
      (i) => (i && document.getElementById(i) || {{}}).innerText || '').join(' ')),
    ...[...(e.labels || [])].map((l) => tidy(l.innerText))].includes(name);
  const all = [...document.querySelectorAll(
    'input,textarea,select,output,meter,progress,button,[aria-label],[aria-labelledby]')];
  const fit = all.filter(called);
  return fit.length === 1 && seen(fit[0]) ? fit[0] : null; }}"""
VALUE = "function() { return this.value; }"
CAN_FILL = """function() { return !this.disabled && !this.readOnly && (this.tagName === 'TEXTAREA'
  || this.tagName === 'INPUT' && !['checkbox', 'radio', 'button', 'submit', 'reset', 'image',
    'file', 'hidden', 'range', 'color'].includes(this.type)); }"""
ENABLED = """function() { return !this.matches(':disabled')
  && this.getAttribute('aria-disabled') !== 'true'; }"""
SHOWN = "function() { return this.innerText; }"
ROWS = """function(most) {
  const role = (e) => e.getAttribute('role') || {TH: 'columnheader', TD: 'cell'}[e.tagName] || '';
  const text = (e) => (e.innerText || '').trim();
  const heads = [...this.querySelectorAll('th,[role=columnheader]')].filter(
    (e) => role(e) === 'columnheader' && e.getAttribute('scope') !== 'row').map(text);
  const rows = [...this.querySelectorAll('tbody tr, tbody [role=row]')];
  return {heads, many: rows.length > most, rows: rows.slice(0, most).map((r) => [
    ...r.querySelectorAll('td,[role=cell]')].filter((e) => role(e) === 'cell').map(text))}; }"""
META = """(name) => { const m = document.querySelectorAll(`meta[name="${CSS.escape(name)}"]`);
  return m.length === 1 ? m[0].getAttribute('content') : null; }"""


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


class NotFound(Exception):
    """The page is not what was registered. Raised only before anything is sent."""


def program() -> str:
    """Edge is part of Windows, so nothing has to be downloaded."""
    if path := os.environ.get("DESKPILOT_BROWSER"):
        return path
    for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        p = Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe"
        if p.is_absolute() and p.exists():
            return str(p)
    raise Lost


class Pipe:
    """Two pipes to one browser that we started: messages of JSON, each ended by a zero."""

    def __init__(self, args: list[str]):
        there, self.out = os.pipe()               # what we say
        back, their = os.pipe()                   # what it says
        how: dict[str, Any] = {}
        try:
            if sys.platform == "win32":
                import msvcrt
                ends = [msvcrt.get_osfhandle(x) for x in (there, their)]
                for h in ends:
                    os.set_handle_inheritable(h, True)
                how["startupinfo"] = subprocess.STARTUPINFO(
                    lpAttributeList={"handle_list": ends})
                args = [*args, f"--remote-debugging-io-pipes={ends[0]},{ends[1]}"]
            else:                                 # there it always uses the numbers 3 and 4
                import fcntl
                ends = [fcntl.fcntl(x, fcntl.F_DUPFD_CLOEXEC, 10) for x in (there, their)]
                how = {"close_fds": False, "preexec_fn": lambda: [
                    os.dup2(x, n) for n, x in zip((3, 4), ends, strict=True)]}
            self.process = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **how)
            if sys.platform != "win32":
                for x in ends:
                    os.close(x)
        finally:
            os.close(there)
            os.close(their)
        self.got: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        threading.Thread(target=self._listen, args=(back,), daemon=True).start()

    def _listen(self, back: int) -> None:
        rest = b""
        try:
            while piece := os.read(back, 1 << 18):
                *whole, rest = (rest + piece).split(b"\0")
                for m in whole:
                    self.got.put(m)
        except OSError:
            pass
        finally:
            os.close(back)
            self.got.put(None)

    def frame(self, _kind: int, data: bytes) -> None:
        data += b"\0"
        while data:
            data = data[os.write(self.out, data):]

    def receive(self, end: float) -> str:
        try:
            m = self.got.get(timeout=max(end - time.monotonic(), 0.001))
        except queue.Empty:
            raise TimeoutError from None
        if m is None:
            self.got.put(None)
            raise Lost
        return m.decode("utf-8", "replace")

    def close(self) -> None:
        try:
            os.close(self.out)                    # the browser ends when nobody can speak to it
        except OSError:
            pass
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(5)


class Hidden(Connection):
    """The browser, and what one request may do in it."""

    def __init__(self, site: str):
        """`site`: scheme, host and port. Nothing else can be reached."""
        self.site, url = site, urlsplit(site)
        host = url.hostname or ""
        for old in Path(tempfile.gettempdir()).glob(f"{FOLDER}*"):       # Stop leaves them behind
            if time.time() - old.stat().st_mtime > DAY:
                shutil.rmtree(old, ignore_errors=True)
        self.folder = tempfile.mkdtemp(prefix=FOLDER)
        place = f"[{host}]" if ":" in host else host
        self.ws = Pipe([
            program(), "--headless=new", "--remote-debugging-pipe", "--no-first-run",
            f"--user-data-dir={self.folder}", "--no-default-browser-check", "--disable-sync",
            "--disable-extensions", "--disable-component-update", "--disable-background-networking",
            "--disable-breakpad", "--disable-default-apps", "--mute-audio", "--hide-scrollbars",
            "--window-size=1280,800",
            # No other computer can be looked up at all, whatever a page tries.
            f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE {place}",
            # And no other port: everything else goes to a proxy that does not exist. This also stops
            # what the page rules below never hear of, such as opening a line in advance.
            "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>;"
            f"{place}:{url.port or {'http': 80}.get(url.scheme, 443)}",
            *(["--no-sandbox"] if sys.platform != "win32" else []), "about:blank"])
        self.n, self.end, self.leaving = 0, time.monotonic() + START, False
        self.sessions, self.worlds = {}, {}
        self.fresh()
        self.ask("Browser.getVersion")

    def fresh(self) -> None:
        self.page = ""                            # our own page, and our session on it
        self.home: tuple[str, str] = ("", "")
        self.may_send = self.loaded = False
        self.status = 0                           # of the page itself
        self.methods: dict[str, str] = {}
        self.answers: list[int] = []              # to everything that was not only read

    def heard(self, m: dict[str, Any]) -> None:
        what, p, s = m.get("method"), m.get("params", {}), m.get("sessionId")
        if what == "Fetch.requestPaused":
            r = p["request"]
            u = urlsplit(r["url"])
            # Another site, or a page acting by itself.
            if (u.scheme, u.netloc) != self.home or r["method"] != "GET" and not self.may_send:
                self.send("Fetch.failRequest", {
                    "requestId": p["requestId"], "errorReason": "BlockedByClient"}, s)
            else:
                self.send("Fetch.continueRequest", {"requestId": p["requestId"]}, s)
        elif what == "Target.attachedToTarget":
            # Everything new waits until the same rule holds for it. A window is then closed at once:
            # until it runs, the page that opened it stands still. Workers that outlive the page
            # never start.
            t, new = p["targetInfo"], p["sessionId"]
            if t["targetId"] == self.page or not p["waitingForDebugger"]:
                return
            if t["type"] in ("page", "iframe", "worker"):
                self.guard(new, "window" if t["type"] == "page" else t["type"])
            if t["type"] not in ("iframe", "worker"):
                self.send("Target.closeTarget", {"targetId": t["targetId"]}, None)
        elif s != self.sessions.get(self.page):
            return
        elif what == "Network.requestWillBeSent":
            if "redirectResponse" in p:
                self.answered(p["requestId"], p["redirectResponse"])
            self.methods[p["requestId"]] = p["request"]["method"]
        elif what == "Network.responseReceived":
            self.answered(p["requestId"], p["response"])
            if p.get("type") == "Document" and p.get("frameId") == self.page:
                self.status = p["response"]["status"]
        elif what == "Page.loadEventFired":
            self.loaded = True

    def answered(self, request: str, response: dict[str, Any]) -> None:
        if self.methods.get(request, "GET") != "GET":
            self.answers.append(response["status"])

    def guard(self, s: str, kind: str = "page") -> None:
        for method, params in (
                ("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}),
                ("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True,
                                          "flatten": True}),
                ("Runtime.evaluate", {"expression": NO_SIDE_DOORS}) if kind == "worker" else
                ("Page.addScriptToEvaluateOnNewDocument", {
                    "source": NO_SIDE_DOORS, "runImmediately": True}),
                ("Runtime.runIfWaitingForDebugger", {})):
            if kind == "page":
                self.ask(method, s, **params)
            else:
                self.send(method, params, s)      # asked for from within another question

    def until(self, f: Callable[[], Any]) -> None:
        while not f():
            if time.monotonic() > self.end:
                raise TimeoutError
            self.ask("Browser.getVersion")        # whatever has happened is heard meanwhile
            time.sleep(0.01)

    def close(self) -> None:
        self.ws.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class Page:
    """One page in a session of its own, closed with everything in it."""

    def __init__(self, b: Hidden, req: dict[str, Any], path: str):
        base = urlsplit(req["base_url"])
        self.b, b.end = b, time.monotonic() + req["timeout"]
        b.fresh()
        b.home = (base.scheme, base.netloc)
        self.session = b.ask("Target.createBrowserContext", disposeOnDetach=True)[
            "browserContextId"]
        b.ask("Browser.setDownloadBehavior", behavior="deny", browserContextId=self.session)
        b.page = b.ask("Target.createTarget", url="about:blank",
                       browserContextId=self.session)["targetId"]
        self.s = b.sessions[b.page] = b.ask("Target.attachToTarget", targetId=b.page,
                                            flatten=True)["sessionId"]
        b.ask("Target.setAutoAttach", autoAttach=True, waitForDebuggerOnStart=True, flatten=True)
        b.guard(self.s)
        for x in ("Page", "Network", "DOM", "Accessibility"):
            b.ask(f"{x}.enable", self.s)
        b.ask("Network.setBypassServiceWorker", self.s, bypass=True)
        b.loaded = False                          # that was the empty page
        if "errorText" in b.ask("Page.navigate", self.s, url=req["base_url"] + path):
            raise NotFound("PAGE_NOT_AVAILABLE")
        b.until(lambda: b.loaded)
        if b.status != 200:
            raise NotFound("PAGE_NOT_AVAILABLE")
        self.world = b.ask("Page.createIsolatedWorld", self.s, frameId=b.page,
                           worldName="DeskPilot")["executionContextId"]

    def on(self, thing: str, script: str, *args: Any) -> Any:
        r = self.b.ask("Runtime.callFunctionOn", self.s, functionDeclaration=script, objectId=thing,
                       arguments=[{"value": a} for a in args], returnByValue=True)
        if "exceptionDetails" in r:
            raise Said
        return r["result"].get("value")

    def ask(self, script: str, *args: Any, value: bool = False) -> Any:
        r = self.b.ask("Runtime.callFunctionOn", self.s, functionDeclaration=script,
                       executionContextId=self.world, arguments=[{"value": a} for a in args],
                       returnByValue=value)
        if "exceptionDetails" in r:
            raise Said
        return r["result"].get("value" if value else "objectId")

    def labelled(self, name: str, code: str) -> str:
        if not (thing := self.ask(LABELLED, name)):
            raise NotFound(code)
        return thing

    def called(self, role: str, name: str, code: str) -> str:
        """The one thing of this kind with this name, as a screen reader would find it."""
        root = self.b.ask("DOM.getDocument", self.s, depth=0)["root"]["backendNodeId"]
        found = [n["backendDOMNodeId"] for n in self.b.ask(
            "Accessibility.queryAXTree", self.s, backendNodeId=root, role=role)["nodes"]
            if not n.get("ignored") and " ".join(str(
                n.get("name", {}).get("value", "")).split()) == name]
        if len(found) != 1:
            raise NotFound(code)
        return self.b.ask("DOM.resolveNode", self.s, backendNodeId=found[0],
                          executionContextId=self.world)["object"]["objectId"]

    def fill(self, box: str, value: str) -> None:
        if not self.on(box, CAN_FILL) or not self.on(box, READY, True):
            raise NotFound("FIELD_NOT_FOUND")
        if value:
            self.b.ask("Input.insertText", self.s, text=value)
        else:
            for kind in ("keyDown", "keyUp"):
                self.b.ask("Input.dispatchKeyEvent", self.s, type=kind, key="Delete",
                           windowsVirtualKeyCode=46)

    def place(self, thing: str) -> tuple[float, float] | None:
        """The middle of it, if a click there would reach it and nothing moves any more."""
        def middle():
            q = self.b.ask("DOM.getContentQuads", self.s, objectId=thing)["quads"]
            return (sum(q[0][::2]) / 4, sum(q[0][1::2]) / 4) if q else None
        try:
            self.b.ask("DOM.scrollIntoViewIfNeeded", self.s, objectId=thing)
            first = middle()
            time.sleep(STEADY)
            same = first is not None and first == middle()
            return first if same and self.on(thing, ENABLED) and self.on(
                thing, UNDER, *first) else None
        except Said:                              # it is not drawn, or gone
            return None

    def free(self, thing: str) -> tuple[float, float]:
        while not (at := self.place(thing)):      # a pop-up may cover it only for a moment
            if time.monotonic() > self.b.end:
                raise TimeoutError
        return at

    def press(self, at: tuple[float, float]) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.b.send("Input.dispatchMouseEvent", {
                "type": kind, "x": at[0], "y": at[1], "clickCount": 1,
                "button": "none" if kind == "mouseMoved" else "left"}, self.s)

    def close(self) -> None:
        self.b.end = time.monotonic() + 5
        self.b.may_send = False
        self.b.ask("Target.setAutoAttach", autoAttach=False, waitForDebuggerOnStart=False,
                   flatten=True)
        self.b.ask("Target.disposeBrowserContext", browserContextId=self.session)


class Browser:
    """One browser for one worker, and a new session for every request."""

    def __init__(self) -> None:
        self.browser: Hidden | None = None

    def _open(self, req: dict[str, Any], path: str) -> Page:
        url = urlsplit(req["base_url"])
        site = f"{url.scheme}://{url.netloc}"
        if self.browser is None or self.browser.site != site:
            self._leave()
            try:
                self.browser = Hidden(site)
            except (Lost, Said, OSError, TimeoutError) as why:       # no page is open yet
                print("browser did not start:", type(why).__name__, file=sys.stderr, flush=True)
                raise Lost from None
        try:
            return Page(self.browser, req, path)
        except (Lost, Said, NotFound, TimeoutError):
            self._leave()                         # half opened: the next one starts anew
            raise

    def _leave(self) -> None:
        if self.browser is not None:
            self.browser.close()
            self.browser = None

    def _close(self, page: Page | None) -> None:
        if page is not None:
            try:
                page.close()
            except (Lost, Said, TimeoutError):
                self._leave()

    def submit(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """Fill one form and press its button once."""
        form, page, sent = req["form"], None, False
        try:
            page = self._open(req, form["path"])
            filled = []
            for name, value in req["body"].items():
                box = page.labelled(form["labels"][name], "FIELD_NOT_FOUND")
                page.fill(box, value)
                filled.append((box, value))
            button = page.called("button", form["button"], "BUTTON_NOT_FOUND")
            at = page.free(button)
            if any(page.on(box, VALUE) != value for box, value in filled):
                raise NotFound("FIELD_CHANGED")
            if not may_send():
                return done("NOT_SENT", "STOPPED")
            page.b.answers.clear()
            page.b.may_send = sent = True
            page.press(at)
            page.b.until(lambda: page.b.answers)
            status = page.b.answers[0]
            return done("RESPONDED", f"HTTP_{status}", status=200 if status < 400 else status)
        except NotFound as exc:
            return done("NOT_SENT", str(exc))
        except TimeoutError:
            return done("UNKNOWN" if sent else "NOT_SENT", "TIMEOUT")
        except (Lost, Said, OSError):
            return done("UNKNOWN" if sent else "NOT_SENT", "BROWSER_ERROR")
        finally:
            self._close(page)

    def table(self, req: dict[str, Any]) -> dict[str, Any]:
        """Load the list page in a new session and read its table by its headings."""
        listing, page = req["list"], None
        try:
            page = self._open(req, f"{listing['path']}?{urlencode(req['query'])}")
            found = page.on(page.called("table", listing["table"], "TABLE_NOT_FOUND"), ROWS,
                            MAX_ROWS)
            heads, wanted = found["heads"], listing["columns"]
            if any(heads.count(h) != 1 for h in wanted.values()):
                raise NotFound("COLUMN_NOT_FOUND")
            if found["many"]:
                raise NotFound("TOO_MANY_ROWS")
            if any(len(cells) != len(heads) for cells in found["rows"]):
                raise NotFound("TABLE_SHAPE")
            items = [{k: cells[heads.index(h)] for k, h in wanted.items()}
                     for cells in found["rows"]]
            total = str(page.on(page.labelled(listing["total"], "TOTAL_NOT_FOUND"),
                                SHOWN)).strip()
            if not total.isdecimal():
                raise NotFound("TOTAL_NOT_FOUND")
            return done("RESPONDED", "OK", status=200, body={"items": items, "total": int(total)})
        except NotFound as exc:
            return done("UNKNOWN", str(exc))
        except (Lost, Said, OSError, TimeoutError):
            return done("UNKNOWN", "BROWSER_ERROR")
        finally:
            self._close(page)

    def about(self, req: dict[str, Any]) -> dict[str, Any]:
        """The application's own name, from the page head."""
        page = None
        try:
            page = self._open(req, req["path"])
            app, instance = (page.ask(META, f"application-{x}", value=True)
                             for x in ("name", "instance"))
            return done("RESPONDED", "OK", status=200, body={"app": app, "instance": instance})
        except (NotFound, Lost, Said, OSError, TimeoutError):
            return done("UNKNOWN", "PAGE_NOT_AVAILABLE")
        finally:
            self._close(page)
