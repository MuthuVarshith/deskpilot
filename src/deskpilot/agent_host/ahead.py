"""Steps that a model named ahead of time, so that it is not asked again after each one.

A step named ahead is only a proposal, like every other. It is sent alone, after the step before it
was proven, and only if the window or page is still the one that the model had in mind. Otherwise
the rest is dropped and the model looks again. Rules: docs/SYSTEM_ARCHITECTURE.md, section 8.
"""

from typing import Any

from ..core.learning.place import FIELDS, found, place

TEXT_FIELD = "TEXT_FIELD"                          # the only field of a window not seen yet
# After these the person or an outside program decides what comes next.
NOT_AHEAD = ("web.your_turn", "web.accept_site", "schedule.", "mcp.")


class Dropped(Exception):
    """Why the steps named ahead end here."""


def whose(a: dict[str, Any]) -> str | None:
    """The application whose screen a step uses. None: it uses none."""
    group, _, name = a["action"].partition(".")
    if group == "web":
        return None if name == "open" else "web"
    return a["arguments"].get("app") if group == "desktop" and name != "open" else None


def windows(screen: dict[str, Any]) -> int:
    return str(screen.get("title", "")).count(" / ") + 1


def by_name(screen: dict[str, Any], name: str) -> int:
    """An element that the model could not have a number for yet. It must be the only one."""
    es = screen["elements"]
    if name == TEXT_FIELD:
        fit = [e for e in es if e["role"] in FIELDS and not {"disabled", "password"} & set(
            e.get("state") or [])]
    else:
        fit = [e for e in es if e.get("name", "").casefold() == name.casefold()
               and e["role"].lower() not in ("text", "labeltext")]
    if len(fit) != 1:
        raise Dropped("ELEMENT_NOT_FOUND")
    return fit[0]["n"]


def ready(a: dict[str, Any], seen: dict[str, Any] | None,
          now: dict[str, Any] | None) -> dict[str, Any]:
    """The step for the newest screen. `seen` is the last one that the model looked at."""
    if a["action"].startswith(NOT_AHEAD) or a["action"] in ("finish", "give_up"):
        raise Dropped("NOT_AHEAD")
    if whose(a) is None:
        return a
    if now is None:
        raise Dropped("SCREEN_NOT_READ")
    if a["action"].startswith("desktop.") and windows(now) != (windows(seen) if seen else 1):
        raise Dropped("ANOTHER_WINDOW")            # a question or a message has come up
    if now.get("needs_person") != (seen or {}).get("needs_person"):
        raise Dropped("NEEDS_PERSON")
    args = dict(a["arguments"])
    name = a["action"].partition(".")[2]
    if name in ("look", "check"):
        return a
    said = args.get("screen")
    if said is not None and (seen is None or said != seen["screen"]):
        raise Dropped("OLD_SCREEN")
    if "element" in args:
        n = args["element"]
        if isinstance(n, str):
            args["element"] = by_name(now, n)
        else:
            if seen is None or seen.get("address") != now.get("address") \
                    or n not in [e["n"] for e in seen["elements"]]:
                raise Dropped("ELEMENT_NOT_FOUND")
            args["element"] = found(now, place(seen, n))
            if args["element"] is None:
                raise Dropped("SCREEN_LOOKS_DIFFERENT")
    return {**a, "arguments": {**args, "screen": now["screen"]}}
