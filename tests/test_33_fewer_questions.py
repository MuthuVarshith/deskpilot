"""Several steps from one answer of the model, and exact commands without a model. Against an
invented desktop and invented models."""

import json

import pytest

from deskpilot.agent_host.ahead import Dropped, ready
from deskpilot.core.broker import desktop
from deskpilot.core.learning import quick
from testlab.fake_desktop import FakeDesktop
from tests.test_17_planner import plan

APPS = ["notepad", "calculator", "explorer"]
OPEN = ("desktop.open", {"app": "notepad"})
TYPE = ("desktop.type", {"app": "notepad", "element": "TEXT_FIELD", "text": "Milk"})
CHECK = ("desktop.check", {"app": "notepad", "shows": ["Milk"], "unsaved_is_fine": True})


def says(first, *then):
    def step(s):
        return {"action": s[0], "arguments": s[1], "reason": "test", "expected_effect": {}}
    return json.dumps({**step(first), "then": [step(s) for s in then]})


def run(env, fake, think, request="Write Milk", **kw):
    def body(core, e):
        fake.attach(core)
        desktop.register(core.registry)
        core.complete(e.task, True)
        e.task = core.create_task(request)
        if kw.pop("by_quick", False):
            kw["quick"] = quick.steps(request, core.desktop_apps())
        r = plan(core, e, think, **kw)
        return {**r, "pressed": [p[0] for p in fake.pressed], "text": fake.text,
                "app": fake.app, "asked": len(core.log.tasks[e.task].approvals)}
    return env().run(body)


def one_by_one(answers):
    return lambda results: answers.pop(0)


# -- steps named ahead ------------------------------------------------------------------------

def test_a_note_needs_two_answers_instead_of_four(env):
    r = run(env, FakeDesktop(files=True), one_by_one([says(OPEN, TYPE, CHECK), says(("finish", {}))]))
    assert (r["outcome"], len(r["bodies"]), r["text"]) == ("COMPLETE", 2, "Milk")
    assert [s for _, s in r["states"]] == ["VERIFIED"] * 3      # each one alone, each one proven


def test_the_model_still_looks_at_a_window_it_never_saw_before_the_task_ends(env):
    check = (CHECK[0], {**CHECK[1], "finish": True})
    r = run(env, FakeDesktop(files=True), one_by_one([says(OPEN, TYPE, check), says(("finish", {}))]))
    assert (r["outcome"], len(r["bodies"])) == ("COMPLETE", 2)


def test_a_check_in_the_middle_does_not_end_the_task(env):
    check = (CHECK[0], {**CHECK[1], "finish": True})
    more = (TYPE[0], {**TYPE[1], "text": " and tea"})
    last = (CHECK[0], {**CHECK[1], "shows": ["Milk and tea"]})
    r = run(env, FakeDesktop(), one_by_one([says(OPEN, TYPE, check, more, last),
                                           says(("finish", {}))]))
    assert (r["outcome"], r["text"]) == ("COMPLETE", "Milk and tea")


def test_the_rest_is_dropped_when_a_step_is_not_proven(env):
    fake = FakeDesktop(lies=True)                  # it says that it typed, and did not
    r = run(env, fake, one_by_one([says(OPEN, TYPE, ("desktop.press", {
        "app": "notepad", "keys": ["Ctrl+S"]}), CHECK), says(("give_up", {}))]))
    assert r["pressed"] == ["open", "type"] and r["outcome"] != "COMPLETE"
    told = json.loads(json.loads(r["bodies"][1])["messages"][-1]["content"])
    assert told["not_done"] == {"why": "STEP_NOT_PROVEN", "steps": ["desktop.press", "desktop.check"]}


def test_the_rest_is_dropped_when_a_message_comes_up(env):
    fake = FakeDesktop(extra=[("Button", "Go", "", []), ("Button", "Close", "", [])])
    fake.does["Go"] = lambda: setattr(fake, "title", "Window / Are you sure?")
    go, close = [("desktop.click", {"app": "notepad", "element": n}) for n in ("Go", "Close")]
    r = run(env, fake, one_by_one([says(OPEN, go, close), says(("give_up", {}))]))
    assert r["pressed"] == ["open", "click"]
    assert '"why\\": \\"ANOTHER_WINDOW' in r["bodies"][1]


