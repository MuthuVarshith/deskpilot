"""The core as a running program: one user, one shell, one task at a time."""

import json
import os
import secrets
import sys
import threading
from pathlib import Path
from typing import Any

from .broker import desktop
from .broker.engine import Config, Core
from .broker.pool import WorkerPool, supervisor_channel
from .contract.models import Route
from .ipc import api
from .ipc.auth import Role, role_key

SHELL_RESTARTS = 3
AGENT_START = 30.0
HEAR_LIMIT = 45.0                                 # the first time, the speech model is loaded too


class Program:
    def __init__(self, sup, data: Path, config: dict[str, Any],
                 agent: dict[str, Any] | None = None, gateway: dict[str, Any] | None = None):
        """`agent` and `gateway` replace the model settings. Only the test lab passes them."""
        self.data, self.config = data, config
        self.core = Core(Config(data, list(config.get("folders", []))),
                         WorkerPool(sup, data / "control.bin"))
        for app_id, a in config.get("apps", {}).items():
            self.core.registry.register(app_id, a["identity"], a["version"], {
                Route(r): v for r, v in a["routes"].items()})
        if sys.platform == "win32" or "desktop_apps" in config:
            desktop.register(self.core.registry, config.get("desktop_apps"))
        self.agent_config = agent or {k: config[k] for k in ("provider", "model") if k in config}
        self.gateway_config = gateway or {"allowed": config.get("allowed_providers", []),
                                          "local_only": config.get("local_only", False)}
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.current: str | None = None
        self.restarts = 0

    # -- processes ---------------------------------------------------------------

    def run(self) -> None:
        core = self.core
        core.recover()
        table = api.methods(core, None)
        self.server, secret = api.serve(
            self.data, "core", {Role.SHELL: {**table[Role.SHELL], **self.shell_calls()},
                                Role.GATEWAY: table[Role.GATEWAY]},
            lock=self.lock, gone=self.left)
        self.shell_key = role_key(secret, Role.SHELL).hex()
        self.gateway_address = api.new_address(self.data, "gateway")
        self.gateway_key = secrets.token_hex(32)
        with self.lock:
            core.pool.start_process("deskpilot.model_gateway.main", {
                "core": str(self.server.path), "core_key": role_key(secret, Role.GATEWAY).hex(),
                "listen": self.gateway_address, "agent_key": self.gateway_key,
                **self.gateway_config})
            self.start_shell()
            for t in core.log.tasks.values():     # carry on after a restart
                if t.status == "RUNNING":
                    self.current = t.task_id
                    if not core.pool.control.stopped:
                        self.start_agent(t.task_id)
                    break
        self.quit.wait()

    def start_shell(self) -> None:
        self.core.pool.start_shell({"core": str(self.server.path), "key": self.shell_key,
                                    "data": str(self.data / "shell"),
                                    **self.core.pool.stop_door()})

    def start_agent(self, task_id: str) -> None:
        """Each task gets its own channel and key, so an old agent cannot touch a new task."""
        core = self.core
        server, secret = api.serve(
            self.data, "agent", {Role.AGENT: api.methods(core, task_id)[Role.AGENT]},
            lock=self.lock, connections=1, gone=lambda role: self.agent_left(task_id, server))
        core.pool.start_process("deskpilot.agent_host.main", {
            "core": str(server.path), "core_key": role_key(secret, Role.AGENT).hex(),
            "gateway": self.gateway_address, "gateway_key": self.gateway_key,
            "task": task_id, **self.agent_config})

        def never_came() -> None:
            if not server.proven:
                self.agent_left(task_id, server)
        t = threading.Timer(AGENT_START, never_came)
        t.daemon = True
        t.start()

    def left(self, role: Role) -> None:
        if role is not Role.SHELL or self.quit.is_set():
            return
        self.restarts += 1                        # the panel crashed; Stop must stay reachable
        if self.restarts > SHELL_RESTARTS:
            self.quit.set()
            return
        with self.lock:
            self.start_shell()

    def agent_left(self, task_id: str, server) -> None:
        """An agent that ends without finishing never leaves a task looking busy or done."""
        server.close()
        with self.lock:
            t = self.core.log.tasks[task_id]
            if t.status != "RUNNING" or self.quit.is_set():
                return
            self.core.handle_stops()
            for o in list(t.operations.values()):
                if o.state.value == "AWAITING_APPROVAL":
                    v = self.core.approval_view(o.operation_id)
                    self.core.decide(v["approval_id"], v["fingerprint"], False)
            self.core.complete(task_id, gave_up=True)

    # -- what the shell may ask ----------------------------------------------------

    def shell_calls(self) -> dict[str, Any]:
        return {"task.start": self.start_task, "app.view": self.view, "app.quit": self.quit.set,
                "voice.hear": self.hear}

    def hear(self, pcm: str, more: bool) -> dict[str, Any]:
        """The person's own voice from the panel, as text for the panel. It starts nothing, and
        neither the sound nor the text is logged."""
        if not isinstance(pcm, str) or not isinstance(more, bool):
            return {"refused": "BAD_SOUND"}
        r = self.core.pool.call("read-voice", {
            "driver": "hear", "pcm": pcm, "more": more,
            "folder": str(self.data.parent / "speech")}, HEAR_LIMIT)
        if r["outcome"] != "RESPONDED":
            return {"refused": r["detail_code"]}
        return {"text": r["body"]["text"]} if r["body"] else {}

    def start_task(self, request: str) -> dict[str, Any]:
        if not isinstance(request, str) or not request.strip() or len(request) > 10_000:
            return {"refused": "EMPTY_OR_TOO_LONG"}
        if self.core.pool.control.stopped:
            return {"refused": "STOPPED"}
        if self.current and self.core.log.tasks[self.current].status == "RUNNING":
            return {"refused": "BUSY"}
        if not self.agent_config:
            return {"refused": "NO_MODEL"}
        self.current = self.core.create_task(request.strip())
        self.start_agent(self.current)
        return {"task_id": self.current}

    def view(self) -> dict[str, Any]:
        """Everything the panel shows. Secrets are already placeholders here."""
        core = self.core
        core.handle_stops()
        out: dict[str, Any] = {"stopped": core.pool.control.stopped, "task": None,
                               "model": self.agent_config.get("model"), "waiting": []}
        if self.current:
            t = core.log.tasks[self.current]
            out["task"] = {
                "task_id": t.task_id, "status": t.status,
                "request": json.loads(core.log.value(t.request_ref) or '""'),
                "steps": [{"operation_id": o.operation_id, "tool": o.tool, "state": o.state.value,
                           "grade": o.grade, "detail": o.detail}
                          for o in t.operations.values()]}
            out["waiting"] = api.methods(core, None)[Role.SHELL]["approval.waiting"]()
        return out


def main() -> None:
    """Windows: started by the supervisor. Linux forks and calls Program directly."""
    cfg = json.loads(sys.stdin.readline())
    Program(supervisor_channel(cfg), Path(cfg["data"]), cfg["config"]).run()
    os._exit(0)                                   # do not wait for server threads


if __name__ == "__main__":
    main()
