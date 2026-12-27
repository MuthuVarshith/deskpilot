"""Website tools for the person's own browser. Rules: docs/SECURITY_MODEL.md, section 10.

The model sees a numbered list of what one tab shows. DeskPilot never pays, never solves a CAPTCHA
and never types a password or a card number. A sign-in code goes from the person's hand to the
page, and nothing else in DeskPilot ever holds it.
"""

import os
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints

from ..contract.models import Risk, Route, Strict
from ..learning.saved import QUOTED
from ..policy.approval_view import visible
from ..privacy import on_screen
from ..privacy.detectors import normalise
from ..privacy.vault import PLACEHOLDER
from ..verify.grade import Finding
from .desktop import RISKY
from .tools import Context, Reader, Tool

Number = Annotated[int, Field(ge=1, le=100_000)]
Words = Annotated[str, StringConstraints(min_length=1, max_length=2000)]

PART = 200                               # elements in one part of a screen
SHOWN = ("role", "name", "value", "state", "text", "kind", "site")
FRAME = "Frame"                          # stands for a frame whose site nobody agreed to
FIELD_KINDS = {"PASSWORD": "PASSWORD_FIELD", "CODE": "CODE_FIELD", "CARD": "CARD_FIELD"}
PICKED = ("radio", "checkbox", "option", "tab", "switch", "menuitemradio", "menuitemcheckbox")
AS_IN_WINDOWS = {**dict.fromkeys(PICKED, "ListItem"), "textbox": "Edit", "searchbox": "Edit",
                 "spinbutton": "Edit", "combobox": "Edit", "button": "Button", "link": "Hyperlink"}
NOWHERE = [-10_000, -10_000, 0, 0]
NOT_TYPED = ("button", "link", "text", "heading", *PICKED)
CURRENCY = r"(?:₹|\brs\.?|\binr\b|[$€£]|\busd\b|\beur\b)"
AMOUNT = re.compile(rf"{CURRENCY}\s*\d[\d.,]*|\d[\d.,]*\s*(?:₹|€|\brupees\b|\binr\b|/-)", re.I)

# Buttons that commit the person's money. DeskPilot never presses one and never offers to.
FINAL = re.compile(
    r"\bpay\b|\b(make|submit) (a |the )?payment\b|\bbuy (it )?(now|with)\b|"
    r"^\W*(buy|purchase|order|donate)\W*$|\bplace (the |your |my |an )?order\b|\border now\b|"
    r"\b(confirm|complete|finish|finali[sz]e|submit) (?:\w+ ){0,3}(booking|reservation|order|"
    r"purchase|payment)s?\b|\b(confirm|agree|accept) (and|&) (book|reserve|order)\b|"
    r"^\W*(paypal|g ?pay|google pay|paytm|phonepe|amazon pay|apple pay|paynow)\W*$|\b(book|reserve) (and|&) pay|\btransfer (money|now)\b|\b(buy|purchase) (the |your |my |this )?(flights?|tickets?|seats?)\W*$|\bdonate now\b|"
    r"(भुगतान|पेमेंट|पे) कर|खरीदें|ख\u093cरीदें|अभी ख\u093c?रीद|ऑर्डर कर|(बुकिंग|ऑर्डर) (की )?पुष्टि|"
    r"చెల్లించ|పేమెంట్ చేయ|కొనండి|కొనుగోలు చేయ|ఆర్డర్ చేయ|"
    r"(బుకింగ్|ఆర్డర్)\S* ?(ని |ను )?(నిర్ధారించ|ధృవీకరించ)|"
    r"ಪಾವತಿಸಿ|(ಪಾವತಿ|ಪೇಮೆಂಟ್|ಖರೀದಿ|ಆರ್ಡರ್) ಮಾಡಿ|ಖರೀದಿಸಿ|(ಬುಕಿಂಗ್|ಆರ್ಡರ್)\S* ?(ಅನ್ನು )?"
    r"(ದೃಢೀಕರಿಸಿ|ಖಚಿತಪಡಿಸಿ)", re.I)
# Said about money, but nothing is paid by it. The person is asked instead.
NOT_NOW = re.compile(
    r"\bpay(ment)? (later|nothing( now| today| until \w+)?|(at|on) (the )?(hotel|property|desk|counter|venue|arrival|"
    r"check[- ]?in|pick[- ]?up|store))\b|\b(no need|don.?t (need|have)|how|ways?) to pay( now| today)?\b", re.I)
ONWARD = re.compile(r"^\W*(continue|next|proceed|go on|done|finish)\b|आगे बढ|जारी रख|"
                    r"కొనసాగ|ముందుకు|ಮುಂದುವರ", re.I)
AUTHORISE = re.compile(r"\bauthori[sz]e\b", re.I)
AGAIN = re.compile(r"\b(refresh|reload|new|change|another|audio|sound)\b", re.I)
AVOID = re.compile(r"\b(never|not|don.?t|avoid|except|without)\b[^.;!?\n]{0,40}$", re.I)
ASK = re.compile(
    r"\b(book|booking|reservation|reserve|check ?out|payment|confirm|cancel|subscribe|donate)\b|"
    r"भुगतान|पेमेंट|बुक|भेजें|हटाए|रद्द|చెల్లింపు|పేమెంట్|బుక్|పంపండి|తొలగించ|రద్దు|"
    r"ಪಾವತಿ|ಪೇಮೆಂಟ್|ಬುಕ್|ಕಳುಹಿಸಿ|ಅಳಿಸಿ|ರದ್ದು", re.I)
