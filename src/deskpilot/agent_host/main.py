"""Agent process: one channel to the core, one to the model gateway, nothing else."""

import json
import sys
import time

from ..core.ipc.auth import Client, Role
from ..core.ipc.server import connect
from .planner import Planner
from .replay import Replay
from .scripted import SpreadsheetAgent


class IpcPort:
    def __init__(self, core: Client):
        self.core = core

    def propose(self, raw):
        return self.core.call("task.propose", raw=raw)

    def wait(self, reply):
        while "AWAITING_APPROVAL" in (reply["state"], reply["effect"]):
            time.sleep(0.05)
            reply = {**self.core.call("task.status", op_id=reply["operation_id"]),
                     "observation": reply.get("observation")}
        return reply

    def history(self):
        return self.core.call("task.history")

    def finish(self):
        return self.core.call("task.finish")


def main() -> None:
    cfg = json.loads(sys.stdin.readline())
    core = Client(connect(cfg["core"]), Role.AGENT, bytes.fromhex(cfg["core_key"]))
    for _ in range(100):
        try:
            sock = connect(cfg["gateway"])
            break
        except OSError:
            time.sleep(0.05)
    model = Client(sock, Role.AGENT_TO_GATEWAY, bytes.fromhex(cfg["gateway_key"]))
    if "model" in cfg or cfg.get("steps") or cfg.get("quick"):
        def ask(messages):
            if "model" not in cfg:
                return {"error": "NOT_CHOSEN"}
            return model.call("model.ask", request={
                "task_id": cfg["task"], "provider": cfg["provider"], "model": cfg["model"],
                "wants_action": True, "max_output_tokens": 4096, "messages": messages})

        def person(kind, lines):
            """Waits for the person, as long as it takes. Stop ends the wait too."""
            while (answer := core.call("task.ask", kind=kind, lines=lines)) == "WAIT":
                time.sleep(0.2)
            return answer == "YES"

        p = Planner(IpcPort(core), cfg["task"], core.call("task.context"), ask,
                lambda gave_up, says="": core.call("task.finish", gave_up=gave_up, says=says,
                                                   why=p.why),
                replay=Replay(cfg["steps"]) if cfg.get("steps") else None,
                quick=cfg.get("quick"),
                may_use_model=lambda why: person("STUCK", [why]),
                news=lambda: core.call("task.words"),
                agree=(lambda steps: person("PLAN", steps)) if cfg.get("plan_first") else None)
        p.run()
        return
    agent = SpreadsheetAgent(IpcPort(core), cfg["task"], cfg["sheet"], cfg["report"],
                             cfg.get("obey_notes", False), cfg.get("send", False))
    plain = agent.do

    def do(tool, args, kind, values=None, **kw):
        """Send every masked observation through the gateway, as a real planner would."""
        r = plain(tool, args, kind, values, **kw)
        if r.get("observation") is not None:
            model.call("model.ask", request={
                "task_id": cfg["task"], "provider": "fake", "model": "fake-1",
                "messages": [{"role": "tool", "text": json.dumps(r["observation"])}]})
        return r

    agent.do = do
    agent.run()


if __name__ == "__main__":
    main()
