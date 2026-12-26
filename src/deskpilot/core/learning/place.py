"""How a place on the screen is known again when a saved task is repeated.

The core writes it down when an action is sent. The replay works it out again from the new screen
and goes on only if both are equal. Both use the masked list that the agent is shown.
"""

import re
from typing import Any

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
