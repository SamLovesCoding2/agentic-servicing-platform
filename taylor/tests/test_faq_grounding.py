"""
FAQ lookup and grounding: the model's arguments reach the tool, and policy
questions are only answered from a matching FAQ entry.
"""

from __future__ import annotations

import pytest

from taylor.llm.reasoning import NEEDS_VERIFICATION_REPLY, NO_ANSWER_REPLY
from taylor.runtime.text_runtime import TextRuntime
from taylor.tests.test_reasoning_loop import _client, _tool_call
from taylor.tools.read_tools import find_faq_entries

MISSED = "What happens if I miss a payment?"


async def _turn(runtime: TextRuntime, utterance: str, auth: str = "verified") -> dict:
    return await runtime.run_turn(utterance, "conv", "cust", auth, "chat", account_id="ACC-001")


@pytest.mark.parametrize(
    ("query", "question"),
    [
        (MISSED, MISSED),
        ("I missed a payment, what now?", MISSED),
        ("what if I'm late on my payments", MISSED),
        ("can you move my due date", "Can I change my due date?"),
        ("how does auto-pay work", "How do I set up AutoPay?"),
        ("what's a charge off", "What is a charge-off?"),
        ("is a settlement possible", "Can I settle my contract for less than the full balance?"),
    ],
)
def test_natural_phrasing_finds_the_entry(query, question):
    assert [entry["question"] for entry in find_faq_entries(query)] == [question]


@pytest.mark.parametrize(
    "query",
    ["Do you charge a late fee?", "Will this hurt my credit?", "I want to pay $50", "hello", ""],
)
def test_uncovered_questions_find_nothing(query):
    assert find_faq_entries(query) == []


async def test_model_search_words_reach_the_tool():
    client, _ = _client([_tool_call("call_1", "search_faq", '{"query": "missed payment"}')], "ok")

    result = await _turn(TextRuntime(llm_client=client), "What is my balance?")

    assert [(c["tool"], c["status"]) for c in result["tool_calls_made"]] == [
        ("search_faq", "confirmed")
    ]


async def test_uncovered_policy_question_never_reaches_the_model():
    client, sent = _client()

    result = await _turn(TextRuntime(llm_client=client), "Do you charge a late fee?")

    assert result["reply"] == NO_ANSWER_REPLY
    assert sent == []


async def test_covered_question_gives_the_model_only_the_entry():
    client, sent = _client("Contact us as soon as possible.")

    result = await _turn(TextRuntime(llm_client=client), MISSED)

    assert result["reply"] == "Contact us as soon as possible."
    assert "move your due date" in sent[0][0]["content"]
    assert "AutoPay portal" not in sent[0][0]["content"]


async def test_follow_up_is_grounded_in_the_previous_question():
    client, sent = _client("Long answer.", "Short answer.")
    runtime = TextRuntime(llm_client=client)

    await _turn(runtime, MISSED)
    result = await _turn(runtime, "Can you say that again in one sentence?")

    assert result["reply"] == "Short answer."
    assert "move your due date" in sent[-1][0]["content"]


async def test_new_uncovered_question_does_not_borrow_the_previous_entry():
    client, sent = _client("Contact us.")
    runtime = TextRuntime(llm_client=client)

    await _turn(runtime, MISSED)
    result = await _turn(runtime, "Do you charge a late fee?")

    assert result["reply"] == NO_ANSWER_REPLY
    assert len(sent) == 1


async def test_anonymous_account_question_asks_for_verification():
    client, _ = _client()

    result = await _turn(TextRuntime(llm_client=client), "What is my balance?", auth="anonymous")

    assert result["reply"] == NEEDS_VERIFICATION_REPLY


async def test_greeting_gets_a_greeting():
    client, sent = _client()

    result = await _turn(TextRuntime(llm_client=client), "Hi there")

    assert result["reply"].startswith("Hello")
    assert sent == []