DUE = re.compile(
    r"\b(payable|to pay|(amount|total) due|(grand|order|sub)[ -]?total|"
    r"total (price|fare|amount|cost)|total)\b|कुल|మొత్తం|ಒಟ್ಟು", re.I)
CAPTCHA = re.compile(
    r"captcha|not a robot|\bi(.m| am) human\b|verify (that )?you.?( a)?re( a)? human|"
    r"(characters|letters|text) (shown |you see )?in the (image|picture)|रोबोट|రోబో|ರೋಬೋ", re.I)
UPI = re.compile(r"\bupi\b|\bvpa\b", re.I)
MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER = re.compile(r"(?<![\w])[1-9]\d+(?!\w)")
YEAR = re.compile(r"20\d\d")
WHO = re.compile(r"\b(?i:for|passengers?|travell?ers?|guests?|names?)(?: (?i:is|are))?:? "
                 r"((?:[A-Z][\w'’-]+ ){1,3}[A-Z][\w'’-]+)")
CLOCK = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?|\d+ ?(?:seconds?|secs?|minutes?|mins?|s|m)\b", re.I)


class Open(Strict):
    url: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    screen: Number | None = None


class Look(Strict):
    part: Annotated[int, Field(ge=1, le=50)] = 1


class Click(Strict):
    screen: Number
    element: Number


class TypeText(Strict):
    screen: Number
    element: Number
    text: Words
    replace: bool = True


class Choose(Strict):
    screen: Number
    element: Number
    option: Annotated[str, StringConstraints(min_length=1, max_length=300)]


class Back(Strict):
    screen: Number


class AcceptSite(Strict):
    site: Annotated[str, StringConstraints(min_length=1, max_length=253)]


class YourTurn(Strict):
    what: Literal["SIGN_IN", "CAPTCHA", "CODE"]
    screen: Number
    element: Number | None = None


class Check(Strict):
    shows: Annotated[tuple[Words, ...], Field(min_length=1, max_length=10)]
    not_sent_is_fine: bool = False


# -- sites ---------------------------------------------------------------------------------

def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def site_of(host: str) -> str:
    return host.removeprefix("www.")


def bad_address(url: str, local: tuple[str, ...]) -> str | None:
    try:
        u = urlsplit(url)
        host, _ = (u.hostname or "").lower(), u.port
    except ValueError:
        return "BAD_ADDRESS"
    if u.username is not None or u.password is not None or re.search(r"[\s\\\x00-\x1f]", url):
        return "BAD_ADDRESS"
    if host in local:
        return None if u.scheme in ("http", "https") else "BAD_ADDRESS"
    if u.scheme != "https" or "." not in host.strip(".") or host.endswith(
            (".local", ".localhost", ".internal", ".lan", ".home", ".arpa")):
        return "BAD_ADDRESS"
    try:
        ip_address(host.strip("[]"))
        return "BAD_ADDRESS"
    except ValueError:                             # browsers also read 127.1 and 0x7f.1 as numbers
        last = host.rstrip(".").split(".")[-1]
        return "BAD_ADDRESS" if re.fullmatch(r"0x[0-9a-f]*|\d+", last) else None


def named(host: str, request: str) -> bool:
    """Did the person write this site, or the site it belongs to, as a word of its own?"""
    parts = site_of(host).split(".")
    return any(not AVOID.search(request[:m.start()]) for i in range(len(parts) - 1)
               for m in re.finditer(
                   rf"(?<![\w.@-])(?:www\.)?{re.escape('.'.join(parts[i:]))}(?![\w-]|\.\w)",
                   request, re.I))


# -- what is known about the tab of one task -----------------------------------------------

class Web:
    """Lives in memory only. After a restart DeskPilot no longer owns any tab."""

    def __init__(self, request: str = "", local: tuple[str, ...] = (), vault: Any = None,
                 later: tuple[str, ...] = (), others: Callable[[], list[str]] = list) -> None:
        self.request, self.local, self.vault = request, local, vault
        self.later = later                                # what the person said after the request
        self.others = others                              # what other tools were proven to enter
        self.entered: list[str] = []                      # typed, chosen, pressed or opened
        self.signed_in = False                            # the person did that part
        self.missing: list[str] = []                      # details that the last check missed
        self.tabs: list[str] = []                         # the newest one is in use
        self.count, self.part = 0, 1
        self.shown: dict[str, Any] = {}                   # `last` as the agent got it, masked
        self.last: dict[str, Any] | None = None           # the newest numbered screen
        self.before: dict[str, Any] | None = None         # read just before the last action
        self.target: dict[str, Any] | None = None         # the element in `before`
        self.first: list[str] | None = None               # every text after the last web.open
        self.acted = self.unread = False
        self.allowed: set[str] = set()
        self.waiting: dict[str, str] = {}                 # operation: a code not yet typed
        self.lengths: dict[str, int] = {}                 # operation: how long its code was
        self.used: set[str] = set()                       # so that a page cannot show it back

    def may(self, host: str) -> bool:
        return bool(host) and (host in self.local or named(host, self.request)
                               or any(host == a or host.endswith("." + a) for a in self.allowed))

    def may_be_on(self, url: str) -> bool:
        """An agreed site, and protected on the way."""
        host = host_of(url)
        return self.may(host) and (host in self.local or urlsplit(url).scheme == "https")

    def give(self, op_id: str, code: str) -> None:
        self.waiting[op_id] = code
        self.lengths[op_id] = len(code)
        self.used.add(code)

    def clean(self, v: Any) -> Any:
        if isinstance(v, str):
            for code in self.used:
                v = re.sub(r"[\s\u200b-\u200d.,·-]*".join(map(re.escape, code)), "[CODE]", v,
                           flags=re.I)
            return v
        if isinstance(v, dict):
            return {k: x if k in ("tab", "loader", "id") else self.clean(x) for k, x in v.items()}
        return [self.clean(x) for x in v] if isinstance(v, list) else v

    def add(self, body: dict[str, Any]) -> dict[str, Any]:
        self.count += 1
        if self.last is None or self.last["loader"] != body["loader"]:
            self.part = 1
        self.last = {**body, "screen": self.count, "elements": [
            {**e, "n": i} for i, e in enumerate(body["elements"], 1)]}
        if self.first is None:
            self.first = [*texts(self.last), *body.get("hidden", [])]
        return self.last


