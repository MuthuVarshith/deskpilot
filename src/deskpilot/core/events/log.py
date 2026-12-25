"""Append-only event log. The core is the only writer."""

import copy
import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import rfc8785
from sqlalchemy import Connection, Engine, text

from .state import Operation, ReplayError, TaskState, apply
from .types import SCHEMA_VERSION, E, Strict, parse


class TaskLocked(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def event_hash(row: dict[str, Any]) -> str:
    fields = ("event_id", "task_id", "operation_id", "seq", "event_type", "schema_version",
              "occurred_at", "launch_id", "payload", "prev_hash")
    return hashlib.sha256(rfc8785.dumps({k: row[k] for k in fields})).hexdigest()


class EventLog:
    def __init__(self, engine: Engine, launch_id: str,
                 on_commit: Callable[[str, str, str | None, TaskState], None] | None = None):
        self.engine = engine
        self.launch_id = launch_id
        self.tasks: dict[str, TaskState] = {}
        self._hook = on_commit or (lambda *a: None)

    # -- writing ---------------------------------------------------------------

    def append(self, task_id: str, *items: tuple[E, str | None, Strict],
               values: list[tuple[str, str, str]] = ()) -> TaskState:
        """Save one or more events, and the projections, in a single transaction."""
        current = self.tasks.get(task_id) or TaskState(task_id)
        if current.status == "LOCKED":
            raise TaskLocked(task_id)
        draft = copy.copy(current)
        for name in ("operations", "approvals", "used_approvals", "secret_sources",
                     "refused"):
            setattr(draft, name, dict(getattr(current, name)))
        rows, touched = [], {}
        for ev, op_id, payload in items:
            seq = draft.last_seq + 1
            op = apply(draft, seq, ev, op_id, self.launch_id, payload)
            if op:
                touched[op.operation_id] = op
            row = {
                "event_id": str(uuid.uuid4()), "task_id": task_id, "operation_id": op_id,
                "seq": seq, "event_type": ev.value, "schema_version": SCHEMA_VERSION,
                "occurred_at": now().isoformat(), "launch_id": self.launch_id,
                "payload": json.dumps(payload.model_dump(mode="json"), ensure_ascii=False,
                                      sort_keys=True),
                "prev_hash": draft.last_hash,
            }
            row["hash"] = event_hash(row)
            draft.last_hash = row["hash"]
            rows.append(row)
        label, op_ref = items[-1][0].value, items[-1][1]
        self._hook("before", label, op_ref, current)
        with self.engine.begin() as conn:
            for ref, sensitivity, value in values:
                conn.execute(text(
                    "INSERT INTO payload_values(value_ref, task_id, sensitivity, value) "
                    "VALUES (:r, :t, :s, :v)"),
                    {"r": ref, "t": task_id, "s": sensitivity, "v": value})
            for row in rows:
                conn.execute(text(
                    "INSERT INTO events(event_id, task_id, operation_id, seq, event_type, "
                    "schema_version, occurred_at, launch_id, payload, prev_hash, hash) VALUES "
                    "(:event_id, :task_id, :operation_id, :seq, :event_type, :schema_version, "
                    ":occurred_at, :launch_id, :payload, :prev_hash, :hash)"), row)
            self._project(conn, draft, touched.values())
        self.tasks[task_id] = draft
        self._hook("after", label, op_ref, draft)
        return draft

    def _project(self, conn: Connection, t: TaskState, ops) -> None:
        conn.execute(text(
            "INSERT INTO tasks(task_id, status, last_seq) VALUES (:i, :s, :q) "
            "ON CONFLICT(task_id) DO UPDATE SET status = :s, last_seq = :q"),
            {"i": t.task_id, "s": t.status, "q": t.last_seq})
        for o in ops:
            conn.execute(text(
                "INSERT INTO operations(operation_id, task_id, tool, effect_kind, effect_key, "
                "effect_generation, state, risk, route, fingerprint, dispatch_status, grade, "
                "last_seq) VALUES (:id, :t, :tool, :kind, :key, :gen, :state, :risk, :route, "
                ":fp, :ds, :grade, :seq) ON CONFLICT(operation_id) DO UPDATE SET "
                "state = :state, risk = :risk, route = :route, fingerprint = :fp, "
                "dispatch_status = :ds, grade = :grade, last_seq = :seq"),
                {"id": o.operation_id, "t": o.task_id, "tool": o.tool, "kind": o.effect_kind,
                 "key": o.effect_key, "gen": o.effect_generation, "state": o.state.value,
                 "risk": o.risk, "route": o.route, "fp": o.fingerprint,
                 "ds": o.dispatch_status, "grade": o.grade, "seq": o.last_seq})
            for a in t.approvals.values():
                if a.operation_id == o.operation_id:
                    conn.execute(text(
                        "INSERT INTO approvals(approval_id, operation_id, fingerprint, "
                        "launch_id, status, expires_at) VALUES (:i, :o, :f, :l, :s, :e) "
                        "ON CONFLICT(approval_id) DO UPDATE SET status = :s"),
                        {"i": a.approval_id, "o": a.operation_id, "f": a.fingerprint,
                         "l": a.launch_id, "s": a.status, "e": a.expires_at})
            for approval_id, op_id in t.used_approvals.items():
                if op_id == o.operation_id:
                    conn.execute(text(
                        "INSERT INTO approval_uses(approval_id, operation_id) "
                        "SELECT :a, :o WHERE NOT EXISTS (SELECT 1 FROM approval_uses "
                        "WHERE approval_id = :a AND operation_id = :o)"),
                        {"a": approval_id, "o": op_id})

    # -- reading ---------------------------------------------------------------

    def value(self, ref: str) -> str | None:
        with self.engine.begin() as conn:
            return conn.execute(text("SELECT value FROM payload_values WHERE value_ref = :r"),
                                {"r": ref}).scalar()

    def rows(self, task_id: str) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            return [dict(r) for r in conn.execute(text(
                "SELECT * FROM events WHERE task_id = :t ORDER BY seq"),
                {"t": task_id}).mappings()]

    def replay(self, task_id: str, upto: int | None = None) -> TaskState:
        """Rebuild from events alone. Raises ReplayError when the history is not sound."""
        t = TaskState(task_id)
        for row in self.rows(task_id):
            if upto is not None and row["seq"] > upto:
                break
            if row["prev_hash"] != t.last_hash or event_hash(row) != row["hash"]:
                raise ReplayError(f"hash chain broken at seq {row['seq']}")
            try:
                ev = E(row["event_type"])
                payload = parse(ev, row["schema_version"], row["payload"])
                apply(t, row["seq"], ev, row["operation_id"], row["launch_id"], payload)
            except ReplayError:
                raise
            except Exception as exc:
                raise ReplayError(f"seq {row['seq']}: {type(exc).__name__}") from exc
            t.last_hash = row["hash"]
        return t

    def load_all(self) -> dict[str, str]:
        """Replay every task at start-up. Returns the tasks that had to be locked."""
        locked: dict[str, str] = {}
        with self.engine.begin() as conn:
            ids = list(conn.execute(text(
                "SELECT DISTINCT task_id FROM events ORDER BY task_id")).scalars())
        for task_id in ids:
            try:
                self.tasks[task_id] = self.replay(task_id)
            except ReplayError as exc:
                locked[task_id] = str(exc)
                self.tasks[task_id] = TaskState(task_id, status="LOCKED")
        self.rebuild_projections(locked)
        return locked

    def rebuild_projections(self, locked: dict[str, str]) -> None:
        with self.engine.begin() as conn:
            # A locked task keeps its rows, so its effects still block a repeat.
            keep = "(SELECT operation_id FROM operations WHERE task_id IN " \
                   "(SELECT value FROM json_each(:l)))"
            p = {"l": json.dumps(list(locked))}
            for table in ("approval_uses", "approvals"):
                conn.execute(text(f"DELETE FROM {table} WHERE operation_id NOT IN {keep}"), p)
            for table in ("operations", "tasks"):
                conn.execute(text(f"DELETE FROM {table} WHERE task_id NOT IN "
                                  "(SELECT value FROM json_each(:l))"), p)
            for t in self.tasks.values():
                self._project(conn, t, t.operations.values())

    def projection(self, task_id: str) -> dict[str, tuple[str, str | None, int]]:
        with self.engine.begin() as conn:
            return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(text(
                "SELECT operation_id, state, grade, last_seq FROM operations "
                "WHERE task_id = :t"), {"t": task_id})}

    def find_live_effect(self, key: str) -> list[Operation]:
        return [o for t in self.tasks.values() for o in t.operations.values()
                if o.effect_key == key]
