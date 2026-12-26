"""Repeats the steps of a saved task without a model. Every step is an ordinary proposal.

It goes on only while each step is proven and the screen offers exactly the element that was used
before. Otherwise it ends, and the person decides whether the model may go on.
"""

from typing import Any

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
            screen = next((r["observation"] for _, r in reversed(done)
                           if isinstance(r.get("observation"), dict)
                           and r["observation"].get("app") == args["app"]
                           and "elements" in r["observation"]), None)
            if screen is None:
                return self._end("SCREEN_LOOKS_DIFFERENT")
            args["screen"] = screen["screen"]
            if "element" in args:
                want = s["element"]
                same = [e["n"] for e in screen["elements"]
                        if (e.get("role"), e.get("name", "")) == (want["role"], want["name"])]
                if len(same) != want["of"]:
                    return self._end("SCREEN_LOOKS_DIFFERENT")
                args["element"] = same[want["nth"]]
        self.at += 1
        return {"action": s["tool"], "arguments": args, "reason": "A step of a saved task",
                "expected_effect": s["expected"]}

    def _end(self, why: str) -> None:
        self.why = why
