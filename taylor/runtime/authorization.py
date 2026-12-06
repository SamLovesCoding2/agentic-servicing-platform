"""Versioned authorization artifacts.

An artifact binds actor + amount + date + method + disclosures. If any bound
field changes, the artifact no longer matches and must be re-obtained.

NOTE: the live runtime does not yet capture customer consent, so nothing calls
`build_authorization_artifact` outside tests. Execution tools stay hidden from
the model until a consent flow supplies an artifact and sets action_status to
AUTHORIZED. That is intentional: payments are unreachable, not faked.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from taylor.core.state import AuthLevel


def build_authorization_artifact(
    *,
    customer_id: str,
    auth_level: AuthLevel | str,
    action_intent: dict[str, Any],
    method_token: str | None = None,
) -> dict[str, Any] | None:
    """Build a consent artifact, or None if the actor lacks step-up auth."""
    level = AuthLevel(auth_level) if isinstance(auth_level, str) else auth_level
    if level != AuthLevel.STEP_UP:
        return None
    return {
        "artifact_id": f"auth_{uuid4().hex[:12]}",
        "customer_id": customer_id,
        "action_type": action_intent.get("type", "schedule_payment"),
        "actor": {"customer_id": customer_id, "auth_level": level.value},
        "bound_values": {
            "amount": action_intent.get("amount"),
            "date": action_intent.get("date"),
            "method_token": method_token or action_intent.get("method_token"),
        },
        "disclosures": {
            "amount_disclosed": True,
            "date_disclosed": True,
            "method_disclosed": True,
            "no_guarantee_claim": True,
        },
        "version": 1,
        "is_valid": True,
        "created_at": datetime.now(UTC).isoformat(),
    }


def artifact_matches(artifact: dict[str, Any] | None, action_intent: dict[str, Any]) -> bool:
    """True only if the artifact is valid and every bound value still matches."""
    if not artifact or not artifact.get("is_valid", False):
        return False
    bound = artifact.get("bound_values", {})
    return all(bound.get(k) == action_intent.get(k) for k in ("amount", "date", "method_token"))
