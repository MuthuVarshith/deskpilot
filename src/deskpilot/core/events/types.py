"""Event types and their payload models. Mirrors docs/EVENT_LOG_AND_RECOVERY.md section 3."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import JsonValue

from ..contract.models import Grade, Risk, Route, State, Strict


class E(StrEnum):
    TASK_CREATED = "TASK_CREATED"
    WORDS_ADDED = "WORDS_ADDED"
    PROPOSAL_REFUSED = "PROPOSAL_REFUSED"
    ACTION_PROPOSED = "ACTION_PROPOSED"
    ACTION_VALIDATED = "ACTION_VALIDATED"
    POLICY_EVALUATED = "POLICY_EVALUATED"
    APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
    APPROVAL_GRANTED = "APPROVAL_GRANTED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    ACTION_INTENT_COMMITTED = "ACTION_INTENT_COMMITTED"
    DISPATCH_STARTED = "DISPATCH_STARTED"
    DRIVER_RETURNED = "DRIVER_RETURNED"
    VERIFICATION_STARTED = "VERIFICATION_STARTED"
    ACTION_VERIFIED = "ACTION_VERIFIED"
    ACTION_FAILED = "ACTION_FAILED"
    ACTION_UNCERTAIN = "ACTION_UNCERTAIN"
    ACTION_CANCELLED = "ACTION_CANCELLED"
    UNCERTAIN_ACKNOWLEDGED = "UNCERTAIN_ACKNOWLEDGED"
    STOP_REQUESTED = "STOP_REQUESTED"
    STOP_ACKNOWLEDGED = "STOP_ACKNOWLEDGED"
    STOP_CLEARED = "STOP_CLEARED"
    WORKER_TERMINATED = "WORKER_TERMINATED"
    LEASE_CHANGED = "LEASE_CHANGED"
    MODEL_REQUEST_SENT = "MODEL_REQUEST_SENT"
    MODEL_REQUEST_BLOCKED = "MODEL_REQUEST_BLOCKED"
    SECURITY_VIOLATION = "SECURITY_VIOLATION"
    RECOVERY_STARTED = "RECOVERY_STARTED"
    RECOVERY_COMPLETED = "RECOVERY_COMPLETED"
    TASK_COMPLETED = "TASK_COMPLETED"


class TaskCreated(Strict):
    request_ref: str
    limits: dict[str, int]
    saved_id: str | None = None         # the saved task it came from


class WordsAdded(Strict):
    words_ref: str                      # what the person said while the task was running


class ProposalRefused(Strict):
    reason: Literal["SCHEMA", "DUPLICATE_OPERATION_ID", "DUPLICATE_EFFECT", "LIMIT", "STOPPED"]
    existing_operation_id: str | None = None
    detail: str = ""
    tool: str = "unknown"               # a registered name, never text from the agent


class ActionProposed(Strict):
    proposal: dict[str, JsonValue]      # personal values replaced by references
    effect_kind: str
    effect_key: str
    effect_generation: int
    tool_schema_version: str


class ActionValidated(Strict):
    ok: bool
    failed_checks: tuple[str, ...] = ()


class PolicyEvaluated(Strict):
    decision: Literal["ALLOW", "ASK", "DENY"]
    risk: Risk
    route: Route | None
    policy_version: str
    fingerprint: str | None
    reasons: tuple[str, ...] = ()


class ApprovalRequested(Strict):
    approval_id: str
    fingerprint: str
    expires_at: str


class ApprovalRef(Strict):
    approval_id: str
    fingerprint: str | None = None


class IntentCommitted(Strict):
    effect_key: str
    idempotency_key: str


class DispatchStarted(Strict):
    worker: str
    stop_number: int
    approval_id: str | None


class DriverReturned(Strict):
    driver: str
    outcome: Literal["RESPONDED", "NOT_SENT", "UNKNOWN"]
    reported_success: bool | None
    detail_code: str
    object_id: str | None = None


class VerificationStarted(Strict):
    mode: Literal["INITIAL", "RECONCILE"]
    read_route: Route
    reason: str = ""


class Outcome(Strict):
    grade: Grade
    verifier: str
    observed: dict[str, JsonValue] = {}
    mismatches: tuple[str, ...] = ()
    effect: Literal["PRESENT", "ABSENT", "WRONG_VALUES", "DUPLICATED", "UNKNOWN"]
    detail: str = ""
    object_id: str | None = None
    secret_sources: dict[str, JsonValue] = {}


class Cancelled(Strict):
    reason: Literal["STOP", "DEADLINE", "CHANGED", "RESTART"]
    detail: str = ""


class Note(Strict):
    detail: dict[str, JsonValue] = {}


class TaskCompleted(Strict):
    outcome: Literal["COMPLETE", "PARTIAL", "FAILED", "BLOCKED", "UNCERTAIN"]
    counts: dict[str, int]


PAYLOADS: dict[E, type[Strict]] = {
    E.TASK_CREATED: TaskCreated,
    E.WORDS_ADDED: WordsAdded,
    E.PROPOSAL_REFUSED: ProposalRefused,
    E.ACTION_PROPOSED: ActionProposed,
    E.ACTION_VALIDATED: ActionValidated,
    E.POLICY_EVALUATED: PolicyEvaluated,
    E.APPROVAL_REQUESTED: ApprovalRequested,
    E.APPROVAL_GRANTED: ApprovalRef,
    E.APPROVAL_REJECTED: ApprovalRef,
    E.APPROVAL_EXPIRED: ApprovalRef,
    E.ACTION_INTENT_COMMITTED: IntentCommitted,
    E.DISPATCH_STARTED: DispatchStarted,
    E.DRIVER_RETURNED: DriverReturned,
    E.VERIFICATION_STARTED: VerificationStarted,
    E.ACTION_VERIFIED: Outcome,
    E.ACTION_FAILED: Outcome,
    E.ACTION_UNCERTAIN: Outcome,
    E.ACTION_CANCELLED: Cancelled,
    E.TASK_COMPLETED: TaskCompleted,
}
for _e in E:
    PAYLOADS.setdefault(_e, Note)

SCHEMA_VERSION = 1


def target_state(event: E, payload: Strict) -> State | None:
    """Which state this event moves its operation to, or None for a plain record."""
    match event:
        case E.ACTION_PROPOSED:
            return State.PROPOSED
        case E.ACTION_VALIDATED:
            return State.VALIDATED if payload.ok else State.DENIED
        case E.POLICY_EVALUATED:
            return {"ALLOW": State.APPROVED, "DENY": State.DENIED, "ASK": None}[payload.decision]
        case E.APPROVAL_REQUESTED:
            return State.AWAITING_APPROVAL
        case E.APPROVAL_GRANTED:
            return State.APPROVED
        case E.APPROVAL_REJECTED:
            return State.DENIED
        case E.ACTION_INTENT_COMMITTED:
            return State.INTENT_COMMITTED
        case E.DISPATCH_STARTED:
            return State.DISPATCH_STARTED
        case E.DRIVER_RETURNED:
            return State.DRIVER_RETURNED
        case E.VERIFICATION_STARTED:
            return State.VERIFICATION_PENDING
        case E.ACTION_VERIFIED:
            return State.VERIFIED
        case E.ACTION_FAILED:
            return State.FAILED
        case E.ACTION_UNCERTAIN:
            return State.UNCERTAIN
        case E.ACTION_CANCELLED:
            return State.CANCELLED
    return None


def parse(event: E, version: int, payload: dict[str, Any] | str) -> Strict:
    if version != SCHEMA_VERSION:
        raise ValueError(f"unknown schema version {version} for {event}")
    model = PAYLOADS[event]
    if isinstance(payload, str):
        return model.model_validate_json(payload)
    return model.model_validate(payload)
