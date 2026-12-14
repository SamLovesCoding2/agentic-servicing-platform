"""Backward-compatible phrase detection, now backed by the rule classifier.

Prefer `taylor.compliance.classifier` for new code: it returns categories
instead of a single matched phrase.
"""

from __future__ import annotations

from taylor.compliance.classifier import RuleComplianceClassifier

_RULES = RuleComplianceClassifier()


def detect_compliance_phrase(text: str) -> str | None:
    """Return the first matching compliance category for the utterance, if any."""
    verdict = _RULES.classify(text)
    return verdict.categories[0] if verdict.escalate else None
