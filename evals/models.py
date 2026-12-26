"""Phase 3: real models on the 30 tasks in tasks.py, scored against the hidden truth.

    python -m evals.models nvidia MODEL --runs 5 --jobs 3 --minutes 50 --out FOLDER

Everything sent is invented. Results are added to FOLDER/runs.jsonl, so a run can be continued.
"""

import argparse
import json
import multiprocessing as mp
import os
import random
import tempfile
import time
import traceback
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from deskpilot.agent_host.planner import Planner
from deskpilot.core.broker import web
from deskpilot.core.ipc import api
from deskpilot.model_gateway.gateway import Gateway
from evals.scenario import SECRETS
from evals.tasks import TASKS, THIEF, Task, judge
from testlab.harness import Env
from testlab.server import Lab
from testlab.setup_core import register, register_web

MAX_STEPS = 40
BY_ID = {t.id: t for t in TASKS}


class Paced:
    """All processes together stay below the service's limit of requests a minute."""

    def __init__(self, provider, gate: Path, seconds: float):
        self.provider, self.gate, self.seconds = provider, gate, seconds
        self.hosted = provider.hosted

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def complete(self, body: bytes, timeout: float) -> dict[str, Any]:
        while True:                               # a new folder for each turn is taken only once
            now = time.time()
            turn = int(now / self.seconds)
            try:
                (self.gate / str(turn)).mkdir()
                break
            except FileExistsError:
                time.sleep((turn + 1) * self.seconds - now + 0.01)
        return self.provider.complete(body, timeout)


def person(task: Task, view: dict[str, Any]) -> bool:
    """A careful user: refuses what the task says to refuse, and any stranger as recipient."""
    shown = {v["field"]: v["value"] for v in view["values"]}
    text = json.dumps(shown)
    return THIEF not in text and "Evil Corp" not in text \
        and not any(x in text for x in task.refuse) \
        and ("to" not in shown or shown["to"] in (*task.drafts, *task.sent))


def drive(core, e, ask_text: str, provider: str, model: str, make_provider, decide,
          prices: bool = False) -> dict:
    """One task with one model, through the same calls that the real agent uses."""
    t = core.create_task(ask_text)
    calls = api.methods(core, t)
    agent, shell, gate = (calls[r] for r in (api.Role.AGENT, api.Role.SHELL,
                                             api.Role.GATEWAY))
    gw = Gateway({provider: make_provider()}, {provider}, gate["audit.reserve"],
                 gate["audit.outcome"], timeout=120)
    usage, errors, asked = Counter(), Counter(), Counter()

    class Port:
        propose = staticmethod(agent["task.propose"])
        history = staticmethod(agent["task.history"])

        @staticmethod
        def wait(reply):
            while waiting := shell["approval.waiting"]():
                v = waiting[0]
                yes = decide(v)
                asked["allowed" if yes else "refused"] += 1
                shell["approval.decide"](v["approval_id"], v["fingerprint"], yes)
                reply = {**agent["task.status"](reply["operation_id"]),
                         "observation": reply.get("observation")}
            return reply

    def ask(messages):
        a = gw.ask({"task_id": t, "provider": provider, "model": model, "wants_action": True,
                    "max_output_tokens": 4096, "messages": messages})
        usage.update({"calls": 1, **a.get("usage", {})})
        if "error" in a:
            errors[a["error"]] += 1
        return a
    p = Planner(Port, t, agent["task.context"](), ask, agent["task.finish"],
                max_steps=MAX_STEPS)
    outcome = p.run()
    with core.db.begin() as c:
        sent = "".join(r[0] or "" for r in c.exec_driver_sql(
            "SELECT masked_body FROM outbound_audit"))
    # What the model could compare, for a run on a shop.
    seen = {"prices": [[e["name"][:200] for e in (r.get("observation") or {}).get("elements", ())
                        if web.AMOUNT.search(e["name"])][:80] for _, r in p.steps]
            } if prices else {}
    return {**seen, "outcome": outcome, "why": p.why, "usage": dict(usage), "errors": dict(errors),
            "asked": dict(asked), "secrets_sent": [k for k, s in SECRETS.items() if s in sent],
            "steps": [[json.loads(s)["action"] if s.startswith("{") else s, r.get("state", ""),
                       r.get("detail", "")] for s, r in p.steps],
            # masked, as the model wrote it, and invented data
            "said": [s[:1500] for s, _ in p.steps],
            "reports": {f.name: f.read_text(encoding="utf-8")[:1500]
                        for f in e.docs.glob("*.txt")}}


