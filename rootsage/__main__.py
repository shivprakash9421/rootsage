from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from . import agent, rules
from .case import DATA_ROOT, list_cases, load_case
from .challenge_eval import evaluate_challenger, report
from .challenger import STYLES, Challenger
from .evaluate import evaluate, score_retrieval
from .knowledge import SOURCES, load_documents, load_split
from .llm import ChatClient, LLMError
from .retriever import METHODS, EmbeddingCache, Retriever, default_method
from .tools import Toolbox


def show(text: str) -> None:
    print(text, flush=True)


def embedder(client: ChatClient):
    if not client.embed_model:
        return None
    return EmbeddingCache(client.embed, client.embed_model, DATA_ROOT.parent / "embedding_cache.json")


def pick(args, on_step=lambda text: None, client: ChatClient | None = None):
    if args.engine == "rules":
        if args.rag != "off":
            raise LLMError("--rag needs --engine llm or team")
        if args.challenge:
            raise LLMError("--challenge needs --engine llm or team")
        return rules.investigate
    client = client or ChatClient(model=args.model)
    client.on_wait = lambda message: show(f"  ... {message}")
    knowledge = None
    if args.rag != "off":
        knowledge = Retriever(load_documents(args.rag), embedder(client))
        show(f"Knowledge  {len(knowledge.documents)} documents, {knowledge.method} search")
    challenger = Challenger(client, knowledge, args.challenge) if args.challenge else None
    if args.engine == "team":
        try:
            from . import team
        except ModuleNotFoundError as error:
            raise LLMError(f"{error}. Run: python -m pip install -r requirements.txt") from error
        return lambda box: team.investigate(box, client, knowledge=knowledge, on_step=on_step, challenger=challenger)
    return lambda box: agent.investigate(box, client, knowledge=knowledge, on_step=on_step, challenger=challenger)


def investigate(args) -> None:
    incident, truth = load_case(args.case)
    show(f"Incident   {incident.case_id}\nSymptom    {incident.symptom}")
    start, live = time.monotonic(), args.engine != "rules"
    client = ChatClient(model=args.model) if live else None
    if client:
        show(f"Model      {client.model}")
    investigator = pick(args, lambda text: show(f"  {time.monotonic() - start:4.0f}s  {text}"), client)
    show("\nInvestigation")
    if live:
        show("  asking the model, each step appears as it happens")
    result = investigator(Toolbox(incident))
    if not live:
        for step in result.steps:
            show(f"  {step}")
    if d := result.diagnosis:
        show(f"\nROOT CAUSE {d.component}: {d.root_cause}\n           {d.explanation}\n\nProof (checked against raw data)")
        for c in d.citations:
            show(f"  [{c.evidence_id}] {' '.join(c.quote.split())[:200]}")
    else:
        show(f"\nESCALATED TO HUMAN\n           {result.escalation_reason}")
    if args.show_answer:
        show(f"\nExpected   {truth.component}: {truth.root_cause}")
    if client:
        show(f"\nAPI requests used: {client.requests}")


def run_eval(args) -> None:
    name = args.split or args.system
    cases = load_split()[args.split] if args.split else list_cases(args.system)
    cases = cases[args.skip:][: args.limit]
    client = ChatClient(model=args.model) if args.engine != "rules" else None
    setup = {"engine": args.engine, "model": client.model if client else None, "rag": args.rag, "cases_from": name,
             "challenge": args.challenge, "search": default_method(bool(client.embed_model)) if client and args.rag != "off" else None}
    finished = []
    if args.resume:
        out = Path(args.resume)
        saved = json.loads(out.read_text(encoding="utf-8"))
        if {key: saved.get(key) for key in setup} != setup:
            raise LLMError(f"{out} was made with other settings, so its results cannot be mixed with this run.")
        finished = saved["cases"]
    else:
        out = Path("runs") / f"{datetime.now():%Y%m%d-%H%M%S}-{args.engine}-{args.rag}{'-challenge-' + args.challenge if args.challenge else ''}-{name}.json"
        out.parent.mkdir(exist_ok=True)
    rows_so_far = [row for row in finished if row["case"] in cases]
    done = len(rows_so_far)

    def save(rows: list[dict]) -> None:
        out.write_text(json.dumps({**setup, "cases": rows}, indent=2), encoding="utf-8")

    def on_case(row: dict) -> None:
        nonlocal done
        done += 1
        rows_so_far.append(row)
        save(rows_so_far)  # after every case, so a stopped run loses nothing
        if args.engine != "rules" or args.verbose or row["outcome"] == "wrong":
            show(f"{done:>3}/{len(cases)} {row['outcome']:<10} {row['case']:<26} expected {row['expected']} | got {row['answer']}")

    show(f"Results go to {out}" + (f"   ({done} cases already finished)" if done else ""))
    score, rows = evaluate(cases, pick(args, client=client), on_case, finished)
    engine = f"{args.engine} ({client.model}, {client.requests} API requests)" if client else args.engine
    show(f"\nEngine: {engine}   Knowledge: {args.rag}   Challenger: {args.challenge or 'off'}   Cases: {name}\n{score.report()}")
    save(rows)
    if len(rows) < len(cases):
        show(f"\nNot finished. Run the same command again and add: --resume {out}")


def search(args) -> None:
    retriever = Retriever(load_documents(args.rag), embedder(ChatClient()))
    show(f"{len(retriever.documents)} documents, {retriever.method} search\n")
    for n, hit in enumerate(retriever.search(args.query, args.top), 1):
        show(f"{n}. {hit.document.title}   [{hit.document.id}]\n   {' '.join(hit.document.text.split())[:220]}...\n")


