"""A finished task is saved by itself, and its steps are used again when the same task is asked
for. An invented desktop and invented models. The real program and its panel are in test_19."""

import json
import re
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from deskpilot.agent_host.replay import Replay
from deskpilot.core.broker import desktop
from deskpilot.core.db import engine as db
from deskpilot.core.learning import saved as L
from deskpilot.core.main import Program
from deskpilot.core.talk import Talk
from testlab.fake_desktop import FakeDesktop
from testlab.fake_web import FakeWeb
from tests.test_17_planner import plan
from tests.test_24_learning import adds, never, s
from tests.test_26_desktop_again import CARD, NOTE, SUM, does, note
from tests.test_28_web_rules import on

ADD = 'Add the customer "Asha Rao" with asha@one.example from "Blue Sky"'


class Desk:
    """The real Program without its processes: the planner runs here, against its own calls."""

    def __init__(self, core, e, fake=None, model=True):
        self.core, self.e, self.asked = core, e, []
        core.complete(e.task, True)                # the harness opens one
        if fake:
            fake.attach(core)
            desktop.register(core.registry)
        p = self.p = Program.__new__(Program)
        p.core, p.data, p.films, p.question, p.current = core, e.data, {}, None, None
        p.agent_config = {"provider": "brain", "model": "m"} if model else {}
        p.servers, p.leaning, p.lock, p.earlier = {}, set(), threading.Lock(), {}
        p.reasons = {}
        p.talk = Talk(p)
        p.start_agent = lambda task, steps=None, plan=False, quick=None: setattr(
            self, "begun", (steps, plan))          # exact commands: see test_33_fewer_questions.py

    def go(self, started, think=never, approve=True, agree=True):
        """What agent_host/main.py does."""
        assert "task_id" in started, started
        self.e.task = task = started["task_id"]
        (steps, first), shown = self.begun, []

        def person(kind, lines):
            said = self.p.ask_person(task, kind, lines)
            if said == "WAIT":
                self.asked.append((kind, lines))
            return said == "YES"
        self.during = self.p.view()["task"]
        r = plan(self.core, self.e, think, approve=approve,
                 replay=Replay(steps) if steps else None,
                 may_use_model=lambda why: person("STUCK", [why]),
                 finish=lambda gave_up: self.p.finished(task, gave_up),
                 **({"agree": lambda lines: shown.append(lines) or agree} if first else {}))
        return {**r, "calls": len(r["bodies"]), "plan": shown}

    def ask(self, request, think=never, plan=False, **kw):
        return self.go(self.p.start_task(request, plan), think, **kw)

    def saved(self):
        return [(x["version"], x["by_itself"], x["inputs"]) for x in self.core.learning.all()]


def run(env, body, fake=None, **kw):
    return env().run(lambda core, e: body(Desk(core, e, fake, **kw), e))


# -- is it the same request? ------------------------------------------------------------------------

def one(request, inputs, *steps):
    return {"request": L.slots(request, inputs), "inputs": inputs, "steps": [
        {"tool": t, "arguments": a, "expected": {}, "place": {}, "model": "NEVER"}
        for t, a in steps]}


NOTES = one(NOTE, ["notes.txt", "Milk"],
            ("desktop.open", {"app": "notepad", "path": f"/docs/{s(0)}"}),
            ("desktop.type", {"app": "notepad", "text": s(1)}))
PLAIN = one("Open notes.txt and add 12 for a@b.example", ["notes.txt", "12", "a@b.example"],
            ("desktop.open", {"app": "notepad", "path": f"/docs/{s(0)}"}))