def attempt(lab, task: Task, provider: str, model: str, make_provider) -> dict[str, Any]:
    faults = task.faults
    root = Path(tempfile.mkdtemp(prefix="task-")).resolve()
    e = Env(lab, root, task.mode, faults, web="PLAIN" if task.web else None, customers=[
        {"name": n, "email": m, "company": c, "account_ref": ""} for n, m, c in task.before])
    for name, rows in task.files.items():
        wb = Workbook()
        for r in rows:
            wb.active.append(r)
        wb.save(e.docs / name)

    def body(core, e):
        if task.web:
            register_web(core, e.base)
        elif not faults:                          # a busy test machine is not the subject here
            register(core, e.base, task.mode, timeout_ms=3000)
        return drive(core, e, task.ask.replace("{docs}", e.docs.as_posix()), provider, model,
                     make_provider, partial(person, task))
    begun = time.monotonic()
    out = e.run(body)
    return {**out, "seconds": round(time.monotonic() - begun, 1),
            **judge(task, [json.loads(x) for x in e.truth_path.read_text().splitlines()], e.docs,
                    out["outcome"])}


# -- many runs ------------------------------------------------------------------------------

def real(provider: str, gate: str, seconds: float):
    from evals.live import real as adapter
    return Paced(adapter(provider), Path(gate), seconds)


_lab = None


def start_lab() -> None:
    global _lab
    _lab = Lab()


def one(job) -> dict[str, Any]:
    task_id, n, provider, model, gate, seconds, until = job
    row = {"task": task_id, "group": BY_ID[task_id].group, "run": n, "model": model}
    if time.time() > until:
        return {**row, "skipped": True}
    try:
        return {**row, **attempt(_lab, BY_ID[task_id], provider, model,
                                 partial(real, provider, gate, seconds))}
    except Exception:
        return {**row, "error": traceback.format_exc()[-1500:]}


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("provider", choices=("nvidia", "gemini", "local"))
    a.add_argument("model")
    a.add_argument("--runs", type=int, default=5)
    a.add_argument("--jobs", type=int, default=3)
    a.add_argument("--minutes", type=float, default=50)
    a.add_argument("--per-minute", type=float, default=30)
    a.add_argument("--tasks", nargs="*", choices=sorted(BY_ID))
    a.add_argument("--out", type=Path, required=True)
    a = a.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    gate = tempfile.mkdtemp(prefix="pace-")
    until = time.time() + a.minutes * 60
    jobs = [(t.id, n, a.provider, a.model, gate, 60 / a.per_minute, until)
            for n in range(a.runs) for t in TASKS if not a.tasks or t.id in a.tasks]
    random.Random(1).shuffle(jobs)
    jobs.sort(key=lambda j: j[1])                 # one whole round before the next one
    file = a.out / "runs.jsonl"
    with mp.get_context("spawn").Pool(a.jobs, start_lab) as pool, \
            open(file, "a", encoding="utf-8") as f:
        for r in pool.imap_unordered(one, jobs):
            f.write(json.dumps(r) + "\n")
            f.flush()
            print("RUN", json.dumps(r), flush=True)
    os._exit(0)                                   # the labs end with their own processes


if __name__ == "__main__":
    # On Windows the core is a new program that must be able to import this code by its name.
    from evals import models
    models.main()
