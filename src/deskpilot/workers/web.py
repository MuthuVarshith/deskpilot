"""Works in the user's own browser, in a tab of its own.

It speaks the Chrome DevTools Protocol to a browser that the person has allowed to be reached. It
attaches only to a tab it opened, or one that such a tab opened. The person's other tabs are never
attached to. It never starts or closes the browser, changes how it presents itself, or hides that
it is automated. No error text here holds what was typed or what a page shows.

The scripts below are fixed and ours. They run apart from the page's own scripts. Nothing from a
model or a page becomes code: it is only ever passed as a value.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import struct
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..core.privacy.detectors import SENSITIVE_HEADER

ALLOW_LIMIT = 60.0                  # Chrome asks the person before it lets anyone in
MAX_ELEMENTS, MAX_NAME, MAX_VALUE, MAX_BODY = 2000, 300, 1000, 700_000
SETTLE, QUIET = 8.0, 0.15           # seconds: at most for a page to load, and between two looks
SHOW = 0.25                         # how long the element is marked before it is used

FIELDS = ("textbox", "searchbox", "combobox", "spinbutton")
PICKERS = ("Date", "DateTime", "InputTime")                       # Chrome's names for them
INTERACTIVE = (*FIELDS, *PICKERS, "button", "link", "checkbox", "radio", "switch", "tab",
               "menuitem", "menuitemcheckbox", "menuitemradio", "option", "slider", "listbox",
               "treeitem", "DisclosureTriangle", "ColorWell")
SET_BY_VALUE = ("date", "time", "month", "week", "datetime-local")
INLINE = {"SPAN", "B", "I", "EM", "STRONG", "SMALL", "FONT", "U", "SUP", "SUB", "MARK", "BDI",
          "TIME", "ABBR", "S", "DEL", "INS", "CODE"}
STATES = ("disabled", "checked", "selected", "required", "readonly", "pressed")

CODE = re.compile(
    r"\botp\b|otp[_-]?(code|input|field|box|digit)|one[ -]?time[ -]?(pass|code|pin)|"
    r"(verification|security|login|sign[ -]?in|sms|authentication|confirmation)[ -]?(code|pin)|"
    r"\b(2fa|mfa|totp)\b|digit code|code (we |was )?(sent|texted)|"
    r"ओटीपी|सत्यापन कोड|ఓటీపీ|ఓటిపి|ధృవీకరణ కోడ్|ಒಟಿಪಿ|ಓಟಿಪಿ|ಪರಿಶೀಲನಾ ಕೋಡ್", re.I)
NOT_CODE = re.compile(r"pin ?-?code|postal|\bzip\b|coupon|promo|country code|पिन ?कोड|పిన్ ?కోడ్|"
                      r"ಪಿನ್ ?ಕೋಡ್", re.I)
PASSWORD = re.compile(r"\bpass(word|code|phrase)\b|\b[mt]pin\b|पासवर्ड|"
                      r"పాస్\u200c?వర్డ్|ಪಾಸ್\u200c?ವರ್ಡ್", re.I)
CARD = re.compile(r"card[ _-]?(number|num|no\b|holder|pin)|cardnumber|name on (the )?card|"
                  r"\bcv[vcn]2?\b|\bcsc\b|\bvalid (thru|till|until)\b|\b(credit|debit) card\b|"
                  r"\bupi\b|\bvpa\b|expiry (date|month|year)|कार्ड नंबर|కార్డ్ నంబర్|ಕಾರ್ಡ್ ಸಂಖ್ಯೆ", re.I)
# A "security code" is the one on a card when the page speaks of cards.
CARD_CODE = re.compile(r"security code", re.I)
CARD_PAGE = re.compile(r"\bcv[vc]2?\b|\bcard (ending|number|details)\b|\b(saved|credit|debit|your) cards?\b|"
                       r"\b(visa|mastercard|rupay|amex)\b", re.I)
CAPTCHA_HOSTS = ("hcaptcha.com", "challenges.cloudflare.com", "arkoselabs.com", "funcaptcha.com",
                 "captcha-delivery.com", "geetest.com", "recaptcha.net")
CAPTCHA_ANSWERS = ("g-recaptcha-response", "h-captcha-response", "cf-turnstile-response")
PAYMENT_HOSTS = ("stripe.com", "stripe.network", "razorpay.com", "payu.in", "payu.com",
                 "paytm.in", "paytm.com", "billdesk.com", "cashfree.com", "phonepe.com",
                 "paypal.com", "juspay.in", "ccavenue.com", "adyen.com", "braintreegateway.com",
                 "checkout.com", "easebuzz.in", "instamojo.com", "worldpay.com")


def done(outcome: str, code: str, **kw: Any) -> dict[str, Any]:
    return {"outcome": outcome, "detail_code": code, **kw}


class Refused(Exception):
    """Nothing was sent. The argument is one of our own fixed codes."""


class Lost(Exception):
    """The browser, or the way to it, is gone."""


class Said(Exception):
    """The browser refused one command. Its words are not kept: they can hold page content."""


# -- the way to the browser ---------------------------------------------------------------

def user_data(browser: Any) -> Path:
    if isinstance(browser, dict):
        return Path(browser["user_data"])
    if browser not in ("chrome", "msedge"):
        raise Refused("BROWSER_NOT_REACHABLE")
    if sys.platform == "win32":
        part = {"chrome": "Google/Chrome", "msedge": "Microsoft/Edge"}[browser]
        return Path(os.environ.get("LOCALAPPDATA", "")) / part / "User Data"
    return Path.home() / ".config" / {"chrome": "google-chrome", "msedge": "microsoft-edge"}[
        browser]


class Socket:
    """A WebSocket to this computer only (RFC 6455): what DevTools needs and nothing more."""

    def __init__(self, port: int, path: str, timeout: float):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=min(timeout, 5))
        try:
            key = base64.b64encode(secrets.token_bytes(16)).decode()
            self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
                            ).encode())
            self.s.settimeout(timeout)
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                c = self.s.recv(1)               # what follows the head belongs to the first frame
                if not c or len(head) > 8000:
                    raise Lost
                head += c
            proof = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            if not head.startswith(b"HTTP/1.1 101") or proof.encode() not in head:
                raise Lost
        except BaseException:
            self.s.close()
            raise
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buffer, self.parts = b"", []

    def frame(self, kind: int, data: bytes) -> None:
        n, mask = len(data), secrets.token_bytes(4)
        head = bytes([0x80 | kind]) + (
            bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n)
            if n < 65536 else bytes([0xFF]) + struct.pack(">Q", n))
        covered = (int.from_bytes(data, "big") ^ int.from_bytes(
            (mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big") if n else b""
        self.s.settimeout(10)
        self.s.sendall(head + mask + covered)

    def _need(self, n: int, end: float) -> None:
        while len(self.buffer) < n:
            self.s.settimeout(max(end - time.monotonic(), 0.001))
            got = self.s.recv(1 << 18)
            if not got:
                raise Lost
            self.buffer += got

    def receive(self, end: float) -> str:
        """A time limit leaves everything in place, so the next call goes on correctly."""
        while True:
            self._need(2, end)
            first, n, at = self.buffer[0], self.buffer[1] & 127, 2
            if n > 125:
                at = 4 if n == 126 else 10
                self._need(at, end)
                n = int.from_bytes(self.buffer[2:at], "big")
            self._need(at + n, end)
            data, self.buffer = self.buffer[at:at + n], self.buffer[at + n:]
            kind = first & 15
            if kind == 8:
                raise Lost
            if kind == 9:
                self.frame(10, data)
            elif kind < 3:
                self.parts.append(data)
                if first & 0x80:
                    whole, self.parts = b"".join(self.parts), []
                    return whole.decode("utf-8", "replace")


class Browser:
    """One connection. Commands go to the browser itself or to one of our tabs."""

    def __init__(self, folder: Path, timeout: float):
        try:
            port, path = (folder / "DevToolsActivePort").read_text().split()[:2]
            if not re.fullmatch(r"/devtools/browser/[\w-]+", path):
                raise ValueError
            self.ws = Socket(int(port), path, timeout)
        except (OSError, ValueError, Lost):
            raise Refused("BROWSER_NOT_REACHABLE") from None
        self.n, self.end = 0, 0.0
        self.leaving = False                              # we were asked to open another page
        self.sessions: dict[str, str] = {}                # tab: our session on it
        self.worlds: dict[str, tuple[str, int]] = {}      # tab: page, and where our scripts run

    def send(self, method: str, params: dict[str, Any], session: str | None) -> int:
        self.n += 1
        try:
            self.ws.frame(1, json.dumps({
                "id": self.n, "method": method, "params": params,
                **({"sessionId": session} if session else {})}).encode())
        except OSError:
            raise Lost from None
        return self.n

    def ask(self, method: str, session: str | None = None, **params: Any) -> dict[str, Any]:
        mine = self.send(method, params, session)
        while True:
            try:
                m = json.loads(self.ws.receive(self.end))
            except TimeoutError:
                raise
            except (OSError, ValueError):
                raise Lost from None
            if m.get("id") == mine:
                if "error" in m:
                    raise Said
                return m.get("result", {})
            if m.get("method") == "Page.javascriptDialogOpening":
                leave = self.leaving and m["params"].get("type") == "beforeunload"
                self.send("Page.handleJavaScriptDialog", {"accept": leave}, m.get("sessionId"))
            elif m.get("method") == "Target.detachedFromTarget":
                gone = m["params"].get("sessionId")
                self.sessions = {t: s for t, s in self.sessions.items() if s != gone}


# -- the scripts --------------------------------------------------------------------------

LOADED = ("[document.readyState, document.getElementsByTagName('*').length, "
          "performance.getEntriesByType('resource').length, location.href].join('|')")
UNDER = """function(x, y) {
  let hit = document.elementFromPoint(x, y);
  while (hit && hit.shadowRoot && hit.shadowRoot.elementFromPoint(x, y)
         && hit.shadowRoot.elementFromPoint(x, y) !== hit)
    hit = hit.shadowRoot.elementFromPoint(x, y);
  const me = this.nodeType === 1 ? this : this.parentElement;
  if (!hit || !me) return false;
  for (let e = hit; e; e = e.parentNode || e.host) {
    if (e === me) return true;
    // Another button inside this element would get the click.
    if (e.matches && e.matches('a[href],button,[role=button],input[type=submit],input[type=image]'))
      return false;
    if (me.labels && [...me.labels].includes(e)) return !hit.closest('a,button');
  }
  return false; }"""
LABEL = "function() { return (this.labels && this.labels[0]) || null; }"
LENGTH = "function() { return (this.value || '').length; }"
BOXES = """function() { return this.maxLength === 1
  && document.querySelectorAll('input[maxlength="1"]').length >= 4; }"""
READY = """function(replace) {
  if (this.ownerDocument.activeElement !== this && !this.contains(document.activeElement)
      && !(this.getRootNode().activeElement === this)) this.focus();
  if (typeof this.value === 'string') {
    if (replace) this.select();
    else try { this.setSelectionRange(this.value.length, this.value.length); } catch (e) {}
  } else {
    const r = document.createRange(), s = getSelection();
    r.selectNodeContents(this);
    if (!replace) r.collapse(false);
    s.removeAllRanges(); s.addRange(r);
  }
  return this.getRootNode().activeElement === this; }"""
FOCUSED = "function() { return this.getRootNode().activeElement === this; }"
# Before letter i of a code: is the keyboard still in a code field? Moves on to the next box.
CODE_PLACE = """function(i) {
  const now = this.getRootNode().activeElement;
  if (this.maxLength !== 1) return now === this;
  const all = [...this.getRootNode().querySelectorAll('input[maxlength="1"]')];
  const want = all[all.indexOf(this) + i];
  if (!want || !all.includes(now)) return false;
  if (now !== want) want.focus();
  return this.getRootNode().activeElement === want; }"""
SET_VALUE = """function(v) {
  const old = this.value;
  this.value = v;
  if (this.value !== v) { this.value = old; return false; }
  this.dispatchEvent(new Event('input', {bubbles: true}));
  this.dispatchEvent(new Event('change', {bubbles: true}));
  return true; }"""
FIND_OPTION = """function(name) {
  const clean = (s) => s.replace(/\\s+/g, ' ').trim();
  const fit = [...this.options].filter((o) => clean(o.label || o.text) === name);
  return fit.length === 1 && !fit[0].disabled ? fit[0].index : -1; }"""
CHOOSE = """function(i) {
  this.selectedIndex = i;
  this.dispatchEvent(new Event('input', {bubbles: true}));
  this.dispatchEvent(new Event('change', {bubbles: true}));
  return true; }"""


# -- what a page shows --------------------------------------------------------------------

def tidy(v: Any) -> str:
    return " ".join(str(v if v is not None else "").split())


def attributes(node: dict[str, Any]) -> dict[str, str]:
    a = node.get("attributes", [])
    return {k.lower(): v for k, v in zip(a[::2], a[1::2], strict=False)}


def kind_of(node: dict[str, Any], name: str, boxes: bool = False) -> str:
    """Fields that only the person fills in. A card's CVV is no sign-in code. CODE comes before
    PASSWORD: some sites hide codes like passwords."""
    if node.get("nodeName") not in ("INPUT", "TEXTAREA"):
        return ""
    a = attributes(node)
    auto, kind = a.get("autocomplete", "").lower(), a.get("type", "text").lower()
    if kind in ("checkbox", "radio", "button", "submit", "reset", "image", "file", "hidden"):
        return ""
    said = " ".join((name, *(a.get(k, "") for k in ("name", "id", "placeholder", "aria-label"))))
    said = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", said).replace("_", " ")
    if auto.startswith("cc-") or " cc-" in auto:
        return "CARD"
    if "one-time-code" in auto:
        return "CODE"
    if CARD.search(said):
        return "CARD"
    if boxes or CODE.search(said) and not NOT_CODE.search(said):
        return "CODE"
    return "PASSWORD" if kind == "password" or PASSWORD.search(said) else ""


def on(host: str, known: tuple[str, ...]) -> bool:
    return any(host == h or host.endswith("." + h) for h in known)


def frame_kind(src: str) -> str:
    u = urlsplit(src)
    host = u.hostname or ""
    if "size=invisible" in src:
        return ""
    if on(host, CAPTCHA_HOSTS) or on(host, ("google.com", "gstatic.com")) \
            and u.path.startswith("/recaptcha/"):
        return "CAPTCHA"
    return "PAYMENT" if on(host, PAYMENT_HOSTS) else ""


def asks_for_a_card(frame: dict[str, Any]) -> bool:
    """A frame of the same site: is there a card field in it, or in a frame inside it?"""
    if "contentDocument" not in frame:
        return False
    dom = Dom(frame["contentDocument"])
    labels = {attributes(dom.nodes[i]).get("for"): dom.text(i) for i in dom.named("LABEL")}

    def said(i: int) -> str:
        up = i
        while up and dom.nodes[up].get("nodeName") != "LABEL":
            up = dom.parent.get(up, 0)
        return labels.get(attributes(dom.nodes[i]).get("id"), "") + (dom.text(up) if up else "")
    return any(kind_of(dom.nodes[i], said(i)) == "CARD" for i in dom.named("INPUT")) or any(
        frame_kind(attributes(dom.nodes[i]).get("src", "")) == "PAYMENT"
        or asks_for_a_card(dom.nodes[i]) for i in dom.named("IFRAME"))


class Dom:
    """The page's own tree, by the numbers that every connection shares."""

    def __init__(self, root: dict[str, Any]):
        self.nodes: dict[int, dict[str, Any]] = {}
        self.parent: dict[int, int] = {}
        todo = [(root, 0)]
        while todo:
            n, above = todo.pop()
            i = n["backendNodeId"]
            self.nodes[i], self.parent[i] = n, above
            below = [*(s for s in n.get("shadowRoots", [])
                       if s.get("shadowRootType") != "user-agent"), *n.get("children", [])]
            todo += [(c, i) for c in reversed(below)]

    def named(self, name: str) -> list[int]:
        return [i for i, n in self.nodes.items() if n.get("nodeName") == name]

    def text(self, i: int) -> str:
        """Also text that is kept from screen readers: a button must not be called one thing and
        show another."""
        out, todo = [], [self.nodes.get(i, {})]
        while todo:
            n = todo.pop()
            if n.get("nodeName") in ("SCRIPT", "STYLE", "TEMPLATE", "OPTION"):
                continue
            a = attributes(n)
            if "hidden" in a or re.search(r"display\s*:\s*none", a.get("style", "")):
                continue
            if n.get("nodeType") == 3:
                out.append(n.get("nodeValue", ""))
            if n.get("nodeName") == "IMG":
                out.append(a.get("alt", ""))
            todo += reversed([*n.get("shadowRoots", []), *n.get("children", [])])
        return tidy(" ".join(out))

    def block(self, i: int) -> int:
        i = self.parent.get(i, 0)
        while i and self.nodes[i].get("nodeName") in INLINE:
            i = self.parent.get(i, 0)
        return i

    def options(self, i: int) -> list[str]:
        out, todo = [], [self.nodes[i]]
        while todo:
            n = todo.pop()
            if n.get("nodeName") == "OPTION":
                out.append((tidy(attributes(n).get("label")) or tidy(" ".join(
                    c.get("nodeValue", "") for c in n.get("children", []))))[:MAX_NAME])
            else:
                todo += reversed(n.get("children", []))
        return out[:300]