@pytest.mark.parametrize("yes", [True, False])
def test_a_risky_step_named_ahead_still_asks_the_person(env, yes):
    fake = FakeDesktop(extra=[("Button", "Delete", "", []), ("Button", "7", "", [])])
    fake.does["Delete"] = lambda: setattr(fake, "text", "gone")
    delete, seven = [("desktop.click", {"app": "notepad", "element": n}) for n in ("Delete", "7")]
    r = run(env, fake, one_by_one([says(OPEN, delete, seven), says(("give_up", {}))]), approve=yes)
    assert r["asked"] == 1
    assert (r["text"], "click" in r["pressed"]) == (("gone", True) if yes else ("", False))


def test_a_number_means_the_element_the_model_saw_even_if_the_numbers_moved(env):
    fake = FakeDesktop(extra=[("Button", "One", "", []), ("Button", "Two", "", [])])
    # A new line in front moves every number by one.
    fake.does["One"] = lambda: fake.extra.insert(0, ("Text", "One is done", "", []))
    fake.does["Two"] = lambda: setattr(fake, "text", "two")
    clicks = [("desktop.click", {"app": "notepad", "screen": 1, "element": n}) for n in (2, 3)]
    r = run(env, fake, one_by_one([says(OPEN), says(*clicks), says(("give_up", {}))]))
    assert r["text"] == "two" and r["pressed"] == ["open", "click", "click"]


def test_too_many_or_half_steps_are_refused_by_the_gateway(env):
    bad = [says(OPEN, *[TYPE] * 13), json.dumps({"action": "finish", "arguments": {}, "reason": "",
                                               "expected_effect": {}, "then": [{"action": "x"}]})]
    r = run(env, FakeDesktop(), one_by_one(bad))
    assert r["why"] == "MODEL_BAD_OUTPUT" and r["pressed"] == []


PAGE = {"screen": 4, "site": "a.example", "address": "https://a.example/form", "title": "Form",
        "elements": [{"n": 1, "role": "textbox", "name": "Name"},
                     {"n": 2, "role": "textbox", "name": "City"},
                     {"n": 3, "role": "button", "name": "Search"}]}


def web(name, **args):
    return {"action": "web." + name, "arguments": args, "expected_effect": {}}


def test_a_web_form_is_filled_in_from_one_answer():
    now = {**PAGE, "screen": 5, "elements": [
        {"n": 1, "role": "textbox", "name": "Name", "value": "Asha"},
        {"n": 2, "role": "alert", "name": "Fine"},
        {"n": 3, "role": "textbox", "name": "City"}, {"n": 4, "role": "button", "name": "Search"}]}
    assert ready(web("type", element=2, text="Pune"), PAGE, now)["arguments"] == {
        "element": 3, "text": "Pune", "screen": 5}


@pytest.mark.parametrize("change, why", [
    ({"address": "https://a.example/other"}, "ELEMENT_NOT_FOUND"),
    ({"needs_person": "PAYMENT"}, "NEEDS_PERSON"),
    ({"elements": PAGE["elements"][:2]}, "SCREEN_LOOKS_DIFFERENT")])
def test_a_web_step_is_dropped_when_the_page_is_another_one(change, why):
    with pytest.raises(Dropped, match=why):
        ready(web("click", element=3), PAGE, {**PAGE, "screen": 5, **change})


@pytest.mark.parametrize("name", ["web.your_turn", "web.accept_site", "schedule.create",
                                  "mcp.x.y", "finish", "give_up"])
def test_what_the_person_or_an_outside_program_decides_is_never_named_ahead(name):
    with pytest.raises(Dropped, match="NOT_AHEAD"):
        ready({"action": name, "arguments": {}}, PAGE, PAGE)


