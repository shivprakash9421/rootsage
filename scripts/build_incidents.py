"""Write past incidents into knowledge/incidents.json, from the memory split only."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rootsage.case import load_case  # noqa: E402
from rootsage.knowledge import load_split  # noqa: E402
from rootsage.signals import fingerprint  # noqa: E402
from rootsage.tools import Toolbox  # noqa: E402


def main() -> int:
    records = []
    for case_id in load_split()["memory"]:
        incident, truth = load_case(case_id)
        records.append({
            "id": f"incident/{case_id}",
            "signals": fingerprint(Toolbox(incident)),
            "root_cause": truth.root_cause,
            "where": "the shared database" if truth.component.endswith("mysql") else "the failing service itself",
        })
    target = ROOT / "knowledge" / "incidents.json"
    target.write_text(json.dumps(records, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(records)} past incidents to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
