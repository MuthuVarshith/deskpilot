"""Stop timing (gate G-9) and speed, measured in real processes on this machine."""

import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from deskpilot.agent_host.scripted import make
from deskpilot.core.db.engine import migrate, open_engine
from deskpilot.core.events import types as T
from deskpilot.core.events.log import EventLog
from deskpilot.core.events.types import E
from deskpilot.supervisor.supervisor import request_stop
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


def main():
    lab = Lab()
    out = {"system": f"{platform.system()} {platform.release()} {platform.machine()}",
           "frozen": frozen(lab, 50), "busy": busy(lab, 50), "speed": speed(lab)}
    lab.close()
    Path("evals/results").mkdir(parents=True, exist_ok=True)
    Path("evals/results/measure.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
