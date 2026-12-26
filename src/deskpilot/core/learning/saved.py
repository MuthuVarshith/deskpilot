"""Tasks that can be repeated, and what the person taught. Rules: docs/SYSTEM_ARCHITECTURE.md,
section 6.

A saved task is a list of proposals with slots for the person's own words. It holds no approval,
no permission and no result: running it sends every step through the gateway again. A task that a
model finished, with every action proven, is saved by itself unless the person switched that off.
Only DeskPilot's own steps are kept, never what the person did.
"""

import json
import re
import unicodedata
import uuid
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import text

from ..contract.models import State
from ..privacy.detectors import has_secret
from ..privacy.vault import PLACEHOLDER
from .place import COMMANDS, FIELDS, WEB_FIELDS, holds

OPEN, CLOSE = "\ue000", "\ue001"                   # around the number of a slot
SLOT = re.compile(f"{OPEN}(\\d+){CLOSE}")
QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”|„([^“”]+)[“”]|«([^»]+)»|‘([^’]+)’|(?<!\w)\'([^\']+)\'(?!\w)')
WORD = re.compile(r"[^\s,;\"“”„«»‘’]+")
OWN = ("app", "screen", "element")                 # never the person's words to be compared
NUMBER = re.compile(r"\d|^(zero|one|two|three|four|five|six|seven|eight|nine)$", re.I)
MAX_SAVED, MAX_LESSONS, MAX_LESSON = 100, 30, 300
VERSIONS = 5                                       # older ones are dropped
VALUE, EDGES = re.compile(r"[\d.@/\\]"), ".!?:()[]"
LETTERS = re.compile(r"[\w\u0300-\u036f\u0900-\u0dff\u200c\u200d]+")
# What to do depends on what is there, which saved steps cannot know. The list is not complete.
CONDITION = re.compile(
    r"\b(if|unless|whether|otherwise|else|depend(s|ing)|until|while|as long as|in case|each|every|"
    r"all|any|only)\b|अगर|यदि|वरना|नहीं तो|जब तक|प्रत्येक|सभी|(?<!\S)हर(?!\S)|ఒకవేళ|ంటే|"
    r"లేకపోతే|ప్రతి|అన్ని|ಒಂದು ವೇಳೆ|ದರೆ|ಪ್ರತಿ|ಎಲ್ಲಾ", re.I)
