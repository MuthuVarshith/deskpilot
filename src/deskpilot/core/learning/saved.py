"""Tasks the person saved, and what they taught. Rules: docs/SYSTEM_ARCHITECTURE.md, section 6.

A saved task is a list of proposals with slots for the person's own words. It holds no approval,
no permission and no result: running it sends every step through the gateway again. Nothing is
saved unless the person asks for it.
"""

import json
import re
import uuid
from typing import Any

from sqlalchemy import text

from ..contract.models import State
from ..privacy.detectors import has_secret
from ..privacy.vault import PLACEHOLDER
from .place import COMMANDS, FIELDS

OPEN, CLOSE = "\ue000", "\ue001"                   # around the number of a slot
SLOT = re.compile(f"{OPEN}(\\d+){CLOSE}")
QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”|„([^“”]+)[“”]|«([^»]+)»|‘([^’]+)’|(?<!\w)\'([^\']+)\'(?!\w)')
WORD = re.compile(r"[^\s,;\"“”„«»‘’]+")
OWN = ("app", "screen", "element")                 # never the person's words to be compared
NUMBER = re.compile(r"\d|^(zero|one|two|three|four|five|six|seven|eight|nine)$", re.I)
MAX_SAVED, MAX_LESSONS, MAX_LESSON = 100, 30, 300


class NotSaved(Exception):
    pass


# -- finding the person's own words in the steps ------------------------------------------

def words(request: str) -> list[str]:
    """Quoted text, and words that look like a value: with a digit, a dot, a slash or an @."""
    out = [next(g for g in m.groups() if g) for m in QUOTED.finditer(request)]
    for w in WORD.findall(QUOTED.sub(" ", request)):
        w = w.strip(".!?:()[]")
        if re.search(r"[\d.@/\\]", w):
            out.append(w)
    return out


def inside(value: str) -> re.Pattern:
    return re.compile(rf"(?<!\w){re.escape(value)}(?!\w)")


