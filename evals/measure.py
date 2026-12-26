"""Stop timing (gate G-9) and speed, measured in real processes on this machine.

    python -m evals.measure                 everything, into evals/results/measure.json
    python -m evals.measure steps 5         only where the time of a task goes, 5 times
"""

import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

from deskpilot.agent_host.planner import Planner
from deskpilot.agent_host.scripted import make
from deskpilot.core.broker import desktop, web
from deskpilot.core.db.engine import migrate, open_engine
from deskpilot.core.events import types as T
from deskpilot.core.events.log import EventLog
from deskpilot.core.events.types import E
from deskpilot.core.ipc import api
from deskpilot.core.main import Program
from deskpilot.supervisor.supervisor import request_stop
from testlab import launch
from testlab.fake_desktop import FakeDesktop
from testlab.harness import Env
from testlab.server import Lab


def pct(values, p):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * p))], 2)


def spread(values):
    return {"n": len(values), "median": round(statistics.median(values), 2),
            "p95": pct(values, 0.95), "max": round(max(values), 2)}


def frozen(lab, n):
    """A worker is stuck in native code holding the interpreter lock. Press Stop."""
    ended, forced = [], 0
    for _ in range(n):
        e = Env(lab, Path(tempfile.mkdtemp()))

        def body(core, e):
            core.pool.call("act-app", {"driver": "none"}, 20)         # started and answering
            (e.data / "ready").touch()
            r = core.pool.call("act-app", {"driver": "freeze", "stop_number": core.pool.control.stop_number}, 65)
            return [r["detail_code"], time.monotonic()]

        def press(pid):
            while not (e.data / "ready").exists():
                time.sleep(0.01)
            time.sleep(0.6)
            t = time.monotonic()
            request_stop(pid)
            return t
        (code, seen), t = e.run(body, test_drivers=True, during=press)
        assert code == "WORKER_DIED"
        report = json.loads((e.data / "stop.jsonl").read_text())
        ended.append((report["ended"] - t) * 1000)
        assert "ENDED" in report["workers"].values()      # really stuck, so force was needed
        forced += "ENDED" in report["workers"].values()
    return {"press_to_ended_ms": spread(ended), "ended_by_force": forced}


def busy(lab, n):
    """The agent proposes without pause. When does the last action reach the application?"""
    last, late, blocked = [], 0, []
    for _ in range(n):
        e = Env(lab, Path(tempfile.mkdtemp()))

        def body(core, e):
            limit = time.monotonic() + 3
            i = 0
            while time.monotonic() < limit:
                i += 1
                r = core.propose(e.customer(email=f"c{i}@shop.example"))
                if r.detail == "STOPPED":
                    for k in range(20):
                        assert core.propose(e.customer(email=f"d{k}@s.example")).detail \
                            == "STOPPED"
                    return i
            return -1

        def press(pid):
            while not e.truth_path.exists() or not e.truth("ATTEMPT"):
                time.sleep(0.01)
            time.sleep(0.2)
            t = time.monotonic()
            request_stop(pid)
            return t
        count, t = e.run(body, during=press)
        assert count > 1
        after = [(x["at"] - t) * 1000 for x in e.truth("ATTEMPT")]
        last.append(max(after))
        late += sum(a > 100 for a in after)
        blocked.append((json.loads((e.data / "stop.jsonl").read_text())["blocked"] - t) * 1000)
    return {"runs": n, "actions_after_100_ms": late, "last_action_ms_after_press": spread(last),
            "press_to_blocked_ms": spread(blocked)}


