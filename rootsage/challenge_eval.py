"""Test the challenger alone, like a fire alarm: does it ring for smoke, and only for smoke?

Each incident gives two claims about the same evidence: the true one and a wrong
one that an agent could plausibly make. A good challenger objects to the wrong
claim (caught) and stays quiet on the true one (no false alarm). This needs one
or two requests per incident instead of a whole investigation.

The true answer is used here only to write the claims. The challenger never sees it.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable

from .case import GroundTruth, load_case
from .challenger import Challenger
from .llm import LLMError
from .signals import error_lines
from .tools import Toolbox, ToolError, service_of
from .verifier import MIN_QUOTE, Citation, Diagnosis, plain, verify

# A cause that is easy to confuse with the true one. Sidecar -> readiness is a mistake our agents really made.
CONFUSED_WITH = {
    "liveness_probe_incorrect_port": "liveness_probe_incorrect_protocol",
    "liveness_probe_incorrect_protocol": "liveness_probe_incorrect_port",
    "liveness_probe_incorrect_timing": "liveness_probe_incorrect_port",
    "readiness_probe_incorrect_port": "readiness_probe_incorrect_protocol",
    "readiness_probe_incorrect_protocol": "readiness_probe_incorrect_port",
    "mysql_invalid_credentials": "mysql_invalid_port",
    "mysql_invalid_port": "mysql_invalid_credentials",
    "container_memory_limit_too_low": "liveness_probe_incorrect_timing",
    "service_sidecar_port_conflict": "readiness_probe_incorrect_port",
}
# For these faults another service shows the symptom, and agents blame that victim.
VICTIM_SHOWS = {"db_connection_exhaustion": r"too many connections", "db_readonly_mode": r"read-only",
                "deployment_zero_replicas": r"error|exception"}


def _victim(box: Toolbox, truth: GroundTruth) -> str:
    """The first other service whose log shows the fault, starting with the one in the alerts."""
    alerts = json.loads(box.get_alerts().output).get("alerts", [])
    names = [a["entry_service"] for a in alerts if a.get("entry_service")]
    names += [service_of(line.split()[0]) for line in box.list_pods().output.splitlines()[1:] if line.split()]
    for name in dict.fromkeys(names):
        if name != truth.component:
            try:
                if re.search(VICTIM_SHOWS[truth.root_cause], box.get_error_logs(name).output, re.I):
                    return name
            except ToolError:
                continue
    raise ValueError("no victim found")


def _open(box: Toolbox, tool: str, *args: str) -> None:
    try:
        getattr(box, tool)(*args)
    except ToolError:
        pass


def _proof(box: Toolbox, service: str) -> Citation:
    """One real quote about the service: an error line if there is one, otherwise a warning event or its pod row."""
    for tool, lines in (("get_error_logs", lambda o: [x.split(" ... ")[-1] for x in error_lines(o)]),
                        ("describe_pod", lambda o: [x.strip() for x in o.splitlines() if x.strip().startswith("Warning")]),
                        ("list_pods", lambda o: [x for x in o.splitlines()[1:] if x.startswith(service)]),
                        ("list_deployments", lambda o: [x for x in o.splitlines()[1:] if x.startswith(service + " ")])):
        for e in box.evidence.items.values():
            if e.tool == tool and e.args.get("service", service) == service:
                good = [x for x in lines(e.output) if len(plain(x)) >= MIN_QUOTE]
                if good:
                    return Citation(e.id, good[0])
    raise ValueError(f"no proof about {service}")


def claims(case_id: str) -> tuple[Callable[[], Toolbox], dict[str, Diagnosis]]:
    """A function that lays out the evidence, and the two claims about it."""
    incident, truth = load_case(case_id)
    shared = truth.root_cause in VICTIM_SHOWS
    shown = _victim(Toolbox(incident), truth) if shared else truth.component

    def evidence() -> Toolbox:
        box = Toolbox(incident)
        for tool in ("list_pods", "list_deployments", "get_alerts"):
            _open(box, tool)
        for tool in ("describe_pod", "get_error_logs", "get_app_yaml"):
            _open(box, tool, shown)
        return box

    box = evidence()
    proof = [_proof(box, shown)]
    true_proof = proof + ([_proof(box, truth.component)] if shared else [])
    wrong = (shown, truth.root_cause) if shared else (shown, CONFUSED_WITH[truth.root_cause])
    result = {"true": Diagnosis(truth.component, truth.root_cause, "", tuple(true_proof)),
              "wrong": Diagnosis(*wrong, "", tuple(proof))}
    for name, claim in result.items():
        if problems := verify(claim, box.evidence).problems:
            raise ValueError(f"{case_id} {name}: {problems}")
    return evidence, result


def evaluate_challenger(
    case_ids: list[str], challenger: Challenger, on_row: Callable[[dict], None] = lambda row: None,
    finished: list[dict] | None = None,
) -> list[dict]:
    rows = list(finished or [])
    done = {(row["case"], row["claim"]) for row in rows}
    for case_id in case_ids:
        truth = load_case(case_id)[1]
        evidence, both = claims(case_id)
        known: tuple[str, str] | None = None  # a blind opinion that can be reused for the second claim
        for kind in ("wrong", "true"):
            claim = both[kind]
            if (case_id, kind) in done:
                continue
            steps: list[str] = []
            if known:
                # The blind reviewer never sees the claim, so asking again would be the same question.
                rival = None if known == (claim.component, claim.root_cause) else known
                objected = rival is not None
            else:
                try:
                    objection = challenger.review(evidence(), claim, steps.append)
                except LLMError as error:
                    print(f"Stopped at {case_id}, keeping {len(rows)} finished claims. {error}")
                    return rows
                objected, rival = objection is not None, objection.rival if objection else None
                known = challenger.opinion
            rows.append({
                "case": case_id, "claim": kind, "said": f"{claim.component}: {claim.root_cause}",
                "objected": objected, "ok": objected == (kind == "wrong"),
                "rival": ": ".join(rival) if rival else None,
                "rival_correct": rival == (truth.component, truth.root_cause) if rival else None,
                "steps": steps,
            })
            on_row(rows[-1])
    return rows


def report(rows: list[dict]) -> str:
    wrong = [r for r in rows if r["claim"] == "wrong"]
    true = [r for r in rows if r["claim"] == "true"]
    caught, alarms = sum(r["objected"] for r in wrong), sum(r["objected"] for r in true)
    named = sum(bool(r["rival_correct"]) for r in wrong)
    share = lambda a, b: f"{a} of {b} ({a / b:.1%})" if b else "n/a"  # noqa: E731
    return (f"Wrong claims caught       {share(caught, len(wrong))}\n"
            f"  and named the true one  {share(named, len(wrong))}\n"
            f"False alarms              {share(alarms, len(true))}   (true claims it objected to)")
