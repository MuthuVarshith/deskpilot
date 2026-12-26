"""Secrets that only the place on the screen gives away: "4711" is harmless, in a field called PIN
it is not. Used for the list that the model gets and for a film. docs/SECURITY_MODEL.md section 8."""

import re
from typing import Any

from ..contract.models import Sensitivity
from ..learning.place import FIELDS
from .detectors import SENSITIVE_HEADER, Unclassifiable, has_secret, normalise, scan

PRESSABLE = ("Button", "SplitButton", "MenuItem", "Hyperlink")
CODE = re.compile(r"[\d\s-]*\d[\d\s-]*")
ONE_BOX = re.compile(r"(?i)|\d+|.*\b(digit|character|box)\b.*")
DATE = re.compile(r"\d{4}-\d\d-\d\d|\d\d-\d\d-\d{4}")
Element = dict[str, Any]


def says_secret(text: str) -> bool:
    return SENSITIVE_HEADER.search(normalise(text)) is not None


def beside(label: list[int], field: list[int]) -> bool:
    """Is the field right of the label, or just below it?"""
    (x, y, w, h), (a, b, c, d) = label, field
    return (y < b + d and b < y + h and 0 <= a - (x + w) + 3 <= 300) or (
        x < a + c and a < x + w and 0 <= b - (y + h) + 3 <= 40)


def _labelled(e: Element) -> bool:
    """Could this element be the value for a label such as "PIN"?"""
    if e["role"] in FIELDS:
        return bool(e["value"]) and (ONE_BOX.fullmatch(e["name"]) is not None
                                     or CODE.fullmatch(e["value"]) is not None)
    return e["role"] == "Text" and CODE.fullmatch(e["value"] or e["name"]) is not None


def alone(e: Element, known: frozenset[str]) -> bool:
    """A secret can be recognised in this element without looking at any other."""
    return any(has_secret(t, known) for t in (e["name"], e["value"]) if t)


def by_place(s: dict[str, Any], known: frozenset[str]) -> list[Element]:
    """Elements to hide whole because of their name or of what stands beside them. May raise
    Unclassifiable."""
    all_ = [*s["elements"], *s.get("unlisted", [])]
    out = [e for e in all_ if e["value"] and e["role"] != "ListItem" and says_secret(e["name"])]
    labels = [e for e in all_ if e["role"] not in (*PRESSABLE, "ListItem") and not e["value"]
              and len(e["name"]) <= 60 and says_secret(e["name"])]
    under = False                                  # the label "PIN", then its boxes
    for e in s["elements"]:
        if e in labels:
            under = True
        elif _labelled(e):
            if under or any(beside(x["rect"], e["rect"]) for x in labels):
                out.append(e)
        elif e["role"] not in PRESSABLE:
            under = False
    # A card number in four boxes, or "Password:" beside its value: read as one line, too.
    line, owner = "", []
    for e in all_:
        if e["role"] in PRESSABLE or e in out or alone(e, known):
            continue
        for t in (e["name"], e["value"]):
            if t:
                t = normalise(t) + " "
                line, owner = line + t, owner + [e] * len(t)
    for h in scan(line, known):
        if h.sensitivity is Sensitivity.SECRET:
            for e in owner[h.start:h.end]:
                if e not in out and not DATE.match(e["value"] or e["name"]):
                    out.append(e)
    return out


def for_model(s: dict[str, Any], known: frozenset[str], hide: Any) -> dict[str, Any]:
    """The screen with these elements hidden. `hide(text)` gives the placeholder. Everything else
    is still masked text by text afterwards."""
    try:
        found = {e["n"] for e in by_place(s, known) if "n" in e}
    except Unclassifiable:
        found = {e["n"] for e in s["elements"] if e["role"] in (*FIELDS, "Text")}

    def one(e: Element) -> Element:
        if e["n"] not in found:
            return e
        key = "value" if e["value"] else "name"
        return {**e, key: hide(normalise(e[key]))}
    return {**s, "elements": [one(e) for e in s["elements"]]}
