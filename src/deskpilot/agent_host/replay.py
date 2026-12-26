"""Repeats the steps of a saved task without a model. Every step is an ordinary proposal.

It goes on only while each step is proven and the screen offers exactly the element that was used
before. Otherwise it ends. Then the core says whether a model goes on: the person is asked if they
pressed Run on a saved task, and not if they only asked for the task.
"""

import json
import re
from typing import Any

from ..core.learning.place import found, place, spot, spotted

FINISH = {"action": "finish", "arguments": {}, "reason": "All saved steps are proven",
          "expected_effect": {}}


def as_keys(line: str) -> list[str]:
    return [k for i, part in enumerate(line.split("\t")) for k in ([part] if i % 2 else part) if k]


def in_words(s: dict[str, Any]) -> str:
    """One step for a person, made from the tool and its arguments."""
    a, name = s["arguments"], s["tool"].split(".")[-1]
    if name == "open" and "app" in a:
        file = re.split(r"[\\/]", a["path"])[-1] if a.get("path") else ""
        return f"Open {a['app'].capitalize()}" + (f" with {file}" if file else "")
    if name == "type":
        return f"Write “{a['text']}”"
    if name == "press":
        return "Press " + " ".join(as_keys(a["keys"]))
    if name == "click":
        return f"Click “{s['place']['name'] or 'a button without a name'}”"
    if name == "check":
        return "Check that this is shown: " + ", ".join(a["shows"])
    values = ", ".join(str(v) for k, v in a.items() if isinstance(v, str | int | float)
                       and k not in ("screen", "element") and not isinstance(v, bool) and v != "")
    return name.replace("_", " ").capitalize() + (f": {values}" if values else "")


class Replay:
    def __init__(self, steps: list[dict[str, Any]]) -> None:
        self.steps, self.at = steps, 0
        self.why = ""                              # set once: why it cannot go on

    def plan(self, most: int = 10) -> list[str]:
        """What the person is shown before it starts."""
        out = []
        for s in self.steps:
            if s["model"]:
                out.append("The AI model decides what comes next")
                break
            line = " ".join(in_words(s).split())
            out.append(line if len(line) <= 120 else line[:119] + "…")
        return out if len(out) <= most else [
            *out[:most - 1], f"And {len(out) - most + 1} more steps"]

    def next(self, done: list[tuple[str, dict[str, Any]]]) -> dict[str, Any] | None:
        """The next action, or None with the reason in `why`."""
        if self.why:
            return None
        if self.at and done[-1][1]["state"] != "VERIFIED":
            return self._end("STEP_NOT_PROVEN")
        if self.at == len(self.steps):
            return FINISH
        s = self.steps[self.at]
        if s["model"]:
            return self._end("NEEDS_A_DECISION")
        args = dict(s["arguments"])
        if "keys" in args:
            args["keys"] = as_keys(args["keys"])
        if s["tool"].startswith("web.") and args.get("screen") is not None:
            if look := self._on_page(done, s["place"], args):
                return look
            if self.why:
                return None
        elif "screen" in args and not s["tool"].startswith("web."):
            last, screen = self._screen(done, args["app"])
            if screen is None and last != "desktop.look":      # after a person was asked
                return {"action": "desktop.look", "arguments": {"app": args["app"]},
                        "reason": "To see the window again", "expected_effect": {}}
            if screen is None or not self._fits(screen, s["place"], args):
                return self._end("SCREEN_LOOKS_DIFFERENT")
        self.at += 1
        return {"action": s["tool"], "arguments": args, "reason": "A step of a saved task",
                "expected_effect": s["expected"]}

    def _on_page(self, done: list[tuple[str, dict[str, Any]]], want: dict[str, Any],
                 args: dict[str, Any]) -> dict[str, Any] | None:
        """Fills in the numbers of today. A page may still be loading, or have several parts, so
        it is looked at once more before a model is asked."""
        said, result = next(((json.loads(x), r) for x, r in reversed(done)
                             if x.startswith('{"action": "web.')), ({"action": ""}, {}))
        page = result.get("observation")
        if isinstance(page, dict) and "screen" in page:
            now = spot(page, None)
            if "role" in want:
                args["element"] = spotted(page, want)
            if args.get("element") if "role" in want else now == want:
                args["screen"] = page["screen"]
                return None
        if said["action"] == "web.look":
            self._end("SCREEN_LOOKS_DIFFERENT")
            return None
        return {"action": "web.look", "arguments": {"part": want.get("part", 1)},
                "reason": "To see the page again", "expected_effect": {}}

    @staticmethod
    def _screen(done: list[tuple[str, dict[str, Any]]], app: str) -> tuple[str, Any]:
        """The last action in this application, and the window after it, if it was read."""
        for said, result in reversed(done):
            a = json.loads(said)
            if a["action"].startswith("desktop.") and a["arguments"].get("app") == app:
                seen = result.get("observation")
                return a["action"], seen if isinstance(seen, dict) and "elements" in seen else None
        return "", None

    @staticmethod
    def _fits(screen: dict[str, Any], want: dict[str, Any], args: dict[str, Any]) -> bool:
        args["screen"] = screen["screen"]
        if "element" not in args:
            return place(screen, None) == want
        args["element"] = found(screen, want)
        return args["element"] is not None

    def _end(self, why: str) -> None:
        self.why = why