def leaves(v: Any):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from leaves(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from leaves(x)


def swap(v: Any, f) -> Any:
    if isinstance(v, str):
        return f(v)
    if isinstance(v, dict):
        return {k: swap(x, f) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [swap(x, f) for x in v]
    return v


def as_text(keys: list[str]) -> str:
    return "".join(k if len(k) == 1 else f"\t{k}\t" for k in keys)


def slots(line: str, values: list[str]) -> str:
    """Longest first, so that a file name inside a path does not break the path."""
    for i in sorted(range(len(values)), key=lambda i: -len(values[i])):
        parts = re.split(f"({OPEN}\\d+{CLOSE})", line)
        line = "".join(p if SLOT.fullmatch(p) else inside(values[i]).sub(f"{OPEN}{i}{CLOSE}", p)
                       for p in parts)
    return line


def fill(v: Any, values: list[str]) -> Any:
    return swap(v, lambda s: SLOT.sub(lambda m: values[int(m[1])], s))


def explained(line: str, request: str) -> bool:
    """Did every word of it come from the person?"""
    rest = " ".join(SLOT.sub(" ", line).split()).casefold()
    return not re.search(r"\w", rest) or inside(rest).search(
        " ".join(request.split()).casefold()) is not None


# -- making a saved task --------------------------------------------------------------------

def learn(core, task_id: str) -> dict[str, Any]:
    """From a finished, proven task. Steps that cannot be repeated safely are not guessed: then
    only the request is kept, and the model plans it again each time."""
    t = core.log.tasks.get(task_id)
    if t is None or t.status != "COMPLETE":
        raise NotSaved("NOT_PROVEN")
    request = core.asked(task_id)                  # with what the person added while it ran
    if not request or PLACEHOLDER.search(request) or OPEN in request:
        raise NotSaved("HOLDS_A_SECRET")
    kept, sound, data = [], True, False
    for op in t.operations.values():
        if op.state is State.VERIFIED:
            if op.tool == "desktop.look":
                continue
            sound = sound and not op.tool.startswith("web.")     # websites change too often
            data = data or op.effect_kind == "READ" and not op.tool.startswith("desktop.")
            try:
                p = core.proposal(op)
            except Exception:
                raise NotSaved("DATA_WAS_DELETED") from None
            args = p.model_dump(mode="json")["arguments"]
            step = {"tool": op.tool, "arguments": args, "data": data,
                    "expected": dict(p.expected_effect.values)}
            if "screen" in args:
                step["place"] = core.touched.get(op.operation_id)
                sound = sound and step["place"] is not None
            kept.append(step)
        elif not (op.state in (State.CANCELLED, State.DENIED)
                  or op.state is State.FAILED and op.effect == "ABSENT"):
            sound = False                          # it may have changed something
    flat = [x for s in kept for x in leaves([s["arguments"], s["expected"], s.get("place")])]
    sound = sound and not any(PLACEHOLDER.search(x) or OPEN in x for x in flat) and any(
        s["tool"] == "desktop.check" or core.tools.get(s["tool"]).kind != "READ" for s in kept)
    if not sound:
        return {"request": request, "inputs": [], "steps": []}

    named = [x for s in kept for k, v in s["arguments"].items() if k not in ("app", "keys")
             for x in leaves(v) if len(x) > 1 and inside(x).search(request)]
    values = list(dict.fromkeys([*words(request), *named]))
    steps = []
    for s in kept:
        args = dict(s["arguments"])
        if "keys" in args:
            args["keys"] = as_text(args["keys"])
        new = {k: v if k == "app" else swap(v, lambda x: slots(x, values))
               for k, v in args.items()}
        where = {k: v if k == "controls" else swap(v, lambda x: slots(x, values))
                 for k, v in s.get("place", {}).items()}
        steps.append({
            "tool": s["tool"], "arguments": new,
            "expected": swap(s["expected"], lambda x: slots(x, values)),
            "place": where,
            "model": who_decides(s["tool"], new, request, s["data"], where)})
    used = sorted({int(n) for s in steps for x in leaves([s["arguments"], s["place"]])
                   for n in SLOT.findall(x)})
    place = {old: str(i) for i, old in enumerate(used)}
    steps = swap(steps, lambda x: SLOT.sub(lambda m: f"{OPEN}{place[int(m[1])]}{CLOSE}", x))
    values = [values[i] for i in used]
    if data:                                       # what was read decides what comes next
        steps.append({"tool": "finish", "model": "ALWAYS"})
    return {"request": slots(request, values), "inputs": values, "steps": steps}


def who_decides(tool: str, args: dict[str, Any], request: str, data: bool,
                where: dict[str, Any] | None = None) -> str:
    """NEVER: the step repeats. IF_CHANGED: it holds something worked out from the person's words,
    such as a sum. ALWAYS: it holds something that may have been read, which can differ next time.
    A wrong result that is looked for is not found, so `shows` may be IF_CHANGED."""
    def one(k: str, v: Any) -> str:
        if k in OWN or isinstance(v, bool) or v is None:
            return "NEVER"
        if k == "path":                            # the folder may be left out of the request
            v = re.split(r"[\\/]", v.rstrip("\\/"))[-1]
        if k == "keys":
            numbers = re.findall(r"[\d.,]*\d", SLOT.sub(" ", re.sub(r"\t[^\t]*\t", " ", v)))
            return "NEVER" if not numbers else "IF_CHANGED" if all(
                inside(x).search(request) for x in numbers) else "ALWAYS"
        if not isinstance(v, (int, float)) and all(explained(x, request) for x in leaves(v)) \
                and not (isinstance(v, (dict, list)) and any(
                    isinstance(x, (int, float)) for x in flat_(v))):
            return "NEVER"
        return "IF_CHANGED" if k == "shows" else "ALWAYS"
    says = {one(k, v) for k, v in args.items()}
    if where and "role" in where and not explained(where["name"], request) and (
            where["role"] not in COMMANDS + FIELDS          # one of many, such as a file
            or where["role"] in COMMANDS and NUMBER.search(where["name"])):
        says.add("ALWAYS")
    if says <= {"NEVER"}:
        return "NEVER"
    return "ALWAYS" if data or "ALWAYS" in says else "IF_CHANGED"


def flat_(v: Any):
    for x in (v.values() if isinstance(v, dict) else v):
        if isinstance(x, (dict, list)):
            yield from flat_(x)
        else:
            yield x


# -- keeping them -----------------------------------------------------------------------------

class Learning:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def _now(self) -> str:
        return self.core.clock().isoformat()

    def _newest(self, saved_id: str) -> dict[str, Any] | None:
        return next((s for s in self.all() if s["saved_id"] == saved_id), None)

    def all(self) -> list[dict[str, Any]]:
        with self.db.begin() as c:
            rows = c.execute(text(
                "SELECT * FROM saved_tasks s WHERE version = (SELECT max(version) FROM "
                "saved_tasks WHERE saved_id = s.saved_id) ORDER BY name")).mappings().all()
        return [{**r, "inputs": json.loads(r["inputs"]), "steps": json.loads(r["steps"])}
                for r in rows]

    def _write(self, saved_id: str, version: int, name: str, w: dict[str, Any],
               task_id: str | None) -> None:
        with self.db.begin() as c:
            c.execute(text(
                "INSERT INTO saved_tasks(saved_id, version, name, request, inputs, steps, "
                "task_id, created_at) VALUES (:i, :v, :n, :r, :p, :s, :t, :at)"),
                {"i": saved_id, "v": version, "n": name, "r": w["request"],
                 "p": json.dumps(w["inputs"], ensure_ascii=False),
                 "s": json.dumps(w["steps"], ensure_ascii=False), "t": task_id,
                 "at": self._now()})

    def save(self, task_id: str, name: str) -> dict[str, Any]:
        """A task that came from a saved one becomes its next version."""
        name = " ".join(name.split())[:60] if isinstance(name, str) else ""
        if not name or has_secret(name):
            raise NotSaved("NAME")
        w = learn(self.core, task_id)
        old = self._newest(self.core.log.tasks[task_id].saved_id or "")
        if old is None and len(self.all()) >= MAX_SAVED:
            raise NotSaved("TOO_MANY")
        saved_id = old["saved_id"] if old else str(uuid.uuid4())
        self._write(saved_id, old["version"] + 1 if old else 1, name, w, task_id)
        return {"saved_id": saved_id, "without_model": bool(w["steps"]) and all(
            s["model"] == "NEVER" for s in w["steps"])}

    def forget(self, saved_id: str) -> None:
        with self.db.begin() as c:
            c.execute(text("DELETE FROM saved_tasks WHERE saved_id = :i"), {"i": saved_id})
            c.execute(text("DELETE FROM lessons WHERE saved_id = :i"), {"i": saved_id})

    def prepare(self, saved_id: str, values: list[str]) -> dict[str, Any]:
        """The request and the steps with the person's new words in them."""
        s = self._newest(saved_id)
        if s is None:
            raise NotSaved("UNKNOWN")
        if not isinstance(values, list) or len(values) != len(s["inputs"]) or not all(
                isinstance(v, str) and v.strip() and len(v) <= 2000 and OPEN not in v
                and "\t" not in v for v in values):
            raise NotSaved("INPUTS")
        changed = values != s["inputs"]
        return {"request": fill(s["request"], values), "steps": [
            {**fill(x, values), "model": x["model"] == "ALWAYS"
             or x["model"] == "IF_CHANGED" and changed} for x in s["steps"]]}

    # -- what the person taught -------------------------------------------------------------

    def teach(self, words_: str, saved_id: str | None) -> None:
        """A correction. A saved task that it belongs to is planned again next time: its old
        steps are the ones that were not right."""
        line = " ".join(words_.split()) if isinstance(words_, str) else ""
        if not line or len(line) > MAX_LESSON:
            raise NotSaved("LESSON_LENGTH")
        if has_secret(line):
            raise NotSaved("HOLDS_A_SECRET")
        if len(self.lessons()) >= MAX_LESSONS:
            raise NotSaved("TOO_MANY")
        old = self._newest(saved_id) if saved_id else None
        with self.db.begin() as c:
            c.execute(text("INSERT INTO lessons(lesson_id, saved_id, lesson, created_at) VALUES "
                           "(:i, :s, :l, :t)"),
                      {"i": str(uuid.uuid4()), "s": saved_id if old else None, "l": line,
                       "t": self._now()})
        if old and old["steps"]:
            self._write(saved_id, old["version"] + 1, old["name"], {**old, "steps": []}, None)

    def lessons(self) -> list[dict[str, Any]]:
        with self.db.begin() as c:
            return [dict(r) for r in c.execute(text(
                "SELECT lesson_id, saved_id, lesson FROM lessons ORDER BY created_at"
            )).mappings()]

    def unteach(self, lesson_id: str) -> None:
        with self.db.begin() as c:
            c.execute(text("DELETE FROM lessons WHERE lesson_id = :i"), {"i": lesson_id})

    def for_task(self, task_id: str) -> list[str]:
        """General ones, and those of the saved task it came from. Secrets are hidden as always."""
        own = self.core.log.tasks[task_id].saved_id
        return [self.core.vault(task_id).mask(x["lesson"]) for x in self.lessons()
                if x["saved_id"] in (None, own)]
