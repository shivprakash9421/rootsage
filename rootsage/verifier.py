"""Check a diagnosis against the raw evidence with plain code, not another model.

A diagnosis is accepted only when
1. its root cause is a known one,
2. every quote really exists in the evidence it cites, and
3. at least one citation is about the component being blamed.

This proves that the evidence is real. It does not yet prove that the evidence
is enough to support the conclusion; that is the job of the Level 4 challenger.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .taxonomy import ROOT_CAUSES
from .tools import EvidenceStore

MIN_QUOTE = 12


@dataclass(frozen=True)
class Citation:
    evidence_id: str
    quote: str


@dataclass(frozen=True)
class Diagnosis:
    component: str
    root_cause: str
    explanation: str
    citations: tuple[Citation, ...]


@dataclass
class Verdict:
    problems: list[str] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return not self.problems


def plain(text: str) -> str:
    """Make a quote and its source comparable: same words, one space between them.

    Logs are recorded as JSON, where a line break is written \\n and a quote mark \\".
    A model quotes them as normal text, and that must not count as invented.
    """
    for escaped, normal in (("\\n", " "), ("\\r", " "), ("\\t", " "), ('\\"', '"')):
        text = text.replace(escaped, normal)
    return " ".join(text.split())


def verify(diagnosis: Diagnosis, store: EvidenceStore) -> Verdict:
    verdict = Verdict()
    if diagnosis.root_cause not in ROOT_CAUSES:
        verdict.problems.append(f"Unknown root cause '{diagnosis.root_cause}'.")
    if not diagnosis.component:
        verdict.problems.append("No component was named.")
    if not diagnosis.citations:
        verdict.problems.append("No evidence was cited.")

    about_component = False
    for citation in diagnosis.citations:
        if citation.evidence_id.startswith("K"):
            verdict.problems.append(f"{citation.evidence_id} is general knowledge, not proof from this incident. Cite E ids.")
            continue
        evidence = store.items.get(citation.evidence_id)
        if evidence is None:
            verdict.problems.append(f"{citation.evidence_id} does not exist.")
            continue
        quote = plain(citation.quote)
        if len(quote) < MIN_QUOTE:
            verdict.problems.append(f"Quote from {evidence.id} is too short to prove anything.")
            continue
        if quote not in plain(evidence.output):
            verdict.problems.append(f"Quote not found in {evidence.id}: '{quote[:80]}'")
            continue
        if diagnosis.component and (
            evidence.args.get("service") == diagnosis.component or diagnosis.component in quote
        ):
            about_component = True

    if diagnosis.citations and not about_component:
        verdict.problems.append(
            f"No valid citation is about '{diagnosis.component}'. Open its logs or description and quote them. If it "
            "logs nothing itself, quote the error seen by others and also a line that names it, such as its pod row."
        )
    return verdict
