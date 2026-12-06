"""Compliance-sensitive phrase detection (pre-routing safety net)."""

from __future__ import annotations

COMPLIANCE_PHRASES: list[str] = [
    "death",
    "deceased",
    "bankruptcy",
    "bankrupt",
    "attorney",
    "lawyer",
    "legal counsel",
    "dispute",
    "not my debt",
    "identity theft",
    "cease and desist",
]


def detect_compliance_phrase(text: str) -> str | None:
    """Return the first compliance-sensitive phrase found in the utterance, if any."""
    text_lower = text.lower()
    for phrase in COMPLIANCE_PHRASES:
        if phrase in text_lower:
            return phrase
    return None
