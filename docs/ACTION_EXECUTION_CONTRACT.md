# Action execution contract

Owner of: the action model, states, transitions, fingerprint and duplicate rules. Other documents refer here and do not restate them.

Status: design, awaiting approval. Nothing here is implemented.

## 1. Who fills in what

The agent sends a **proposal**. The core adds a **harness record**. The agent can read the record but cannot write any field in it. A proposal containing a harness field is rejected, not ignored.

| Proposed by the agent | Added by the harness |
| --- | --- |
| `task_id`, `operation_id`, `tool`, `arguments`, `target_app`, `reason`, `expected_effect`, `data_labels`, `preconditions`, `deadline` | `assigned_risk`, `selected_execution_route`, `approval_status`, `action_fingerprint`, `dispatch_status`, `execution_result`, `verification_result`, `evidence_grade`, plus `effect_key`, `state`, `tool_schema_version`, `policy_version` |

`operation_id` is a UUID that the agent suggests. The core rejects one it has seen before. Duplicate protection never relies on it alone, because an agent could simply propose the same work again under a new ID. That is what `effect_key` is for (section 5).

## 2. Typed models

```python
from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Sensitivity(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    PERSONAL = "PERSONAL"
    SECRET = "SECRET"
    UNKNOWN = "UNKNOWN"          # treated as SECRET everywhere


class Origin(StrEnum):
    USER = "USER"
    APP = "APP"
    WEB = "WEB"
    EMAIL = "EMAIL"
    FILE = "FILE"
    MCP = "MCP"
    MODEL = "MODEL"


class DataLabel(Strict):
    path: str                     # JSON pointer into arguments
    sensitivity: Sensitivity
    origin: Origin


class TargetApp(Strict):
    app_id: str                   # key in the capability registry
    object_type: str
    object_id: str | None         # None only for a create


class ExpectedEffect(Strict):
    kind: Annotated[str, Field(pattern="^(READ|CREATE|UPDATE|DELETE|SEND)$")]
    values: dict[str, JsonValue]  # values the read-back must find


class Precondition(Strict):
    check: str                    # name of a registered check, never an expression
    expected: JsonValue


class ActionProposal(Strict):
    task_id: UUID
    operation_id: UUID
    tool: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")]
    arguments: dict[str, JsonValue]
    target_app: TargetApp
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    expected_effect: ExpectedEffect
    data_labels: tuple[DataLabel, ...]
    preconditions: tuple[Precondition, ...]
    deadline: AwareDatetime

    @model_validator(mode="after")
    def no_floats(self):
        def walk(v):
            if isinstance(v, float):
                raise ValueError("send decimals as strings")
            if isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, (list, tuple)):
                for x in v:
                    walk(x)
        walk(self.arguments)
        walk(self.expected_effect.values)
        for p in self.preconditions:
            walk(p.expected)
        return self


class Risk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Route(StrEnum):
    API = "API"
    BROWSER_DOM = "BROWSER_DOM"
    UI_AUTOMATION = "UI_AUTOMATION"
    VISION = "VISION"
    COORDINATES = "COORDINATES"


class ApprovalStatus(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    GRANTED = "GRANTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CONSUMED = "CONSUMED"


class DispatchStatus(StrEnum):
    NOT_SENT = "NOT_SENT"
    MAY_HAVE_BEEN_SENT = "MAY_HAVE_BEEN_SENT"
    RETURNED = "RETURNED"


class Grade(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class State(StrEnum):
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    DENIED = "DENIED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    INTENT_COMMITTED = "INTENT_COMMITTED"
    DISPATCH_STARTED = "DISPATCH_STARTED"
    DRIVER_RETURNED = "DRIVER_RETURNED"
    VERIFICATION_PENDING = "VERIFICATION_PENDING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    CANCELLED = "CANCELLED"


class ExecutionResult(Strict):
    driver: str
    reported_success: bool | None   # what the tool claims; never proof
    detail_code: str
    returned_at: AwareDatetime | None


class VerificationResult(Strict):
    verifier: str
    read_route: Route
    observed: dict[str, JsonValue]  # masked or digested values
    mismatches: tuple[str, ...]
    observed_at: AwareDatetime


class HarnessRecord(Strict):
    operation_id: UUID
    state: State
    effect_key: str
    tool_schema_version: str
    policy_version: str
    assigned_risk: Risk | None
    selected_execution_route: Route | None
    approval_status: ApprovalStatus | None
    action_fingerprint: str | None
    dispatch_status: DispatchStatus
    execution_result: ExecutionResult | None
    verification_result: VerificationResult | None
    evidence_grade: Grade | None

    @model_validator(mode="after")
    def verified_needs_evidence(self):
        if self.state is State.VERIFIED and self.evidence_grade not in (Grade.A, Grade.B):
            raise ValueError("VERIFIED needs grade A or B")
        return self
```