def states(ax: dict[str, Any]) -> list[str]:
    p = {x["name"]: x["value"].get("value") for x in ax.get("properties", [])}
    out = [s for s in STATES if p.get(s) in (True, "true")]
    out += ["partly checked"] if p.get("checked") == "mixed" else []
    out += ["invalid"] if p.get("invalid") not in (None, False, "false") else []
    return out + ([] if "expanded" not in p else ["expanded" if p["expanded"] else "collapsed"])


def listed(tree: list[dict[str, Any]], dom: Dom, pressable: set[int]) -> list[dict[str, Any]]:
    """In the order of the page. Texts of one line are one element, so that a number in several
    pieces can still be recognised, and hidden if it must be."""
    by = {n["nodeId"]: n for n in tree}
    boxes = sum(attributes(dom.nodes[i]).get("maxlength") == "1"
                for i in dom.named("INPUT")) >= 4
    role = lambda n: n.get("role", {}).get("value", "")
    name = lambda n: tidy(n.get("name", {}).get("value"))
    named = {name(n) for n in tree if not n.get("ignored") and role(n) in INTERACTIVE}

    def day(n: dict[str, Any]) -> bool:
        """A cell of a calendar that is itself the button."""
        todo = [by[c] for c in n.get("childIds", []) if c in by]
        while todo:
            x = todo.pop()
            if role(x) in INTERACTIVE and not x.get("ignored"):
                return False
            todo += [by[c] for c in x.get("childIds", []) if c in by]
        i = n.get("backendDOMNodeId", 0)
        return i in pressable or "tabindex" in attributes(dom.nodes.get(i, {}))
    out: list[dict[str, Any]] = []
    todo: list[tuple[dict[str, Any], str, bool]] = [(tree[0], "", False)] if tree else []
    while todo:
        n, covered, label = todo.pop()
        i, r, t = n.get("backendDOMNodeId", 0), role(n), name(n)
        node = dom.nodes.get(i, {})
        inside = True
        if n.get("ignored"):
            pass
        elif r in INTERACTIVE or r == "gridcell" and day(n):
            e = {"id": i, "role": r, "name": t[:MAX_NAME],
                 "value": tidy(n.get("value", {}).get("value"))[:MAX_VALUE], "state": states(n),
                 "kind": kind_of(node, t, boxes and attributes(node).get("maxlength") == "1")}
            shown = dom.text(i) if node.get("nodeName") not in ("INPUT", "SELECT", "TEXTAREA") \
                else ""
            if node.get("nodeName") == "INPUT" and r == "button":     # its face, not its name
                face = attributes(node)
                shown = tidy(face.get("value") or face.get("alt"))
            if r in FIELDS or r in PICKERS or r == "listbox":
                inside = r == "listbox" and node.get("nodeName") != "SELECT" or \
                    node.get("nodeName") not in ("INPUT", "SELECT", "TEXTAREA") and r == "combobox"
                shown = "" if r != "combobox" or not inside else shown
            if node.get("nodeName") == "SELECT":
                e["options"] = dom.options(i)
            if shown and shown != t:
                e["text"] = shown[:MAX_NAME]
            if node.get("nodeName") in ("INPUT", "TEXTAREA") and not e["kind"] \
                    and r in FIELDS and SENSITIVE_HEADER.search(f"{t} " + " ".join(
                        attributes(node).get(k, "") for k in ("name", "id", "placeholder"))) \
                    and not NOT_CODE.search(t):
                e["hide"] = True
            out.append(e)
            covered = f"{covered} {t} {shown}"
        elif r == "heading" and t:
            out.append({"id": i, "role": "Heading", "name": t[:MAX_NAME], "value": "",
                        "state": [], "kind": ""})
            covered = f"{covered} {t}"
        elif r == "StaticText":
            inside = False
            if t and t not in covered and not (label and t in named):
                up, near = i, False
                for _ in range(4):
                    near = near or up in pressable and dom.nodes[up].get(
                        "nodeName") not in ("BODY", "HTML", "#document", "FORM")
                    up = dom.parent.get(up, 0)
                block, last = dom.block(i), out[-1] if out else {}
                above = dom.parent.get(i, 0)
                a = attributes(dom.nodes.get(above, {}))
                alone = above in pressable and dom.nodes[above].get("nodeName") in INLINE \
                    or bool({"tabindex", "aria-label", "role", "onclick"} & set(a))
                if alone:                                 # a day, or one of several choices
                    out.append({"id": i, "role": "Text", "name": t[:MAX_VALUE], "value": "",
                                "state": ["clickable"] if near else [], "kind": "", "block": -i})
                    if tidy(a.get("aria-label")) not in ("", t):
                        out[-1]["text"] = tidy(a["aria-label"])[:MAX_NAME]
                elif last.get("role") == "Text" and last["block"] == block:
                    last["name"] = f"{last['name']} {t}"[:MAX_VALUE]
                else:
                    out.append({"id": i, "role": "Text", "name": t[:MAX_VALUE], "value": "",
                                "state": ["clickable"] if near else [], "kind": "",
                                "block": block})
        elif r in ("image", "img") and t and t not in covered:
            out.append({"id": i, "role": "Image", "name": t[:MAX_NAME], "value": "",
                        "state": [], "kind": ""})
        if inside:
            todo += [(by[c], covered, label or r == "LabelText")
                     for c in reversed(n.get("childIds", [])) if c in by]
    speaks_of_cards = CARD_PAGE.search(" ".join(
        n.get("nodeValue", "") for n in dom.nodes.values() if n.get("nodeType") == 3)) or any(
        e["kind"] == "CARD" for e in out)
    for e in out:
        e.pop("block", None)
        if e["kind"] == "CODE" and speaks_of_cards and CARD_CODE.search(e["name"]) \
                and "one-time-code" not in attributes(dom.nodes[e["id"]]).get("autocomplete", ""):
            e["kind"] = "CARD"
    return out


