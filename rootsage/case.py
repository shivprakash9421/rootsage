"""Load incident snapshots from Cloud-OpsBench.

The ground truth is kept in a separate object so that an investigator can never
receive it by accident.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DATA_ROOT = Path(__file__).resolve().parent.parent / "data" / "cloud-opsbench"


@dataclass(frozen=True)
class Incident:
    """Everything an on-call engineer would know when the alert fires."""

    case_id: str
    namespace: str
    symptom: str
    tool_cache: dict


@dataclass(frozen=True)
class GroundTruth:
    component: str
    root_cause: str


def load_case(case_id: str, data_root: Path = DATA_ROOT) -> tuple[Incident, GroundTruth]:
    """Load a case such as ``boutique/runtime/3``."""
    folder = data_root / "benchmark" / case_id
    if not folder.is_dir():
        raise FileNotFoundError(
            f"Case '{case_id}' not found. Run: python scripts/get_data.py"
        )
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    cache = json.loads((folder / "tool_cache.json").read_text(encoding="utf-8"))
    truth = GroundTruth(
        component=meta["result"]["fault_object"].split("/", 1)[1],
        root_cause=meta["result"]["root_cause"],
    )
    return Incident(case_id, meta["namespace"], meta["query"], cache), truth


def list_cases(system: str, category: str = "runtime", data_root: Path = DATA_ROOT) -> list[str]:
    folder = data_root / "benchmark" / system / category
    if not folder.is_dir():
        raise FileNotFoundError(f"No cases in {folder}. Run: python scripts/get_data.py")
    names = [p.name for p in folder.iterdir() if (p / "metadata.json").exists()]
    names.sort(key=lambda n: (not n.isdigit(), int(n) if n.isdigit() else 0, n))
    return [f"{system}/{category}/{name}" for name in names]
