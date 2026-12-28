"""Steps that a model named ahead of time, so that it is not asked again after each one.

A step named ahead is only a proposal, like every other. It is sent alone, after the step before it
was proven, and only if the window or page is still the one that the model had in mind. Otherwise
the rest is dropped and the model looks again. Rules: docs/SYSTEM_ARCHITECTURE.md, section 9.
"""

from typing import Any

from ..core.learning.place import ANSWERS, FIELDS, found, place, spot, spotted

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


def fields(screen: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in screen["elements"] if e["role"] in FIELDS and not {"disabled", "password"}
            & set(e.get("state") or [])]


def own(action: str, **arguments: Any) -> dict[str, Any]:
    """A step that no model named."""
    return {"action": action, "arguments": arguments, "expected_effect": {}, "reason": ""}


def by_name(screen: dict[str, Any], name: str) -> int:
    """An element that the model could not have a number for yet. It must be the only one."""
    es = screen["elements"]
    if name == TEXT_FIELD:
        fit = fields(screen)
    else:
        fit = [e for e in es if e.get("name", "").casefold() == name.casefold()
               and e["role"].lower() not in ("text", "labeltext")]
    if len(fit) != 1:
        raise Dropped("ELEMENT_NOT_FOUND")
    return fit[0]["n"]


def same_element(seen: dict[str, Any], now: dict[str, Any], n: int, web: bool) -> int | None:
    if not web:
        return found(now, place(seen, n))
    def said(page: dict[str, Any]) -> list[str]:
        return [e.get("name", "") for e in page["elements"] if e["role"] in ("Text", "Heading")]
    want = spot(seen, n)
    if want is None or ANSWERS.match(want["name"].strip()) and said(seen) != said(now):
        return None                                # "Continue" means what the page asks
    return spotted(now, want)


def ready(a: dict[str, Any], seen: dict[str, Any] | None,
          now: dict[str, Any] | None, just_opened: bool = False) -> dict[str, Any]:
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
    web = a["action"].startswith("web.")
    if web and (seen or {}).get("address") != now.get("address"):
        raise Dropped("ANOTHER_PAGE")
    if name == "press" and seen and place(seen, None) != place(now, None):
        raise Dropped("SCREEN_LOOKS_DIFFERENT")    # the keys go to whatever is in front
    if args.get("element") is not None:
        n = args["element"]
        if isinstance(n, str):
            args["element"] = by_name(now, n)
            if just_opened and not args.get("new_line") and next(
                    e for e in now["elements"] if e["n"] == args["element"]).get("value"):
                raise Dropped("FIELD_IS_NOT_EMPTY")          # perhaps an older draft
        else:
            if seen is None or n not in [e["n"] for e in seen["elements"]]:
                raise Dropped("ELEMENT_NOT_FOUND")
            args["element"] = same_element(seen, now, n, web)
            if args["element"] is None:
                raise Dropped("SCREEN_LOOKS_DIFFERENT")
    return {**a, "arguments": {**args, "screen": now["screen"]}}