# -- exact commands -----------------------------------------------------------------------------

@pytest.mark.parametrize("line, app", [
    ("Open Notepad", "notepad"), ("please open the calculator app.", "calculator"),
    ("Could you open File Explorer?", "explorer"), ("नोटपैड खोलो", "notepad"),
    ("कैलकुलेटर को खोलो।", "calculator"), ("notepad kholo", "notepad"),
    ("నోట్‌ప్యాడ్ తెరువు", "notepad"), ("నోట్ప్యాడ్‌ని తెరవండి", "notepad"),
    ("ನೋಟ್‌ಪ್ಯಾಡ್ ತೆರೆಯಿರಿ", "notepad")])
def test_opening_an_app_needs_no_model(line, app):
    assert [(s["action"], s["arguments"]) for s in quick.steps(line, APPS)] == [
        ("desktop.open", {"app": app})]


@pytest.mark.parametrize("line", [
    'Open Notepad and write "Buy milk"', 'write "Buy milk" in notepad',
    "Open Notepad, then type “Buy milk”.", 'नोटपैड खोलो और "Buy milk" लिखो',
    'నోట్‌ప్యాడ్ తెరిచి "Buy milk" అని రాయి', 'ನೋಟ್‌ಪ್ಯಾಡ್ ತೆರೆದು "Buy milk" ಎಂದು ಬರೆಯಿರಿ'])
def test_writing_quoted_text_needs_no_model(line):
    s = quick.steps(line, APPS)
    assert [x["action"] for x in s] == ["desktop.open", "desktop.type", "desktop.check"]
    assert s[1]["arguments"]["text"] == "Buy milk"


@pytest.mark.parametrize("line", [
    "Open Notepad and write a poem", "Do not open Notepad", "Open Notepad if it is Monday",
    "Open Notepad and Calculator", "Open Word", "How do I open Notepad?", "नोटपैड मत खोलो",
    'Open Notepad and write "a" and save it', 'Open Notepad and write "a" and "b"',
    'Open Calculator and write "a"', "Open notes.txt", 'Open Notepad and write " "',
    'Open Notepad and write "4111 1111 1111 1111"', "Open Notepad later", ""])
def test_anything_else_goes_to_the_model(line):
    assert quick.steps(line, APPS) is None


def test_only_apps_that_deskpilot_may_open():
    assert quick.steps("Open Notepad", ["calculator"]) is None


@pytest.mark.parametrize("line, text", [("Open Notepad", ""),
                                        ('Open Notepad and write "Milk"', "Milk")])
def test_an_exact_command_is_complete_without_any_answer_of_a_model(env, line, text):
    r = run(env, FakeDesktop(), None, line, by_quick=True)
    assert (r["outcome"], r["bodies"], r["text"]) == ("COMPLETE", [], text)


def test_the_model_takes_over_when_an_exact_command_does_not_work(env):
    fake = FakeDesktop(extra=[("Edit", "Find", "", [])])       # two fields: which one?
    text = (TYPE[0], {**TYPE[1], "screen": 1, "element": 1})
    r = run(env, fake, one_by_one([says(text, CHECK), says(("finish", {}))]),
            'Open Notepad and write "Milk"', by_quick=True)
    assert (r["outcome"], r["pressed"], r["text"]) == ("COMPLETE", ["open", "type"], "Milk")


def test_opening_alone_is_not_enough_when_more_was_asked(env):
    """The person's sentence decides it, not the model."""
    r = run(env, FakeDesktop(), one_by_one([says(OPEN)] + [says(("finish", {}))] * 3),
            "Open Notepad and write a poem")
    assert r["outcome"] == "PARTIAL"


def test_the_plan_of_an_exact_command_is_shown_first(env):
    shown = []
    r = run(env, FakeDesktop(), None, 'Open Notepad and write "Milk"', by_quick=True,
            agree=lambda lines: shown.append(lines) or False)
    assert r["pressed"] == [] and r["why"] == "PLAN_NOT_WANTED"
