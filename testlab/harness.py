"""Run a test body inside a real core process, under a real supervisor."""

import json
import re
import time
import traceback
import uuid
from pathlib import Path

from deskpilot.agent_host.scripted import make
from deskpilot.core.broker.engine import Config, Core
from deskpilot.core.broker.pool import WorkerPool
from deskpilot.supervisor.supervisor import request_stop
from testlab import launch
from testlab.setup_core import CONTROL, register


class Env:
    """Everything one test needs. Lives in the test process and in each core process."""

    def __init__(self, lab, root: Path, mode: str = "M1", faults=None, mcp=None, web=None, bus=None,
                 elsewhere="", customers=(), **cfg):
        self.lab, self.mode, self.cfg = lab, mode, cfg
        self.id, self.task = uuid.uuid4().hex, str(uuid.uuid4())
        self.data, self.docs = root / "data", root / "docs"
        self.data.mkdir()
        self.docs.mkdir()
        self.truth_path, self.pid = root / "truth.jsonl", root / "supervisor.pid"
        self.base = lab.world(
            id=self.id, mode=mode, truth=str(self.truth_path), faults=faults or {}, seed=1,
            mcp=mcp or {}, web=web, bus=bus or {}, elsewhere=elsewhere, customers=[
                {"name": "Control", "email": CONTROL, "company": "", "account_ref": ""},
                *customers])

    def run(self, body, test_drivers=False, during=None):
        """`body(core, env)` runs in the core. Its result comes back; its failure is raised."""
        result = self.data.parent / "result.json"
        result.unlink(missing_ok=True)

        def core_main(sup):
            try:
                core = Core(Config(self.data, [str(self.docs)], **self.cfg),
                            WorkerPool(sup, self.data / "control.bin"))
                register(core, self.base, self.mode)
                core.recovered = core.recover()
                core.create_task("Say hello to friend@shop.example", self.task)
                out = {"ok": body(core, self)}
            except BaseException:
                out = {"error": traceback.format_exc()}
            result.write_text(json.dumps(out))

        self.supervisor, wait = launch.start(self.data, core_main, test_drivers)
        self.pid.write_text(str(self.supervisor))
        seen = during(self.supervisor) if during else None
        wait()
        out = json.loads(result.read_text()) if result.exists() else {
            "error": f"the core ended without an answer: {self.last_words()}"}
        assert "error" not in out, out["error"]
        return out["ok"] if during is None else (out["ok"], seen)

    def last_words(self) -> str:
        """Windows only: what the core wrote before it ended."""
        file = self.data / "stderr.log"
        return file.read_text(encoding="utf-8", errors="replace")[-800:] if file.exists() else ""

    def stop(self):
        """Press Stop, from any process."""
        limit = time.monotonic() + 5
        while not self.pid.exists() or not self.pid.read_text():
            assert time.monotonic() < limit
            time.sleep(0.005)
        request_stop(int(self.pid.read_text()))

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


def without_digests(raw: bytes) -> bytes:
    """A code of six digits can stand in a SHA-256 by chance, as on 28 December 2026."""
    return re.sub(rb"[0-9a-f]{64}", b"", raw)


def events(core, task, kind=None):
    rows = core.log.rows(task)
    return [json.loads(r["payload"]) | {"_type": r["event_type"], "_op": r["operation_id"]}
            for r in rows if kind is None or r["event_type"] == kind]
