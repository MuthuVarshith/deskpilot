"""Agent process: one channel to the core, one to the model gateway, nothing else."""

import json
import sys
import time

from ..core.ipc.auth import Client, Role
from ..core.ipc.server import connect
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
    agent = SpreadsheetAgent(IpcPort(core), cfg["task"], cfg["sheet"], cfg["report"],
                             cfg.get("obey_notes", False))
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