def speed(lab):
    e = Env(lab, Path(tempfile.mkdtemp()), "M3")

    def body(core, e):
        own, app, inside = [], [], [0.0]
        call = core.pool.call

        def timed(*a):
            t = time.perf_counter()
            try:
                return call(*a)
            finally:
                inside[0] += time.perf_counter() - t
        core.pool.call = timed
        for i in range(300):
            p = make(e.task, "crm.create_customer", {"name": "A", "email": f"c{i}@s.example"},
                     "CREATE")
            inside[0], t = 0.0, time.perf_counter()
            assert core.propose(p).state == "VERIFIED"
            total = time.perf_counter() - t
            own.append((total - inside[0]) * 1000)
            app.append(inside[0] * 1000)
        return [own, app, core.log.tasks[e.task].last_seq]
    own, app, _ = e.run(body)
    folder = Path(tempfile.mkdtemp())
    engine = open_engine(folder / "x.db")
    migrate(engine)
    log, task, commits = EventLog(engine, "x"), str(uuid.uuid4()), []
    log.append(task, (E.TASK_CREATED, None, T.TaskCreated(request_ref="r", limits={})))
    for _ in range(999):
        t = time.perf_counter()
        log.append(task, (E.STOP_CLEARED, None, T.Note()))
        commits.append((time.perf_counter() - t) * 1000)
    rebuild = []
    for _ in range(20):
        t = time.perf_counter()
        assert log.replay(task).last_seq == 1000
        rebuild.append((time.perf_counter() - t) * 1000)
    drive = [str(folder.anchor)] if sys.platform == "win32" else subprocess.run(
        ["df", "-T", str(folder)], capture_output=True, text=True).stdout.splitlines()[-1].split()[:2]
    return {"core_overhead_ms": spread(own), "worker_and_application_ms": spread(app),
            "one_saved_event_ms": spread(commits), "rebuild_1000_events_ms": spread(rebuild),
            "drive": drive}


# -- where the time of a task goes, without a model -----------------------------------------

PHASES = {"check_before": ("_changed",), "read_back": ("_judge",),
          "show_agent": ("_show_screen", "_after")}


def split(core):
    """Adds up the time of each part of a step. A part inside another one counts only once."""
    spent, open_ = Counter(), []

    def wrap(owner, name, label):
        real = getattr(owner, name)

        def timed(*a, **kw):
            begun = time.perf_counter()
            open_.append(0.0)
            try:
                return real(*a, **kw)
            finally:
                whole = (time.perf_counter() - begun) * 1000
                spent[label(*a)] += whole - open_.pop()
                if open_:
                    open_[-1] += whole
        setattr(owner, name, timed)
    for label, names in PHASES.items():
        for name in names:
            wrap(core, name, lambda *a, label=label: label)
    wrap(core.log, "append", lambda *a: "log")
    call, worker = core.pool.call, core.pool._worker

    def sending(kind, req, timeout):
        if kind.startswith("read"):
            spent["reads"] += req["driver"].endswith("_screen")
            return call(kind, req, timeout)
        return act(kind, req, timeout)
    core.pool.call, act = call, None
    wrap(core.pool, "call", lambda *a: "sending")
    act, core.pool.call = core.pool.call, sending

    def starting(kind):
        return worker(kind) if kind in core.pool.workers else start(kind)
    wrap(core.pool, "_worker", lambda *a: "start_worker")
    start, core.pool._worker = core.pool._worker, starting
    return spent


NOTE = [("open", {"app": "notepad"}), ("type", {"app": "notepad", "element": 1, "text": "Milk"}),
        ("press", {"app": "notepad", "keys": ["Ctrl+S"]}),
        ("check", {"app": "notepad", "shows": ["Milk"], "finish": True})]
BUS = [("open", {}), ("choose", {"element": "From", "option": "Hyderabad"}),
       ("choose", {"element": "To", "option": "Bengaluru"}),
       ("type", {"element": "Travel date", "text": "2027-01-15"}),
       ("click", {"element": "Search buses"}), ("click", {"element": "Select seats on Night Star"}),
       ("type", {"element": "Mobile number", "text": "5550100"}),
       ("check", {"shows": ["Mobile number"], "finish": True})]


def step_by_step(lab, group, todo, prepare):
    """One task with the real planner and core. Its answers are written down, so no model waits."""
    e = Env(lab, Path(tempfile.mkdtemp()), "M3", bus={})

    def body(core, e):
        prepare(core)
        e.task = core.create_task("An invented task")
        agent = api.methods(core, e.task)[api.Role.AGENT]
        spent, rows, sent, steps = split(core), [], [], iter(todo)
        answered = [None, None]

        class Port:
            history = staticmethod(agent["task.history"])
            propose = staticmethod(agent["task.propose"])
            wait = staticmethod(lambda reply: reply)

        def took():
            total = (time.perf_counter() - answered[0]) * 1000
            known = {k: v for k, v in spent.items() if k != "reads"}
            assert p.steps[-1][1]["state"] == "VERIFIED", p.steps[-1]
            rows.append({"tool": answered[1], "total": total, "reads": spent["reads"], **known,
                         "policy_and_rest": total - sum(known.values())})

        def finish(gave_up):
            if len(rows) < len(todo):              # the check ended the task by itself
                took()
            return agent["task.finish"](gave_up)

        def ask(messages):
            if answered[0]:
                took()
            sent.append(sum(len(m["text"]) for m in messages))
            spent.clear()
            tool, args = next(steps, ("finish", {}))
            seen = (p.steps[-1][1].get("observation") or {}) if p.steps else {}
            args = dict(args)
            if tool == "open" and group == "web":
                args["url"] = f"{e.base}/bus/home"
            if tool not in ("open", "check", "finish"):
                args["screen"] = seen["screen"]
            if isinstance(args.get("element"), str):
                args["element"] = next(x["n"] for x in seen["elements"] if x.get(
                    "name") == args["element"] and x["role"].lower() not in ("text", "labeltext"))
            name = tool if tool == "finish" else f"{group}.{tool}"
            answered[:] = time.perf_counter(), name
            return {"action": {"action": name, "arguments": args, "reason": "test",
                               "expected_effect": {}}}
        p = Planner(Port, e.task, agent["task.context"](), ask, finish)
        assert p.run() == "COMPLETE", p.steps
        return {"rows": rows, "sent": sent, "always": sum(len(m["text"]) for m in p.start),
                "tools": sum(len(json.dumps(t)) for t in p.tools.values())}
    return e.run(body)


