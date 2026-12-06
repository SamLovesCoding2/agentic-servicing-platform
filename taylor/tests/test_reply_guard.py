"""Tests for the reply guard and persist-before-success ordering in the coordinator."""

from __future__ import annotations

from typing import Any

import pytest

from taylor.core.reply_guard import (
    ActionEvidence,
    contains_completion_claim,
    evidence_from_tool_calls,
    guard_reply,
)
from taylor.llm.client import LLMClient
from taylor.runtime.turn_coordinator import TurnCoordinator
from taylor.tools.envelope import ToolResult
from taylor.tools.registry import ToolRegistry

CLAIMS = [
    "Your payment has been scheduled for Friday.",
    "I've scheduled your payment.",
    "We have processed the payment of $300.",
    "Your phone number was updated successfully.",
    "Confirmation number: ABC123.",
    "You're all set!",
    "Done! That went through.",
]
NON_CLAIMS = [
    "Your balance is $1,250.00.",
    "A payment plan of $300 per month would be valid. Would you like to proceed?",
    "I received your question about due dates.",
    "Payments are typically scheduled within one business day.",
    "Let me transfer you to a specialist.",
]


@pytest.mark.parametrize("text", CLAIMS)
def test_claims_detected(text):
    assert contains_completion_claim(text), text


@pytest.mark.parametrize("text", NON_CLAIMS)
def test_non_claims_not_flagged(text):
    assert not contains_completion_claim(text), text


class TestGuardReply:
    def test_unbacked_claim_is_stripped(self):
        out = guard_reply(
            "Your balance is $500. Your payment has been scheduled.", ActionEvidence()
        )
        assert out.rewritten
        assert "scheduled" not in out.reply
        assert "$500" in out.reply

    def test_only_claim_falls_back_to_nothing_done(self):
        out = guard_reply("Your payment has been scheduled.", ActionEvidence())
        assert out.reply == "I haven't made any changes to your account yet."

    def test_unknown_is_rendered_as_pending_not_model_text(self):
        ev = ActionEvidence(tool="schedule_payment", status="unknown", persisted=True)
        out = guard_reply("Great news, your payment went through!", ev)
        assert "pending" in out.reply and "went through" not in out.reply

    def test_rejected_is_rendered_as_failure(self):
        ev = ActionEvidence(tool="schedule_payment", status="rejected", persisted=True)
        out = guard_reply("All done, payment scheduled!", ev)
        assert out.reply == "We weren't able to complete that request."

    def test_confirmed_and_persisted_is_rendered_from_tool_result(self):
        ev = ActionEvidence(
            tool="schedule_payment", status="confirmed", confirmation_id="CONF-9", persisted=True
        )
        out = guard_reply("whatever the model said", ev)
        assert out.reply == "Your payment has been scheduled. Confirmation number: CONF-9."

    def test_confirmed_but_not_persisted_never_claims_success(self):
        ev = ActionEvidence(
            tool="schedule_payment", status="confirmed", confirmation_id="CONF-9", persisted=False
        )
        out = guard_reply("Your payment has been scheduled.", ev)
        assert "scheduled" not in out.reply and "CONF-9" not in out.reply
        assert "pending" in out.reply

    def test_execution_on_non_sensitive_route_is_still_judged_by_tool_calls(self):
        calls = [{"tool": "schedule_payment", "status": "unknown", "action_id": "a1"}]
        ev = evidence_from_tool_calls(calls, None, persisted=True)
        assert "pending" in guard_reply("Payment scheduled!", ev).reply


# ── Coordinator: persist before speak, real handoff ──────────────────────────

class _FailingDB:
    async def save_session(self, **_: Any) -> None:
        raise RuntimeError("db down")

    async def save_tool_action(self, **_: Any) -> None: ...
    async def save_authorization_artifact(self, *_: Any) -> None: ...
    async def save_audit_event(self, **_: Any) -> None: ...


class _OkDB(_FailingDB):
    def __init__(self) -> None:
        self.saved_actions: list[str] = []

    async def save_session(self, **_: Any) -> None: ...

    async def save_tool_action(self, **kw: Any) -> None:
        self.saved_actions.append(kw["status"])


class _ScriptedLLM(LLMClient):
    """Pretends to be the model: claims success without calling any tool."""

    def __init__(self) -> None: ...

    async def chat_with_tools(self, **_: Any) -> dict[str, Any]:
        return {"content": "Great, your payment has been scheduled!", "tool_calls": [], "usage": None}


def _coordinator(database=None, **kw) -> TurnCoordinator:
    return TurnCoordinator(
        tool_registry=ToolRegistry(), llm_client=_ScriptedLLM(), database=database, **kw
    )


async def _turn(c: TurnCoordinator, utterance: str = "I want to pay $300") -> dict[str, Any]:
    return await c.run_turn(
        utterance=utterance,
        conversation_id="c1",
        customer_id="cust1",
        auth_level="step_up",
        channel="voice",
    )


async def test_model_claiming_success_without_action_is_rewritten():
    result = await _turn(_coordinator(database=_OkDB()))
    assert "scheduled" not in result["reply"].lower()


async def test_offline_mode_never_fakes_a_payment():
    c = TurnCoordinator(tool_registry=ToolRegistry(), llm_client=None)
    result = await _turn(c)
    assert "CONF-MOCK" not in result["reply"]
    assert result["success_language_allowed"] is False
    assert "haven't made any changes" in result["reply"]


async def test_persistence_failure_is_not_silent_and_blocks_success(caplog):
    result = await _turn(_coordinator(database=_FailingDB()))
    assert result["state"]["action_persisted"] is False
    assert result["success_language_allowed"] is False
    assert any("Persisting action outcome failed" in r.message for r in caplog.records)


async def test_gate_failure_invokes_real_transfer_tool(monkeypatch):
    from taylor.runtime import turn_coordinator as tc
    from taylor.tools.execution_tools import TransferToAgentTool

    monkeypatch.setattr(tc, "completion_gate", lambda s: {"gate_result": {"gate_passed": False}})
    registry = ToolRegistry()
    registry.register(TransferToAgentTool())
    c = TurnCoordinator(tool_registry=registry, llm_client=_ScriptedLLM(), database=_OkDB())
    result = await _turn(c, "what is a payment plan")
    assert [t["tool"] for t in result["tool_calls_made"]] == ["transfer_to_agent"]
    assert "transferring you" in result["reply"].lower()


async def test_gate_failure_without_transfer_tool_does_not_claim_transfer(monkeypatch):
    from taylor.runtime import turn_coordinator as tc

    monkeypatch.setattr(tc, "completion_gate", lambda s: {"gate_result": {"gate_passed": False}})
    result = await _turn(_coordinator(database=_OkDB()), "what is a payment plan")
    assert "transferring you" not in result["reply"].lower()
    assert "wasn't able to start a transfer" in result["reply"]


async def test_transfer_tool_runs_without_authorization_artifact():
    """Regression: the registry used to demand a consent artifact for human handoff."""
    from taylor.tools.envelope import ToolEnvelope
    from taylor.tools.execution_tools import TransferToAgentTool

    registry = ToolRegistry()
    registry.register(TransferToAgentTool())
    env = ToolEnvelope.create("c", "t", "cust", "anonymous", intent_type="transfer_to_agent")
    result: ToolResult = await registry.invoke("transfer_to_agent", env, {"channel": "voice"})
    assert result.status == "confirmed"
