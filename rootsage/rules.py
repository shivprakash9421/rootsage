"""Rule-based baseline: the checks an engineer would try first.

It needs no model, and gives the score that the LLM agent has to beat.
The rules were written using Online Boutique cases only.
"""
from __future__ import annotations

import re

from .result import Result
from .tools import Toolbox, ToolError, service_of
from .verifier import Citation, Diagnosis, verify


def _line(text: str, *needles: str) -> str | None:
    for line in text.splitlines():
        if all(n in line for n in needles):
            return line.strip()
    return None


def unhealthy_services(pod_table: str) -> list[str]:
    found = []
    for line in pod_table.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 4 or cols[2] == "Completed":
            continue
        ready, _, wanted = cols[1].partition("/")
        if ready != wanted or cols[2] != "Running" or cols[3] != "0":
            found.append(service_of(cols[0]))
    return list(dict.fromkeys(found))


def classify(description: str) -> tuple[str, str, list[str]] | None:
    """Return (root cause, explanation, quotes) or None when no rule matches."""
    for marker in ("OOM-killed", "OOMKilled"):
        if line := _line(description, marker):
            return "container_memory_limit_too_low", "The container was killed for exceeding its memory limit.", [line]

    port = re.search(r"^\s*Port:\s+(\d+)/TCP", description, re.M)
    for probe in ("Liveness", "Readiness"):
        config = _line(description, f"{probe}:", "delay=")
        failure = _line(description, f"{probe} probe failed")
        if not config or not failure:
            continue
        name = probe.lower()
        if "malformed HTTP response" in failure:
            return f"{name}_probe_incorrect_protocol", f"The {name} probe speaks HTTP to a non-HTTP port.", [config, failure]
        target = re.search(r":(\d+)", config)
        if port and target and port[1] != target[1]:
            why = f"The {name} probe checks port {target[1]}, but the container listens on {port[1]}."
            return f"{name}_probe_incorrect_port", why, [config, failure]
        if probe == "Liveness" and "#failure=1" in config:
            return "liveness_probe_incorrect_timing", "The liveness probe restarts the container after one early failure.", [config, failure]
    return None


def investigate(box: Toolbox) -> Result:
    pods = box.list_pods()
    steps = [f"{pods.id} list_pods"]
    suspects = unhealthy_services(pods.output)
    for service in suspects:
        try:
            evidence = box.describe_pod(service)
        except ToolError as error:
            steps.append(f"describe_pod({service}): {error}")
            continue
        steps.append(f"{evidence.id} describe_pod({service})")
        if match := classify(evidence.output):
            cause, why, quotes = match
            diagnosis = Diagnosis(service, cause, why, tuple(Citation(evidence.id, q) for q in quotes))
            verdict = verify(diagnosis, box.evidence)
            if verdict.accepted:
                return Result(diagnosis, steps=steps)
            steps.extend(verdict.problems)
    reason = f"No rule explains the state of: {', '.join(suspects)}." if suspects else "Every pod looks healthy."
    return Result(None, reason, steps)