@pytest.mark.parametrize(("task", "request_", "want"), [
    (NOTES, NOTE, ["notes.txt", "Milk"]),
    (NOTES, '  open  "notes.txt", add the LINE\n"Milk" and save. ', ["notes.txt", "Milk"]),
    (NOTES, 'Open "list.txt", add the line "Two  eggs, and tea." and save!',
     ["list.txt", "Two  eggs, and tea."]),
    (NOTES, 'Open "notes.txt", add the line "Milk" and save, then delete report.txt', None),
    (NOTES, 'Do not open "notes.txt", add the line "Milk" and save', None),
    (NOTES, 'Open "notes.txt", remove the line "Milk" and save', None),
    (NOTES, 'Open "notes.txt", add the line Rice and save', None),
    (NOTES, 'Open "notes.txt", add the line "Milk" and "Rice" and save', None),
    (NOTES, 'Open "notes.txt", add the line "" and save', None),
    (NOTES, 'Open “notes.txt”, add the line “Milk” and save', None),
    (PLAIN, "Open list.txt and add 7 for c@d.example", ["list.txt", "7", "c@d.example"]),
    (PLAIN, "Open list.docx and add 7 for c@d.example", None),         # another application
    (PLAIN, "Open ../list.txt and add 7 for c@d.example", None),
    (PLAIN, "Open list.txt and add 7.5 for c@d.example", None),
    (PLAIN, "Open list.txt and add seven for c@d.example", None),
    (PLAIN, 'Open list.txt and add "7" for c@d.example', None),
    (PLAIN, "Open list.txt and add 7 8 for c@d.example", None),
    (PLAIN, "Open list.txt and add 7 for Asha", None)])
def test_only_the_values_may_differ(task, request_, want):
    assert L.fits(task, request_) == want


def test_a_value_that_is_also_an_ordinary_part_of_the_steps_stays():
    """The steps would still open Notepad, or still write the old words."""
    app = one('Open "Notepad" and write "Notepad"', ["Notepad"],
              ("desktop.open", {"app": "notepad"}), ("desktop.type", {"text": s(0)}))
    assert L.fits(app, 'Open "Notepad" and write "Notepad"') == ["Notepad"]
    assert L.fits(app, 'Open "Calculator" and write "Calculator"') is None
    small = one('Write "Milk" twice', ["Milk"], ("x.y", {"text": s(0)}), ("x.y", {"text": "milk"}))
    assert L.fits(small, 'Write "Rice" twice') is None
    part = {**one('Add "Asha Rao"', ["Asha Rao"]), "inputs": ["Asha Rao", "Asha"]}
    assert L.fits(part, 'Add "Asha Rao"') and L.fits(part, 'Add "Ravi Iyer"') is None
    twice = one('Write "tea" and "tea"', ["tea"], ("x.y", {"text": s(0)}))
    assert L.fits(twice, 'Write "rice" and "rice"') == ["rice"]
    assert L.fits(twice, 'Write "rice" and "tea"') is None


def test_letters_that_can_be_written_in_two_ways_are_the_same():
    said = one("Write the word café in Notepad", ["café"], ("x.y", {"text": s(0)}))
    assert L.fits(said, "write the word cafe\u0301 in notepad") == ["café"]
    telugu = one("నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి", ["నమస్కారం"], ("x.y", {"text": s(0)}))
    assert L.fits(telugu, "నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి.") == ["నమస్కారం"]
    assert L.fits(telugu, "నోట్‌ప్యాడ్ తెరిచి ధన్యవాదాలు అని రాయి") is None


@pytest.mark.parametrize(("request_", "want"), [
    ('If the file says "x", write "y"', True), ("Delete every note", True),
    ("Write tea unless it is there", True), ("అది ఉంటే తెరువు", True), ("अगर है तो खोलो", True),
    ('Write "if only"', False), (NOTE, False), ("నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి", False)])
def test_a_request_with_a_condition_is_known(request_, want):
    assert L.depends(request_) is want


# -- saved, found and repeated -------------------------------------------------------------------------

