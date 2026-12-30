"""Freeze which incidents may be remembered, tuned on, and tested on.

Run once. knowledge/split.json is committed, and changing it makes old scores
incomparable.

memory  RootSage may retrieve these as "past incidents".
dev     Look at these while improving prompts and retrieval.
test    Never open these. Use them only for final numbers.
"""
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rootsage.case import list_cases, load_case  # noqa: E402

SEED = 42
PER_CAUSE = {"memory": 2, "dev": 2}
# Already opened by hand in Level 1, so they can never be test cases.
SEEN = {"boutique/runtime/9", "boutique/runtime/26", "trainticket/runtime/81", "trainticket/runtime/84"}
TARGET = ROOT / "knowledge" / "split.json"


def _one_cause_at_a_time(cases: list, groups: dict) -> list:
    """Order cases so that the first 12 cover all 12 root causes (useful with --limit)."""
    rows = [[c for c in groups[cause] if c in cases] for cause in sorted(groups)]
    return [row[i] for i in range(max(map(len, rows))) for row in rows if i < len(row)]


def main() -> int:
    if TARGET.exists():
        print(f"{TARGET} already exists. Delete it first if you really want new splits.")
        return 1
    groups = defaultdict(list)
    for system in ("boutique", "trainticket"):
        for case_id in list_cases(system):
            groups[load_case(case_id)[1].root_cause].append(case_id)

    rng = random.Random(SEED)
    split = {"memory": [], "dev": [], "test": []}
    for cause in sorted(groups):
        seen = [c for c in groups[cause] if c in SEEN]
        fresh = [c for c in groups[cause] if c not in SEEN]
        rng.shuffle(fresh)
        dev = seen + fresh[: PER_CAUSE["dev"] - len(seen)]
        fresh = [c for c in fresh if c not in dev]
        split["dev"] += dev
        split["memory"] += fresh[: PER_CAUSE["memory"]]
        split["test"] += fresh[PER_CAUSE["memory"]:]
    split = {name: _one_cause_at_a_time(cases, groups) for name, cases in split.items()}
    TARGET.write_text(json.dumps(split, indent=1) + "\n", encoding="utf-8")
    print({name: len(cases) for name, cases in split.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
