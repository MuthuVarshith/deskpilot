"""Tasks at a set time: started once, never silently late, and only after the person agreed."""

import json
import os
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from deskpilot.agent_host.scripted import make
from deskpilot.core.main import Program
from deskpilot.core.schedule import MAX_PLANNED, NotPlanned, Plan, Schedule, first_run, run_after
from testlab import launch
from testlab.setup_core import register
from tests.test_17_planner import plan

LINUX = sys.platform != "win32"


@pytest.fixture
def zone():
    """Changes the computer's time zone, which only Linux allows for one process."""
    if not LINUX:
        pytest.skip("NOT TESTED: the time zone of one process cannot be changed on Windows")
    old = os.environ.get("TZ")

    def to(name):
        os.environ["TZ"] = name
        time.tzset()
    yield to
    os.environ.pop("TZ") if old is None else os.environ.update(TZ=old)
    time.tzset()


class Clock:
    def __init__(self, wall):
        self.set(wall)

    def set(self, wall):
        self.now = datetime.fromisoformat(wall).astimezone(UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def made(tmp_path):
    clock = Clock("2027-03-01T08:00")              # a Monday
    return Schedule(tmp_path / "schedule", clock), clock


def wall(when):
    return when.astimezone().strftime("%Y-%m-%dT%H:%M")


def test_a_task_waits_for_its_time_and_is_taken_once(made):
    s, clock = made
    i = s.add("Open Notepad", "2027-03-01T09:00")
    assert s.take(True) is None
    clock.set("2027-03-01T09:00")
    plan_id, p = s.take(True)
    assert (plan_id, p.request) == (i, "Open Notepad") and s.take(True) is None
    s.started(plan_id, p)
    assert s.all() == []


def test_a_crash_before_the_start_shows_it_as_missed_and_never_runs_it_again(made):
    s, clock = made
    i = s.add("Open Notepad", "2027-03-01T09:00")
    clock.set("2027-03-01T09:01")
    s.take(True)                                   # and then the core is gone
    again = Schedule(s.folder, clock)
    assert again.take(True) is None
    assert [(x["id"], x["state"], x["next"]) for x in again.all()] == [(i, "MISSED", None)]
    assert again.missed(i).request == "Open Notepad"


def test_too_late_is_never_run_silently(made):
    s, clock = made
    s.add("Once", "2027-03-01T09:00")
    s.add("Daily", "2027-03-01T09:00", "DAILY")
    clock.set("2027-03-03T10:00")                  # the laptop was off for two days
    assert s.take(True) is None
    x = {p["request"]: p for p in s.all()}
    assert (x["Once"]["state"], x["Once"]["next"]) == ("MISSED", None)
    assert x["Daily"]["state"] == "MISSED"
    assert wall(datetime.fromisoformat(x["Daily"]["next"])) == "2027-03-04T09:00"
    clock.set("2027-03-04T09:00")
    i, p = s.take(True)
    s.started(i, p)
    assert {p["request"]: p["state"] for p in s.all()} == {"Once": "MISSED", "Daily": "WAITING"}


def test_while_busy_it_waits_a_little_and_then_counts_as_missed(made):
    s, clock = made
    s.add("Open Notepad", "2027-03-01T09:00")
    clock.set("2027-03-01T09:10")
    assert s.take(False) is None and s.all()[0]["state"] == "WAITING"
    clock.set("2027-03-01T09:16")
    assert s.take(False) is None and s.all()[0]["state"] == "MISSED"


@pytest.mark.parametrize(("at", "repeat", "now", "want"), [
    ("2027-03-01T09:00", "ONCE", "2027-03-01T09:00", None),
    ("2027-03-01T09:00", "DAILY", "2027-03-01T09:00", "2027-03-02T09:00"),
    ("2027-03-01T09:00", "WEEKLY", "2027-03-10T09:00", "2027-03-15T09:00"),
    ("2027-03-01T09:00", "WEEKDAYS", "2027-03-05T09:00", "2027-03-08T09:00")])
def test_the_next_time(at, repeat, now, want):
    got = run_after(Plan(request="x", at=at, repeat=repeat), Clock(now).now)
    assert (got and wall(got)) == want


def test_weekdays_never_start_on_a_weekend():
    assert wall(first_run(Plan(request="x", at="2027-03-06T09:00", repeat="WEEKDAYS"))) \
        == "2027-03-08T09:00"


def test_nine_stays_nine_when_daylight_saving_starts(zone):
    zone("Europe/Berlin")                          # 28 March 2027
    p = Plan(request="x", at="2027-03-27T09:00", repeat="DAILY")
    first = first_run(p)
    then = run_after(p, first)
    assert wall(then) == "2027-03-28T09:00" and then - first == timedelta(hours=23)


@pytest.mark.parametrize(("request_", "at", "why"), [
    ("Pay with 4111 1111 1111 1111", "2027-03-01T09:00", "HOLDS_A_SECRET"),
    ("Write to [CARD_1]", "2027-03-01T09:00", "HOLDS_A_SECRET"),
    ("Open Notepad", "2027-03-01T08:00", "TIME_IS_PAST"),
    ("Open Notepad", "2027-02-30T09:00", "NOT_A_TIME_OR_TASK"),
    ("Open Notepad", "tomorrow", "NOT_A_TIME_OR_TASK"),
    ("  ", "2027-03-01T09:00", "NOT_A_TIME_OR_TASK")])
def test_what_cannot_be_planned(made, request_, at, why):
    with pytest.raises(NotPlanned, match=why):
        made[0].add(request_, at)
    assert made[0].all() == []


def test_the_list_has_a_limit_and_ids_are_not_paths(made):
    s, _ = made
    for n in range(MAX_PLANNED):
        s.add(f"Task {n}", "2027-03-01T09:00")
    with pytest.raises(NotPlanned, match="TOO_MANY"):
        s.add("One more", "2027-03-01T09:00")
    s.forget(s.all()[0]["id"])
    assert len(s.all()) == MAX_PLANNED - 1
    for bad in ("../deskpilot", "", None, "x" * 32):
        with pytest.raises(NotPlanned, match="UNKNOWN"):
            s.forget(bad)


@pytest.mark.parametrize("junk", [b"", b"{}", b"\xff\xfe", b'{"request":"x","at":"never"}', b"[" * 9999])
def test_a_damaged_file_is_shown_and_stops_nothing(made, junk):
    s, clock = made
    (s.folder / f"{'a' * 32}.json").write_bytes(junk)
    s.add("Open Notepad", "2027-03-01T09:00")
    assert sorted(x["state"] for x in s.all()) == ["DAMAGED", "WAITING"]
    clock.set("2027-03-01T09:00")
    assert s.take(True)[1].request == "Open Notepad"
    s.forget("a" * 32)
    assert [x["state"] for x in s.all()] == ["MISSED"]


# -- proposed by the agent ---------------------------------------------------------------------

def soon(hours=2):
    return (datetime.now() + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M")


def propose(core, e, args):
    raw = make(e.task, "schedule.create", args, "CREATE")
    raw["target_app"] = {"app_id": "schedule", "object_type": "planned task", "object_id": None}
    return core.propose(raw)


def test_the_person_sees_the_time_and_the_task_before_it_is_planned(env):
    at = soon()

    def body(core, e):
        core.schedule.register(core.registry)
        args = {"request": "కాలిక్యులేటర్ తెరువు", "at": at, "repeat": "DAILY"}
        r = propose(core, e, args)
        v = core.approval_view(r.operation_id)
        before = core.schedule.all()
        done = core.decide(v["approval_id"], v["fingerprint"], True)
        twice = propose(core, e, args)
        kept = core.schedule.all()
        core.schedule.forget(kept[0]["id"])
        new = propose(core, e, args)
        return {"state": r.state, "shown": {x["field"]: x["value"] for x in v["values"]},
                "why": v["why_asked"], "before": before, "done": [done.state, done.grade],
                "twice": twice.detail, "kept": kept, "new": new.state}
    r = env().run(body)
    assert r["state"] == "AWAITING_APPROVAL" and r["before"] == []
    assert r["shown"] == {"request": "కాలిక్యులేటర్ తెరువు", "at": at, "repeat": "DAILY"}
    assert r["why"] == ["STARTS_BY_ITSELF_LATER"]
    assert r["done"] == ["VERIFIED", "A"] and r["twice"] == "DUPLICATE_EFFECT"
    assert [(x["request"], x["at"], x["state"]) for x in r["kept"]] == [
        ("కాలిక్యులేటర్ తెరువు", at, "WAITING")]
    assert r["new"] == "AWAITING_APPROVAL"         # removed by the person, so it can be planned again


def test_a_no_or_a_past_time_plans_nothing(env):
    def body(core, e):
        core.schedule.register(core.registry)
        out = []
        for at, yes in ((soon(), False), (soon(-2), True)):
            v = core.approval_view(propose(core, e, {"request": "x y", "at": at}).operation_id)
            r = core.decide(v["approval_id"], v["fingerprint"], yes)
            out.append([r.state, r.detail])
        return out, core.schedule.all()
    out, left = env().run(body)
    assert out == [["DENIED", "PERSON_SAID_NO"], ["CANCELLED", "CHANGED:TIME_IS_PAST"]]
    assert left == []


def test_a_model_is_told_the_time_and_plans_instead_of_doing(env):
    at = soon()

    def think(results):
        return ("finish", {}) if results else (
            "schedule.create", {"request": "Open Notepad", "at": at}, {"at": at})

    def body(core, e):
        without = plan(core, e, lambda r: ("give_up", {}))["bodies"][0]
        e.task = core.create_task("Open Notepad in two hours")
        core.schedule.register(core.registry)
        r = plan(core, e, think, approve=True)
        return r, without, [x["request"] for x in core.schedule.all()]
    r, without, planned = env().run(body)
    assert r["outcome"] == "COMPLETE" and planned == ["Open Notepad"]
    assert "It is now " in r["bodies"][0] and datetime.now().strftime("%Y-%m-%d") in r["bodies"][0]
    assert "schedule.create" not in without


# -- the real program ----------------------------------------------------------------------------

def says(action, arguments=None):
    return {"text": json.dumps({"action": action, "arguments": arguments or {}, "reason": "test",
                                "expected_effect": {}}), "wants_action": True}


def run_program(e, add, seconds):
    """The whole program without a panel. Its clock is moved so that a full minute comes soon."""
    data, base, docs, out = e.data, e.base, str(e.docs), str(e.data.parent / "seen.json")
    script = [says("files.write_report", {"path": str(e.docs / "out.txt"), "content": "hello"}),
              says("finish")]

    def core_main(sup):
        p = Program(sup, data, {"folders": [docs]}, agent={"provider": "fake", "model": "fake-1"},
                    gateway={"sink": out + ".sent", "script": script})
        register(p.core, base, "M1")
        p.look_every, real = 0.05, datetime.now(UTC)
        shift = timedelta(seconds=57 - real.second if real.second <= 57 else 117 - real.second)
        p.core.clock = lambda: datetime.now(UTC) + (shift if add else shift + timedelta(minutes=1))
        if add:
            minute = p.core.clock().astimezone() + timedelta(minutes=1)
            p.core.schedule.add("Write hello", minute.strftime("%Y-%m-%dT%H:%M"))

        def watch():
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                time.sleep(0.1)
                with p.lock:
                    tasks = [t.status for t in p.core.log.tasks.values()]
                if add and tasks and "RUNNING" not in tasks:
                    time.sleep(0.5)                # long enough to start it a second time by mistake
                    break
            with p.lock:
                v = p.view()
                with open(out, "w") as f:
                    json.dump({"tasks": [t.status for t in p.core.log.tasks.values()],
                               "planned": v["planned"], "request": (v["task"] or {}).get(
                                   "request")}, f)
            p.quit.set()
        threading.Thread(target=watch, daemon=True).start()
        p.run()
        os._exit(0)
    _, wait = launch.start(data, core_main)
    assert wait() == 0
    with open(out) as f:
        return json.load(f)


def test_a_planned_task_starts_by_itself_once_and_a_restart_does_not_repeat_it(env):
    e = env()
    assert run_program(e, True, 25) == {
        "tasks": ["COMPLETE"], "planned": [], "request": "Write hello"}
    assert (e.docs / "out.txt").read_text() == "hello"
    again = run_program(e, False, 2)
    assert again["tasks"] == ["COMPLETE"] and again["planned"] == []


def test_the_panels_calls(env):
    e = env()

    def body(core, e):
        """The calls themselves, on a Program that never starts its processes."""
        p = Program.__new__(Program)
        p.core, p.current, p.agent_config = core, None, {"model": "m", "provider": "p"}
        begun = []
        p.start_agent = lambda task_id, steps=None, plan=False: begun.append(task_id)
        out = [p.plan_task("Open Notepad", "nonsense")]
        i = p.plan_task("Open Notepad", soon(1))["id"]
        out.append(p.run_missed(i))                # it is waiting, not missed
        real = core.clock
        core.clock = lambda: real() + timedelta(minutes=61)
        p.start_due()
        first = len(begun)
        p.start_due()
        busy = p.plan_task("Second", (datetime.now() + timedelta(minutes=70)).strftime(
            "%Y-%m-%dT%H:%M"))["id"]
        core.clock = lambda: real() + timedelta(minutes=71)
        p.start_due()                              # the first task is still running
        state = core.schedule.all()[0]["state"]
        core.clock = lambda: real() + timedelta(minutes=90)
        p.start_due()
        late = core.schedule.all()[0]["state"]
        refused = p.run_missed(busy)
        core.complete(p.current)
        ran = p.run_missed(busy)
        return {"out": out, "first": first, "state": state, "late": late, "refused": refused,
                "ran": "task_id" in ran, "begun": len(begun), "left": core.schedule.all(),
                "bad": p.forget_planned("../x")}
    r = e.run(body)
    assert r["out"] == [{"refused": "NOT_A_TIME_OR_TASK"}, {"refused": "NOT_MISSED"}]
    assert (r["first"], r["state"], r["late"]) == (1, "WAITING", "MISSED")
    assert r["refused"] == {"refused": "BUSY"} and r["ran"] and r["begun"] == 2
    assert r["left"] == [] and r["bad"] == {"refused": "UNKNOWN"}


def test_nothing_starts_while_stopped(env):
    e = env()

    def body(core, e):
        p = Program.__new__(Program)
        p.core, p.current, p.agent_config = core, None, {"model": "m", "provider": "p"}
        begun = []
        p.start_agent = lambda *a, **kw: begun.append(1)
        p.plan_task("Open Notepad", soon(1))
        core.pool.call("read-files", {"driver": "hash_file", "path": "/x", "folders": []}, 5)
        e.stop()
        end = time.monotonic() + 5
        while not core.pool.control.stopped and time.monotonic() < end:
            time.sleep(0.01)
        real = core.clock
        core.clock = lambda: real() + timedelta(minutes=61)
        p.start_due()
        return begun, core.schedule.all()[0]["state"]
    assert e.run(body) == [[], "WAITING"]
