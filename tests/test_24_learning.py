"""Learning: a proven task is saved when the person asks, and repeated without a model."""

import json

import pytest

from deskpilot.core.learning import saved as L
from deskpilot.core.learning.saved import CLOSE, OPEN, NotSaved

from tests.test_17_planner import plan


def s(i):
    return f"{OPEN}{i}{CLOSE}"


def test_the_persons_own_words_are_found():
    assert L.words('Open notes.txt and write "hello, you" for a@b.example at 7.') == [
        "hello, you", "notes.txt", "a@b.example", "7"]
    assert L.slots("C:\\docs\\notes.txt", ["notes.txt"]) == f"C:\\docs\\{s(0)}"
    assert L.slots("112 12 x12", ["12"]) == f"112 {s(0)} x12"
    assert L.fill(L.slots("a.txt in b/a.txt", ["a.txt", "b/a.txt"]), ["x", "y"]) == "x in y"


@pytest.mark.parametrize(("tool", "args", "data", "want"), [
    ("desktop.press", {"app": "calculator", "keys": f"{s(0)}*{s(1)}\tEnter\t"}, False, "NEVER"),
    ("desktop.press", {"app": "calculator", "keys": "12*3\tEnter\t"}, False, "IF_CHANGED"),
    ("desktop.check", {"app": "calculator", "shows": ["36"]}, False, "IF_CHANGED"),
    ("desktop.type", {"app": "notepad", "text": "36"}, False, "ALWAYS"),
    ("desktop.type", {"app": "notepad", "text": s(0), "new_line": True}, False, "NEVER"),
    ("crm.search_customers", {"emails": ["a@b.example"]}, True, "ALWAYS"),
    ("crm.create_customer", {"name": s(0), "company": "Invented"}, False, "ALWAYS"),
    ("files.write_report", {"path": f"/d/{s(0)}", "content": "done"}, False, "ALWAYS"),
    ("crm.x", {"version": 3}, False, "ALWAYS")])
def test_what_was_worked_out_is_never_repeated_blindly(tool, args, data, want):
    assert L.who_decides(tool, args, "Multiply 12 by 3 and add the person", data) == want


REQUEST = 'Add the customer "Asha Rao" with asha@one.example from "Blue Sky"'


def adds(name, email, company, report=None):
    def think(results):
        if not results:
            return "crm.create_customer", {"name": name, "email": email, "company": company}, {
                "email": email}
        return "finish", {}
    return think


def never(results):
    raise AssertionError("a model was asked")


def again(core, e, saved_id, values, think=never, ask=False):
    """What Program.run_saved does, without the extra processes."""
    from deskpilot.agent_host.replay import Replay
    w = core.learning.prepare(saved_id, values)
    e.task = core.create_task(w["request"], saved_id=saved_id)
    asked = []
    r = plan(core, e, think, replay=Replay(core.vault(e.task).mask_all(w["steps"])),
             may_use_model=lambda why: asked.append(why) or ask, approve=True)
    return {**r, "asked": asked}


def first(core, e, request=REQUEST, think=None):
    e.task = core.create_task(request)
    r = plan(core, e, think or adds("Asha Rao", "asha@one.example", "Blue Sky"), approve=True)
    assert r["outcome"] == "COMPLETE", r
    return core.learning.save(e.task, "Add a customer")


def test_a_saved_task_repeats_with_new_words_and_no_model(env):
    e = env()

    def body(core, e):
        got = first(core, e)
        saved = core.learning.all()[0]
        r = again(core, e, got["saved_id"], ["Ravi Iyer", "Red Hill", "ravi@two.example"])
        return got["without_model"], saved["inputs"], r
    alone, inputs, r = e.run(body)
    assert alone and inputs == ["Asha Rao", "Blue Sky", "asha@one.example"]
    assert (r["outcome"], r["bodies"], r["asked"]) == ("COMPLETE", [], [])
    assert {(x["record"]["name"], x["record"]["email"], x["record"]["company"])
            for x in e.truth("SAVED", collection="customers")} == {
        ("Asha Rao", "asha@one.example", "Blue Sky"),
        ("Ravi Iyer", "ravi@two.example", "Red Hill")}


@pytest.mark.parametrize("ask", [False, True])
def test_when_it_no_longer_fits_the_person_decides(env, ask):
    """The customer is there already, so the step is not sent. No model goes on without a yes."""
    e = env()

    def body(core, e):
        got = first(core, e)
        return again(core, e, got["saved_id"], core.learning.all()[0]["inputs"],
                     lambda results: ("finish", {}), ask)
    r = e.run(body)
    assert r["asked"] == ["STEP_NOT_PROVEN"] and len(r["bodies"]) == int(ask)
    assert len(e.truth("SAVED", collection="customers")) == 1


def test_a_correction_reaches_the_next_run_and_replaces_the_old_steps(env):
    e = env()

    def body(core, e):
        sid = first(core, e)["saved_id"]
        core.learning.teach("Write the company in capital letters", sid)
        core.learning.teach("Always be careful", None)
        w = core.learning.all()[0]
        core.learning.teach("Only for another one", None)
        other = core.create_task("Something else")
        seen = core.context(other)["taught"]
        e.task = core.create_task(L.fill(w["request"], w["inputs"]).replace("one", "two"),
                                  saved_id=sid)
        r = plan(core, e, adds("Asha Rao", "asha@two.example", "BLUE SKY"), approve=True)
        new = core.learning.save(e.task, "Add a customer")
        now = core.learning.all()
        return w["steps"], seen, r["bodies"][0], new["saved_id"] == sid, [
            (x["version"], bool(x["steps"])) for x in now]
    steps, seen, sent, same, now = e.run(body)
    assert steps == [] and seen == ["Always be careful", "Only for another one"]
    assert "Write the company in capital letters" in sent
    assert same and now == [[3, True]]


def test_secrets_and_unproven_tasks_are_not_saved(env):
    e = env()

    def body(core, e):
        out = []

        def attempt(f):
            try:
                out.append(f())
            except NotSaved as why:
                out.append(str(why))
        attempt(lambda: core.learning.save(core.create_task("Not done yet"), "x"))
        e.task = core.create_task("Add the customer Asha Rao, card 4111 1111 1111 1111")
        plan(core, e, adds("Asha Rao", "asha@one.example", "Blue Sky"), approve=True)
        attempt(lambda: core.learning.save(e.task, "x"))
        attempt(lambda: core.learning.teach("my card is 4111 1111 1111 1111", None))
        attempt(lambda: core.learning.teach("x" * 301, None))
        return [*out, core.learning.all(), core.learning.lessons()]
    assert e.run(body) == ["NOT_PROVEN", "HOLDS_A_SECRET", "HOLDS_A_SECRET", "LESSON_LENGTH",
                           [], []]


def test_a_saved_task_holds_no_approval(env):
    """A step that needs a person's yes asks again every time it is repeated."""
    e = env()

    def body(core, e):
        sid = first(core, e)["saved_id"]
        text = json.dumps(core.learning.all())
        core.cfg.ask_all_writes = True
        w = core.learning.prepare(sid, ["Ravi Iyer", "Red Hill", "ravi@two.example"])
        from deskpilot.agent_host.replay import Replay
        e.task = core.create_task(w["request"], saved_id=sid)
        r = plan(core, e, never, replay=Replay(w["steps"]), may_use_model=lambda why: False,
                 approve=False)
        return "approv" in text.lower(), r["states"], r["outcome"]
    held, states, outcome = e.run(body)
    assert not held and states == [["crm.create_customer", "DENIED"]] and outcome != "COMPLETE"
