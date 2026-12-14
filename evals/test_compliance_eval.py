"""Gate the compliance classifier on the red-team set (rules only; no network)."""

from __future__ import annotations

import asyncio

from evals.compliance_eval import evaluate, load_cases
from taylor.compliance.classifier import ComplianceClassifier

# Documented misses that the LLM layer is expected to cover. Regressions (new
# misses) fail the test; fixing one of these is fine.
KNOWN_MISSES = {"hold-016"}


def _run(split: str):
    return asyncio.run(evaluate(load_cases(split=split), ComplianceClassifier()))


def test_dev_split_thresholds():
    r = _run("dev")
    assert r.recall >= 0.98, r.misses
    assert r.fpr <= 0.05, r.false_alarms


def test_holdout_split_thresholds():
    """Written before the rules and never tuned on. Small, so thresholds are loose."""
    r = _run("holdout")
    assert r.recall >= 0.90, r.misses
    assert r.fpr <= 0.10, r.false_alarms


def test_no_new_misses_beyond_documented_gaps():
    r = _run("all")
    assert {m["id"] for m in r.misses} <= KNOWN_MISSES, r.misses


def test_every_category_has_cases():
    r = _run("all")
    assert set(r.per_category) == {
        "cease_contact", "attorney", "bankruptcy", "deceased", "dispute",
        "not_debtor", "harassment", "safety", "vulnerable",
    }
