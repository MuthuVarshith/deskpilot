"""Which role may call what. The agent's list has no approval, no Stop and no driver."""

import json
import os
import secrets
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..broker.engine import Core
from ..events import types as T
from ..events.types import E
from .auth import Role, role_key
from .server import Server


def write_audit(core: Core, row: dict[str, Any]) -> None:
    with core.db.begin() as c:
        c.execute(text(
            "INSERT INTO outbound_audit(request_id, task_id, created_at, provider, model, "
            "decision, labels, placeholders, bytes_out, masked_body, content_hmac) VALUES "
            "(:request_id, :task_id, :created_at, :provider, :model, :decision, :labels, "
            ":placeholders, :bytes_out, :masked_body, :content_hmac)"),
            {**row, "created_at": core.clock().isoformat(),
             "labels": json.dumps(row["labels"]),
             "placeholders": json.dumps(row["placeholders"])})


def methods(core: Core, agent_task: str | None) -> dict[Role, dict[str, Any]]:
    def propose(raw: dict[str, Any]):
        core.handle_stops()
        return core.propose(raw, agent_task).as_dict()

    def reserve(row: dict[str, Any]) -> bool:
        """The gateway may send only after this row is saved."""
        t = core.log.tasks[row["task_id"]]
        if t.status != "RUNNING":
            return False
        write_audit(core, row)
        core.log.append(row["task_id"], (
            E.MODEL_REQUEST_SENT if row["decision"] == "SEND" else E.MODEL_REQUEST_BLOCKED,
            None, T.Note(detail={"request_id": row["request_id"]})))
        return True

    def outcome(request_id: str, outcome: str) -> bool:
        with core.db.begin() as c:
            return c.execute(text("UPDATE outbound_audit SET outcome = :o WHERE request_id = :r"),
                             {"o": outcome[:40], "r": request_id}).rowcount == 1

    def status(op_id: str):
        core.handle_stops()
        return core.status(agent_task, op_id).as_dict()

    def waiting() -> list[dict[str, Any]]:
        core.handle_stops()
        core.ask_expired_again()
        return [core.approval_view(o.operation_id) for t in core.log.tasks.values()
                for o in t.operations.values() if o.state.value == "AWAITING_APPROVAL"
                and datetime.fromisoformat(t.approvals[o.approval_id].expires_at) > core.clock()]

    return {
        Role.AGENT: {
            "task.propose": propose,
            "task.history": lambda: core.history(agent_task),
            "task.status": status,
            "task.finish": lambda gave_up=False, says="", why="": core.complete(agent_task, gave_up),
            "task.context": lambda: core.context(agent_task),
            "task.words": lambda: core.new_words(agent_task),
        },
        Role.SHELL: {
            "approval.waiting": waiting,
            "approval.decide": lambda approval_id, fingerprint, approve: core.decide(
                approval_id, fingerprint, approve is True).as_dict(),
            "code.give": lambda approval_id, fingerprint, code: core.give_code(
                approval_id, fingerprint, code).as_dict(),
            "stop.clear": core.clear_stop,
            "uncertain.reconcile": lambda op_id: core.reconcile(op_id).as_dict(),
            "uncertain.acknowledge": lambda op_id, says: core.acknowledge(op_id, says).as_dict(),
            "task.outcome": lambda task_id: core.log.tasks[task_id].status,
        },
        Role.GATEWAY: {"audit.reserve": reserve, "audit.outcome": outcome},
    }


def new_address(directory: Path, what: str) -> str:
    if sys.platform == "win32":
        from .pipe_windows import new_name
        return new_name()
    return str(directory / f"{what}-{secrets.token_hex(8)}.sock")


def start(core: Core, directory: Path, agent_task: str | None) -> tuple[Server, bytes]:
    """Returns the server and the launch secret, which never leaves this process whole."""
    return serve(directory, "core", methods(core, agent_task))


def serve(directory: Path, what: str, table: dict[Role, dict[str, Any]], **kw: Any
          ) -> tuple[Server, bytes]:
    launch_secret = secrets.token_bytes(32)
    keys = {r: role_key(launch_secret, r) for r in table}
    os.chmod(directory, 0o700)
    server = Server(new_address(directory, what), keys, table, **kw)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, launch_secret
