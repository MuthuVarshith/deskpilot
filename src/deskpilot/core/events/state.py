"""One reducer, used for live execution and for replay, so the two cannot disagree."""

from dataclasses import dataclass, field, replace
from typing import Any

from ..contract import transitions
from ..contract.models import DispatchStatus, Grade, State
from .types import E, Strict, target_state


class ReplayError(Exception):
    pass


@dataclass(frozen=True)
class Operation:
    operation_id: str
    task_id: str
    tool: str
    effect_kind: str
    effect_key: str
    effect_generation: int
    tool_schema_version: str
    proposal: dict[str, Any]
    state: State = State.PROPOSED
    risk: str | None = None
    route: str | None = None
    policy_version: str | None = None
    fingerprint: str | None = None
    approval_id: str | None = None
    needs_person: bool = False
    dispatch_status: str = DispatchStatus.NOT_SENT.value
    driver: dict[str, Any] | None = None
    object_id: str | None = None
    grade: str | None = None
    effect: str | None = None
    detail: str = ""
    observed: dict[str, Any] = field(default_factory=dict)
    last_seq: int = 0


@dataclass(frozen=True)
class Approval:
    approval_id: str
    operation_id: str
    fingerprint: str
    launch_id: str
    status: str
    expires_at: str


@dataclass
class TaskState:
    task_id: str
    status: str = "RUNNING"
    last_seq: int = 0
    last_hash: str | None = None
    request_ref: str = ""
    limits: dict[str, int] = field(default_factory=dict)
    operations: dict[str, Operation] = field(default_factory=dict)
    approvals: dict[str, Approval] = field(default_factory=dict)
    used_approvals: dict[str, str] = field(default_factory=dict)
    secret_sources: dict[str, Any] = field(default_factory=dict)
    saved_id: str | None = None
    words: tuple[str, ...] = ()         # what the person added, as references
    refused: dict[str, int] = field(default_factory=dict)   # refused and not yet put right


def apply(t: TaskState, seq: int, event: E, op_id: str | None, launch_id: str,
          p: Strict) -> Operation | None:
    """Apply one event. Raises InvalidTransition or ReplayError; changes nothing then."""
    if seq != t.last_seq + 1:
        raise ReplayError(f"expected seq {t.last_seq + 1}, got {seq}")
    if (seq == 1) != (event is E.TASK_CREATED):
        raise ReplayError("a task starts with exactly one TASK_CREATED")
    if t.status in ("COMPLETE", "PARTIAL", "FAILED", "BLOCKED", "UNCERTAIN") \
            and target_state(event, p) is not None:
        raise ReplayError("the task has finished")

    new = target_state(event, p)
    op = t.operations.get(op_id) if op_id else None
    if (event is E.APPROVAL_REQUESTED and op is not None and op.approval_id
            and op.state is State.AWAITING_APPROVAL
            and t.approvals[op.approval_id].status == "EXPIRED"):
        new = None                  # asking again after expiry or a restart
    if new is not None:
        if op_id is None:
            raise ReplayError(f"{event} needs an operation")
        transitions.check(op.state if op else None, new)

    match event:
        case E.TASK_CREATED:
            t.request_ref, t.limits, t.saved_id = p.request_ref, dict(p.limits), p.saved_id
        case E.WORDS_ADDED:
            if t.status != "RUNNING":
                raise ReplayError("the task has finished")
            t.words += (p.words_ref,)
        case E.PROPOSAL_REFUSED:
            if p.reason not in ("DUPLICATE_EFFECT", "DUPLICATE_OPERATION_ID"):
                t.refused[p.tool] = seq
        case E.ACTION_PROPOSED:
            t.refused.pop(p.proposal["tool"], None)
            op = Operation(op_id, t.task_id, p.proposal["tool"], p.effect_kind, p.effect_key,
                           p.effect_generation, p.tool_schema_version, p.proposal)
        case E.ACTION_VALIDATED:
            op = replace(op, detail=",".join(p.failed_checks))      # our own codes, never content
        case E.POLICY_EVALUATED:
            op = replace(op, detail=",".join(p.reasons) if p.decision == "DENY" else "",
                         risk=p.risk.value, route=p.route.value if p.route else None,
                         policy_version=p.policy_version, fingerprint=p.fingerprint,
                         needs_person=p.decision == "ASK")
        case E.APPROVAL_REQUESTED:
            if p.approval_id in t.approvals:
                raise ReplayError("approval ID reused")
            t.approvals[p.approval_id] = Approval(p.approval_id, op_id, p.fingerprint,
                                                  launch_id, "PENDING", p.expires_at)
            op = replace(op, approval_id=p.approval_id)
        case E.APPROVAL_GRANTED | E.APPROVAL_REJECTED | E.APPROVAL_EXPIRED:
            a = t.approvals.get(p.approval_id)
            if a is None or a.operation_id != op_id:
                raise ReplayError("unknown approval")
            status = {E.APPROVAL_GRANTED: "GRANTED", E.APPROVAL_REJECTED: "REJECTED",
                      E.APPROVAL_EXPIRED: "EXPIRED"}[event]
            t.approvals[p.approval_id] = replace(a, status=status)
            if event is E.APPROVAL_REJECTED:
                op = replace(op, detail="PERSON_SAID_NO")
        case E.DISPATCH_STARTED:
            if op.needs_person != (p.approval_id is not None):
                raise ReplayError("dispatch without the required approval")
            if p.approval_id is not None:
                a = t.approvals.get(p.approval_id)
                if (p.approval_id in t.used_approvals or a is None or a.status != "GRANTED"
                        or a.operation_id != op_id or a.fingerprint != op.fingerprint):
                    raise ReplayError("approval cannot be used")
                t.used_approvals[p.approval_id] = op_id
                t.approvals[p.approval_id] = replace(a, status="CONSUMED")
            op = replace(op, dispatch_status=DispatchStatus.MAY_HAVE_BEEN_SENT.value)
        case E.DRIVER_RETURNED:
            status = {"RESPONDED": DispatchStatus.RETURNED, "NOT_SENT": DispatchStatus.NOT_SENT,
                      "UNKNOWN": DispatchStatus.MAY_HAVE_BEEN_SENT}[p.outcome]
            op = replace(op, driver=p.model_dump(mode="json"), dispatch_status=status.value,
                         object_id=p.object_id)
        case E.ACTION_VERIFIED | E.ACTION_FAILED | E.ACTION_UNCERTAIN:
            if event is E.ACTION_VERIFIED and p.grade not in (Grade.A, Grade.B):
                raise ReplayError("VERIFIED needs grade A or B")
            op = replace(op, grade=p.grade.value, effect=p.effect, detail=p.detail,
                         observed=dict(p.observed), object_id=p.object_id or op.object_id)
            t.secret_sources.update(p.secret_sources)
        case E.ACTION_CANCELLED:
            op = replace(op, detail=p.reason + (":" + p.detail if p.detail else ""))
        case E.TASK_COMPLETED:
            open_ops = [o for o in t.operations.values() if o.state not in transitions.FINAL]
            if p.outcome == "COMPLETE" and (open_ops or t.refused):
                raise ReplayError("COMPLETE with unfinished or uncertain operations")
            t.status = p.outcome

    if op is not None:
        op = replace(op, state=new or op.state, last_seq=seq)
        t.operations[op.operation_id] = op
    t.last_seq = seq
    return op
