"""Run a test body inside a real core process, under a real supervisor."""

import json
import os
import traceback
import uuid
from pathlib import Path

from deskpilot.agent_host.scripted import make
from deskpilot.core.broker.engine import Config, Core
from deskpilot.core.broker.pool import WorkerPool
from deskpilot.supervisor import process_control as pc
from deskpilot.supervisor.supervisor import Supervisor
from testlab.setup_core import CONTROL, register


class Env:
    """Everything one test needs. Lives in the test process and in each core process."""

    def __init__(self, lab, root: Path, mode: str = "M1", faults=None, mcp=None, **cfg):
        self.lab, self.mode, self.cfg = lab, mode, cfg
        self.id, self.task = uuid.uuid4().hex, str(uuid.uuid4())
        self.data, self.docs = root / "data", root / "docs"
        self.data.mkdir()
        self.docs.mkdir()
        self.truth_path, self.pid = root / "truth.jsonl", root / "supervisor.pid"
        self.base = lab.world(
            id=self.id, mode=mode, truth=str(self.truth_path), faults=faults or {}, seed=1,
            mcp=mcp or {}, customers=[
                {"name": "Control", "email": CONTROL, "company": "", "account_ref": ""}])

    def run(self, body, test_drivers=False, during=None, wait=True):
        """`body(core, env)` runs in the core. Its result comes back; its failure is raised."""
        r, w = os.pipe()

        def core_main(sup):
            os.close(r)
            try:
                core = Core(Config(self.data, [str(self.docs)], **self.cfg),
                            WorkerPool(sup, self.data / "control.bin"))
                register(core, self.base, self.mode)
                core.recovered = core.recover()
                core.create_task("Say hello to friend@shop.example", self.task)
                out = {"ok": body(core, self)}
            except BaseException:
                out = {"error": traceback.format_exc()}
            with os.fdopen(w, "w") as f:
                json.dump(out, f)

        def supervisor():
            self.pid.write_text(str(os.getpid()))
            Supervisor(self.data, core_main, test_drivers=test_drivers).run()

        pid = pc.start(supervisor)
        os.close(w)
        seen = during(pid) if during else None
        with os.fdopen(r) as f:
            raw = f.read()
        if wait:
            os.waitpid(pid, 0)
        out = json.loads(raw) if raw else {"error": "the core ended without an answer"}
        assert "error" not in out, out["error"]
        return out["ok"] if during is None else (out["ok"], seen)

    def truth(self, event=None, **match):
        rows = [json.loads(x) for x in self.truth_path.read_text().splitlines()]
        return [x for x in rows if (event is None or x["event"] == event) and not x.get("seed")
                and all(x.get(k) == v for k, v in match.items())]

    # -- short forms used inside a body -------------------------------------------

    def customer(self, name="Asha", email="asha@shop.example", **kw):
        return make(self.task, "crm.create_customer",
                    {"name": name, "email": email, "company": "Shop"}, "CREATE", **kw)

    def draft(self, core, to="friend@shop.example", body="Hello"):
        r = core.propose(make(self.task, "email.create_draft",
                              {"to": to, "subject": "Hi", "body": body}, "CREATE"))
        assert r.state == "VERIFIED", r
        return r.object_id

    def send(self, core, to="friend@shop.example", body="Hello", **kw):
        return make(self.task, "email.send", {"draft_id": self.draft(core, to, body), "to": to,
                                              "subject": "Hi", "body": body}, "SEND", **kw)


def events(core, task, kind=None):
    rows = core.log.rows(task)
    return [json.loads(r["payload"]) | {"_type": r["event_type"], "_op": r["operation_id"]}
            for r in rows if kind is None or r["event_type"] == kind]