# On a website a button can be a choice, such as a bus. Only these are commands for sure.
COMMAND = re.compile(
    r"(search|find|go on|go|continue|next|proceed|submit|send|get (?:the |an? )?(?:code|otp)|verify|"
    r"log ?in|sign ?in|save|done|आगे बढ|जारी रख|కొనసాగ|ముందుకు|ಮುಂದುವರ)(?!\w)", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
DAY = re.compile(r"\b(?:(\d{1,2})(?:st|nd|rd|th)? (?:of )?([a-z]{3,9})|([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|"
                 r"th)?),? (\d{4})\b", re.I)
HAND_OVER = {"tool": "finish", "model": "ALWAYS"}   # here a model decides what comes next

BACK = set(unicodedata.normalize("NFC", """
    it its that this these those there here them they he she him her his again same before previous
    last earlier also too more another other instead back continue go on next yes redo repeat undo
    वह वही यह यही इसे उसे इसको उसको इसमें उसमें इसका उसका फिर दोबारा दुबारा वहाँ वहां यहाँ यहां भी और उन्हें इन्हें पिछला जारी
    అది ఇది అదే ఇదే దాన్ని దీన్ని దానిని దీనిని దానిలో దీనిలో అందులో ఇందులో మళ్లీ మళ్ళీ అక్కడ ఇక్కడ కూడా ఇంకా అవి ఇవి ఆ ఈ కొనసాగించు
    ಅದು ಇದು ಅದೇ ಇದೇ ಅದನ್ನು ಇದನ್ನು ಅದರಲ್ಲಿ ಇದರಲ್ಲಿ ಮತ್ತೆ ಅಲ್ಲಿ ಇಲ್ಲಿ ಕೂಡ ಇನ್ನೂ ಅವು ಇವು ಆ ಈ ಮುಂದುವರಿಸು""").split())


class NotSaved(Exception):
    pass


# -- finding the person's own words in the steps ------------------------------------------

def words(request: str) -> list[str]:
    """Quoted text, and words that look like a value: with a digit, a dot, a slash or an @."""
    out = [next(g for g in m.groups() if g) for m in QUOTED.finditer(request)]
    for w in WORD.findall(QUOTED.sub(" ", request)):
        w = w.strip(EDGES)
        if VALUE.search(w):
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
    only the request is kept, and the model plans it again each time. Of a website task the
    beginning is kept, up to the first step that a model must decide again."""
    t = core.log.tasks.get(task_id)
    if t is None or t.status != "COMPLETE":
        raise NotSaved("NOT_PROVEN")
    request = core.asked(task_id)                  # with what the person added while it ran
    if not request or PLACEHOLDER.search(request) or OPEN in request:
        raise NotSaved("HOLDS_A_SECRET")
    if any(op.tool.startswith("command.") for op in t.operations.values()):
        raise NotSaved("KNOWN_ALREADY")            # such a command never needs a model
    kept, sound, data, cut = [], True, False, False
    site = any(op.tool.startswith("web.") for op in t.operations.values())
    for op in t.operations.values():
        if op.state is State.VERIFIED:
            if op.tool in ("desktop.look", "web.look"):
                continue
            data = data or op.effect_kind == "READ" and not op.tool.startswith(("desktop.", "web."))
            try:
                p = core.proposal(op)
            except Exception:
                raise NotSaved("DATA_WAS_DELETED") from None
            args = p.model_dump(mode="json")["arguments"]
            step = {"tool": op.tool, "arguments": args, "data": data,
                    "expected": dict(p.expected_effect.values)}
            if op.tool == "web.open":              # the same from every page
                args["screen"] = None
            elif "screen" in args:
                step["place"] = core.touched.get(op.operation_id)
                sound = sound and step["place"] is not None
            if op.tool.startswith("web."):         # these numbers are new each time
                args |= {k: 0 for k in ("screen", "element") if args.get(k)}
            sound = sound and not any(PLACEHOLDER.search(x) or OPEN in x for x in leaves(
                [args, step["expected"], {k: v for k, v in step.get("place", {}).items()
                                          if k != "others"}]))
            if sound:
                kept.append(step)
        elif not (op.state in (State.CANCELLED, State.DENIED)
                  or op.state is State.FAILED and op.effect == "ABSENT"
                  or op.tool in ("web.look", "web.check", "desktop.look", "desktop.check")):
            sound = False                          # it may have changed something
        if site and not sound:                     # what was proven before it can still be used
            sound = cut = True
            break
    sound = sound and any(
        s["tool"] == "desktop.check" or core.tools.get(s["tool"]).kind != "READ" for s in kept)
    if not sound:
        return {"request": request, "inputs": [], "steps": []}

    named = [x for s in kept for k, v in s["arguments"].items() if k not in ("app", "keys", "what")
             for x in leaves(v) if len(x) > 1 and inside(x).search(request)]
    values = list(dict.fromkeys([*words(request), *named]))
    hosts = {urlsplit(s["arguments"]["url"]).netloc for s in kept if s["tool"] == "web.open"}
    values = [v for v in values if not any(inside(v).search(h) or h in v for h in hosts)]
    typed = {x for s in kept for k, x in s["arguments"].items() if k in ("text", "option")}
    steps, opened = [], False
    for s in kept:
        args = dict(s["arguments"])
        if "keys" in args:
            args["keys"] = as_text(args["keys"])
        who, near = None, dict(s.get("place", {}))
        if s["tool"].startswith("web."):
            who, more = on_a_site(s, request, values, typed, opened)
            near = {k: v for k, v in near.items() if k not in ("others", "empty")} | more
            opened = True
        new = {k: v if k in ("app", "what") else swap(v, lambda x: slots(x, values))
               for k, v in args.items()}
        where = {k: v if k in ("controls", "needs", "kind", "role") else
                 swap(v, lambda x: slots(x, values)) for k, v in near.items()}
        steps.append({
            "tool": s["tool"], "arguments": new,
            "expected": swap(s["expected"], lambda x: slots(x, values)),
            "place": where,
            "model": "ALWAYS" if s["data"] and who else who or who_decides(
                s["tool"], new, request, s["data"], where)})
    used = sorted({int(n) for s in steps for x in leaves([s["arguments"], s["place"]])
                   for n in SLOT.findall(x)})
    place = {old: str(i) for i, old in enumerate(used)}
    steps = swap(steps, lambda x: SLOT.sub(lambda m: f"{OPEN}{place[int(m[1])]}{CLOSE}", x))
    values = [values[i] for i in used]
    if site:                                       # the names of later places are not needed
        end = next((i for i, s in enumerate(steps) if s["model"] == "ALWAYS"), len(steps))
        steps = steps[:end] + [HAND_OVER] * bool(end and (cut or data or end < len(steps)))
    elif data:                                     # what was read decides what comes next
        steps.append(HAND_OVER)
    return {"request": slots(request, values), "inputs": values, "steps": steps}


def on_a_site(s: dict[str, Any], request: str, values: list[str], typed: set[str],
              opened: bool) -> tuple[str, dict[str, Any]]:
    """Who decides a step on a website, and what else the replay must compare. Offers change, so a
    choice repeats only if the person named it. The words of the page decide nothing here except
    that a model is asked."""
    tool, a, w = s["tool"].removeprefix("web."), s["arguments"], s.get("place") or {}
    said = lambda v: explained(slots(v, values), request)      # noqa: E731
    if tool == "open":
        return "ALWAYS" if not same_address(a["url"], said, opened) else "IF_CHANGED" \
            if SLOT.search(slots(a["url"], values)) else "NEVER", {}
    if tool == "check":                            # one that is not there is not found, see below
        return "NEVER" if all(map(said, a["shows"])) else "IF_CHANGED", {}
    if tool == "back" or tool == "your_turn" and a["what"] != "CODE":
        return "NEVER", {}
    if tool == "your_turn":                        # the person is asked; the code is in no step
        return "NEVER" if w["kind"] == "CODE" and w["nth"] == 0 else "ALWAYS", {}
    if tool not in ("click", "type", "choose") or w["of"] > 1:         # which of its equals?
        return "ALWAYS", {}
    if tool != "click":
        text_ = a["option"] if tool == "choose" else a["text"]
        more = {} if a.get("replace", True) else {"empty": True}
        if more and not w["empty"] or w["role"].lower() not in WEB_FIELDS:
            return "ALWAYS", {}
        return "NEVER" if said(text_) else "IF_CHANGED" if same_day(text_, request) \
            else "ALWAYS", more
    if w["role"].lower() in WEB_FIELDS:
        return "NEVER", {}
    more: dict[str, Any] = {}
    names = names_in(request, values)
    if w["role"].lower() != "option":              # the city typed before does not name a bus
        names = [x for x in names if not any(holds(x).search(t) for t in typed)]
    for label in filter(None, (w["name"], w["text"], w["face"])):
        one = named_by(label, w["others"], request, values, names)
        if one is None or more and one and one != more:
            return "ALWAYS", {}
        more |= one
    return "NEVER" if w["name"] else "ALWAYS", more


def names_in(request: str, values: list[str]) -> list[str]:
    """What can name a choice: a value with letters, or words with capitals that stand together."""
    out = {v for v in values if re.search(r"[^\W\d_]{2}", v)}
    for run in re.findall(r"[A-Z][\w'-]+(?: [A-Z][\w'-]+)+", request):
        w = run.split()
        out |= {" ".join(w[i:j]) for i in range(len(w)) for j in range(i + 2, len(w) + 1)}
    return sorted(out, key=lambda x: (-len(x), x))


def named_by(label: str, others: list[str], request: str, values: list[str], names: list[str]
             ) -> dict[str, str] | None:
    """Did the person name this button, link or choice, or is it a plain command? Then what makes
    it the only one. A number alone, such as a day in a calendar, can mean several things."""
    line = slots(label, values)
    if explained(line, request):
        return {} if re.search(r"[^\W\d_]{2}", label) else None
    if NUMBER.search(SLOT.sub(" ", line)) or len(label) > 100:
        return None
    if m := COMMAND.match(label):
        start = m[1].casefold()
        return None if any(x.casefold().startswith(start) for x in others) else {"starts": start}
    for x in names:
        if holds(x).search(label):
            return None if any(map(holds(x).search, others)) else {"named": x}
    return None


def same_address(url: str, said: Any, opened: bool) -> bool:
    """The site was agreed to. The rest of the address must not hold what a page gave, or what the
    model worked out, such as a date."""
    if said(url):
        return True
    u = urlsplit(url)
    parts = [x for x in u.path.split("/") if x and not said(x)]
    return not u.fragment and not (opened and parts) and not any(
        re.search(r"\d", x) or len(x) > 40 for x in parts) and (
        not u.query or bool(q := parse_qsl(u.query, keep_blank_values=True))
        and all(said(v) for _, v in q))


def same_day(text_: str, request: str) -> bool:
    """2027-01-15, when the request says 15 January 2027. Not "tomorrow", which moves on."""
    days = {(int(m[5]), MONTHS.index(mon) + 1, int(m[1] or m[4])) for m in DAY.finditer(request)
            if (mon := (m[2] or m[3])[:3].casefold()) in MONTHS}
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", text_)
    return m is not None and tuple(map(int, m.groups())) in days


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


# -- is it the same request? --------------------------------------------------------------------

def depends(request: str) -> bool:
    """Does the request, outside quotes, say that the steps depend on something?"""
    return CONDITION.search(QUOTED.sub(" ", request)) is not None


def points_back(request: str) -> bool:
    """Does it need the talk before it, as "write that there again" does? The list is not complete."""
    return any(w in BACK for w in LETTERS.findall(QUOTED.sub(" ", unicodedata.normalize(
        "NFC", request)).casefold()))


def one_form(request: str) -> str:
    return unicodedata.normalize("NFC", request).strip().rstrip(".!?।").rstrip()


def places(line: str) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """Where quoted text stands, and where words that look like a value do. See `words`."""
    quoted = {m.span(m.lastindex) for m in QUOTED.finditer(line)}
    loose = set()
    for m in WORD.finditer(QUOTED.sub(lambda q: " " * len(q[0]), line)):
        a = m.end() - len(m[0].lstrip(EDGES))
        b = a + len(m[0].strip(EDGES))
        if VALUE.search(line[a:b]):
            loose.add((a, b))
    return quoted, loose


def sort_of(w: str) -> tuple[Any, ...]:
    """A file may take the place of a file with the same ending, a number that of a number."""
    w = w.casefold()
    if not re.search(r"[^\W\d_]", w):
        return "value", re.sub(r"\d+", "0", w)
    if re.fullmatch(r"[^@/\\]+@[^@/\\]+", w):
        return ("mail",)
    end = re.search(r"\.([^\W\d_]\w*)$", w)
    if re.search(r"[/\\]", w):
        return "path", re.match(r"(\w+:)?[/\\]*", w)[0], end and end[1]
    return ("file", end[1]) if end else ("value", re.sub(r"\d+", "0", w))


def as_typed(text_: str) -> str:
    """A pattern for this text with any white space."""
    return r"\s+".join(re.escape(x) for x in re.split(r"\s+", text_))


def fixed_words(steps: list[dict[str, Any]]) -> set[str]:
    """What the steps would write or look for again, whatever the new request says."""
    out: set[str] = set()
    for s in steps:
        if s["model"] == "NEVER":
            where = {k: v for k, v in s["place"].items() if k not in (
                "controls", "page", "needs", "state", "kind", "starts")}
            for x in leaves([s["arguments"], s["expected"], where]):
                out.update(LETTERS.findall(SLOT.sub(" ", x).casefold()))
    return out


def fits(s: dict[str, Any], request: str) -> list[str] | None:
    """Is this the request that was saved, with other values at most? Then the values. Quoted text
    and words that look like a value may differ. Any other difference is another task: a wrong yes
    would do the wrong thing, a wrong no only asks the model."""
    old = [unicodedata.normalize("NFC", v) for v in s["inputs"]]
    parts = SLOT.split(one_form(s["request"]))             # text, number, text, number ...
    line, stood = "", []
    for i, p in enumerate(parts):
        x = old[int(p)] if i % 2 else p
        if i % 2:
            stood.append((int(p), (len(line), len(line) + len(x))))
        line += x
    quoted, loose = places(line)
    kept = fixed_words(s["steps"])
    fixed = {n for n, at in stood if at not in quoted | loose
             or kept & set(LETTERS.findall(old[n].casefold()))}
    pattern = as_typed(parts[0])
    for (n, at), after in zip(stood, parts[2::2], strict=True):
        free = r"[^\s,;\"“”„«»‘’]+" if at in loose else {
            '"': r'[^"]+', "“": "[^”]+", "„": "[^“”]+", "«": "[^»]+", "‘": "[^’]+"}.get(
            line[at[0] - 1], "[^']+")
        pattern += f"({as_typed(old[n]) if n in fixed else free}){as_typed(after)}"
    new = one_form(request)
    m = re.fullmatch(pattern, new, re.I)
    if m is None:
        return None
    now_quoted, now_loose = places(new)
    values: dict[int, str] = {}
    changed = False
    for i, (n, at) in enumerate(stood, 1):
        v = m[i]
        if n not in fixed and v.casefold() != old[n].casefold():
            changed = True
            if at in quoted and m.span(i) not in now_quoted or at in loose and (
                    m.span(i) not in now_loose or sort_of(v) != sort_of(old[n])):
                return None
        if values.setdefault(n, v) != v:
            return None
    if changed and len(values) < len(old):                 # part of an old value would stay
        return None
    return [s["inputs"][n] if values.get(n, x) == x else values[n] for n, x in enumerate(old)]


# -- keeping them -----------------------------------------------------------------------------

class Learning:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db
        self.kept: dict[str, str] = {}             # task: what was saved by itself after it
        self.found: set[str] = set()               # tasks that repeat steps nobody pointed at
        self.handed: dict[str, int] = {}           # task: its steps before the model took over

    @property
    def by_itself(self) -> bool:
        """The person's switch: save finished tasks and use them again."""
        with self.db.begin() as c:
            return c.execute(text("SELECT value FROM settings WHERE name = 'save_by_itself'")
                             ).scalar() != "false"

    @by_itself.setter
    def by_itself(self, on: bool) -> None:
        with self.db.begin() as c:
            c.execute(text("INSERT INTO settings(name, value) VALUES ('save_by_itself', :v) "
                           "ON CONFLICT(name) DO UPDATE SET value = :v"),
                      {"v": json.dumps(on is True)})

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
               task_id: str | None, by_itself: bool) -> None:
        with self.db.begin() as c:
            c.execute(text(
                "INSERT INTO saved_tasks(saved_id, version, name, request, inputs, steps, "
                "task_id, created_at, by_itself, used_at) VALUES "
                "(:i, :v, :n, :r, :p, :s, :t, :at, :b, :at)"),
                {"i": saved_id, "v": version, "n": name, "r": w["request"],
                 "p": json.dumps(w["inputs"], ensure_ascii=False),
                 "s": json.dumps(w["steps"], ensure_ascii=False), "t": task_id,
                 "at": self._now(), "b": int(by_itself)})
            c.execute(text("DELETE FROM saved_tasks WHERE saved_id = :i AND version <= :v"),
                      {"i": saved_id, "v": version - VERSIONS})

    def _make_room(self) -> None:
        """One that the person saved is never dropped."""
        there = self.all()
        if len(there) < MAX_SAVED:
            return
        own = [s for s in there if s["by_itself"]]
        if not own:
            raise NotSaved("TOO_MANY")
        self.forget(min(own, key=lambda s: s["used_at"] or s["created_at"])["saved_id"])

    def save(self, task_id: str, name: str) -> dict[str, Any]:
        """By the person. A task that came from a saved one becomes its next version."""
        name = " ".join(name.split())[:60] if isinstance(name, str) else ""
        if not name or has_secret(name):
            raise NotSaved("NAME")
        w = learn(self.core, task_id)
        old = self.of(task_id)
        if old is None:
            self._make_room()
        saved_id = old["saved_id"] if old else str(uuid.uuid4())
        self._write(saved_id, old["version"] + 1 if old else 1, name, w, task_id, False)
        return {"saved_id": saved_id, "without_model": bool(w["steps"]) and all(
            s["model"] == "NEVER" for s in w["steps"])}

    def of(self, task_id: str) -> dict[str, Any] | None:
        """The saved task that this one came from, or that was made from it."""
        t = self.core.log.tasks.get(task_id)
        want = t and t.saved_id or self.kept.get(task_id)
        return next((s for s in self.all() if s["saved_id"] == want
                     or not want and s["task_id"] == task_id), None)

    # -- without being asked ------------------------------------------------------------------

    def keep(self, task_id: str) -> str | None:
        """After a finished task: save its steps if they can be repeated and a model chose them."""
        t = self.core.log.tasks[task_id]
        if t.words:                                # its steps belong to no single sentence
            return None
        if t.status != "COMPLETE" or not self.by_itself or not self._model_was_asked(task_id) \
                or self._did_it_twice(task_id):
            return None
        try:
            w = json.loads(json.dumps(learn(self.core, task_id)))
        except NotSaved:
            return None
        request = fill(w["request"], w["inputs"])
        # If a model decides the first step already, there is nothing to repeat.
        if not w["steps"] or w["steps"][0]["model"] == "ALWAYS" or depends(request) \
                or has_secret(request):
            return None
        near = [s for s, _ in self._near(request)]
        old = self._newest(t.saved_id) if t.saved_id else near[0] if near else None
        if t.saved_id and old is None or not t.saved_id and len(near) > 1:
            return None                            # forgotten meanwhile, or nobody knows which
        if old is None:
            try:
                self._make_room()
            except NotSaved:
                return None
        saved_id = old["saved_id"] if old else str(uuid.uuid4())
        if old is None or (old["request"], old["steps"]) != (w["request"], w["steps"]):
            self._write(saved_id, old["version"] + 1 if old else 1,
                        old["name"] if old else " ".join(request.split())[:60], w, task_id,
                        bool(old["by_itself"]) if old else True)
        self.kept[task_id] = saved_id
        return saved_id

    def _model_was_asked(self, task_id: str) -> bool:
        with self.db.begin() as c:
            return c.execute(text("SELECT 1 FROM outbound_audit WHERE task_id = :t AND "
                                  "decision = 'SEND' LIMIT 1"), {"t": task_id}).first() is not None

    def _did_it_twice(self, task_id: str) -> bool:
        """Did the model do something again that the saved steps had done before it took over?"""
        ops = list(self.core.log.tasks[task_id].operations.values())
        n = self.handed.get(task_id, 0)

        def did(some) -> set[str]:
            out = set()
            for o in some:
                if o.state is State.VERIFIED and o.effect_kind != "READ" \
                        and o.tool not in ("desktop.open", "web.open"):
                    a = self.core.proposal(o).model_dump(mode="json")["arguments"]
                    where = self.core.touched.get(o.operation_id, {})
                    out.add(json.dumps([o.tool, {k: v for k, v in a.items() if k not in (
                        "screen", "element")}, where.get("name"), where.get("nth"),
                        where.get("page"), where.get("under")]))
            return out
        return bool(n) and bool(did(ops[:n]) & did(ops[n:]))

    def _near(self, request: str) -> list[tuple[dict[str, Any], list[str]]]:
        return [(s, v) for s in self.all() if (v := fits(s, request)) is not None]

    def belongs(self, request: str) -> tuple[str, list[str], bool] | None:
        """The one saved task with this request, the person's new words, and whether it has steps.
        Two of them: nobody knows which, so none."""
        if not self.by_itself or has_secret(request) or OPEN in request:
            return None
        near = self._near(request)
        return (near[0][0]["saved_id"], near[0][1], bool(near[0][0]["steps"])) \
            if len(near) == 1 else None

    def fitting(self, request: str) -> tuple[str, list[str]] | None:
        """A saved task whose steps can be repeated for this request, and the new words for it."""
        one = self.belongs(request)
        return one[:2] if one and one[2] and not depends(request) else None

    def look_up(self, request: str) -> tuple[str | None, list[dict[str, Any]] | None]:
        """For a new request: the saved task it belongs to and the steps to repeat. One without
        steps, after a correction, still counts, so that the model hears the correction."""
        one = self.belongs(request)
        if one is None:
            return None, None
        if self.fitting(request) is None:
            return one[0], None
        try:
            steps = self.prepare(*one[:2])["steps"]
        except NotSaved:                           # such as a tab in the new words
            return None, None
        return one[0], steps if not steps[0]["model"] else None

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
        with self.db.begin() as c:
            c.execute(text("UPDATE saved_tasks SET used_at = :t WHERE saved_id = :i"),
                      {"t": self._now(), "i": saved_id})
        return {"request": fill(s["request"], values), "steps": [
            {**fill(x, values), "model": x["model"] == "ALWAYS"
             or x["model"] == "IF_CHANGED" and changed} for x in s["steps"]]}

    # -- what the person taught -------------------------------------------------------------

    def teach(self, words_: str, saved_id: str | None) -> None:
        """A correction. A saved task that it belongs to is planned again next time: its old
        steps are the ones that were not right. The person did not choose what was saved by itself,
        so a correction after it is a general one, as for a task that was not saved."""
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
                      {"i": str(uuid.uuid4()), "l": line, "t": self._now(),
                       "s": saved_id if old and not old["by_itself"] else None})
        if old and old["steps"]:
            self._write(saved_id, old["version"] + 1, old["name"], {**old, "steps": []},
                        old["task_id"], bool(old["by_itself"]))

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
