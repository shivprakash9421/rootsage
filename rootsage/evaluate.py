"""Score an investigator on many cases."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .case import load_case
from .llm import LLMError
from .result import Result
from .retriever import Retriever
from .signals import fingerprint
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


def evaluate(
    case_ids: list[str], investigator: Investigator, on_case: Callable[[dict], None] = lambda row: None,
    finished: list[dict] | None = None,
) -> tuple[Score, list[dict]]:
    """Score the cases. ``finished`` holds rows of an earlier run that was interrupted."""
    score, rows = Score(), [row for row in finished or [] if row["case"] in case_ids]
    for row in rows:
        score.add(row["outcome"])
    done = {row["case"] for row in rows}
    for case_id in (c for c in case_ids if c not in done):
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
            "tool_calls": len(result.steps), "steps": result.steps, "rejected": result.rejected, "retrieved": result.retrieved,
            "challenges": result.challenges,
        })
        on_case(rows[-1])
    return score, rows


def score_retrieval(case_ids: list[str], retriever: Retriever, k: int = 3) -> dict[str, float]:
    """How often does search return a document about the true root cause?

    The query is built by code from the abnormal lines, so no LLM is needed.
    """
    ranks = []
    for case_id in case_ids:
        incident, truth = load_case(case_id)
        hits = retriever.search(fingerprint(Toolbox(incident)), k, exclude=case_id)
        ranks.append(next((n for n, hit in enumerate(hits, 1) if hit.document.cause == truth.root_cause), 0))
    n = len(ranks) or 1
    return {"hit@1": sum(r == 1 for r in ranks) / n, f"hit@{k}": sum(r > 0 for r in ranks) / n,
            "mrr": sum(1 / r for r in ranks if r) / n}
