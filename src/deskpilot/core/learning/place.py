"""How a place on the screen or on a website is known again when a saved task is repeated.

The core writes it down when an action is sent. The replay works it out again from the new screen
and goes on only if both are equal. Both use the masked list that the agent is shown.
"""

import re
from typing import Any
from urllib.parse import urlsplit

FIELDS = ("Edit", "Document", "ComboBox")
COMMANDS = ("Button", "SplitButton", "MenuItem")
# These mean nothing without the question above them.
ANSWERS = re.compile(r"^&?(ok|yes|no|(yes|no) to all|cancel|continue|confirm|next|finish|retry|"
                     r"ignore|skip)$", re.I)


def place(screen: dict[str, Any], n: int | None) -> dict[str, Any]:
    """An element: what it is called and which of its equals it is. None, for keys, which go to
    whatever is in front: every button, menu and field of the window."""
    es = [(e["n"], e["role"], e.get("name", ""), e.get("value", "")) for e in screen["elements"]]
    out: dict[str, Any] = {"windows": screen["title"].count(" / ") + 1}
    if n is None:
        return {**out, "controls": [[r, x] for _, r, x, _ in es if r in COMMANDS + FIELDS]}
    at = next(i for i, e in enumerate(es) if e[0] == n)
    role, name = es[at][1:3]
    same = [i for i, e in enumerate(es) if e[1:3] == (role, name)]
    out |= {"role": role, "name": name, "nth": same.index(at), "of": len(same)}
    if role == "Button" and ANSWERS.match(name):
        out["question"] = [e[2] or e[3] for e in es if e[1] == "Text"]
    elif len(same) > 1:                            # which row a second "Edit" button belongs to
        out["beside"] = [(e[2] or e[3])[:80] for e in es[max(0, at - 1):at] + es[at + 1:at + 2]]
    return out


def found(screen: dict[str, Any], want: dict[str, Any]) -> int | None:
    """The number that the same element has on this screen. None: it cannot be told for sure."""
    same = [e["n"] for e in screen["elements"]
            if (e["role"], e.get("name", "")) == (want["role"], want["name"])]
    if want["nth"] < len(same) and place(screen, same[want["nth"]]) == want:
        return same[want["nth"]]
    return None


# -- on a website -----------------------------------------------------------------------------

WEB_FIELDS = ("textbox", "searchbox", "combobox", "spinbutton", "listbox", "date", "datetime",
              "inputtime")
IS_ON = ("checked", "partly checked", "selected", "pressed", "expanded", "collapsed")
HINTS = ("others", "named", "starts", "part", "empty")       # more than what the element is


def holds(words: str) -> re.Pattern:
    return re.compile(rf"(?<!\w){re.escape(words)}(?!\w)", re.I)


def page_of(page: dict[str, Any]) -> str:
    """The address without the parts that are a number of an order, a date or a token."""
    u = urlsplit(page.get("address") or "")
    path = "/".join("*" if re.search(r"\d", x) or len(x) > 24 and "-" not in x else x
                    for x in u.path.split("/"))
    return f"{u.scheme}://{u.netloc}{path}" if u.netloc else str(page.get("site", ""))


def _same(e: dict[str, Any]) -> tuple[str, str, str]:
    return e["role"], e.get("name", ""), e.get("site", "")


def spot(page: dict[str, Any], n: int | None) -> dict[str, Any] | None:
    """What an element of a page is, or only the page. None: it is not in this list. `others` are
    the names of its kind on the page; they are used once and not kept."""
    out: dict[str, Any] = {"page": page_of(page), "needs": page.get("needs_person")}
    if n is None:
        return out
    es = page.get("elements", [])
    at = next((i for i, e in enumerate(es) if e["n"] == n), None)
    if at is None:
        return None
    e = es[at]
    same = [i for i, x in enumerate(es) if _same(x) == _same(e)]
    state = [x for x in e.get("state") or () if x in IS_ON]
    field = e["role"].lower() in WEB_FIELDS
    return out | {
        "role": e["role"], "name": e.get("name", ""), "site": e.get("site", ""),
        "text": e.get("text", ""), "kind": e.get("kind", ""), "state": state,
        "face": "" if field else e.get("value", ""),
        "under": next((x["name"] for x in reversed(es[:at]) if x["role"] == "Heading"), ""),
        "nth": same.index(at), "of": len(same) + e.get("also_in_other_parts", 0),
        "part": page.get("part", 1), "empty": not e.get("value"),
        "others": [x.get("name", "") for i, x in enumerate(es)
                   if i != at and _kin(x) == _kin(e)]}


def _kin(e: dict[str, Any]) -> str:
    """Sites use links as buttons, so both count as one kind."""
    role = e["role"].lower()
    return "button" if role == "link" else role


def spotted(page: dict[str, Any], want: dict[str, Any]) -> int | None:
    """The number of the one element of this page that is the same. Equals are never told apart:
    with two of them, or with another one that the person's words would fit too, it is None. Only
    the boxes for the digits of a sign-in code are equals, and there it is the first one."""
    fit = []
    for e in page.get("elements", []):
        if _same(e) == (want["role"], want["name"], want["site"]):
            is_ = spot(page, e["n"])
            if all(is_[k] == v for k, v in want.items() if k not in HINTS):
                fit.append((e["n"], is_))
    if len(fit) != 1:
        return None
    n, is_ = fit[0]
    if want.get("empty") and not is_["empty"]:                # it would be written behind it
        return None
    if want.get("named") and any(map(holds(want["named"]).search, is_["others"])):
        return None
    if want.get("starts") and any(x.casefold().startswith(want["starts"]) for x in is_["others"]):
        return None
    return n