def run_retrieval(args) -> None:
    cases, embed = load_split()[args.split], embedder(ChatClient())
    show(f"{len(cases)} {args.split} cases\n\n{'knowledge':<10} {'method':<8} {'hit@1':>7} {'hit@3':>7} {'mrr':>6}")
    for source in SOURCES:
        documents = load_documents(source)
        for method in METHODS if embed else ("keyword",):
            s = score_retrieval(cases, Retriever(documents, embed, method))
            show(f"{source:<10} {method:<8} {s['hit@1']:>7.1%} {s['hit@3']:>7.1%} {s['mrr']:>6.2f}")
    if not embed:
        show("\nOnly keyword search was scored. Set EMBED_MODEL in .env to add vector and hybrid.")


def run_challenger_eval(args) -> None:
    client = ChatClient(model=args.model)
    client.on_wait = lambda message: show(f"  ... {message}")
    knowledge = Retriever(load_documents("runbooks"), embedder(client))
    setup = {"test": "challenger", "style": args.style, "model": client.model, "split": args.split, "search": knowledge.method}
    rows: list[dict] = []
    if args.resume:
        out = Path(args.resume)
        saved = json.loads(out.read_text(encoding="utf-8"))
        if {key: saved.get(key) for key in setup} != setup:
            raise LLMError(f"{out} was made with other settings, so its results cannot be mixed with this run.")
        rows = saved["claims"]
    else:
        out = Path("runs") / f"{datetime.now():%Y%m%d-%H%M%S}-challenger-{args.style}-{args.split}.json"
        out.parent.mkdir(exist_ok=True)
    cases = load_split()[args.split][: args.limit]
    show(f"Results go to {out}\nChallenger: {args.style}, {client.model}. Two claims per incident, one true and one wrong.")
    finished = list(rows)

    def on_row(row: dict) -> None:
        rows.append(row)
        out.write_text(json.dumps({**setup, "claims": rows}, indent=2), encoding="utf-8")
        reaction = f"objects, says {row['rival']}" if row["rival"] else "objects" if row["objected"] else "agrees"
        show(f"{len(rows):>3}/{2 * len(cases)} {'ok ' if row['ok'] else 'BAD'} {row['claim']:<5} {row['case']:<24} {row['said']} | {reaction}")

    result = evaluate_challenger(cases, Challenger(client, knowledge, args.style), on_row, finished)
    show(f"\n{report(result)}\nAPI requests used         {client.requests}")
    if len(result) < 2 * len(cases):
        show(f"\nNot finished. Run the same command again and add: --resume {out}")


def _need_mcp():
    """Import MCP only for its own commands, so everything else runs without it."""
    try:
        from . import mcp_client, mcp_server
    except ModuleNotFoundError as error:
        raise LLMError(f"{error}. Run: python -m pip install -r requirements.txt") from error
    return mcp_server, mcp_client


def serve_mcp(args) -> None:
    # Standard output carries the protocol here, so nothing may be printed to it.
    server, _ = _need_mcp()
    incident, _ = load_case(args.case)
    server.build_server(Toolbox(incident)).run("stdio")


def try_mcp(args) -> None:
    _, client = _need_mcp()
    load_case(args.case)  # a clear error for a wrong case name, before a second program is started
    asyncio.run(client.explore(client.server_command(args.case), args.tool, args.service, show))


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
    many.add_argument("--split", choices=["dev", "test"], help="use a frozen split instead of --system")
    many.add_argument("--limit", type=int)
    many.add_argument("--skip", type=int, default=0, help="continue after cases that are already done")
    many.add_argument("--resume", metavar="FILE", help="continue an unfinished run")
    many.add_argument("--verbose", action="store_true")
    many.set_defaults(run=run_eval)

    for command in (one, many):
        command.add_argument("--engine", choices=["rules", "llm", "team"], default="rules",
                             help="rules, one LLM agent, or a team of agents")
        command.add_argument("--model", help="use this model instead of LLM_MODEL from .env")
        command.add_argument("--challenge", nargs="?", const="blind", default="", choices=STYLES,
                             help="let a second agent check each diagnosis: blind (default) or ask")
        command.add_argument("--rag", choices=["off", *SOURCES], default="off", help="knowledge the LLM agent may search")

    find = commands.add_parser("search", help="try the knowledge search by hand")
    find.add_argument("query")
    find.add_argument("--rag", choices=SOURCES, default="all")
    find.add_argument("--top", type=int, default=3)
    find.set_defaults(run=search)

    check = commands.add_parser("retrieval", help="score the search itself, without an LLM")
    check.add_argument("--split", choices=["dev", "test"], default="dev")
    check.set_defaults(run=run_retrieval)

    alarm = commands.add_parser("eval-challenger", help="test the challenger alone with true and wrong claims")
    alarm.add_argument("--style", choices=STYLES, default="blind")
    alarm.add_argument("--split", choices=["dev", "test"], default="dev")
    alarm.add_argument("--limit", type=int)
    alarm.add_argument("--model")
    alarm.add_argument("--resume", metavar="FILE")
    alarm.set_defaults(run=run_challenger_eval)

    serve = commands.add_parser("serve-mcp", help="offer the tools for one incident through MCP")
    serve.add_argument("case")
    serve.set_defaults(run=serve_mcp)

    attempt = commands.add_parser("try-mcp", help="start the MCP server and list or call its tools")
    attempt.add_argument("case")
    attempt.add_argument("--tool", default="")
    attempt.add_argument("--service", default="")
    attempt.set_defaults(run=try_mcp)

    args = parser.parse_args()
    try:
        args.run(args)
    except (FileNotFoundError, LLMError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped by you.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