def only_agreed(w: Web, body: dict[str, Any]) -> dict[str, Any]:
    """What frames of other sites show is taken out here, until the person agrees to the site. One
    line stays for each such frame. A frame counts only if all the frames around it do."""
    body = w.clean(body)
    page, out, hidden, frames = host_of(body["url"]), [], [], set()
    for e in body["elements"]:
        if e.get("kind") in FIELD_KINDS:           # the driver sends none; this makes sure
            e["value"] = ""
        around = [(host_of(o), bad_address(o, w.local) is None) for o in e.get("within") or ()]
        new = next((i for i, (host, fine) in enumerate(around)
                    if not fine or host != page and not w.may(host)), None)
        if new is None:
            out.append({**e, "site": around[-1][0]} if around and around[-1][0] != page else e)
            continue
        hidden += [e[k] for k in ("name", "value", "text") if e.get(k)]
        frame, (host, fine) = "/".join(e["id"].split("/")[:new + 1]), around[new]
        if frame not in frames:
            frames.add(frame)
            out.append({"id": frame, "role": FRAME, "name": host, "site": host, "can_agree": fine})
    return {**body, "elements": out, "hidden": hidden}


def read(ctx: Context, reader: Reader) -> dict[str, Any] | None:
    w = ctx.web
    while w.tabs:
        r = reader({"driver": "web_screen", "browser": ctx.profile["browser"],
                    "tab": w.tabs[-1], "timeout": 15.0})
        if r["outcome"] == "RESPONDED" and isinstance(r.get("body"), dict):
            body = only_agreed(w, r["body"])
            if body["tab"] not in w.tabs:
                w.tabs.append(body["tab"])
            w.unread = False
            return body
        if r["detail_code"] != "TAB_IS_GONE":
            break
        w.tabs.pop()                               # a pop-up closed itself: back to the tab before
    w.unread = True
    return None


def texts(s: dict[str, Any]) -> list[str]:
    return [t for t in (s["title"], *(e.get(k) for e in s["elements"]
                                      for k in ("name", "value", "text"))) if t]


def states(e: dict[str, Any]) -> tuple[str, ...]:
    return tuple(x for x in e.get("state") or () if x != "focused")


def has_cursor(e: dict[str, Any]) -> bool:
    return "focused" in (e.get("state") or ())


def writes_in(e: dict[str, Any]) -> bool:
    return e["role"].lower() in ("textbox", "searchbox", "spinbutton", "date", "datetime",
                                 "inputtime")


def look_of(s: dict[str, Any]) -> tuple:
    """Running clocks do not count as a change."""
    return s["tab"], s["loader"], s["url"], tuple(
        (e["role"], CLOCK.sub("0:00", e["name"]), str(e.get("value") or ""),
         states(e), e.get("length")) for e in s["elements"])


def amounts(s: dict[str, Any]) -> list[str]:
    found = (re.sub(r"\s", "", m[0]).rstrip(".,") for t in texts(s) for m in AMOUNT.finditer(t))
    return list(dict.fromkeys(found))


def element(s: dict[str, Any] | None, n: int | None) -> dict[str, Any] | None:
    return next((e for e in s["elements"] if e["n"] == n), None) if s and n else None


def labels(e: dict[str, Any]) -> list[str]:
    """What it is called and what a person sees on it. A page can make these two differ."""
    seen = [e["name"], e.get("text")]
    if e["role"].lower() == "button":
        seen.append(e.get("value"))
    return [" ".join(normalise(str(t)).split()) for t in seen if t and str(t).strip()]


def final(e: dict[str, Any]) -> bool:
    """A choice such as "Pay at the hotel" is not final by itself. One with an amount is."""
    said = [NOT_NOW.sub(" ", t) for t in labels(e)]
    return any((FINAL.search(t) or AUTHORISE.search(t) and AMOUNT.search(t))
               and (e["role"].lower() not in PICKED or AMOUNT.search(t)) for t in said)


def captcha(e: dict[str, Any]) -> bool:
    return any(map(CAPTCHA.search, labels(e)))


def paying(s: dict[str, Any]) -> bool:
    return any(e.get("kind") == "CARD" for e in s["elements"]) or any(
        f["kind"] == "PAYMENT" for f in s["frames"])