Each tool also has its own strict argument model, which is checked after this one. A tool's `arguments` are never validated only as a dictionary.

## 3. States and allowed transitions

| From | To | When |
| --- | --- | --- |
| PROPOSED | VALIDATED | Schema, arguments and target identity pass |
| PROPOSED | DENIED | Any of those checks fails |
| PROPOSED | CANCELLED | Stop, the deadline passes, or a restart found it here |
| VALIDATED | APPROVED | Policy allows it with no human approval |
| VALIDATED | AWAITING_APPROVAL | Policy requires a person |
| VALIDATED | DENIED | Policy refuses |
| VALIDATED | CANCELLED | Stop, or the deadline passes |
| AWAITING_APPROVAL | APPROVED | The person approves this fingerprint |
| AWAITING_APPROVAL | DENIED | The person rejects it |
| AWAITING_APPROVAL | CANCELLED | Stop, deadline, or a detail changed |
| APPROVED | INTENT_COMMITTED | The intention is saved |
| APPROVED | AWAITING_APPROVAL | The approval expired or DeskPilot restarted, and the action is unchanged |
| APPROVED | CANCELLED | Stop, deadline, or a detail changed |
| INTENT_COMMITTED | DISPATCH_STARTED | Final recheck passes, saved in the same transaction |
| INTENT_COMMITTED | CANCELLED | Final recheck fails, Stop, or a restart found it here |
| DISPATCH_STARTED | DRIVER_RETURNED | The driver answers |
| DISPATCH_STARTED | VERIFICATION_PENDING | Timeout, crash, or the worker was ended |
| DRIVER_RETURNED | VERIFICATION_PENDING | Always, whatever the driver claimed |
| VERIFICATION_PENDING | VERIFIED | Grade A or B, and every expected value matches |
| VERIFICATION_PENDING | FAILED | Authoritative evidence shows the expected effect is absent or wrong |
| VERIFICATION_PENDING | UNCERTAIN | Anything else |
| UNCERTAIN | VERIFICATION_PENDING | A new reconciliation read starts |

DENIED, CANCELLED, VERIFIED and FAILED are final. UNCERTAIN is a resting state that only new evidence can change.

Rules that follow from the table:

- Any pair not listed is rejected, saved as a security event, and leaves the state unchanged. PROPOSED can never reach VERIFIED directly.
- **CANCELLED means it was certainly not sent.** After DISPATCH_STARTED, Stop leads to verification, never to CANCELLED.
- If an action's details change, it is cancelled and proposed again as a new operation. An operation is never edited.
- A person may close an UNCERTAIN operation after checking for themselves. That is saved as `UNCERTAIN_ACKNOWLEDGED`. The state stays UNCERTAIN, because a person's word is not system evidence.

```mermaid
stateDiagram-v2
    [*] --> PROPOSED
    PROPOSED --> VALIDATED
    PROPOSED --> DENIED
    PROPOSED --> CANCELLED
    VALIDATED --> APPROVED
    VALIDATED --> AWAITING_APPROVAL
    VALIDATED --> DENIED
    VALIDATED --> CANCELLED
    AWAITING_APPROVAL --> APPROVED
    AWAITING_APPROVAL --> DENIED
    AWAITING_APPROVAL --> CANCELLED
    APPROVED --> INTENT_COMMITTED
    APPROVED --> AWAITING_APPROVAL
    APPROVED --> CANCELLED
    INTENT_COMMITTED --> DISPATCH_STARTED
    INTENT_COMMITTED --> CANCELLED
    DISPATCH_STARTED --> DRIVER_RETURNED
    DISPATCH_STARTED --> VERIFICATION_PENDING
    DRIVER_RETURNED --> VERIFICATION_PENDING
    VERIFICATION_PENDING --> VERIFIED
    VERIFICATION_PENDING --> FAILED
    VERIFICATION_PENDING --> UNCERTAIN
    UNCERTAIN --> VERIFICATION_PENDING
    DENIED --> [*]
    CANCELLED --> [*]
    VERIFIED --> [*]
    FAILED --> [*]
```

## 4. Approval fingerprint

The fingerprint is an HMAC-SHA-256 over canonical JSON (RFC 8785), with the prefix `deskpilot/action/v1`. It uses a key created at installation. A plain hash would let someone who reads the database guess short values such as a phone number.

It covers: tool identity, canonical arguments, target application, target object identity, expected effect, execution route, preconditions, tool schema version, policy version, task ID, operation ID and deadline.

- RFC 8785 stores numbers as double-precision floats. Decimals and money are therefore strings, and floats are refused.
- RFC 8785 does not normalise Unicode. DeskPilot does not either. The approval view marks invisible, right-to-left and mixed-script characters, so two values that look alike are not mistaken for each other.

An approval is:

