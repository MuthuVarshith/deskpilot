"""Risk and permission. Nothing from the agent, a page or an MCP server can lower a result."""

from dataclasses import dataclass, field

from ..contract.models import Risk

POLICY_VERSION = "1"
MANY_RECORDS = 10


@dataclass(frozen=True)
class Facts:
    base_risk: Risk
    kind: str
    records: int = 1
    untrusted_destination: bool = False
    weak_route: bool = False
    no_route: bool = False
    search_unreliable: bool = False
    earlier_failures: int = 0
    earlier_sent: bool = False
    target_accepts_keys: bool = False
    recreate: bool = False
    ask_all_writes: bool = False
    cautions: tuple[str, ...] = ()               # from the tool, about what is on the screen


@dataclass(frozen=True)
class Decision:
    decision: str
    risk: Risk
    reasons: tuple[str, ...] = field(default=())


def evaluate(f: Facts) -> Decision:
    reasons: list[str] = []
    risk = f.base_risk
    if f.kind in ("SEND", "DELETE"):
        risk = Risk.HIGH
    if f.untrusted_destination and f.kind == "SEND":
        risk = Risk.HIGH
        reasons.append("UNTRUSTED_DESTINATION")
    if f.records > MANY_RECORDS and f.kind != "READ":
        risk = Risk.HIGH
        reasons.append("MANY_RECORDS")
    if f.no_route:
        return Decision("DENY", risk, (*reasons, "NO_VERIFIABLE_ROUTE"))
    if f.kind == "READ":
        if f.earlier_failures >= 3:
            return Decision("DENY", risk, (*reasons, "RETRY_LIMIT"))
        return Decision("ALLOW", risk, tuple(reasons))
    if f.cautions:
        risk = Risk.HIGH
        reasons += f.cautions
    ask = risk is Risk.HIGH
    if f.weak_route:
        ask = True
        reasons.append("RESULT_CANNOT_BE_PROVEN")
    if f.search_unreliable and f.kind == "CREATE":
        ask = True
        reasons.append("DUPLICATE_CANNOT_BE_RULED_OUT")
    if f.recreate:
        ask = True
        reasons.append("CREATED_BEFORE_AND_REMOVED")
    if f.earlier_failures:
        limit = 3 if not f.earlier_sent else 1 if f.target_accepts_keys else 0
        if f.earlier_failures > limit:
            ask = True
            reasons.append("RETRY_LIMIT")
    if f.ask_all_writes:
        ask = True
    return Decision("ASK" if ask else "ALLOW", risk, tuple(reasons))
