"""Words that the speech model got wrong, and a task that ends badly: the person is never stuck, and
evals/whole.py goes on. The real panel, with an invented model and invented windows."""

import json
import sys
from pathlib import Path

import pytest

from deskpilot.agent_host.planner import Planner
from evals import whole
from tests.test_19_panel import (  # noqa: F401
    browser_tool,
    desk,
    pytestmark,
    says,
    screen,
)

HEARD = 'Open calcolator and write "Good morning"'


def planner(answers, agree=lambda steps: True, apps=("notepad", "calculator")):
    """What the model is told, without a core: nothing here reaches an action."""
    asked = []

    def ask(messages):
        asked.append(messages)
        return {"action": answers.pop(0)}
    p = Planner(None, "t", {"request": HEARD, "folders": [], "desktop_apps": list(apps),
                            "tools": [{"tool": "desktop.open"}]},
                ask, lambda gave_up: "BLOCKED" if gave_up else "DONE", agree=agree)
    p.port = type("Port", (), {"history": staticmethod(list)})
    return p, asked


def answer(action, **arguments):
    return {"action": action, "arguments": arguments, "reason": "", "expected_effect": {}}


def test_the_plan_is_made_with_the_names_of_the_apps():
    p, asked = planner([answer("plan", steps=["Open the calculator"]), answer("give_up")],
                       apps=("notepad", "calculator", "payroll"))
    p.run()
    first = " ".join(m["text"] for m in asked[0])
    assert "notepad, calculator, payroll" in first and "misheard" in asked[0][-1]["text"]
    assert HEARD in first and "real name" in asked[0][-1]["text"]


def test_a_model_that_cannot_tell_what_is_meant_ends_without_a_second_try():
    shown = []
    p, asked = planner([answer("give_up")], agree=shown.append)
    assert (p.run(), p.why, len(asked), shown) == ("BLOCKED", "GIVE_UP", 1, [])


def told(d):
    """The results that the model got with its newest question."""
    last = (d.e.data.parent / "sent.jsonl").read_text("utf-8").splitlines()[-1]
    return [json.loads(m["content"]) for m in json.loads(last)["messages"] if m["role"] == "tool"]


@pytest.fixture
def run(desk, tmp_path, monkeypatch):  # noqa: F811
    """evals/whole.py on the real panel. Only Notepad's window and the model are invented."""
    monkeypatch.setattr(whole, "notepad_texts", list)
    monkeypatch.setattr(whole, "tidy", lambda: None)
    server = Path(__file__).parents[1] / "testlab" / "notes_server.py"
    home = tmp_path / "e0"                         # where the first installation of a test is

    def new(*script):
        d = desk(agent="model", script=list(script), settings={
            "desktop_apps": {}, "tool_servers": {"notes": {"command": [
                sys.executable, str(server), str(home / "notes.txt"), "good"]}}})
        assert d.e.data.parent == home
        t = whole.Whole(d.page, home, d.e.docs, 1)
        t.d = d

        def quit():
            t.end()                                # as in the real run, from any state
            assert d.wait() == 0
        t.quit = quit
        return t
    return new


def kinds(t):
    return [r["result"] for r in t.results]


def test_a_misheard_app_leaves_no_one_stuck_and_the_next_parts_go_on(run):
    t = run(says("plan", {"steps": ["Open calcolator", "Write Good morning"]}),
            says("desktop.open", {"app": "calcolator"}), says("give_up"),
            says("mcp.notes.add_note", {"text": "buy tea"}), says("finish"))
    t.open()
    t.line.fill(HEARD)
    assert t.part("plan", t.plan)
    t.part("work", t.work)
    assert t.results[-1]["detail"]["steps"] == [("desktop.open", "CANCELLED")]
    assert t.results[-1]["detail"]["not_done_because"] == ["APP_NOT_ALLOWED"]
    assert told(t.d)[-1]["observation"] == {
        "no_such_app": True, "apps_you_may_open": ["notepad", "calculator", "explorer"]}
    t.open()
    t.page.get_by_text("This failed").wait_for()
    t.line.fill("The person can type the next task")
    t.part("film", t.film)
    t.part("again", t.again)
    t.part("outside", t.outside)
    assert kinds(t) == ["PASSED", "FAILED", "NOT TESTED", "NOT TESTED", "PASSED"], t.results
    t.quit()


def test_a_part_that_leaves_a_question_open_does_not_spoil_the_next_one(run, capfd):
    """This happened on Windows: nobody answered, so the line for a new task never came back."""
    t = run(says("mcp.notes.add_note", {"text": "milk"}), says("finish"),
            says("mcp.notes.add_note", {"text": "buy tea"}), says("finish"))

    def broken():
        t.ready()
        t.allow_notes()
        t.start("Write down milk")
        t.button("DeskPilot needs your answer").wait_for()
        t.open()
        t.card.wait_for()
        raise AssertionError("the test itself was wrong")
    t.part("broken", broken)
    assert t.status() == "RUNNING"
    assert t.card.count() == 1 and t.line.count() == 0        # a person can answer or stop
    assert t.button("Stop", exact=True).count() == 1
    t.ready()
    assert "LEFT BEHIND, now stopped: Add note" in capfd.readouterr().out
    assert t.status() != "RUNNING" and t.line.input_value() == ""
    assert not (t.home / "notes.txt").exists()
    t.quit()


def test_a_question_in_a_panel_that_is_already_open_is_answered(run):
    """A planned task starts by itself, perhaps while the panel is open."""
    t = run(says("mcp.notes.add_note", {"text": "on time"}), says("finish"),
            says("plan", {"steps": ["Nothing"]}), says("finish"))
    t.ready()
    t.allow_notes()
    t.start("Write it down")
    t.open()                                       # so the question comes into the open panel
    assert t.ended(30, yes=True) == "UNCERTAIN"
    t.button("DeskPilot").wait_for()               # and Close was pressed afterwards
    t.open()
    t.line.fill("And one with a plan")
    t.page.get_by_label("Show me the plan first").check()
    t.button("Start", exact=True).click()
    t.closed()
    assert t.ended(30, yes=True) == "BLOCKED"      # this yes closes the panel by itself
    t.quit()
