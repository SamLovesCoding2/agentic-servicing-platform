"""
The messages the reasoning loop actually sends to the model.

A fake OpenAI transport records each request and enforces the Chat Completions
rule that every ``tool`` message answers a preceding assistant ``tool_calls``
entry, so a malformed follow-up fails here the way it would against the API.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as Obj

from taylor.core.state import ActionStatus, SubgraphExit
from taylor.llm.client import LLMClient
from taylor.llm.reasoning import ReasoningEngine
from taylor.runtime.text_runtime import TextRuntime

HISTORY = [
    {"role": "user", "content": "What is my balance?"},
    {"role": "assistant", "content": "Your balance is $500."},
]
STATE = {"conversation_id": "c", "turn_id": "t", "customer_id": "u", "channel": "sms"}


def _tool_call(call_id: str, name: str, arguments: str = "{}"):
    return Obj(id=call_id, function=Obj(name=name, arguments=arguments))


def _check_tool_protocol(messages: list[dict]) -> None:
    pending: set[str] = set()
    for message in messages:
        if message["role"] == "tool":
            assert message["tool_call_id"] in pending, "tool message without a tool_calls request"
            pending.remove(message["tool_call_id"])
            continue
        assert not pending, "tool call left unanswered"
        pending = {call["id"] for call in message.get("tool_calls", [])}
    assert not pending, "tool call left unanswered"


def _client(*turns) -> tuple[LLMClient, list[list[dict]]]:
    """Each turn is a list of tool calls, a text reply, or an exception to raise."""
    sent: list[list[dict]] = []
    script = list(turns)

    async def create(**kwargs):
        if "response_format" in kwargs:  # JSON side calls are not part of the loop
            message = Obj(content="{}", tool_calls=None)
            return Obj(choices=[Obj(message=message, finish_reason="stop")], usage=None)
        _check_tool_protocol(kwargs["messages"])
        sent.append(list(kwargs["messages"]))
        turn = script.pop(0)
        if isinstance(turn, Exception):
            raise turn
        calls = turn if isinstance(turn, list) else None
        message = Obj(content=None if calls else turn, tool_calls=calls)
        return Obj(choices=[Obj(message=message, finish_reason="stop")], usage=None)

    client = LLMClient(api_key="fake")
    client._client = Obj(chat=Obj(completions=Obj(create=create)))
    return client, sent


class _Registry:
    def get_visible_tools(self, state, channel):
        return []

    async def invoke(self, name, envelope, state):
        return Obj(
            status="confirmed",
            data={"tool": name},
            error=None,
            confirmation_id="CONF-1",
            provider_request_id="PR-1",
        )


def _without_system(messages: list[dict]) -> list[dict]:
    return [m for m in messages if m["role"] != "system"]


async def test_first_call_includes_earlier_turns():
    client, sent = _client("Sure.")

    await ReasoningEngine(client, _Registry()).reason(
        "And when is it due?", "account_servicing", dict(STATE), conversation_history=HISTORY
    )

    assert _without_system(sent[0]) == [*HISTORY, {"role": "user", "content": "And when is it due?"}]


async def test_follow_up_after_tools_keeps_utterance_and_tool_requests():
    client, sent = _client(
        [_tool_call("call_1", "get_account_overview"), _tool_call("call_2", "search_faq", '{"q": "due"}')],
        [_tool_call("call_3", "get_payment_methods")],
        "Your payment is due Friday.",
    )

    result = await ReasoningEngine(client, _Registry()).reason(
        "When is it due?", "account_servicing", dict(STATE), conversation_history=HISTORY
    )

    assert result["reply"] == "Your payment is due Friday."
    final = _without_system(sent[-1])
    assert final[:3] == [*HISTORY, {"role": "user", "content": "When is it due?"}]
    assert [m["role"] for m in final[3:]] == ["assistant", "tool", "tool", "assistant", "tool"]
    assert final[3]["tool_calls"][1] == {
        "id": "call_2",
        "type": "function",
        "function": {"name": "search_faq", "arguments": json.dumps({"q": "due"})},
    }
    assert [m["content"] for m in final if m["role"] == "user"].count("") == 0


async def test_model_failure_after_confirmed_payment_keeps_the_outcome():
    client, _ = _client([_tool_call("call_1", "schedule_payment")], RuntimeError("timeout"))

    result = await ReasoningEngine(client, _Registry()).reason(
        "Pay $50", "sensitive_action", dict(STATE)
    )

    assert result["exit_state"] == SubgraphExit.HANDOFF
    assert result["action_status"] == ActionStatus.CONFIRMED
    assert result["action_result"]["confirmation_id"] == "CONF-1"


async def test_runtime_sends_previous_turn_to_the_model():
    client, sent = _client("It is $500.", "It is due Friday.")
    runtime = TextRuntime(llm_client=client)

    for utterance in ("What is my balance?", "What is my due date?"):
        await runtime.run_turn(utterance, "conv", "cust", "verified", "sms")

    assert [m["content"] for m in _without_system(sent[-1])] == [
        "What is my balance?",
        "It is $500.",
        "What is my due date?",
    ]