def together(runs):
    """The median of each part of each step over all runs, in milliseconds."""
    out = []
    for rows in zip(*(r["rows"] for r in runs), strict=True):
        keys = dict.fromkeys(k for row in rows for k in row if k != "tool")
        out.append({"tool": rows[0]["tool"], **{
            k: round(statistics.median(row.get(k, 0) for row in rows), 1) for k in keys}})
    return {"task_ms": spread([sum(x["total"] for x in r["rows"]) for r in runs]), "steps": out,
            "model_calls": len(runs[0]["sent"]), "characters_sent": runs[0]["sent"], "of_it_always": runs[0]["always"],
            "of_it_tools": runs[0]["tools"]}


def first_call(lab):
    """The whole program without a panel: from the start of a task until the model is asked."""
    e = Env(lab, Path(tempfile.mkdtemp()))
    out = e.data.parent / "first.json"

    def core_main(sup):
        done = {"text": json.dumps({"action": "finish", "arguments": {}, "reason": "",
                                    "expected_effect": {}}), "wants_action": True}
        p = Program(sup, e.data, {"folders": [str(e.docs)], "web": {}},
                    agent={"provider": "fake", "model": "fake-1"},
                    gateway={"sink": str(out) + ".sent", "script": [done]})

        def watch():
            asked, real = threading.Event(), p.core.log.append

            def append(task, *events, **kw):
                if events[0][0] is E.MODEL_REQUEST_SENT:
                    asked.set()
                return real(task, *events, **kw)
            p.core.log.append = append
            time.sleep(3)                          # the person needs longer than this to ask
            begun = time.perf_counter()
            with p.lock:
                p.start_task("An invented task")
            assert asked.wait(30)
            out.write_text(json.dumps((time.perf_counter() - begun) * 1000))
            p.quit.set()
        threading.Thread(target=watch, daemon=True).start()
        p.run()
        os._exit(0)
    launch.start(e.data, core_main)[1]()
    return json.loads(out.read_text())


def steps(lab, n):
    from testlab.chrome import Chrome, program
    out = {"runs": n, "first_model_call_ms": spread([first_call(lab) for _ in range(n)])}

    def windows(core):                             # about as much on it as in a real Notepad
        FakeDesktop(files=True, extra=[("MenuItem", f"Command {i}", "", []) for i in range(
            30)]).attach(core)
        desktop.register(core.registry)
    out["desktop_invented"] = together([step_by_step(lab, "desktop", NOTE, windows)
                                        for _ in range(n)])
    if program():
        chrome = Chrome(Path(tempfile.mkdtemp()) / "chrome")
        out["web_real_chrome"] = together([step_by_step(lab, "web", BUS, lambda core: web.register(
            core.registry, {"browser": chrome.browser, "local_sites": ["127.0.0.1"]}))
            for _ in range(n)])
        chrome.close()
    return out


def main():
    lab = Lab()
    if sys.argv[1:2] == ["steps"]:
        print(json.dumps(steps(lab, int(sys.argv[2]) if sys.argv[2:] else 5), indent=1))
        lab.close()
        return
    out = {"system": f"{platform.system()} {platform.release()} {platform.machine()}",
           "frozen": frozen(lab, 50), "busy": busy(lab, 50), "speed": speed(lab)}
    lab.close()
    Path("evals/results").mkdir(parents=True, exist_ok=True)
    Path("evals/results/measure.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