def test_the_second_time_no_model_is_asked(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        one_ = d.ask(NOTE, note(e))
        kept = d.p.view()["task"]
        two = d.ask('open "notes.txt", add the line  "Milk" and save.')
        during, after = d.during, d.p.view()["task"]
        three = d.ask('Open "list.txt", add the line "Rice" and save')
        return (one_["outcome"], one_["calls"] > 0, kept["kept"]["needs_model"], kept["repeats"],
                [(r["outcome"], r["calls"], r["states"][-1]) for r in (two, three)],
                during["repeats"], after["kept"], d.asked, d.saved(), fake.text, fake.title)
    done = ["COMPLETE", 0, ["desktop.check", "VERIFIED"]]
    assert run(env, body, fake) == [
        "COMPLETE", True, False, False, [done, done], True, None, [],
        [[1, 1, ["notes.txt", "Milk"]]], "Milk\nMilk\nRice", "list.txt"]


def test_a_check_that_came_too_early_is_left_out(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        check = ("check", {"app": "notepad", "shows": ["Milk"]})
        r = d.ask(NOTE, does(("open", {"app": "notepad", "path": str(e.docs / "notes.txt")}),
                             ("type", {"app": "notepad", "element": "Text Editor", "text": "Milk",
                                       "new_line": True}), check, ("look", {"app": "notepad"}),
                             ("press", {"app": "notepad", "keys": ["Ctrl+S"]}), check))
        steps = [x["tool"] for x in d.core.learning.all()[0]["steps"]]
        again = d.ask(NOTE)
        return [x for _, x in r["states"]], r["outcome"], steps, again["outcome"], again["calls"]
    assert run(env, body, fake) == [
        ["VERIFIED", "VERIFIED", "FAILED", "VERIFIED", "VERIFIED", "VERIFIED"], "COMPLETE",
        ["desktop.open", "desktop.type", "desktop.press", "desktop.check"], "COMPLETE", 0]


@pytest.mark.parametrize("other", [
    'Open "notes.txt", add the line "Milk" and save, then delete report.txt',
    'Open "notes.txt", add the line "Milk" and close', NOTE.replace("Open", "Look at")])
def test_another_task_goes_to_the_model(env, other):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        r = d.ask(other, note(e))
        return r["calls"] > 0, d.begun[0], len(d.saved())
    assert run(env, body, fake) == [True, None, 2]


def test_two_that_fit_are_none(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        w = d.core.learning.all()[0]
        d.core.learning._write("other", 1, "Other", w, None, False)
        return d.core.learning.fitting(NOTE), d.ask(NOTE, note(e))["calls"] > 0, len(d.saved())
    assert run(env, body, fake) == [None, True, 2]


def test_a_sum_repeats_and_another_sum_is_checked_by_the_model(env):
    """The result of another sum is not known, so the model decides what to look for."""
    fake = FakeDesktop()

    def body(d, e):
        d.ask("What is 12+34?", SUM)
        same = d.ask("what is 12+34")
        other = d.ask("What is 11+22?", does(("open", {}), ("press", {}), (
            "check", {"app": "calculator", "shows": ["6"]})))
        return same["calls"], other["outcome"], other["calls"], d.asked, fake.shown
    assert run(env, body, fake) == [0, "COMPLETE", 2, [], "6"]


# -- what is not saved ------------------------------------------------------------------------------

@pytest.mark.parametrize("why", ["uncertain", "partial", "declined", "secret", "typed secret",
                                 "condition", "off", "read"])
def test_what_is_not_saved_by_itself(env, why):
    fake = FakeDesktop(files=True, lies=why == "uncertain",
                       extra=[("Button", "Delete", "", [])] if why == "declined" else [])
    fake.does["Delete"] = lambda: setattr(fake, "title", "Gone")

    def body(d, e):
        request, think, kw = NOTE, note(e), {}
        if why == "partial":
            think = does(("open", {"app": "notepad", "path": str(e.docs / "notes.txt")}),
                         ("check", {"app": "notepad", "shows": ["never there"]}))
        if why == "declined":
            think = does(("open", {"app": "notepad", "path": str(e.docs / "notes.txt")}),
                         ("click", {"app": "notepad", "element": "Delete"}),
                         ("look", {"app": "notepad"}),
                         ("type", {"app": "notepad", "element": "Text Editor", "text": "Milk"}),
                         ("press", {"app": "notepad", "keys": ["Ctrl+S"]}),
                         ("check", {"app": "notepad", "shows": ["Milk"]}))
            kw = {"approve": False}
        if why == "secret":
            request = NOTE + f" with card {CARD}"
        if why == "typed secret":
            fake.text = CARD
        if why == "condition":
            request = "If it is there, " + NOTE
        if why == "off":
            d.p.save_by_itself(False)
        if why == "read":                          # the first thing it does was not in the request
            request = "Note that we need milk"
        r = d.ask(request, think, **kw)
        return r["outcome"], d.saved(), d.p.view()["task"]["kept"]
    outcome, saved, kept = run(env, body, fake)
    if why == "typed secret":                      # it was only on the screen, not in a step
        assert outcome == "COMPLETE" and CARD not in json.dumps(saved)
        return
    assert (outcome == "COMPLETE") == (why in ("secret", "condition", "off", "read")), outcome
    assert saved == [] and kept is None


def test_a_website_task_is_saved_by_itself_too(env):
    """Until 26 December 2026 it was not. What is kept of it is tested in test_33."""
    def body(t, core):
        t("check", shows=["Search buses"])
        core.learning._model_was_asked = lambda task: True
        outcome, saved_id = core.complete(t.task), core.learning.keep(t.task)
        return outcome, [[s["tool"], s["model"]] for x in core.learning.all()
                         if x["saved_id"] == saved_id for s in x["steps"]]
    assert on(env, FakeWeb(), body)[0] == [
        "COMPLETE", [["web.open", "NEVER"], ["web.check", "IF_CHANGED"]]]


def test_a_request_with_a_secret_never_matches(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        return d.core.learning.look_up(NOTE.replace("Milk", CARD))
    assert run(env, body, fake) == [None, None]


def test_an_error_while_saving_changes_nothing(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.core.learning._write = lambda *a: 1 / 0
        r = d.ask(NOTE, note(e))
        return r["outcome"], d.core.log.tasks[e.task].status, d.saved()
    assert run(env, body, fake) == ["COMPLETE", "COMPLETE", []]


# -- the model takes over ------------------------------------------------------------------------------

def test_the_run_that_was_handed_over_repeats_cleanly(env):
    """Keys go to whatever is in front, so a new button stops the saved steps before Ctrl+S."""
    fake = FakeDesktop(files=True)
    model = does(("open", {}), ("type", {}), ("press", {"app": "notepad", "keys": ["Ctrl+S"]}),
                 ("check", {"app": "notepad", "shows": ["Milk"]}))

    def body(d, e):
        d.ask(NOTE, note(e))
        fake.extra, fake.text, fake.pressed = [("Button", "New", "", [])], "", []
        r = d.ask(NOTE, model)
        did, text = [p[0] for p in fake.pressed], fake.text
        version = d.saved()[0][0]
        fake.text, fake.pressed = "", []
        again = d.ask(NOTE)
        return ([r["outcome"], r["calls"]], did, text, version, [again["outcome"], again["calls"]],
                [p[0] for p in fake.pressed], fake.text, d.asked, len(d.saved()))
    steps = ["open", "type", "press"]              # each of them once
    assert run(env, body, fake) == [["COMPLETE", 3], steps, "Milk", 2, ["COMPLETE", 0], steps,
                                    "Milk", [], 1]


def test_run_in_the_list_still_asks_before_a_model_goes_on(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        fake.extra = [("Button", "New", "", [])]
        w = d.core.learning.all()[0]
        r = d.go(d.p.run_saved(w["saved_id"], w["inputs"]))
        return r["outcome"], r["calls"], d.asked, d.during["repeats"], d.saved()[0][0]
    assert run(env, body, fake) == [
        "PARTIAL", 0, [["STUCK", ["SCREEN_LOOKS_DIFFERENT"]]], False, 1]


def test_what_the_model_did_a_second_time_is_not_saved(env):
    fake = FakeDesktop(files=True)
    line = ("type", {"app": "notepad", "element": "Text Editor", "text": "Milk", "new_line": True})
    model = does(("open", {}), ("type", {}), line,
                 ("press", {"app": "notepad", "keys": ["Ctrl+S"]}),
                 ("check", {"app": "notepad", "shows": ["Milk"]}))

    def body(d, e):
        d.ask(NOTE, note(e))
        fake.extra = [("Button", "New", "", [])]
        return d.ask(NOTE, model)["outcome"], d.saved()[0][0]
    assert run(env, body, fake) == ["COMPLETE", 1]


def test_a_step_that_may_have_been_sent_is_read_first_and_never_repeated(env):
    """The window does not show the line. The model sees "UNCERTAIN" and the window as it is."""
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        fake.lies, fake.pressed = True, []
        r = d.ask(NOTE, lambda results: ("finish", {}))
        return (r["outcome"], r["states"][1], '\\"state\\": \\"UNCERTAIN' in r["bodies"][0],
                [p[0] for p in fake.pressed], d.asked, d.saved()[0][0])
    assert run(env, body, fake) == ["UNCERTAIN", ["desktop.type", "UNCERTAIN"], True,
                                    ["open", "type"], [], 1]


def test_a_customer_that_is_there_already_is_not_made_twice(env):
    """The step is not sent. The model hears why and goes on, without a question."""
    e = env()

    def body(core, e):
        d = Desk(core, e)
        d.ask(ADD, adds("Asha Rao", "asha@one.example", "Blue Sky"))
        r = d.ask(ADD, lambda results: ("finish", {}))
        return r["calls"], r["states"], d.asked
    calls, states, asked = e.run(body)
    assert (calls, asked, len(states)) == (1, [], 1) and states[0][1] != "VERIFIED"
    assert len(e.truth("SAVED", collection="customers")) == 1


def test_without_a_model_it_repeats_and_ends_where_it_no_longer_fits(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        d.p.agent_config = {}
        same = d.ask(NOTE)["outcome"]
        fake.extra = [("Button", "New", "", [])]
        r = d.ask(NOTE)
        return same, r["outcome"], r["calls"], d.p.start_task("Something else")
    assert run(env, body, fake) == ["COMPLETE", "PARTIAL", 0, {"refused": "NO_MODEL"}]


def test_after_a_restart_the_person_is_asked(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        task = d.p.start_task(NOTE)["task_id"]
        d.core.learning = L.Learning(d.core)       # what was only in memory is gone
        d.p.carry_on()
        return d.begun[0], d.p.ask_person(task, "STUCK", ["NEEDS_A_DECISION"])
    assert run(env, body, fake) == [[{"model": True}], "WAIT"]


# -- the person stays in control --------------------------------------------------------------------------

def test_a_risky_button_asks_again_in_the_repeat(env):
    fake = FakeDesktop(extra=[("Button", "Delete", "", [])])
    fake.does["Delete"] = lambda: setattr(fake, "shown", "Deleted")

    def body(d, e):
        model = does(("open", {"app": "calculator"}),
                     ("click", {"app": "calculator", "element": "Delete"}),
                     ("look", {"app": "calculator"}),
                     ("check", {"app": "calculator", "shows": ["Deleted"]}))
        d.ask("Press Delete", model)
        fake.pressed = []
        yes = d.ask("Press Delete")
        asked, pressed = len(d.core.log.tasks[e.task].approvals), len(fake.pressed)
        no = d.ask("Press Delete", lambda results: ("give_up", {}), approve=False)
        return yes["outcome"], yes["calls"], asked, pressed, no["outcome"], len(fake.pressed)
    assert run(env, body, fake) == ["COMPLETE", 0, 1, 2, "PARTIAL", 3]


def test_the_plan_is_made_from_the_saved_steps(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        fake.pressed = []
        no = d.ask(NOTE.replace("Milk", "Rice"), plan=True, agree=False)
        nothing = list(fake.pressed)
        yes = d.ask(NOTE.replace("Milk", "Rice"), plan=True)
        return no["plan"], no["outcome"], nothing, yes["outcome"], yes["calls"]
    lines, no, nothing, yes, calls = run(env, body, fake)
    assert lines == [["Open Notepad with notes.txt", "Write “Rice”", "Press Ctrl+S",
                      "Check that this is shown: Rice"]]
    assert (no, nothing, yes, calls) == ("BLOCKED", [], "COMPLETE", 0)


def test_a_long_plan_is_short_and_says_where_the_model_decides():
    step = {"tool": "crm.create_customer", "arguments": {"name": "A" * 200}, "model": False}
    assert Replay([{**step, "arguments": {"name": "Asha", "vip": True}}, {"model": True}]).plan() \
        == ["Create customer: Asha", "The AI model decides what comes next"]
    many = Replay([step] * 14).plan()
    assert len(many) == 10 and many[-1] == "And 5 more steps" and len(many[0]) == 120


def test_the_switch_is_kept_and_stops_both(env):
    e, fake = env(), FakeDesktop(files=True)

    def first(core, e):
        d = Desk(core, e, fake)
        d.ask(NOTE, note(e))
        before = d.p.view()["saves_by_itself"]
        d.p.save_by_itself(False)
        return before

    def later(core, e):                            # the program was started again
        d = Desk(core, e, fake)
        off = d.p.view()["saves_by_itself"], d.ask(NOTE, note(e))["calls"] > 0, len(d.saved())
        by_hand = "saved_id" in d.p.save(e.task, "Mine")
        d.p.save_by_itself(True)
        return off, by_hand, d.p.view()["saves_by_itself"]
    assert e.run(first) is True
    e.task = "00000000-0000-4000-8000-000000000001"
    assert e.run(later) == [[False, True, 1], True, True]


def test_a_full_list_drops_only_what_was_saved_by_itself(env):
    def body(d, e):
        L.MAX_SAVED, now = 3, d.core.clock()
        learning = d.core.learning

        def at(minutes):
            d.core.clock = lambda: now + timedelta(minutes=minutes)

        def add(i, name=None):
            at(i)
            d.ask(f'Add "P{i} Rao" with p{i}@one.example from "Shop{i}" as number{"x" * i}',
                  adds(f"P{i} Rao", f"p{i}@one.example", f"Shop{i}"))
            if name:
                learning.save(e.task, name)
        names = lambda: sorted(x["name"][:6] for x in learning.all())       # noqa: E731
        add(1, "Mine")
        add(2)
        add(3)
        at(4)
        learning.prepare(next(x["saved_id"] for x in learning.all() if "P2" in x["name"]),
                         ["P2 Rao", "Shop2", "p2@one.example"])             # used just now
        add(5)
        after = names()
        for x in learning.all():                   # the person names all of them
            learning._write(x["saved_id"], x["version"] + 1, x["name"], x, None, False)
        add(6)
        return after, names()
    after, full = run(env, body)
    assert after == full == ['Add "P', 'Add "P', "Mine"]


def test_which_one_makes_room_is_the_one_not_used_for_longest(env):
    def body(d, e):
        L.MAX_SAVED, learning = 2, d.core.learning
        w = {"request": "x", "inputs": [], "steps": []}
        for name, by_itself in (("old", True), ("mine", False)):
            learning._write(name, 1, name, w, None, by_itself)
        learning._make_room()
        left = [x["name"] for x in learning.all()]
        learning._write("other", 1, "other", w, None, False)
        try:
            learning._make_room()
        except L.NotSaved as why:
            return left, str(why), len(learning.all())
    assert run(env, body) == [["mine"], "TOO_MANY", 2]


def test_a_correction_drops_the_steps_and_a_later_success_fills_them_again(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        d.p.teach("Write it in capital letters", e.task)
        dropped = [len(x["steps"]) for x in d.core.learning.all()], d.p.view()["task"]["kept"]
        r = d.ask(NOTE, note(e))
        same = d.ask(NOTE)
        return dropped, "capital letters" in r["bodies"][0], same["calls"], d.saved()
    assert run(env, body, fake) == [[[0], None], True, 0, [[3, 1, ["notes.txt", "Milk"]]]]


def test_saving_it_by_hand_makes_it_the_persons_own(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        d.p.save(e.task, "Shopping")
        d.ask(NOTE)
        w = d.core.learning.all()
        d.core.learning.forget(w[0]["saved_id"])
        return [(x["name"], x["by_itself"]) for x in w], d.ask(NOTE, note(e))["calls"] > 0
    assert run(env, body, fake) == [[["Shopping", 0]], True]


def test_a_planned_task_repeats_its_steps_too(env):
    fake = FakeDesktop(files=True)

    def body(d, e):
        d.ask(NOTE, note(e))
        at = (d.core.clock().astimezone() + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M")
        assert "id" in d.p.plan_task(NOTE, at)
        now = d.core.clock()
        d.core.clock = lambda: now + timedelta(minutes=1)
        d.p.start_due()
        r = d.go({"task_id": d.p.current})
        return r["outcome"], r["calls"], d.core.schedule.all()
    assert run(env, body, fake) == ["COMPLETE", 0, []]


def test_the_scored_evaluations_never_use_saved_steps():
    """They run the core and the planner without Program, which is the only part that looks for a
    saved task. `whole` tests exactly that, and `measure` starts one task in a new folder."""
    evals = Path(__file__).parents[1] / "evals"
    uses = {f.name for f in evals.glob("*.py") if re.search(
        r"core\.main|learning|look_up|start_task", f.read_text(encoding="utf-8"))}
    assert uses <= {"measure.py", "whole.py"}, uses


# -- an older database --------------------------------------------------------------------------------

def test_an_older_database_still_opens(tmp_path):
    path = tmp_path / "deskpilot.db"
    engine = db.open_engine(path)
    db.migrate(engine)
    with engine.begin() as c:                      # as version 0002 made it
        c.exec_driver_sql("DROP TABLE settings")
        c.exec_driver_sql("DROP TABLE saved_tasks")
        c.exec_driver_sql(
            "CREATE TABLE saved_tasks (saved_id TEXT NOT NULL, version INTEGER NOT NULL CHECK "
            "(version >= 1), name TEXT NOT NULL, request TEXT NOT NULL, inputs TEXT NOT NULL CHECK "
            "(json_valid(inputs)), steps TEXT NOT NULL CHECK (json_valid(steps)), task_id TEXT, "
            "created_at TEXT NOT NULL, PRIMARY KEY (saved_id, version)) STRICT")
        c.exec_driver_sql("INSERT INTO saved_tasks VALUES ('a', 1, 'Mine', 'Do it', '[]', '[]', "
                          "NULL, '2026-12-26T10:00:00+00:00')")
        c.exec_driver_sql("UPDATE alembic_version SET version_num = '0002'")
    engine.dispose()
    engine = db.open_engine(path)
    db.migrate(engine)
    learning = L.Learning(SimpleNamespace(db=engine))
    assert [(x["name"], x["by_itself"], x["used_at"]) for x in learning.all()] == [("Mine", 0, None)]
    assert learning.by_itself is True
    learning.by_itself = False
    db.migrate(engine)                             # and once more
    assert learning.by_itself is False


# -- in a conversation ---------------------------------------------------------------------------

@pytest.mark.parametrize(("request_", "want"), [
    ("do it again", True), ("Write that there", True), ("అదే మళ్లీ రాయి", True),
    ("वही फिर से लिखो", True), ("ಅದನ್ನು ಮತ್ತೆ ಬರೆ", True), ('Write "do it again"', False),
    (NOTE, False), ("నోట్‌ప్యాడ్ తెరిచి నమస్కారం అని రాయి", False)])
def test_words_that_point_back_are_known(request_, want):
    assert L.points_back(request_) is want


def test_a_task_corrected_while_it_ran_is_not_saved_by_itself(env):
    """Its first sentence with the corrected steps would write the wrong thing next time."""
    fake = FakeDesktop(files=True)

    def body(d, e):
        steps = note(e, line="Rice")

        def think(results):
            if len(results) == 1:
                assert d.core.add_words(e.task, 'no, the line "Rice"')
            return steps(results)
        r = d.ask(NOTE, think)
        return r["outcome"], "Rice" in fake.text, d.saved(), d.core.learning.look_up(NOTE)
    assert run(env, body, fake) == ["COMPLETE", True, [], [None, None]]


def test_talk_before_a_task_does_not_mix_with_saved_steps(env):
    fake = FakeDesktop(files=True)
    before = [{"who": "YOU", "text": "about the other file"}]

    def body(d, e):
        start = lambda text: d.p.start_task(text, earlier=before)  # noqa: E731
        d.go(start(NOTE), note(e))
        out = [len(d.saved())]                     # the talk may have explained it
        d.ask(NOTE, note(e))
        out.append(len(d.saved()))
        out.append(d.go(start(NOTE))["calls"])     # clear by itself: the saved steps are used
        w = d.core.learning.all()[0]
        w = {"request": "write it again", "inputs": [], "steps": L.fill(w["steps"], w["inputs"])}
        d.core.learning._write("again", 1, "Again", w, None, True)
        found = d.core.learning.look_up("write it again")[0]
        d.go(start("write it again"), note(e))
        return [*out, found, d.begun[0]]
    assert run(env, body, fake) == [0, 1, 0, "again", None]
