"""Typed action contract. Mirrors docs/ACTION_EXECUTION_CONTRACT.md section 2."""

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
