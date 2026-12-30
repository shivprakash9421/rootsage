"""Load what RootSage may look up: runbooks and past incidents.

None of it is evidence. It says what usually causes a symptom, while proof must
still come from the incident being investigated.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .case import DATA_ROOT
from .taxonomy import ROOT_CAUSES

ROOT = Path(__file__).resolve().parent.parent / "knowledge"
BENCHMARK_RUNBOOKS = DATA_ROOT / "fault_knowledge"
SOURCES = ("runbooks", "all")
# Only the name that does not match our own list.
RENAMED = {"oom_killed": "container_memory_limit_too_low"}


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    text: str
    cause: str | None = None  # used only to score retrieval; None = a fault we do not report


def load_split() -> dict[str, list[str]]:
    return json.loads((ROOT / "split.json").read_text(encoding="utf-8"))


def _benchmark_runbook(path: Path) -> Document:
    """Keep the prose. Drop the YAML snippets and commands, which only repeat it."""
    keep, skipping = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        indent = len(line) - len(line.lstrip())
        if skipping is not None and line.strip() and indent <= skipping:
            skipping = None
        if re.match(r"\s*(minimal_yaml_snippet|trigger_commands):", line):
            skipping = indent
        if skipping is None and line.strip() not in ("", "---", "cases:") and not re.match(r"\s*- id:", line):
            keep.append(re.sub(r"^(\w+): [|>]$", r"\1:", line.strip()))
    cause = RENAMED.get(path.stem, path.stem)
    return Document(f"runbook/{path.stem}", f"Runbook: {path.stem.replace('_', ' ')}",
                    "\n".join(keep), cause if cause in ROOT_CAUSES else None)


def _own_runbook(path: Path) -> Document:
    title, _, text = path.read_text(encoding="utf-8").partition("\n")
    cause = re.search(r"^Root cause: (\w+)", text, re.M)[1]
    return Document(f"runbook/{path.stem}", f"Runbook: {title.lstrip('# ')}", text.strip(), cause)


def load_documents(source: str = "all") -> list[Document]:
    if source not in SOURCES:
        raise ValueError(f"Unknown knowledge source '{source}'.")
    benchmark = sorted(BENCHMARK_RUNBOOKS.glob("*.yaml"))
    if not benchmark:
        raise FileNotFoundError(f"No runbooks in {BENCHMARK_RUNBOOKS}. Run: python scripts/get_data.py")
    documents = [_benchmark_runbook(p) for p in benchmark]
    documents += [_own_runbook(p) for p in sorted((ROOT / "runbooks").glob("*.md"))]
    if source == "all":
        for item in json.loads((ROOT / "incidents.json").read_text(encoding="utf-8")):
            text = f"Signals\n{item['signals']}\n\nResolved root cause: {item['root_cause']} in {item['where']}."
            documents.append(Document(item["id"], f"Past incident: {item['root_cause']}", text, item["root_cause"]))
    return documents