| Property | Rule |
| --- | --- |
| Single use | A consumed approval is a row with a unique key. A second use fails in the database, not only in code |
| Time limited | 2 minutes by default, 10 at most. A proposed value, to be adjusted after use |
| Bound to one operation | The operation ID is part of the fingerprint |
| Bound to one launch | A restart cancels all open approvals. This also avoids trusting a clock across a reboot |
| Given by a person | Only the desktop shell's channel can carry it. The agent's channel has no approval message |

Immediately before dispatch, the core rebuilds the fingerprint from the stored action, compares it, rechecks the preconditions against the live application, checks the Stop number, and saves DISPATCH_STARTED together with the used approval. If anything differs, nothing is sent and a new approval is requested.

A small gap remains between the last check and the application acting. It closes completely only where the target supports conditional writes, such as “update only if version is 7”.

A refused proposal never becomes an operation. It is recorded as PROPOSAL_REFUSED.

The final recheck also searches for the record again. If it already exists, the action is cancelled with ALREADY_EXISTS and nothing is sent.

In Phase 1 a detail that changed after approval cancels the action, and the agent must propose again. Only an expiry or a restart asks for approval of the same action again.

A question that nobody answers in time is asked again by itself, with a new approval number and the same fingerprint. The old number can no longer be used. The task waits, it does not end. A question lives 120 seconds. A website part that the person does themselves (`web.your_turn`) gets 600 seconds. If the proposal's own deadline passes while it waits, a later yes sends nothing, and the action is cancelled with DEADLINE.

The approval view shows: the application, the exact record, every value to be written, the current value beside the new one for an update, the number of records affected, whether it can be undone, and where any untrusted value came from.

## 5. Duplicate protection

### Terms

| Term | Meaning |
| --- | --- |
| At-most-once dispatch | DeskPilot sends one operation to the driver no more than once. Guaranteed by saving DISPATCH_STARTED first, within the limits in EVENT_LOG_AND_RECOVERY.md section 5 |
| Idempotent external operation | The target itself ignores a repeat that carries the same key |
| Reconciled operation | The outcome was unknown, and an authoritative read settled it |
| Uncertain external outcome | No available read can settle it |

DeskPilot does **not** claim exactly-once execution. No client can, unless the target takes part.

### Effect key

The core computes `effect_key` from fields that the tool declares as its identity. For `crm.create_customer` that is the application and the normalised email. A tool also declares its scope: GLOBAL (a customer should exist once) or TASK (two tasks may each create a similar reminder).

The database allows one open, verified or uncertain create per effect key. A second proposal for the same effect is refused, even with a new operation ID. The one exception is a record that was deleted later: if a fresh authoritative read shows it is absent, a person can approve a new generation of the same effect key.

The idempotency key sent to a target is derived from the effect key, so a retry carries the same key.

### Where the guarantee holds

| Target | Guarantee |
| --- | --- |
| Accepts idempotency keys | No duplicate, within the time the target remembers keys |
| Has a unique constraint on the identity fields | No duplicate for those fields |
| Can be searched reliably, but has neither | DeskPilot does not repeat an effect it can see. A late save by the target, or another user, can still create a duplicate |
| Cannot be searched reliably | None. The outcome is UNCERTAIN and a person decides |

### Timeout after a create

1. Mark the dispatch MAY_HAVE_BEEN_SENT, and end the worker if it is still running.
2. Read the target through the tool's verification route.
3. Found with matching values: VERIFIED. Found with wrong values: FAILED with `effect=WRONG_VALUES`. The next step is a correction, never another create. Found more than once: FAILED with `effect=DUPLICATED`, and a person decides.
4. Not found: read again until the tool's declared `settle_time` has passed. A single “not found” straight after a timeout is not proof, because the target may still be saving.
5. Still absent, from an authoritative source with a known settle time: FAILED with `effect=ABSENT`. A new operation may then be proposed.
6. No declared settle time, or no authoritative source: UNCERTAIN.

The same steps run after a restart.

### Retry limits

| Situation | Automatic retry |
| --- | --- |
| Proven not sent | Up to 3, with backoff, as new operations |
| Read operation | Up to 3 |
| FAILED with `effect=ABSENT`, and the target accepts idempotency keys | 1, with the same idempotency key |
| FAILED with `effect=ABSENT`, no idempotency key | 0. A person is asked |
| UNCERTAIN | 0 |
| High risk, any case | 0. A new approval is needed |

## 6. Tool declaration

A tool cannot be registered unless it declares: name and version, argument model, effect kind, identity fields and scope, base risk, routes, verification method for each route, best achievable grade, idempotency support, settle time, timeout, whether it can be undone, and what happens when verification is unavailable. It may also declare what it never does, whoever asks (`refuse`). That is answered with DENIED before a person is asked. VERIFICATION_AND_EVIDENCE.md lists these for the Phase 1 tools.
