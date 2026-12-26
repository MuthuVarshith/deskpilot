"""Repeats the steps of a saved task without a model. Every step is an ordinary proposal.

It goes on only while each step is proven and the screen offers exactly the element that was used
before. Otherwise it ends, and the person decides whether the model may go on.
"""

import json
from typing import Any

from ..core.learning.place import found, place

FINISH = {"action": "finish", "arguments": {}, "reason": "All saved steps are proven",
          "expected_effect": {}}


def as_keys(line: str) -> list[str]:
    return [k for i, part in enumerate(line.split("\t")) for k in ([part] if i % 2 else part) if k]


class Replay:
    def __init__(self, steps: list[dict[str, Any]]) -> None:
        self.steps, self.at = steps, 0
        self.why = ""                              # set once: why it cannot go on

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
        if "screen" in args:
            last, screen = self._screen(done, args["app"])
            if screen is None and last != "desktop.look":      # after a person was asked
                return {"action": "desktop.look", "arguments": {"app": args["app"]},
                        "reason": "To see the window again", "expected_effect": {}}
            if screen is None or not self._fits(screen, s["place"], args):
                return self._end("SCREEN_LOOKS_DIFFERENT")
        self.at += 1
        return {"action": s["tool"], "arguments": args, "reason": "A step of a saved task",
                "expected_effect": s["expected"]}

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