# -- the driver ---------------------------------------------------------------------------

class Web:
    def __init__(self, acting: bool):
        self.acting = acting
        self.browser: Browser | None = None
        self.where: Any = None
        self.opener: dict[str, str] = {}                  # a tab, and the tab that opened it

    # -- connections

    def _connect(self, req: dict[str, Any]) -> Browser:
        end = time.monotonic() + req["timeout"]
        if self.browser is not None and self.where == req["browser"]:
            self.browser.end = end
            try:
                self.browser.ask("Browser.getVersion")
                return self.browser
            except (Lost, Said, TimeoutError):
                pass
        self._leave()
        self.browser = Browser(user_data(req["browser"]), min(ALLOW_LIMIT, req["timeout"]))
        self.where, self.browser.end = req["browser"], max(end, time.monotonic() + 5)
        return self.browser

    def _leave(self) -> None:
        if self.browser is not None:
            self.browser.ws.s.close()
            self.browser = None

    def _attach(self, tab: str) -> str:
        b = self.browser
        if tab not in b.sessions:
            try:
                b.sessions[tab] = b.ask("Target.attachToTarget", targetId=tab, flatten=True)[
                    "sessionId"]
            except Said:
                raise Refused("TAB_IS_GONE") from None
        s = b.sessions[tab]
        try:                                              # a question that was open already: no
            b.ask("Page.handleJavaScriptDialog", s, accept=False)
        except Said:
            pass
        if tab not in b.sessions:
            raise Refused("TAB_IS_GONE")
        b.ask("Page.enable", s)
        return s

    def _tabs(self) -> dict[str, dict[str, Any]]:
        """Only the numbers of other tabs are looked at, to find the ones ours opened."""
        return {t["targetId"]: t for t in self.browser.ask("Target.getTargets")["targetInfos"]
                if t["type"] == "page"}

    def _newest(self, tab: str) -> str:
        tabs = self._tabs()
        while True:
            new = [t for t, x in tabs.items() if x.get("openerId") == tab
                   and t not in self.opener]
            for t in new:
                self.opener[t] = tab
            if new:
                tab = new[-1]
            elif tab in tabs:
                # A tab we were told about earlier, and that is still open, stays the newest.
                later = [t for t, o in self.opener.items() if o == tab and t in tabs]
                if not later:
                    return tab
                tab = later[-1]
            elif tab in self.opener:                      # it closed itself: back to its opener
                closed, tab = tab, self.opener[tab]
                self.opener = {t: o for t, o in self.opener.items() if t != closed}
            else:
                raise Refused("TAB_IS_GONE")

    # -- one page

    def _page(self, s: str) -> tuple[str, str]:
        f = self.browser.ask("Page.getFrameTree", s)["frameTree"]["frame"]
        return f["loaderId"], f["url"] + f.get("urlFragment", "")

    def _world(self, tab: str, s: str) -> int:
        """Our scripts see the page, but the page's scripts cannot change what ours use."""
        b = self.browser
        f = b.ask("Page.getFrameTree", s)["frameTree"]["frame"]
        old = b.worlds.get(tab)
        if old is None or old[0] != f["loaderId"]:
            b.worlds[tab] = (f["loaderId"], b.ask(
                "Page.createIsolatedWorld", s, frameId=f["id"], worldName="DeskPilot")[
                    "executionContextId"])
        return b.worlds[tab][1]

    def _run(self, tab: str, s: str, node: int, script: str, *args: Any, value: bool = True
             ) -> Any:
        b = self.browser
        o = b.ask("DOM.resolveNode", s, backendNodeId=node,
                  executionContextId=self._world(tab, s))["object"]["objectId"]
        r = b.ask("Runtime.callFunctionOn", s, functionDeclaration=script, objectId=o,
                  arguments=[{"value": a} for a in args], returnByValue=value)
        if "exceptionDetails" in r:
            raise Said
        return r["result"].get("value") if value else r["result"].get("objectId")

    def _settle(self, tab: str, s: str) -> None:
        b, before = self.browser, None
        limit = min(time.monotonic() + SETTLE, b.end - 2)
        same = 0
        while time.monotonic() < limit and same < 2:
            try:
                now = b.ask("Runtime.evaluate", s, expression=LOADED, returnByValue=True,
                            contextId=self._world(tab, s))["result"].get("value")
            except Said:                                  # it is just moving to another page
                b.worlds.pop(tab, None)
                now = None
            same = same + 1 if now and now == before and now.startswith("complete") else 0
            before = now
            time.sleep(QUIET)

    def _box(self, s: str, node: int) -> tuple[float, float, float, float] | None:
        try:
            q = self.browser.ask("DOM.getBoxModel", s, backendNodeId=node)["model"]["border"]
        except Said:
            return None
        xs, ys = q[::2], q[1::2]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)

    # -- reading

    def screen(self, req: dict[str, Any]) -> dict[str, Any]:
        def read() -> dict[str, Any]:
            tab = self._newest(req["tab"])
            for _ in range(4):
                s = self._attach(tab)
                self._settle(tab, s)
                if (newest := self._newest(tab)) != tab:
                    tab = newest
                    continue
                try:
                    body = self._read(tab, s)
                except Said:                              # the page changed while it was read
                    self.browser.worlds.pop(tab, None)
                    continue
                if body["loader"] == self._page(s)[0]:
                    return done("RESPONDED", "OK", body=body)
            return done("UNKNOWN", "PAGE_KEEPS_CHANGING")
        return self._safely(req, read, reading=True)

    def _read(self, tab: str, s: str) -> dict[str, Any]:
        b = self.browser
        loader, url = self._page(s)
        dom = Dom(b.ask("DOM.getDocument", s, depth=-1, pierce=True)["root"])
        drawn = b.ask("DOMSnapshot.captureSnapshot", s, computedStyles=[])["documents"][0]
        shot, layout = drawn["nodes"], drawn["layout"]
        rects = {shot["backendNodeId"][i]: [round(x) for x in r]
                 for i, r in zip(layout["nodeIndex"], layout["bounds"], strict=True)}
        pressable = {shot["backendNodeId"][i] for i in shot.get("isClickable", {}).get("index", [])}
        found = listed(b.ask("Accessibility.getFullAXTree", s)["nodes"], dom, pressable)
        for e in found[:MAX_ELEMENTS]:
            e["rect"] = rects.get(e["id"])                # tells what stands beside a label
            if e.pop("hide", False) or e["kind"]:
                e["value"] = ""
                e.pop("text", None)
                e["length"] = self._run(tab, s, e["id"], LENGTH)
                e["state"] += ["filled"] if e["length"] else []
        answered = any(
            attributes(n).get("name") in CAPTCHA_ANSWERS and self._run(tab, s, i, LENGTH)
            for i, n in dom.nodes.items() if n.get("nodeName") in ("INPUT", "TEXTAREA"))
        frames = []
        for i in dom.named("IFRAME"):
            a, box = attributes(dom.nodes[i]), self._box(s, i)
            kind = frame_kind(a.get("src", ""))
            if not kind and (CARD.search(a.get("title", "")) or asks_for_a_card(dom.nodes[i])):
                kind = "PAYMENT"
            if box is None or box[2] < 60 or box[3] < (8 if kind == "PAYMENT" else 20) \
                    or box[0] < -2000 or box[1] < -5000 and kind == "CAPTCHA":
                continue
            frames.append({"host": (urlsplit(a.get("src", "")).hostname or "")[:MAX_NAME],
                           "title": tidy(a.get("title"))[:MAX_NAME],
                           "kind": "" if kind == "CAPTCHA" and answered else kind})
        title = tidy(dom.text(dom.named("TITLE")[0]) if dom.named("TITLE") else "")
        body = {"tab": tab, "url": url, "title": title[:MAX_NAME], "loader": loader,
                "elements": found[:MAX_ELEMENTS], "frames": frames[:50],
                "cut": len(found) > MAX_ELEMENTS}
        while len(json.dumps(body)) > MAX_BODY:
            body["elements"] = body["elements"][:len(body["elements"]) * 3 // 4]
            body["cut"] = True
        return body

    # -- acting

    def _safely(self, req: dict[str, Any], work: Callable[[], dict[str, Any]],
                reading: bool = False) -> dict[str, Any]:
        """After the first input, a failure means only that the result is not known."""
        self.sent = False
        try:
            self._connect(req)
            return work()
        except Refused as why:
            code = str(why)
        except TimeoutError:
            code = "TIMEOUT"
        except Lost:
            self._leave()
            code = "BROWSER_NOT_REACHABLE"
        except (Said, OSError):
            code = "ELEMENT_IS_GONE" if not reading else "PAGE_NOT_READ"
        return done("UNKNOWN" if self.sent or reading else "NOT_SENT", code)

    def _go(self, may_send: Callable[[], bool]) -> None:
        if not may_send():
            raise Refused("STOPPED")
        self.sent = True

    def _element(self, req: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
        """The session, the element, and which kind of field it is, if it is still the same."""
        b, tab = self.browser, req["tab"]
        s = self._attach(tab)
        if self._page(s)[0] != req["loader"]:
            raise Refused("PAGE_CHANGED")
        try:
            node = b.ask("DOM.describeNode", s, backendNodeId=req["node"])["node"]
            ax = b.ask("Accessibility.getPartialAXTree", s, backendNodeId=req["node"],
                       fetchRelatives=False)["nodes"][0]
        except (Said, IndexError):
            raise Refused("ELEMENT_IS_GONE") from None
        role, name = ax.get("role", {}).get("value"), tidy(ax.get("name", {}).get("value"))
        if req["role"] in ("Text", "Image"):              # a line can hold several texts
            same = bool(name) and req["name"].startswith(name[:MAX_NAME])
        else:
            same = role == {"Heading": "heading"}.get(req["role"], req["role"]) \
                and name[:MAX_NAME] == req["name"]
        if ax.get("ignored") or not same:
            raise Refused("ELEMENT_IS_GONE")
        if "disabled" in states(ax):
            raise Refused("ELEMENT_IS_DISABLED")
        boxes = node["nodeName"] == "INPUT" and self._run(tab, s, req["node"], BOXES)
        return s, node, kind_of(node, name, boxes)

    def _point(self, tab: str, s: str, node: int) -> tuple[float, float]:
        b = self.browser
        try:
            b.ask("DOM.scrollIntoViewIfNeeded", s, backendNodeId=node)
        except Said:
            pass                                          # hidden by the page; its label may show
        quads: list[list[float]] = []
        try:
            quads = b.ask("DOM.getContentQuads", s, backendNodeId=node)["quads"]
        except Said:
            pass
        view = b.ask("Page.getLayoutMetrics", s)["cssLayoutViewport"]
        w, h = view["clientWidth"], view["clientHeight"]
        for own in (True, False):
            if not own:                                   # a hidden box behind a drawn label
                label = self._run(tab, s, node, LABEL, value=False)
                if not label:
                    break
                try:
                    quads = b.ask("DOM.getContentQuads", s, objectId=label)["quads"]
                except Said:
                    break
            for q in quads:
                x0, x1 = max(min(q[::2]), 0), min(max(q[::2]), w)
                y0, y1 = max(min(q[1::2]), 0), min(max(q[1::2]), h)
                if x1 - x0 < 2 or y1 - y0 < 2:
                    continue
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                if self._run(tab, s, node, UNDER, x, y):
                    return x, y
        raise Refused("COVERED")

    def _show(self, s: str, node: int) -> None:
        """A frame around the element, so the person sees where DeskPilot works."""
        b, color = self.browser, {"r": 20, "g": 120, "b": 90}
        try:
            b.ask("DOM.enable", s)
            b.ask("Overlay.enable", s)
            b.ask("Overlay.highlightNode", s, backendNodeId=node, highlightConfig={
                "borderColor": {**color, "a": 0.9}, "contentColor": {**color, "a": 0.2}})
            time.sleep(SHOW)
            b.ask("Overlay.hideHighlight", s)
            b.ask("Overlay.disable", s)
        except Said:
            pass

    def _press(self, req: dict[str, Any], s: str, may_send: Callable[[], bool]) -> None:
        b, node = self.browser, req["node"]
        self._point(req["tab"], s, node)
        self._show(s, node)
        x, y = self._point(req["tab"], s, node)
        if self._page(s)[0] != req["loader"]:
            raise Refused("PAGE_CHANGED")
        mouse = lambda kind, **kw: b.ask("Input.dispatchMouseEvent", s, type=kind, x=x, y=y, **kw)
        if not may_send():
            raise Refused("STOPPED")
        mouse("mouseMoved")
        if not self._run(req["tab"], s, node, UNDER, x, y):       # a menu can open under the mouse
            raise Refused("COVERED")
        self._go(may_send)
        mouse("mousePressed", button="left", buttons=1, clickCount=1)
        mouse("mouseReleased", button="left", buttons=0, clickCount=1)

    def _letter(self, s: str, c: str) -> None:
        b = self.browser
        if not (c.isascii() and c.isprintable()):
            b.ask("Input.insertText", s, text=c)
            return
        code = {"windowsVirtualKeyCode": ord(c.upper())} if c.isalnum() or c == " " else {}
        b.ask("Input.dispatchKeyEvent", s, type="keyDown", key=c, text=c, **code)
        b.ask("Input.dispatchKeyEvent", s, type="keyUp", key=c, **code)

    def open(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            if urlsplit(req["url"]).scheme not in ("http", "https"):
                raise Refused("NOT_A_WEB_ADDRESS")
            tab, b = req.get("tab"), self.browser
            if tab and tab not in self._tabs():
                raise Refused("TAB_IS_GONE")
            self._go(may_send)
            tab = tab or b.ask("Target.createTarget", url="about:blank")["targetId"]
            s = self._attach(tab)
            b.leaving = True
            try:
                r = b.ask("Page.navigate", s, url=req["url"])
            finally:
                b.leaving = False
            if r.get("errorText"):
                return done("UNKNOWN", "PAGE_NOT_AVAILABLE", body={"tab": tab})
            return done("RESPONDED", "OK", body={"tab": tab})
        return self._safely(req, work)

    def click(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            s, _, _ = self._element(req)
            self._press(req, s, may_send)
            return done("RESPONDED", "OK", body={"sent": True})
        return self._safely(req, work)

    def type(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            s, node, kind = self._element(req)
            if kind:
                raise Refused(f"{kind}_FIELD")
            if req["role"] not in (*FIELDS, *PICKERS) or node["nodeName"] == "SELECT":
                raise Refused("NOT_A_FIELD")
            tab, a, text = req["tab"], attributes(node), req["text"]
            if "readonly" in a:
                raise Refused("NOT_A_FIELD")
            if a.get("type", "").lower() in SET_BY_VALUE:
                self._show(s, req["node"])
                self._go(may_send)
                if not self._run(tab, s, req["node"], SET_VALUE, text):
                    self.sent = False
                    raise Refused("WRONG_FORMAT")
                return done("RESPONDED", "OK", body={"sent": True})
            if node["nodeName"] == "INPUT":
                text = " ".join(text.splitlines())
            self._press(req, s, may_send)
            if not self._run(tab, s, req["node"], READY, bool(req.get("replace"))):
                raise Refused("FOCUS_LOST")
            for c in text:
                if not may_send():
                    raise Refused("STOPPED")
                if not self._run(tab, s, req["node"], FOCUSED):
                    raise Refused("FOCUS_LOST")
                self._letter(s, c)
            return done("RESPONDED", "OK", body={"sent": True})
        return self._safely(req, work)

    def choose(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            s, node, _ = self._element(req)
            if node["nodeName"] != "SELECT":
                raise Refused("NOT_A_FIELD")
            at = self._run(req["tab"], s, req["node"], FIND_OPTION, tidy(req["option"]))
            if at is None or at < 0:
                raise Refused("NO_SUCH_OPTION")
            self._point(req["tab"], s, req["node"])
            self._show(s, req["node"])
            self._go(may_send)
            self._run(req["tab"], s, req["node"], CHOOSE, at)
            return done("RESPONDED", "OK", body={"sent": True})
        return self._safely(req, work)

    def code(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        """The person's sign-in code. Each letter goes only into a code field."""
        def work() -> dict[str, Any]:
            s, _, kind = self._element(req)
            if kind != "CODE":
                raise Refused("NOT_A_FIELD")
            tab = req["tab"]
            self._press(req, s, may_send)
            if not self._run(tab, s, req["node"], READY, True):
                raise Refused("FOCUS_LOST")
            for i, c in enumerate(req["code"]):
                if not may_send():
                    raise Refused("STOPPED")
                if not self._run(tab, s, req["node"], CODE_PLACE, i):
                    raise Refused("FOCUS_LOST")
                self._letter(s, c)
            return done("RESPONDED", "OK", body={"sent": True})
        return self._safely(req, work)

    def back(self, req: dict[str, Any], may_send: Callable[[], bool]) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            s, b = self._attach(req["tab"]), self.browser
            h = b.ask("Page.getNavigationHistory", s)
            i = h["currentIndex"] - 1
            if i < 0 or h["entries"][i]["url"] == "about:blank":
                raise Refused("NO_EARLIER_PAGE")
            self._go(may_send)
            b.ask("Page.navigateToHistoryEntry", s, entryId=h["entries"][i]["id"])
            return done("RESPONDED", "OK", body={"sent": True})
        return self._safely(req, work)
