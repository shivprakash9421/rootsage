"""Reduce an incident to the few lines that look abnormal.

Used in two places: to write past incidents into memory, and to build a search
query when retrieval is scored without an LLM. Names, addresses and times are
removed, because a memory should hold the pattern and not "currencyservice broke".
"""
from __future__ import annotations

import json
import re

from .tools import Toolbox, ToolError, service_of

MAX_SUSPECTS = 3
RECENT_MINUTES = 10
ERROR = re.compile(r"error|exception|denied|refused|failed|failure|too many|read-only|already in use|killed", re.I)
PATTERNS = [
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[.,\d]*(?:Z|[+-]\d\d:\d\d)?"), ""),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b|\b[0-9a-f]{12,}\b"), "<id>"),
    (re.compile(r'(malformed HTTP response) ".*'), r"\1"),
    (re.compile(r"/api/[^\s\"']+"), "<url>"),
    (re.compile(r"(<service>)-[a-z0-9]+-[a-z0-9]{5}(?![a-z0-9])"), r"\1"),
]


def _minutes(ago: str) -> float:
    units = {"d": 1440, "h": 60, "m": 1, "s": 1 / 60}
    return sum(int(n) * units[u] for n, u in re.findall(r"(\d+)([dhms])", ago))


def failing_now(pod_table: str) -> list[tuple[str, bool, str]]:
    """(service, is it ready, status line) for pods that are broken or restarted recently."""
    found = {}
    for line in pod_table.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 4 or cols[2] == "Completed":
            continue
        ready, _, wanted = cols[1].partition("/")
        ago = re.search(r"\((\S+) ago\)", line)
        restarted = cols[3] != "0" and (not ago or _minutes(ago[1]) <= RECENT_MINUTES)
        if ready != wanted or cols[2] != "Running" or restarted:
            state = f"Pod is {cols[2]}, {'ready' if ready == wanted else 'not ready'} ({cols[1]}), " \
                    f"{'restarting' if cols[3] != '0' else 'no restarts'}"
            found.setdefault(service_of(cols[0]), (ready == wanted, state))
    # Pods that are down come before pods that only restarted.
    return [(name, ready, state) for name, (ready, state) in sorted(found.items(), key=lambda x: x[1][0])]


def _strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


def error_lines(logs: str, limit: int = 4) -> list[str]:
    try:
        text = "\n".join(_strings(json.loads(logs)))
    except ValueError:
        text = logs
    lines = [_shorten(line.strip()) for line in text.splitlines() if " INFO " not in line and "\tat " not in line]
    return list(dict.fromkeys(line for line in lines if ERROR.search(line)))[:limit]


def _shorten(line: str, head: int = 100, tail: int = 200) -> str:
    """Keep the end of long lines: Java puts the real reason last."""
    return line if len(line) <= head + tail else f"{line[:head]} ... {line[-tail:]}"


def _pod_lines(description: str) -> list[str]:
    keep = []
    for line in (raw.strip() for raw in description.splitlines()):
        if re.match(r"(Liveness|Readiness):", line) or (line.startswith("Warning ") and "Startup probe" not in line):
            keep.append(re.sub(r"\s+", " ", re.sub(r"\S+ \(x\d+ over \S+\)|\s\S*\d[smhd]\s+(?=kubelet)", " ", line))[:400])
    return keep


def clean(text: str, names: set[str]) -> str:
    for name in sorted(names, key=len, reverse=True):
        text = text.replace(name, "<service>")
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    return re.sub(r"[ \t]+", " ", text)


def fingerprint(box: Toolbox) -> str:
    pods = box.list_pods().output
    deployments = box.list_deployments().output
    names = {service_of(line.split()[0]) for line in pods.splitlines()[1:]}
    names |= {line.split()[0] for line in deployments.splitlines()[1:]}
    lines = []

    for row in deployments.splitlines()[1:]:
        if row.split()[1] == "0/0":
            lines.append("Deployment shows READY 0/0 and has no pod")

    failing = failing_now(pods)
    if len(failing) > MAX_SUSPECTS:
        lines.append(f"Many services are failing at the same time ({len(failing)})")
    for service, ready, state in failing[:MAX_SUSPECTS]:
        pod = _pod_lines(_try(box.describe_pod, service))
        errors = error_lines(_try(box.get_error_logs, service))
        if ready and not errors and not any(line.startswith("Warning") for line in pod):
            continue  # It restarted earlier and has recovered.
        lines += [state, *pod, *errors]
    if not lines:
        lines.append("All pods look healthy but requests fail")
        lines += _follow_alerts(box, names)
    return clean("\n".join(dict.fromkeys(lines)), names)


def _follow_alerts(box: Toolbox, names: set[str]) -> list[str]:
    """No broken pod: read the logs of the alerting service, then of its dependencies."""
    alerts = json.loads(box.get_alerts().output).get("alerts", [])
    entries = list(dict.fromkeys(a["entry_service"] for a in alerts if a.get("entry_service")))
    nearby = [n for e in entries for n in sorted(names) if n != e and n in _try(box.get_dependencies, e)]
    return [line for s in dict.fromkeys(entries + nearby) for line in error_lines(_try(box.get_error_logs, s), 2)][:8]


def _try(tool, service: str) -> str:
    try:
        return tool(service).output
    except ToolError:
        return ""
