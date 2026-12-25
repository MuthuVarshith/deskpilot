"""The only allowed state changes. Mirrors docs/ACTION_EXECUTION_CONTRACT.md section 3."""

from .models import State as S

ALLOWED: frozenset[tuple[S, S]] = frozenset({
    (S.PROPOSED, S.VALIDATED), (S.PROPOSED, S.DENIED), (S.PROPOSED, S.CANCELLED),
    (S.VALIDATED, S.APPROVED), (S.VALIDATED, S.AWAITING_APPROVAL),
    (S.VALIDATED, S.DENIED), (S.VALIDATED, S.CANCELLED),
    (S.AWAITING_APPROVAL, S.APPROVED), (S.AWAITING_APPROVAL, S.DENIED),
    (S.AWAITING_APPROVAL, S.CANCELLED),
    (S.APPROVED, S.INTENT_COMMITTED), (S.APPROVED, S.AWAITING_APPROVAL),
    (S.APPROVED, S.CANCELLED),
    (S.INTENT_COMMITTED, S.DISPATCH_STARTED), (S.INTENT_COMMITTED, S.CANCELLED),
    (S.DISPATCH_STARTED, S.DRIVER_RETURNED), (S.DISPATCH_STARTED, S.VERIFICATION_PENDING),
    (S.DRIVER_RETURNED, S.VERIFICATION_PENDING),
    (S.VERIFICATION_PENDING, S.VERIFIED), (S.VERIFICATION_PENDING, S.FAILED),
    (S.VERIFICATION_PENDING, S.UNCERTAIN),
    (S.UNCERTAIN, S.VERIFICATION_PENDING),
})

FINAL = frozenset({S.DENIED, S.CANCELLED, S.VERIFIED, S.FAILED})
MAY_HAVE_BEEN_SENT = frozenset({
    S.DISPATCH_STARTED, S.DRIVER_RETURNED, S.VERIFICATION_PENDING, S.UNCERTAIN,
})


class InvalidTransition(Exception):
    def __init__(self, old: S | None, new: S):
        super().__init__(f"{old} -> {new} is not allowed")
        self.old, self.new = old, new


def check(old: S | None, new: S) -> None:
    if old is None:
        if new is not S.PROPOSED:
            raise InvalidTransition(old, new)
    elif (old, new) not in ALLOWED:
        raise InvalidTransition(old, new)
