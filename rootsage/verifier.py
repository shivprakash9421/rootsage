"""Check a diagnosis against the raw evidence with plain code, not another model.

A diagnosis is accepted only when
1. its root cause is a known one,
2. every quote really exists in the evidence it cites, and
3. at least one citation is about the component being blamed.

This proves that the evidence is real. It does not yet prove that the evidence
is enough to support the conclusion; that is the job of the challenger (challenger.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .taxonomy import ROOT_CAUSES
from .tools import EvidenceStore, service_of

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
            f"No valid citation is about '{diagnosis.component}'. " + _how_to_cite(diagnosis.component, store)
        )
    return verdict


def find_workload(component: str, store: EvidenceStore) -> tuple[str, str] | None:
    """(evidence id, line) that shows this workload in a pod or deployment list."""
    for evidence in store.items.values():
        if evidence.tool in ("list_pods", "list_deployments"):
            for line in evidence.output.splitlines()[1:]:
                if line.split() and service_of(line.split()[0]) == component:
                    return evidence.id, plain(line)
    return None


def _similar_names(component: str, store: EvidenceStore) -> list[str]:
    """Workloads that share a word with a name the model made up, such as "MySQL database"."""
    words = {w for w in re.findall(r"[a-z]{4,}", component.lower()) if w not in ("service", "database", "server")}
    names = {service_of(line.split()[0]) for e in store.items.values() if e.tool in ("list_pods", "list_deployments")
             for line in e.output.splitlines()[1:] if line.split()}
    return sorted(n for n in names if words & set(re.findall(r"[a-z]{4,}", n)))[:5]


def _how_to_cite(component: str, store: EvidenceStore) -> str:
    row = find_workload(component, store)
    if row:
        return (f"Quote its own logs or description. If it logs nothing itself, quote the error seen by others and "
                f"add this line from {row[0]}: '{row[1]}'")
    if any(e.tool in ("list_pods", "list_deployments") for e in store.items.values()):
        similar = _similar_names(component, store)
        return (f"'{component}' is not the name of a workload here. Keep the same suspect but use its exact name"
                + (f". Similar names: {', '.join(similar)}." if similar else " from the pod or deployment list."))
    return "List the pods first, then quote its logs or description."
