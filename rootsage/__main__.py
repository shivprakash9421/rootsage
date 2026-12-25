from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from . import agent, rules
from .case import list_cases, load_case
from .evaluate import evaluate
from .llm import ChatClient, LLMError
from .tools import Toolbox


def pick(engine: str):
    if engine == "rules":
        return rules.investigate
    client = ChatClient()
    return lambda box: agent.investigate(box, client)


def investigate(args) -> None:
    incident, truth = load_case(args.case)
    print(f"Incident   {incident.case_id}\nSymptom    {incident.symptom}\n\nInvestigation")
    result = pick(args.engine)(Toolbox(incident))
    for step in result.steps:
        print(f"  {step}")
    for problem in result.rejected:
        print(f"  REJECTED {problem}")
    if d := result.diagnosis:
        print(f"\nROOT CAUSE {d.component}: {d.root_cause}\n           {d.explanation}\n\nProof (checked against raw data)")
        for c in d.citations:
            print(f"  [{c.evidence_id}] {' '.join(c.quote.split())[:200]}")
    else:
        print(f"\nESCALATED TO HUMAN\n           {result.escalation_reason}")
    if args.show_answer:
        print(f"\nExpected   {truth.component}: {truth.root_cause}")


def run_eval(args) -> None:
    cases = list_cases(args.system)[: args.limit]
    score, rows = evaluate(cases, pick(args.engine))
    for row in rows:
        if args.verbose or row["outcome"] == "wrong":
            print(f"{row['outcome']:<10} {row['case']:<26} expected {row['expected']} | got {row['answer']}")
    print(f"\nEngine: {args.engine}   System: {args.system}\n{score.report()}")
    Path("runs").mkdir(exist_ok=True)
    out = Path("runs") / f"{datetime.now():%Y%m%d-%H%M%S}-{args.engine}-{args.system}.json"
    out.write_text(json.dumps({"score": vars(score), "cases": rows}, indent=2), encoding="utf-8")
    print(f"\nSaved {out}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="rootsage")
    commands = parser.add_subparsers(required=True)

    one = commands.add_parser("investigate", help="investigate one incident")
    one.add_argument("case", help="for example boutique/runtime/3")
    one.add_argument("--show-answer", action="store_true")
    one.set_defaults(run=investigate)

    many = commands.add_parser("eval", help="score many incidents")
    many.add_argument("--system", choices=["boutique", "trainticket"], default="boutique")
    many.add_argument("--limit", type=int)
    many.add_argument("--verbose", action="store_true")
    many.set_defaults(run=run_eval)

    for command in (one, many):
        command.add_argument("--engine", choices=["rules", "llm"], default="rules")
    args = parser.parse_args()
    try:
        args.run(args)
    except (FileNotFoundError, LLMError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
