"""Canonical fingerprints, effect keys and digests (keyed with the installation key)."""

import hashlib
import hmac
import unicodedata
from typing import Any

import rfc8785

from .models import ActionProposal, Route

DOMAIN = b"deskpilot/action/v1\x00"


def _mac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def canonical(value: Any) -> bytes:
    return rfc8785.dumps(value)


def digest(key: bytes, value: Any) -> str:
    return _mac(key, b"deskpilot/value/v1\x00", canonical(value))


def action_fingerprint(key: bytes, p: ActionProposal, route: Route,
                       tool_schema_version: str, policy_version: str) -> str:
    body = {
        "tool": p.tool,
        "arguments": p.arguments,
        "target_app": p.target_app.app_id,
        "target_object": {"type": p.target_app.object_type, "id": p.target_app.object_id},
        "expected_effect": {"kind": p.expected_effect.kind, "values": p.expected_effect.values},
        "route": route.value,
        "preconditions": [{"check": c.check, "expected": c.expected} for c in p.preconditions],
        "tool_schema_version": tool_schema_version,
        "policy_version": policy_version,
        "task_id": str(p.task_id),
        "operation_id": str(p.operation_id),
        "deadline": p.deadline.isoformat(),
    }
    return _mac(key, DOMAIN, canonical(body))


def normalise_identity(value: Any) -> Any:
    """Identity fields only. Arguments themselves are never normalised."""
    if isinstance(value, str):
        return unicodedata.normalize("NFKC", value).strip().casefold()
    return value


def effect_key(key: bytes, app_id: str, kind: str, object_type: str,
               identity: dict[str, Any], task_scope: str | None) -> str:
    body = {
        "app": app_id, "kind": kind, "object": object_type,
        "identity": {k: normalise_identity(v) for k, v in identity.items()},
        "task": task_scope,
    }
    return _mac(key, b"deskpilot/effect/v1\x00", canonical(body))


def idempotency_key(key: bytes, effect: str, generation: int) -> str:
    return _mac(key, b"deskpilot/idem/v1\x00", f"{effect}:{generation}".encode())
