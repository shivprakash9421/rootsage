"""Score an investigator on many cases."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .case import load_case
from .llm import LLMError
from .result import Result
from .tools import Toolbox

Investigator = Callable[[Toolbox], Result]


@dataclass
class Score:
    total: int = 0
    correct: int = 0
    wrong: int = 0
    escalated: int = 0

    def add(self, outcome: str) -> None:
        self.total += 1
        setattr(self, outcome, getattr(self, outcome) + 1)

    def report(self) -> str:
        n = self.total or 1
        answered = self.correct + self.wrong
        precision = f"{self.correct / answered:.1%}" if answered else "n/a"
        return "\n".join([
            f"Cases                    {self.total}",
            f"Correct (accuracy)       {self.correct} ({self.correct / n:.1%})",
            f"Confidently wrong        {self.wrong} ({self.wrong / n:.1%})",
            f"Escalated to a human     {self.escalated} ({self.escalated / n:.1%})",
            f"Correct when it answers  {precision}",
        ])


def judge(result: Result, truth) -> str:
    if result.escalated:
        return "escalated"
    d = result.diagnosis
    return "correct" if (d.component, d.root_cause) == (truth.component, truth.root_cause) else "wrong"


def evaluate(case_ids: list[str], investigator: Investigator) -> tuple[Score, list[dict]]:
    score, rows = Score(), []
    for case_id in case_ids:
        incident, truth = load_case(case_id)
        try:
            result = investigator(Toolbox(incident))
        except LLMError as error:
            print(f"Stopped at {case_id}, keeping {score.total} finished cases. {error}")
            break
        outcome = judge(result, truth)
        score.add(outcome)
        d = result.diagnosis
        rows.append({
            "case": case_id, "outcome": outcome,
            "expected": f"{truth.component}: {truth.root_cause}",
            "answer": f"{d.component}: {d.root_cause}" if d else result.escalation_reason,
            "tool_calls": len(result.steps), "rejected": result.rejected,
        })
    return score, rows