def unsolved(s: dict[str, Any]) -> bool:
    def open_(e: dict[str, Any]) -> bool:
        role, state = e["role"].lower(), e.get("state") or ()
        if role in ("text", "heading", "link", "image") or not captcha(e):
            return False
        if role in ("textbox", "searchbox"):
            return not (e.get("value") or "filled" in state)
        return "checked" not in state and not (role == "button" and any(
            map(AGAIN.search, labels(e))))
    return any(f["kind"] == "CAPTCHA" for f in s["frames"]) or any(map(open_, s["elements"]))


def needs(s: dict[str, Any]) -> str | None:
    """What only the person can do here."""
    kinds = {e.get("kind") for e in s["elements"]
             if e.get("kind") != "CODE" or "filled" not in (e.get("state") or ())}
    if paying(s):
        return "PAYMENT"
    if unsolved(s):
        return "CAPTCHA"
    if "CODE" in kinds:
        return "CODE"
    if "PASSWORD" in kinds:
        return "SIGN_IN"
    return "PAYMENT" if any(e["role"].lower() == "button" and final(e)
                            for e in s["elements"]) else None


def without_secrets(s: dict[str, Any], vault: Any) -> list[dict[str, Any]]:
    """Short secrets that only their place gives away are hidden by the same rule as in other
    applications. The rest is masked with all other text."""
    seen = on_screen.for_model({"elements": [
        {"n": e["n"], "role": AS_IN_WINDOWS.get(e["role"].lower(), e["role"]), "name": e["name"],
         "value": e.get("value") or "", "rect": e.get("rect") or NOWHERE}
        for e in s["elements"]]}, vault.known, lambda text: vault.placeholder("FIELD", text))
    out = []
    for e, x in zip(s["elements"], seen["elements"], strict=True):
        if (x["name"], x["value"]) != (e["name"], e.get("value") or ""):
            e = {**e, "name": x["name"], "value": x["value"], "text": ""}
        out.append(e)
    return out


