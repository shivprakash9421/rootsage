from __future__ import annotations

from dataclasses import dataclass, field

from .verifier import Diagnosis


@dataclass
class Result:
    """Either a verified diagnosis or an escalation to a human, never both."""

    diagnosis: Diagnosis | None
    escalation_reason: str = ""
    steps: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    retrieved: list[str] = field(default_factory=list)  # knowledge the agent looked up

    challenges: list[str] = field(default_factory=list)  # objections that quoted real evidence

    @property
    def escalated(self) -> bool:
        return self.diagnosis is None
