"""
Reply guard: makes "success language" a structural constraint, not a prompt hope.

Invariant: a customer is only told that something was done (payment scheduled,
phone updated, transfer started) when this turn produced evidence of it:

  * an execution tool returned ``confirmed``, AND
  * that outcome was durably persisted before we speak.

Two mechanisms enforce it:

1. Terminal action outcomes (CONFIRMED / UNKNOWN / REJECTED) are *rendered by
   code* from the tool result. The model's wording is discarded.
2. For every other reply, sentences that claim a completed action are removed
   when no confirmed+persisted action backs them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Execution tools whose "confirmed" result justifies completion language.
EXECUTION_TOOLS = frozenset({"schedule_payment", "update_phone_number", "transfer_to_agent"})

_SUBJECT = (
    r"(?:payment|transaction|request|phone(?:\s+number)?|address|arrangement|"
    r"transfer|appointment|autopay|auto-pay|update|change)"
)
_DONE = (
    r"(?:scheduled|processed|submitted|completed|confirmed|made|updated|received|"
    r"approved|set\s+up|booked|successful(?:ly)?|went\s+through|taken\s+care\s+of)"
)

_FIRST_PERSON_DONE = r"(?:scheduled|processed|submitted|completed|updated|booked|set\s+up|charged)"

_CLAIM_PATTERNS: list[re.Pattern[str]] = [
    # "your payment has been scheduled", "the phone number was updated"
    re.compile(rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}\b(?:has|have|had|was|were|is|been|got)\b[^.!?\n]{{0,15}}\b{_DONE}\b", re.I),
    # "I've scheduled", "I have processed", "we've submitted"
    re.compile(rf"\b(?:i|we)(?:'ve|\s+have|\s+just|\s+went\s+ahead\s+and)?\s+(?:just\s+)?{_FIRST_PERSON_DONE}\b", re.I),
    re.compile(r"\bsuccessfully\b", re.I),
    re.compile(r"\bwent\s+through\b|^\s*done\b", re.I),
    re.compile(r"\bconfirmation\s+(?:number|code|id)\b", re.I),
    re.compile(r"\b(?:you(?:'re|\s+are)|we(?:'re|\s+are)|that(?:'s|\s+is)|it(?:'s|\s+is))\s+(?:all\s+set|done|good\s+to\s+go)\b", re.I),
    re.compile(r"\b(?:transferring|connecting)\s+you\b|\bhave\s+transferred\s+you\b", re.I),
]

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def contains_completion_claim(text: str) -> bool:
    """True if the text asserts that an action was completed."""
    return any(p.search(text) for p in _CLAIM_PATTERNS)


@dataclass(frozen=True)
class ActionEvidence:
    """What this turn can actually prove about executed actions."""

    # Latest execution tool outcome in this turn, if any: tool name + result status.
    tool: str | None = None
    status: str | None = None  # confirmed | unknown | rejected | invalid_request | retryable_failure
    confirmation_id: str | None = None
    persisted: bool = False  # outcome durably stored before we speak

    @property
    def completion_proven(self) -> bool:
        return self.status == "confirmed" and self.persisted


def evidence_from_tool_calls(
    tool_calls: list[dict[str, Any]],
    action_result: dict[str, Any] | None,
    persisted: bool,
) -> ActionEvidence:
    """Derive evidence from the actual tool calls, regardless of which route made them."""
    executed = [tc for tc in tool_calls if tc.get("tool") in EXECUTION_TOOLS]
    if not executed:
        return ActionEvidence(persisted=persisted)
    last = executed[-1]
    confirmation_id = (action_result or {}).get("confirmation_id")
    return ActionEvidence(
        tool=last["tool"],
        status=last.get("status"),
        confirmation_id=confirmation_id,
        persisted=persisted,
    )


# ── Code-rendered outcomes ───────────────────────────────────────────────────

PENDING_REPLY = (
    "We've submitted your request but haven't received confirmation yet, so it's "
    "pending. Please don't submit it again; we'll confirm once we have a result."
)
REJECTED_REPLY = "We weren't able to complete that request."
NOTHING_DONE_REPLY = "I haven't made any changes to your account yet."


def render_outcome(evidence: ActionEvidence) -> str | None:
    """Return a code-rendered reply for a terminal execution outcome, else None."""
    if evidence.tool is None or evidence.tool == "transfer_to_agent":
        return None
    if evidence.status == "confirmed":
        if not evidence.persisted:
            # Provider says yes but we have no durable record: do not claim success.
            return PENDING_REPLY
        if evidence.tool == "schedule_payment":
            suffix = f" Confirmation number: {evidence.confirmation_id}." if evidence.confirmation_id else ""
            return f"Your payment has been scheduled.{suffix}"
        if evidence.tool == "update_phone_number":
            return "Your phone number has been updated."
        return "That request is complete."
    if evidence.status == "unknown":
        return PENDING_REPLY
    if evidence.status in ("rejected", "invalid_request", "retryable_failure"):
        return REJECTED_REPLY
    return None


def strip_unbacked_claims(text: str) -> tuple[str, bool]:
    """Drop sentences that claim completion. Returns (text, changed)."""
    if not text or not contains_completion_claim(text):
        return text, False
    kept = [s for s in _SENTENCE_SPLIT.split(text) if s and not contains_completion_claim(s)]
    cleaned = " ".join(kept).strip()
    return (cleaned or NOTHING_DONE_REPLY), True


@dataclass(frozen=True)
class GuardResult:
    reply: str
    rewritten: bool
    reason: str | None = None


def guard_reply(reply: str, evidence: ActionEvidence) -> GuardResult:
    """Apply the invariant to a model/deterministic reply."""
    rendered = render_outcome(evidence)
    if rendered is not None:
        return GuardResult(rendered, rewritten=rendered != reply, reason=f"rendered_{evidence.status}")

    # Transfer claims are backed only by a confirmed transfer tool call.
    if evidence.tool == "transfer_to_agent" and evidence.status == "confirmed":
        return GuardResult(reply, rewritten=False)

    if evidence.completion_proven:
        return GuardResult(reply, rewritten=False)

    cleaned, changed = strip_unbacked_claims(reply)
    return GuardResult(cleaned, rewritten=changed, reason="unbacked_completion_claim" if changed else None)
