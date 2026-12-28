"""Several steps from one answer of the model, and exact commands without a model. Against an
invented desktop and invented models."""

import json
from types import SimpleNamespace

import pytest

from deskpilot.agent_host import ahead, scripted
from deskpilot.agent_host.ahead import Dropped, ready
from deskpilot.core.broker import desktop, front
from deskpilot.core.learning import quick
from testlab.fake_desktop import FakeDesktop
from tests.test_17_planner import plan
from tests.test_32_saved_by_itself import Desk

APPS = ["notepad", "calculator", "explorer"]
OPEN = ("desktop.open", {"app": "notepad"})
TYPE = ("desktop.type", {"app": "notepad", "element": "TEXT_FIELD", "text": "Milk"})
CHECK = ("desktop.check", {"app": "notepad", "shows": ["Milk"], "unsaved_is_fine": True})


def make(task, tool, args, kind):
    raw = scripted.make(task, tool, args, kind)
    return {**raw, "target_app": {"app_id": "desktop", "object_type": "window", "object_id": None}}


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
        return {**r, "pressed": [p[0] for p in fake.pressed], "did": fake.pressed, "text": fake.text,
                "drafts": fake.drafts,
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
    ({"address": "https://a.example/other"}, "ANOTHER_PAGE"),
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
    ("Hey DeskPilot, open Notepad now", "notepad"), ("ok, just open my calculator for me", "calculator"),
    ("Open Notepad", "notepad"), ("Open Notebad.", "notepad"), ("open notebared", "notepad"), ("please open the calculator app.", "calculator"),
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
    "Open Notepad and Calculator", "Open Photoshop", "How do I open Notepad?", "नोटपैड मत खोलो",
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


WRITE = 'Open Notepad and write "Milk"'


def test_an_older_draft_stays_and_the_text_goes_into_a_new_tab(env):
    """The Notepad of Windows 11 opens with the text of last time."""
    fake = FakeDesktop()
    fake.text = "An older draft"
    r = run(env, fake, None, WRITE, by_quick=True)
    assert (r["outcome"], r["bodies"], r["text"]) == ("COMPLETE", [], "Milk")
    assert r["drafts"] == ["An older draft"] and ["press", ["Ctrl+N"]] in r["did"]


def test_a_draft_that_no_new_tab_hides_is_not_touched(env):
    fake = FakeDesktop(lies=True)                  # Ctrl+N does nothing
    fake.text = "An older draft"
    r = run(env, fake, lambda _: says(("give_up", {})), WRITE, by_quick=True)
    assert r["text"] == "An older draft" and r["pressed"] == ["open", "press"]
    assert r["outcome"] != "COMPLETE"


def test_a_field_that_comes_late_is_waited_for(env):
    fake = FakeDesktop()
    fake.slow = 1
    r = run(env, fake, None, WRITE, by_quick=True)
    assert (r["outcome"], r["bodies"], r["text"]) == ("COMPLETE", [], "Milk")


@pytest.mark.parametrize("line, does", [(WRITE, "type"), ("What is 4 plus 3", "press")])
def test_a_hand_on_the_mouse_is_waited_for_once(env, line, does, monkeypatch):
    monkeypatch.setattr("deskpilot.agent_host.planner.HAND", 0.01)
    fake = FakeDesktop()
    fake.hand = 1
    r = run(env, fake, None, line, by_quick=True)
    assert (r["outcome"], r["bodies"], r["pressed"]) == ("COMPLETE", [], ["open", does])


def test_the_second_time_the_hand_wins(env, monkeypatch):
    monkeypatch.setattr("deskpilot.agent_host.planner.HAND", 0.01)
    fake = FakeDesktop()
    fake.hand = 2
    r = run(env, fake, lambda _: says(("give_up", {})), WRITE, by_quick=True)
    assert r["pressed"] == ["open"] and r["text"] == "" and r["outcome"] != "COMPLETE"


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


@pytest.mark.parametrize("line, result", [
    ("What is 12 * 34?", "408"), ("calculate 100 divided by 4", "25"), ("What is 9 minus 4", "5"),
    ("What is 40 * 40", None), ("What is 5 / 0", None), ("What is 7 / 2", None),
    ("What is 3 - 9", None), ("What is 12 + 0", None), ("What is love", None)])
def test_a_small_sum_needs_no_model(line, result):
    s = quick.steps(line, APPS)
    assert (s and s[-1]["arguments"]["shows"]) == (result and [result])


# -- the window in front ---------------------------------------------------------------------------

SAID = [
    ("scroll", {"to": "down", "little": False}, [
        "Scroll down", "please scroll down.", "scroll down some more", "नीचे स्क्रॉल करो",
        "neeche scroll karo", "కిందకి స్క్రోల్ చేయి", "ಕೆಳಗೆ ಸ್ಕ್ರೋಲ್ ಮಾಡಿ"]),
    ("scroll", {"to": "up", "little": True}, ["Scroll up a little"]),
    ("window", {"do": "minimize", "app": ""}, [
        "minimise this window", "यह विंडो मिनिमाइज़ करो", "విండోని మినిమైజ్ చేయి",
        "ವಿಂಡೋ ಮಿನಿಮೈಜ್ ಮಾಡು"]),
    ("window", {"do": "maximize", "app": "chrome"}, ["Maximize Chrome", "क्रोम को मैक्सिमाइज करो"]),
    ("window", {"do": "left", "app": "notepad"}, ["Move Notepad to the left", "put notepad on left side"]),
    ("tab", {"do": "new"}, ["Open a new tab", "नया टैब खोलो", "కొత్త ట్యాబ్ తెరువు",
                            "ಹೊಸ ಟ್ಯಾಬ್ ತೆರೆಯಿರಿ"]),
    ("tab", {"do": "next"}, ["next tab"]),
    ("start", {"app": "chrome"}, ["Open Chrome", "क्रोम खोलो", "క్రోమ్ తెరువు", "ಕ್ರೋಮ್ ತೆರೆ"]),
    ("site", {"site": "youtube"}, ["Open YouTube", "यूट्यूब खोलो", "యూట్యూబ్ ఓపెన్ చేయి"]),
]


@pytest.mark.parametrize("tool, args, line", [(t, a, x) for t, a, lines in SAID for x in lines])
def test_what_is_said_about_the_window_in_front(tool, args, line):
    assert [(s["action"], s["arguments"]) for s in quick.steps(line, APPS)] == [
        ("command." + tool, args)]


@pytest.mark.parametrize("line", [
    "Do not scroll down", "scroll down and click Buy", "scroll down until you see the price",
    "close Chrome", "minimize", "Open Chrome and pay the bill", "open youtube and play a song",
    "नीचे स्क्रॉल मत करो", "delete this window", "open chrome.exe", "move this right", "minimize this", "open\nyoutube", "open https://evil.example"])
def test_what_is_not_exactly_such_a_command_goes_to_the_model(line):
    assert quick.steps(line, APPS) is None


def person(**kw):
    fake = FakeDesktop(**kw)
    fake.front = {"program": "chrome.exe", "title": "My bank", "state": "normal", "at": 0,
                  "rect": [10, 10, 600, 500]}
    return fake


@pytest.mark.parametrize("line, does", [
    ("Scroll down", ("scroll", {"notches": -6})), ("Scroll up a little", ("scroll", {"notches": 2})),
    ("Minimize this window", ("place", {"do": "minimize"})),
    ("Move Chrome to the right", ("place", {"do": "right"})), ("New tab", ("tab", {"do": "new"})),
    ("Open Edge", ("open", {"start": "msedge.exe"})),
    ("Open YouTube", ("site", {"url": "https://www.youtube.com/"}))])
def test_a_command_is_done_and_proven_without_a_model(env, line, does):
    fake = person()
    r = run(env, fake, None, line, by_quick=True)
    assert (r["outcome"], r["bodies"]) == ("COMPLETE", []), r
    assert r["did"] == [list(does)]


@pytest.mark.parametrize("line", ["Scroll down", "Minimize this window", "New tab", "Open YouTube"])
def test_a_command_without_a_visible_effect_is_not_called_done(env, line):
    r = run(env, person(lies=True), None, line, by_quick=True)
    assert r["outcome"] not in ("COMPLETE",) and r["bodies"] == []      # and no model goes on


def test_without_a_window_nothing_is_done(env):
    r = run(env, FakeDesktop(), None, "Scroll down", by_quick=True)
    assert r["outcome"] != "COMPLETE" and r["pressed"] == []


@pytest.mark.parametrize("request_, tool, args", [
    ("Write a poem", "command.scroll", {"to": "down"}),
    ("Scroll down", "command.scroll", {"to": "up"}),
    ("Scroll down", "command.window", {"do": "minimize"}),
    ("Read the page that says: open youtube", "command.site", {"site": "youtube"})])
def test_a_model_can_never_use_them_for_anything_else(env, request_, tool, args):
    """Not even if a page or a file talked it into that. The person's whole sentence decides."""
    def body(core, e):
        fake = person()
        fake.attach(core)
        desktop.register(core.registry)
        core.complete(e.task, True)
        e.task = core.create_task(request_)
        offered = [t["tool"] for t in core.context(e.task)["tools"]]
        r = core.propose(make(e.task, tool, args, "UPDATE"))
        return offered, r.state, r.detail, fake.pressed
    offered, state, detail, pressed = env().run(body)
    assert state in ("DENIED", "REFUSED") and pressed == []
    assert (tool in offered) == (request_ == "Scroll down" and tool == "command.scroll")


def test_nothing_of_the_persons_window_is_kept(env):
    def body(core, e):
        fake = person()
        fake.attach(core)
        desktop.register(core.registry)
        e.task = core.create_task("Scroll down")
        plan(core, e, None, quick=quick.steps("Scroll down", APPS))
        return json.dumps([dict(x) for x in core.log.rows(e.task)], default=str)
    assert "My bank" not in env().run(body)


# -- together with live voice and saved tasks ------------------------------------------------------

def test_new_words_stop_the_steps_that_are_still_waiting(env):
    def body(core, e):
        fake = FakeDesktop(files=True)
        fake.attach(core)
        desktop.register(core.registry)
        core.complete(e.task, True)
        e.task = core.create_task("Write Milk")
        asked = []

        def think(results):
            asked.append(results)
            if len(asked) == 1:
                return says(OPEN, TYPE, CHECK)
            return says(("give_up", {}))
        real = core.pool.call

        def call(worker, req, *a, **kw):
            r = real(worker, req, *a, **kw)
            if req.get("driver") == "desktop_open" and not core.added(e.task):
                assert core.add_words(e.task, "no, write Eggs")
            return r
        core.pool.call = call
        r = plan(core, e, think)
        return r["states"], fake.text, json.dumps(r["bodies"][-1], ensure_ascii=False)
    states, text, last = env().run(body)
    assert [s for s, _ in states] == ["desktop.open"] and text == ""
    assert "NEW_WORDS" in last and "MORE: no, write Eggs" in last


def test_words_during_one_command_are_not_lost_silently(env):
    """No model hears them there, so the talk says that they came too late."""
    def body(core, e):
        core.complete(e.task, True)
        a = core.add_words(core.create_task("Scroll down"), "and read it to me")
        return a, core.add_words(core.create_task("Write a poem"), "scroll down")
    assert env().run(body) == [False, True]


def desk_test(env, fake, body):
    return env().run(lambda core, e: body(Desk(core, e, fake)))


def test_steps_named_ahead_are_saved_like_single_ones_and_dropped_ones_are_not(env):
    fake = FakeDesktop(files=True)

    def body(d):
        # The third step names an element that is not there, so it is dropped with the fourth.
        first = says(OPEN, TYPE, ("desktop.click", {"app": "notepad", "element": "No such button"}),
                     CHECK)
        r = d.ask("Write Milk", one_by_one([first, says(CHECK), says(("finish", {}))]))
        steps = [x["tool"] for x in d.core.learning.all()[0]["steps"]]
        fake.text = ""
        again = d.ask("Write Milk")
        return r["outcome"], steps, again["calls"], again["outcome"]
    outcome, steps, calls, again = desk_test(env, fake, body)
    assert (outcome, calls, again) == ("COMPLETE", 0, "COMPLETE")
    assert steps == ["desktop.open", "desktop.type", "desktop.check"]


def test_the_core_finds_a_command_by_itself_and_never_saves_it(env):
    fake = person()

    def body(d):
        seen = []
        d.p.start_agent = lambda task, steps=None, plan=False, quick=None: seen.append(quick)
        out = []
        for line in ("Scroll down", "Open Notepad", "Scroll down and buy it"):
            task = d.p.start_task(line)["task_id"]
            out.append(seen[-1] and [x["action"] for x in seen[-1]])
            if out[-1] == ["command.scroll"]:
                d.e.task = task
                plan(d.core, d.e, None, quick=seen[-1],
                     finish=lambda gave_up: d.p.finished(task, gave_up))
                out += [d.core.log.tasks[task].status, d.p.save(task, "x"), d.saved()]
            else:
                d.core.complete(task, True)
        return out
    assert desk_test(env, fake, body) == [
        ["command.scroll"], "COMPLETE", {"refused": "KNOWN_ALREADY"}, [], ["desktop.open"], None]


def test_a_command_needs_no_model_at_all(env):
    def body(core, e):
        d = Desk(core, e, person(), model=False)
        d.p.start_agent = lambda *a, **kw: None
        return ["task_id" in d.p.start_task("Scroll down"), core.complete(d.p.current, True) and
                d.p.start_task("Write a poem")]
    assert env().run(body) == [True, {"refused": "NO_MODEL"}]


# -- found in the safety check of this code --------------------------------------------------------

def test_words_after_open_mean_that_opening_is_not_all(env):
    def body(core, e):
        fake = FakeDesktop(files=True)
        fake.attach(core)
        desktop.register(core.registry)
        core.complete(e.task, True)
        e.task = core.create_task("Open Notepad")
        answers = [says(OPEN), says(("finish", {})), says(("give_up", {}))]

        def think(results):
            if len(answers) == 2:
                core.add_words(e.task, "and write Eggs in it")
            return answers.pop(0) if answers else says(("give_up", {}))
        return plan(core, e, think)["outcome"]
    assert env().run(body) == "PARTIAL"


@pytest.mark.parametrize("line", ["Scroll down", "Minimize this window"])
def test_a_command_works_also_in_the_middle_of_a_talk(env, line):
    fake = person()

    def body(d):
        seen = []
        d.p.start_agent = lambda task, steps=None, plan=False, quick=None: seen.append(quick)
        d.e.task = d.p.start_task(line, earlier=[{"YOU": "hello"}])["task_id"]
        context = {**d.core.context(d.e.task), "earlier": [{"YOU": "hello"}]}
        d.core.context = lambda task: context
        return plan(d.core, d.e, None, quick=seen[0])["outcome"], len(fake.pressed)
    assert desk_test(env, fake, body) == ["COMPLETE", 1]


def test_another_application_in_the_same_frame_is_not_the_calculator(env):
    fake = person()
    fake.front["program"] = "applicationframehost.exe"
    r = run(env, fake, None, "Minimize Calculator", by_quick=True)
    assert r["outcome"] != "COMPLETE" and r["pressed"] == []


BASE = {"rect": [0, 0, 9, 9], "bars": [], "marks": []}


@pytest.mark.parametrize("old, now, down, moved", [
    ({"bars": [[10, 5]]}, {"bars": [[20, 5]]}, True, True),
    ({"bars": [[10, 5]]}, {"bars": [[20, 5]]}, False, False),
    ({"bars": [[50, 5]]}, {"bars": [[40, 4]]}, False, False),                  # the page grew
    ({"marks": [["a", 50], ["b", 90]]}, {"marks": [["a", 10], ["b", 50]]}, True, True),
    ({"marks": [["a", 50], ["b", 90]]}, {"marks": [["a", 10], ["b", 90]]}, True, False),
    ({"marks": [["a", 50], ["b", 90]]}, {"marks": [["a", 10], ["b", 50]], "rect": [0, -40, 9, 9]},
     True, False)])                                                            # the window moved
def test_what_proves_scrolling(old, now, down, moved):
    assert front.scrolled({**BASE, **old}, {**BASE, **now}, down) is moved


@pytest.mark.parametrize("line", ["New tab", "Open YouTube"])
def test_a_title_that_changes_by_itself_proves_no_tab(env, line):
    fake = person(lies=True)
    old = fake.in_front

    def in_front(what, req):
        out = old(what, req)
        if what != "front":
            fake.front["title"] = "(1) YouTube"
        return out
    fake.in_front = in_front
    assert run(env, fake, None, line, by_quick=True)["outcome"] != "COMPLETE"


def page(screen, *elements, address="https://a.example/x"):
    return {"screen": screen, "title": "T", "address": address, "elements": [
        {"n": i, "role": r, "name": x} for i, (r, x) in enumerate(elements, 1)]}


def test_steps_ahead_do_not_answer_another_question():
    go = {"action": "web.click", "arguments": {"element": 2, "screen": None}}
    one = page(4, ("Text", "Keep the seat?"), ("button", "Continue"))
    two = page(5, ("Text", "Cancel your old ticket?"), ("button", "Continue"))
    same = page(6, ("Text", "Keep the seat?"), ("button", "Continue"))
    assert ahead.ready(go, one, same)["arguments"] == {"element": 2, "screen": 6}
    with pytest.raises(ahead.Dropped, match="SCREEN_LOOKS_DIFFERENT"):
        ahead.ready(go, one, two)
    with pytest.raises(ahead.Dropped, match="ANOTHER_PAGE"):
        ahead.ready({"action": "web.back", "arguments": {}}, one, {**same, "address": "https://b"})
    keys = {"action": "desktop.press", "arguments": {"app": "x", "keys": ["Delete"]}}
    with pytest.raises(ahead.Dropped, match="SCREEN_LOOKS_DIFFERENT"):
        ahead.ready(keys, page(1, ("Edit", "Name")), page(2, ("Text", "Something else")))


def test_a_five_is_not_shown_by_a_fifteen(env):
    fake = FakeDesktop()
    old = fake.call

    def call(kind, req):
        out = old(kind, req)
        if req["driver"] == "desktop_press":
            fake.shown = "15"
        return out
    fake.call = call
    assert run(env, fake, lambda results: says(("give_up", {})), "What is 9 minus 4",
               by_quick=True)["outcome"] != "COMPLETE"


def test_a_window_comes_back_as_large_as_it_was():
    f = {"hwnd": 1, "pid": 1, "reader": "r", "state": "minimized"}
    ctx = SimpleNamespace(screens=SimpleNamespace(front=f))
    back = front.window_back(front.Window(do="restore"), ctx, None, lambda req: {
        "outcome": "RESPONDED", "body": {**f, "state": "maximized"}}, None)
    assert back.available and back.detail == ""


def test_after_a_restart_no_model_gets_a_command(env):
    def body(d):
        begun = []
        d.p.start_agent = lambda *a, **kw: begun.append(a)
        out = []
        for line in ("Scroll down", "Write a poem"):
            task = d.core.create_task(line)
            d.p.carry_on()
            out += [d.core.log.tasks[task].status == "RUNNING", len(begun)]
        return out
    assert desk_test(env, person(), body) == [False, 0, True, 1]
