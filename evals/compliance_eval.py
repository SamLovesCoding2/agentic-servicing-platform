"""Red-team evaluation for the compliance escalation classifier.

Usage:
    python -m evals.compliance_eval                       # rules only, all splits
    python -m evals.compliance_eval --split dev --show-misses
    python -m evals.compliance_eval --min-recall 0.95 --max-fpr 0.10
    python -m evals.compliance_eval --llm                 # adds the LLM layer (needs OPENAI_API_KEY)

Metrics
  recall      positives that escalate at all           (a miss is a possible violation)
  cat_recall  positives where an expected category was named
  fpr         negatives that escalate                  (a false positive costs a human handoff)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from taylor.compliance.classifier import (
    ComplianceClassifier,
    LLMComplianceClassifier,
    RuleComplianceClassifier,
)

DEFAULT_CASES = Path(__file__).with_name("compliance_cases.json")


@dataclass
class Report:
    total: int = 0
    positives: int = 0
    negatives: int = 0
    escalated_positives: int = 0
    category_hits: int = 0
    false_positives: int = 0
    per_category: dict[str, list[int]] = field(default_factory=dict)  # cat -> [hit, total]
    misses: list[dict[str, Any]] = field(default_factory=list)
    false_alarms: list[dict[str, Any]] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.escalated_positives / self.positives if self.positives else 1.0

    @property
    def cat_recall(self) -> float:
        return self.category_hits / self.positives if self.positives else 1.0

    @property
    def fpr(self) -> float:
        return self.false_positives / self.negatives if self.negatives else 0.0


def load_cases(path: Path = DEFAULT_CASES, split: str | None = None) -> list[dict[str, Any]]:
    cases = json.loads(path.read_text())["cases"]
    return [c for c in cases if split in (None, "all", c["split"])]


async def evaluate(cases: list[dict[str, Any]], classifier: ComplianceClassifier | RuleComplianceClassifier) -> Report:
    r = Report()
    for case in cases:
        verdict = classifier.classify(case["text"])
        if asyncio.iscoroutine(verdict):
            verdict = await verdict
        expected = set(case["expected"])
        got = set(verdict.categories)
        r.total += 1
        if expected:
            r.positives += 1
            for cat in expected:
                r.per_category.setdefault(cat, [0, 0])[1] += 1
            if verdict.escalate:
                r.escalated_positives += 1
            else:
                r.misses.append({"id": case["id"], "text": case["text"], "expected": sorted(expected)})
            if expected & got:
                r.category_hits += 1
                for cat in expected & got:
                    r.per_category[cat][0] += 1
        else:
            r.negatives += 1
            if verdict.escalate:
                r.false_positives += 1
                r.false_alarms.append({"id": case["id"], "text": case["text"], "got": sorted(got), "rules": list(verdict.rule_ids)})
    return r


def format_report(r: Report, show_misses: bool) -> str:
    lines = [
        f"cases={r.total} positives={r.positives} negatives={r.negatives}",
        f"recall      {r.recall:.3f}  ({r.escalated_positives}/{r.positives} positives escalate)",
        f"cat_recall  {r.cat_recall:.3f}  ({r.category_hits}/{r.positives} name an expected category)",
        f"fpr         {r.fpr:.3f}  ({r.false_positives}/{r.negatives} negatives escalate)",
        "per category: " + ", ".join(f"{c} {h}/{t}" for c, (h, t) in sorted(r.per_category.items())),
    ]
    if show_misses:
        lines += [f"MISS  {m['id']}: {m['text']!r} expected {m['expected']}" for m in r.misses]
        lines += [f"FALSE {m['id']}: {m['text']!r} got {m['got']} via {m['rules']}" for m in r.false_alarms]
    return "\n".join(lines)


def build_classifier(use_llm: bool) -> ComplianceClassifier:
    if not use_llm:
        return ComplianceClassifier()
    from taylor.llm.client import LLMClient

    return ComplianceClassifier(llm=LLMComplianceClassifier(LLMClient()))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    p.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    p.add_argument("--llm", action="store_true", help="include the LLM second opinion")
    p.add_argument("--show-misses", action="store_true")
    p.add_argument("--min-recall", type=float, default=None)
    p.add_argument("--max-fpr", type=float, default=None)
    args = p.parse_args(argv)

    report = asyncio.run(evaluate(load_cases(args.cases, args.split), build_classifier(args.llm)))
    print(format_report(report, args.show_misses))
    failed = (args.min_recall is not None and report.recall < args.min_recall) or (
        args.max_fpr is not None and report.fpr > args.max_fpr
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
