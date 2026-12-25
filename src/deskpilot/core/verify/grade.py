"""Fixed-code grading. Mirrors docs/VERIFICATION_AND_EVIDENCE.md. The driver's claim is not an input."""

from dataclasses import dataclass, field
from typing import Any

from ..contract.models import Grade


@dataclass(frozen=True)
class Finding:
    """What an independent read saw.

    authoritative: the source owns the data.
    complete: the source would have shown every matching record, so absence means absence.
    """
    available: bool
    records: list[dict[str, Any]] = field(default_factory=list)
    authoritative: bool = True
    complete: bool = True
    detail: str = ""


@dataclass(frozen=True)
class Verdict:
    state: str                       # VERIFIED, FAILED or UNCERTAIN
    grade: Grade
    effect: str
    mismatches: tuple[str, ...] = ()
    detail: str = ""
    object_id: str | None = None

    @property
    def settled(self) -> bool:
        return self.state == "VERIFIED"


def grade(expected: dict[str, Any], f: Finding, settle_known: bool) -> Verdict:
    if not f.available:
        return Verdict("UNCERTAIN", Grade.D, "UNKNOWN", detail=f.detail or "READ_UNAVAILABLE")
    if not f.records:
        if f.authoritative and f.complete and settle_known:
            return Verdict("FAILED", Grade.D, "ABSENT", detail=f.detail or "NOT_FOUND")
        return Verdict("UNCERTAIN", Grade.D, "UNKNOWN", detail=f.detail or "ABSENCE_NOT_PROVEN")
    if len(f.records) > 1:
        return Verdict("FAILED" if f.authoritative else "UNCERTAIN", Grade.D, "DUPLICATED",
                       detail=f"{len(f.records)}_RECORDS")
    r = f.records[0]
    wrong = tuple(k for k, v in expected.items() if k not in r or r[k] != v)
    oid = str(r["id"]) if r.get("id") is not None else None
    if wrong:
        if f.authoritative and f.complete:
            return Verdict("FAILED", Grade.D, "WRONG_VALUES", wrong, f.detail, oid)
        return Verdict("UNCERTAIN", Grade.D, "UNKNOWN", wrong, f.detail, oid)
    if not f.complete:
        # The record is there, but a second copy cannot be ruled out.
        return Verdict("UNCERTAIN", Grade.C, "UNKNOWN", detail="UNIQUENESS_NOT_PROVEN",
                       object_id=oid)
    return Verdict("VERIFIED", Grade.A if f.authoritative else Grade.B, "PRESENT",
                   detail=f.detail, object_id=oid)