def for_model(w: Web) -> dict[str, Any]:
    s = w.last
    host = host_of(s["url"])
    if w.may(host) and not w.may_be_on(s["url"]):
        return {"screen": s["screen"], "site": site_of(host), "page":
                "Not shown: this page came without protection (http). Use web.back."}
    if not w.may(host):
        return {"screen": s["screen"], "site": site_of(host) or "none", "page":
                "Not shown: the user has not agreed to this site. Use web.accept_site or web.back."}
    out = {"screen": s["screen"], "site": host, "address": s["url"].split("?")[0].split("#")[0],
           "title": s["title"]}
    if what := needs(s):
        out["needs_person"] = what
    parts = max(1, -(-len(s["elements"]) // PART))
    part = min(w.part, parts)
    if parts > 1:
        out |= {"part": part, "parts": parts}
    every = without_secrets(s, w.vault)
    here = every[(part - 1) * PART:part * PART]
    out["elements"] = [
        {"n": e["n"], **{k: e[k] for k in SHOWN if e.get(k)},
         **({"options": e["options"][:60]} if e.get("options") else {})} for e in here]
    if parts > 1:                                  # an equal that this part does not show
        same = lambda e: (e["role"], e["name"], e.get("site") or "")  # noqa: E731
        more = Counter(map(same, every)) - Counter(map(same, here))
        for e, x in zip(here, out["elements"], strict=True):
            if more[same(e)]:
                x["also_in_other_parts"] = more[same(e)]
    if s.get("cut"):
        out["cut"] = True
    for e in out["elements"]:
        if e["role"] == FRAME:
            e["text"] = "Not shown: the user has not agreed to this site. Use web.accept_site " \
                        "only if the task needs this part of the page."
    return out


# -- never, and when a person must be asked ------------------------------------------------

def never(a: Any, w: Web, s: dict[str, Any], e: dict[str, Any] | None) -> str | None:
    if not w.may_be_on(s["url"]):
        return "NEW_SITE"
    if e is None:
        return None
    if e["role"] == FRAME:
        return "NEW_SITE"
    if isinstance(a, Click):
        if captcha(e):
            return "CAPTCHA_IS_YOURS"
        if final(e) or paying(s) and e["role"].lower() != "link":
            return "PAYMENT_IS_YOURS"
        return None
    if code := FIELD_KINDS.get(e.get("kind") or ""):
        return code
    if captcha(e):
        return "CAPTCHA_IS_YOURS"
    return "PAYMENT_IS_YOURS" if any(map(UPI.search, labels(e))) else None


def refuse(a: Any, ctx: Context) -> str | None:
    """Before anybody is asked. The same is looked at again just before sending."""
    w = ctx.web
    s = w.last
    if s is None or getattr(a, "screen", s["screen"]) != s["screen"]:
        return None                                # the check before sending says so
    return never(a, w, s, element(s, getattr(a, "element", None)))


def refuse_open(a: Open, ctx: Context) -> str | None:
    return bad_address(a.url, ctx.web.local)


def refuse_turn(a: YourTurn, ctx: Context) -> str | None:
    s = ctx.web.last
    if a.what != "CODE" or s is None or a.screen != s["screen"]:
        return None
    if not ctx.web.may_be_on(s["url"]):
        return "NEW_SITE"
    e = element(s, a.element)
    if e and e["role"] == FRAME:
        return "NEW_SITE"
    if confirms(s, e):
        return "PAYMENT_IS_YOURS"
    return None if e and e.get("kind") == "CODE" else "NOT_A_CODE_FIELD"


def confirms(s: dict[str, Any], e: dict[str, Any] | None) -> bool:
    """A bank's code confirms a payment. Banks also ask for it in a frame of their own, so a frame
    of another site gets no code while any amount is shown."""
    return paying(s) or bool(e and e.get("site") and amounts(s))


def risks(s: dict[str, Any], e: dict[str, Any]) -> tuple[str, ...]:
    role, seen, out = e["role"].lower(), labels(e), []
    if role in PICKED:
        return ("MAY_NOT_BE_UNDONE",) if any(map(FINAL.search, seen)) else ()
    if not seen:
        out.append("NO_NAME")
    if any(ASK.search(t) or RISKY.search(t) or NOT_NOW.search(t)
           for t in seen if role != "link" or len(t) <= 40):
        out.append("MAY_NOT_BE_UNDONE")
    goes_on = role in ("button", "heading", "image") or role == "text" and "clickable" in (
        e.get("state") or ()) or role == "link" and any(
        ONWARD.search(t) and len(t) <= 40 for t in seen)
    if goes_on and any(DUE.search(t) for t in texts(s)) and amounts(s):
        out.append("AMOUNT_ON_THE_PAGE")
    if any(visible(t)[1] for t in seen):
        out.append("DISGUISED_NAME")
    return tuple(out)


def cautions(a: Click, ctx: Context) -> tuple[str, ...]:
    s = ctx.web.last
    e = element(s, a.element) if s and s["screen"] == a.screen else None
    return risks(s, e) if e else ()


def open_cautions(a: Open, ctx: Context) -> tuple[str, ...]:
    return () if ctx.web.may(host_of(a.url)) else ("NEW_SITE",)


# -- checks before sending -----------------------------------------------------------------

def same_element(s: dict[str, Any], now: dict[str, Any], e: dict[str, Any]) -> dict | None:
    """By its number in the browser, or, when the page drew itself again, if there is only one
    like it before and now. Always in the same frame, with the same page loaded in it."""
    def like(x):
        return (str(x["id"]).rpartition("/")[0], x["role"], x["name"], x.get("value"), states(x),
                x.get("text"), x.get("kind"))
    by_id = [x for x in now["elements"] if x["id"] == e["id"]]
    if by_id:
        return by_id[0] if like(by_id[0]) == like(e) else None
    was, there = ([x for x in p["elements"] if like(x) == like(e)] for p in (s, now))
    return there[0] if len(was) == len(there) == 1 else None


def still_the_same(a: Any, ctx: Context, reader: Reader) -> str | None:
    w = ctx.web
    s = w.last
    if s is None:
        return "OPEN_A_PAGE_FIRST"
    if a.screen != s["screen"]:
        return "OLD_SCREEN"
    n = getattr(a, "element", None)
    e = element(s, n)
    if n and e is None:
        return "NO_SUCH_ELEMENT"
    if e and "disabled" in (e.get("state") or ()):
        return "ELEMENT_IS_DISABLED"
    if isinstance(a, TypeText) and e["role"].lower() in NOT_TYPED:
        return "NOT_A_FIELD"
    if isinstance(a, Choose) and e.get("options") is not None and a.option not in e["options"]:
        return "NO_SUCH_OPTION"
    now = read(ctx, reader)
    if now is None:
        return "PAGE_NOT_READ"
    w.before = now
    if isinstance(a, Back):
        return None
    if now["loader"] != s["loader"]:
        return "SCREEN_CHANGED"
    w.target = found = same_element(s, now, e)
    if found is None:
        return "SCREEN_CHANGED"
    if isinstance(a, YourTurn):
        if not w.may_be_on(now["url"]):
            return "NEW_SITE"
        return "PAYMENT_IS_YOURS" if confirms(now, found) else None if found.get("kind") == "CODE" \
            else "SCREEN_CHANGED"
    if why := never(a, w, now, found):
        return why
    if isinstance(a, Click):
        if writes_in(found) and has_cursor(found) and has_cursor(e):
            return "CURSOR_IS_THERE_USE_WEB_TYPE"  # nothing would change, so nothing could be proven
        old, new = risks(s, e), risks(now, found)
        if new != old or old and amounts(s) != amounts(now):
            return "SCREEN_CHANGED"                # not what the person agreed to
    return None


def turn_check(a: YourTurn, ctx: Context, reader: Reader) -> str | None:
    """After a sign-in or a CAPTCHA the page is meant to be another one, so it is not compared."""
    if a.what != "CODE":
        return None if ctx.web.tabs else "OPEN_A_PAGE_FIRST"
    if ctx.operation_id not in ctx.web.waiting:
        return "NO_CODE"
    return still_the_same(a, ctx, reader)


def shows_site(now: dict[str, Any], site: str) -> bool:
    """The page itself, or a frame in it."""
    return site_of(site.lower()) in {site_of(host_of(now["url"])), *(
        site_of(e["site"]) for e in now["elements"] if e.get("site") and e.get("can_agree", True))}


def site_check(a: AcceptSite, ctx: Context, reader: Reader) -> str | None:
    now = read(ctx, reader)
    if now is None:
        return "PAGE_NOT_READ"
    return None if shows_site(now, a.site) else "NOT_ON_THAT_SITE"


def has_page(a: Any, ctx: Context, reader: Reader) -> str | None:
    return None if ctx.web.tabs else "OPEN_A_PAGE_FIRST"


# -- requests and independent checks -------------------------------------------------------

def ask(ctx: Context, driver: str, timeout: float = 20.0, **kw: Any) -> dict[str, Any]:
    return {"driver": driver, "browser": ctx.profile["browser"],
            "tab": ctx.web.tabs[-1] if ctx.web.tabs else None, "timeout": timeout, **kw}


def on_element(ctx: Context, driver: str, timeout: float = 20.0, **kw: Any) -> dict[str, Any]:
    e = ctx.web.target
    ctx.web.acted = True
    return ask(ctx, driver, timeout, loader=ctx.web.before["loader"], node=e["id"], role=e["role"],
               name=e["name"], **kw)


def open_request(a: Open, ctx: Context) -> dict[str, Any]:
    w = ctx.web
    if not w.may(host_of(a.url)):                  # only reached after the person said yes
        w.allowed.add(site_of(host_of(a.url)))
    if not w.acted:                                # else the proof must still be something new
        w.first = None
    w.before = w.last
    return ask(ctx, "web_open", 25.0, url=a.url)


def turn_request(a: YourTurn, ctx: Context) -> dict[str, Any]:
    if a.what != "CODE":
        return ask(ctx, "web_screen", 15.0)
    return on_element(ctx, "web_code", code=ctx.web.waiting.pop(ctx.operation_id))


def site_request(a: AcceptSite, ctx: Context) -> dict[str, Any]:
    ctx.web.allowed.add(site_of(a.site.lower()))
    return ask(ctx, "web_screen", 15.0)


def open_back(a: Open, ctx: Context, oid, reader: Reader, body) -> Finding:
    w = ctx.web
    if not (isinstance(body, dict) and isinstance(body.get("tab"), str)):
        return Finding(False, detail="NO_PAGE")
    if body["tab"] not in w.tabs:
        w.tabs.append(body["tab"])
    now = read(ctx, reader)
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")
    host = host_of(now["url"])
    fresh = w.before is None or now["loader"] != w.before["loader"]
    w.entered.append(a.url)
    return Finding(True, [{"open": bool(host) and fresh}], authoritative=False,
                   detail="" if site_of(host) == site_of(host_of(a.url)) else "OTHER_SITE")


def changed_back(a: Any, ctx: Context, oid, reader: Reader, body) -> Finding:
    """Grade B proves only this: right after it, the page itself looked different."""
    now = read(ctx, reader)
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")
    different = ctx.web.before is not None and look_of(now) != look_of(ctx.web.before)
    if isinstance(a, Click) and not different and ctx.web.before and (was := ctx.web.target) \
            and now["loader"] == ctx.web.before["loader"] and writes_in(was):
        # In a field, the cursor is all that a click changes.
        x = next((x for x in now["elements"] if x["id"] == was["id"]), {})
        different = has_cursor(x) and not has_cursor(was)
    if isinstance(a, Click) and different and ctx.web.target:
        ctx.web.entered += labels(ctx.web.target)
    return Finding(True, [{"changed": different}], authoritative=False,
                   detail="" if different else "NOTHING_CHANGED")


def tidy(text: str) -> str:
    """Sites add spaces, dashes and capitals. Nothing else may differ."""
    return re.sub(r"[\s()-]", "", str(text)).casefold()


def field_back(a: Any, ctx: Context, oid, reader: Reader, body) -> Finding:
    now, e = read(ctx, reader), ctx.web.target
    if now is None or e is None:
        return Finding(False, detail="PAGE_NOT_READ")
    x = next((x for x in now["elements"] if x["id"] == e["id"]), None)
    if now["loader"] != ctx.web.before["loader"] or x is None:
        return Finding(False, detail="FIELD_IS_GONE")
    old, have = str(e.get("value") or ""), str(x.get("value") or "")
    key, said = ("option", a.option) if isinstance(a, Choose) else ("text", a.text)
    want = said if key == "option" or a.replace else old + said
    if x.get("length") is not None:                # a hidden value: only its length is known
        right = x["length"] == len(said) if a.replace else False
    else:
        right = tidy(have) == tidy(want)
    if right:
        ctx.web.entered.append(said)
    # The same text can stand there from before. That is no proof that it was added now.
    return Finding(True, [{key: said if right else have if have != said else None}],
                   authoritative=False,
                   detail="" if right else "NOTHING_CHANGED" if have == old else "OTHER_TEXT")


def turn_back(a: YourTurn, ctx: Context, oid, reader: Reader, body) -> Finding:
    now = read(ctx, reader)
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")
    fields = [e for e in now["elements"] if e.get("kind") == "CODE"]
    if a.what != "CODE":
        left = unsolved(now) if a.what == "CAPTCHA" else any(
            e.get("kind") == "PASSWORD" for e in now["elements"])
        ctx.web.signed_in = ctx.web.signed_in or a.what == "SIGN_IN" and not left
        return Finding(True, [{"done": False}], detail="STILL_THERE") if left else \
            Finding(True, [{"done": True}], authoritative=False)
    before = ctx.web.before
    if before is None or ctx.operation_id not in ctx.web.lengths:
        return Finding(False, detail="PAGE_NOT_READ")
    if now["loader"] != before["loader"] or not fields:
        return Finding(True, [{"done": True}], authoritative=False, detail="PAGE_MOVED_ON")
    if sum(e.get("length") or 0 for e in fields) == ctx.web.lengths[ctx.operation_id]:
        return Finding(True, [{"done": True}], authoritative=False)
    return Finding(True, [{"done": False}], detail="OTHER_LENGTH")


def site_back(a: AcceptSite, ctx: Context, oid, reader: Reader, body) -> Finding:
    now = read(ctx, reader)
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")
    return Finding(True, [{"accepted": shows_site(now, a.site)}], authoritative=False)


def look_back(a: Look, ctx: Context, oid, reader: Reader, body) -> Finding:
    if not isinstance(body, dict):
        return Finding(True, [], detail="RESULT_LOST")
    now = read(ctx, reader)
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")

    def controls(s):
        return {(e["role"], CLOCK.sub("", e["name"])) for e in s["elements"]
                if e["role"].lower() != "text"}
    one, two = controls(only_agreed(ctx.web, body)), controls(now)
    same = body["loader"] == now["loader"] and len(one & two) >= 0.9 * len(one | two)
    return Finding(True, [{"same": same}], authoritative=False)


def look_request(a: Look, ctx: Context) -> dict[str, Any]:
    ctx.web.part = a.part
    return ask(ctx, "web_screen", 15.0)


def details(text: str) -> list[str]:
    """What the person gave to be entered, as far as its form alone tells: quoted text, addresses
    for e-mail, a full name after a word such as "for", and numbers of two digits or more. Years
    are often not shown, so they are left out."""
    text = PLACEHOLDER.sub(" x ", text)            # a hidden secret is not for the page to show
    quoted = [next(g for g in m.groups() if g) for m in QUOTED.finditer(text)]
    rest = MAIL.sub(" ", QUOTED.sub(" ", text))
    return [*quoted, *MAIL.findall(QUOTED.sub(" ", text)), *WHO.findall(rest),
            *(n for n in NUMBER.findall(plain_digits(rest)) if not YEAR.fullmatch(n))]


def plain_digits(text: str) -> str:
    """1,240 and digits of another script, as 1240."""
    return re.sub(r"(?<=\d),(?=\d)", "", "".join(
        str(unicodedata.digit(c)) if c.isdecimal() else c for c in text))


def not_used(w: Web, here: list[str]) -> list[str]:
    """Details of the request that DeskPilot was not proven to enter anywhere, and that the page
    does not show either. Then something is still missing, whatever else the page shows."""
    old = set(w.first or [])
    seen = [plain_digits(t) for t in (*w.entered, *w.others(), *(t for t in here if t not in old))]
    flat, everything = [tidy(t) for t in seen], [tidy(plain_digits(t)) for t in here]

    def used(d: str) -> bool:
        if d.isdecimal():
            whole = re.compile(rf"(?<!\w)0*{int(d)}(?:st|nd|rd|th)?(?!\w)")
            return any(map(whole.search, seen)) or len(d) > 2 and any(d in t for t in flat) \
                or w.signed_in and len(d) > 6      # their own number, typed by themselves
        if any(tidy(plain_digits(d)) in t for t in (*flat, *everything)):
            return True
        # Some forms have a field for each part of a name.
        return w.signed_in and "@" in d or d in names and all(
            any(tidy(part) == t for t in flat) for part in d.split())
    names = WHO.findall(w.request)
    late = [d for t in w.later for d in details(t)]
    missing = [d for d in dict.fromkeys(details(w.request)) if not used(d)]
    # A detail that was given later can take the place of an earlier one.
    return [] if late and not set(missing) & set(late) and len(missing) <= len(late) else missing


def only_typed(s: dict[str, Any], shows: tuple[str, ...], shown: Callable) -> bool:
    """Does a text stand only in a field? Then nobody has sent it yet."""
    out = [t for t in (s["title"], *(e.get(k) for e in s["elements"] for k in (
        ("name", "text") if writes_in(e) else ("name", "value", "text")))) if t]
    return not all(shown(t, out) for t in shows)


def check_back(a: Check, ctx: Context, oid, reader: Reader, body) -> Finding:
    w, now = ctx.web, read(ctx, reader)
    w.missing = []
    if now is None:
        return Finding(False, detail="PAGE_NOT_READ")
    if not w.may_be_on(now["url"]):
        return Finding(False, detail="NEW_SITE")

    def count(t: str, where: list[str]) -> int:
        """Whole words and numbers only: "Seat 1" is not shown by "Seat 12"."""
        t = " ".join(t.split())
        whole = re.compile((r"(?<!\w)(?<!\d[.,])" if t[:1].isalnum() else "") + re.escape(t) + (
            r"(?!\w)(?!,\d)(?!\.(?!0+(?!\d))\d)" if t[-1:].isalnum() else ""))
        return sum(whole.search(" ".join(h.split())) is not None for h in where)
    here = texts(now)
    if not all(count(t, here) for t in a.shows):
        return Finding(True, [{"shows": False}], detail="NOT_SHOWN")
    if w.acted and all(count(t, here) <= count(t, w.first or []) for t in a.shows):
        return Finding(True, [{"shows": False}], detail="WAS_THERE_BEFORE")
    if w.acted:
        left = needs(now)
        if left in ("CAPTCHA", "CODE"):
            return Finding(True, [{"shows": False}], detail="PERSON_IS_NEEDED")
        w.missing = not_used(w, here)
        if w.missing:
            return Finding(True, [{"shows": False}], detail="NOT_USED")
        if left != "PAYMENT" and not a.not_sent_is_fine and only_typed(now, a.shows, count):
            return Finding(True, [{"shows": False}], detail="NOT_SENT")
    return Finding(True, [{"shows": True}])


def after(a: Any, ctx: Context, reader: Reader) -> dict[str, Any] | None:
    """The page again, for the agent. No second wait when it could not be read a moment ago."""
    now = None if ctx.web.unread else read(ctx, reader)
    if now is None:
        return {"page": "There is no page, or it cannot be read now."}
    ctx.web.add(now)
    out = for_model(ctx.web)
    if isinstance(a, Check) and ctx.web.missing:
        out["not_used"] = ctx.web.missing
    return out


def show(a: Any, ctx: Context) -> dict[str, Any]:
    """What a person is asked about: names from the page instead of numbers."""
    s = ctx.web.last
    if isinstance(a, Open):
        return {"site": site_of(host_of(a.url)), "address": a.url}
    host = site_of(host_of(s["url"])) if s else ""
    if isinstance(a, AcceptSite):
        return {"site": a.site, **({"shown_inside": host} if s and host != site_of(
            a.site.lower()) else {})}
    e = element(s, getattr(a, "element", None))
    out: dict[str, Any] = {"site": host}
    if e and e.get("site"):
        out = {"site": site_of(e["site"]), "shown_inside": host}
    if isinstance(a, YourTurn):
        out = {"what": a.what, **out}
        return out | ({"field": e["name"]} if e and e["name"] else {})
    if e:
        seen = labels(e)
        out["button"] = seen[0] if seen else f"a {e['role'].lower()} without a name"
        if len(set(seen)) > 1:
            out["also_says"] = " / ".join(dict.fromkeys(seen[1:]))
        if (sums := amounts(s)) and any(DUE.search(t) for t in texts(s)):
            out["amounts_on_the_page"] = ", ".join(sums[:6])
    return out


def usual_browser() -> str:
    """Chrome, or Edge on a Windows computer where Chrome was never used."""
    if sys.platform != "win32":
        return "chrome"
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    there = [(local / p / "User Data").is_dir() for p in ("Google/Chrome", "Microsoft/Edge")]
    return "msedge" if there == [False, True] else "chrome"


def chosen(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    s = {"local_sites": [], **(settings or {})}
    return s if "browser" in s else s | {"browser": usual_browser()}


def register(registry: Any, settings: dict[str, Any] | None = None) -> None:
    s = chosen(settings)
    if unknown := set(s) - {"browser", "local_sites"}:
        raise ValueError(f"web: unknown settings {sorted(unknown)}")
    registry.register("web", {"kind": "local"}, "1", {Route.BROWSER_DOM: {
        "status": "CONFIRMED", "best_grade": "B", "detail": {
            **s, "timeout_ms": 15_000, "settle_ms": 3000, "search_reliable": True}}})


def web_tools() -> list[Tool]:
    def tool(name, args, kind, request, effect, back, check, undo, no=refuse, **kw):
        return Tool(f"web.{name}", "1", "web", kind, "page", args,
                    lambda a: a.model_dump(mode="json"), "TASK",
                    Risk.LOW if kind == "READ" else Risk.MEDIUM, "B", undo, "web",
                    request=request, effect=effect, read_back=back, precheck=check,
                    max_grade="B", show=show, after=after, refuse=no, **kw)
    nothing = lambda a, ctx: None
    return [
        tool("open", Open, "UPDATE", open_request, lambda a: {"open": True}, open_back,
             lambda *a: None, "The tab can be closed", refuse_open, cautions=open_cautions),
        tool("look", Look, "READ", look_request, lambda a: {"same": True}, look_back, has_page,
             "Nothing is changed", nothing),
        tool("click", Click, "UPDATE", lambda a, c: on_element(c, "web_click"),
             lambda a: {"changed": True}, changed_back, still_the_same,
             "It depends on the button", cautions=cautions),
        tool("type", TypeText, "UPDATE", lambda a, c: on_element(
            c, "web_type", 20.0 + 0.05 * len(a.text), text=a.text, replace=a.replace),
             lambda a: {"text": a.text}, field_back, still_the_same,
             "The text can be removed again"),
        tool("choose", Choose, "UPDATE", lambda a, c: on_element(
            c, "web_choose", option=a.option), lambda a: {"option": a.option}, field_back,
             still_the_same, "Another one can be chosen"),
        tool("back", Back, "UPDATE", lambda a, c: ask(c, "web_back"),
             lambda a: {"changed": True}, changed_back, still_the_same,
             "The page can be opened again", nothing),
        tool("accept_site", AcceptSite, "UPDATE", site_request, lambda a: {"accepted": True},
             site_back, site_check, "It counts only for this task", nothing,
             cautions=lambda a, c: ("NEW_SITE",)),
        tool("your_turn", YourTurn, "UPDATE", turn_request, lambda a: {"done": True}, turn_back,
             turn_check, "You do this part yourself", refuse_turn,
             cautions=lambda a, c: ("YOUR_TURN",), answer_seconds=600),
        tool("check", Check, "READ", lambda a, c: ask(c, "web_screen", 15.0),
             lambda a: {"shows": True}, check_back, has_page, "Nothing is changed", nothing),
    ]


def tidy_code(code: Any) -> str | None:
    """As typed or spoken, also with digits of another script."""
    if not isinstance(code, str) or len(code) > 60:
        return None
    code = "".join(str(unicodedata.digit(c)) if c.isdigit() else c
                   for c in re.sub(r"[\s-]", "", normalise(code)))
    return code if re.fullmatch(r"[A-Za-z0-9]{3,12}", code) else None
