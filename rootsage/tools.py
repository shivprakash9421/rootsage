"""Read-only diagnostic tools that replay a recorded incident.

Every successful call is stored in an EvidenceStore under an id (E1, E2, ...).
A diagnosis must cite these ids, which makes each claim checkable later.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .case import Incident

MAX_CHARS = 6000


@dataclass(frozen=True)
class Evidence:
    id: str
    tool: str
    args: dict
    output: str


@dataclass
class EvidenceStore:
    items: dict[str, Evidence] = field(default_factory=dict)

    def add(self, tool: str, args: dict, output: str) -> Evidence:
        evidence = Evidence(f"E{len(self.items) + 1}", tool, args, output)
        self.items[evidence.id] = evidence
        return evidence


class ToolError(Exception):
    """The call was invalid. The message is safe to show to the model."""


class Toolbox:
    def __init__(self, incident: Incident):
        self.incident = incident
        self.evidence = EvidenceStore()
        self._index: dict[tuple[str, str], object] = {}
        for key, value in incident.tool_cache.items():
            tool, sep, raw = key.partition(":")
            if sep and raw.startswith("{"):
                self._index[(tool, self._canonical(json.loads(raw)))] = value

    # ---- tools -------------------------------------------------------------

    def list_pods(self) -> Evidence:
        """List every pod with its readiness, status and restart count."""
        return self._record("list_pods", {}, self._resources("pods"))

    def list_deployments(self) -> Evidence:
        """List deployments with desired and available replicas."""
        return self._record("list_deployments", {}, self._resources("deployments"))

    def describe_pod(self, service: str) -> Evidence:
        """Show configuration, probes, last state and events for a service's pod."""
        for (tool, raw), value in self._index.items():
            args = json.loads(raw)
            if (
                tool == "DescribeResource"
                and args.get("resource_type") == "pods"
                and service_of(args.get("name", "")) == service
            ):
                return self._record("describe_pod", {"service": service}, value)
        raise ToolError(f"No pod found for service '{service}'.")

    def get_error_logs(self, service: str) -> Evidence:
        """Show grouped error patterns from a service's logs."""
        value = self._get("GetErrorLogs", namespace=self.incident.namespace, service_name=service)
        return self._record("get_error_logs", {"service": service}, value)

    def get_app_yaml(self, service: str) -> Evidence:
        """Show the deployed YAML configuration of a service."""
        return self._record("get_app_yaml", {"service": service}, self._get("GetAppYAML", app_name=service))

    def get_dependencies(self, service: str) -> Evidence:
        """Show which services call this one and which it calls."""
        value = self._get("GetServiceDependencies", service_name=service)
        return self._record("get_dependencies", {"service": service}, value)

    def get_alerts(self) -> Evidence:
        """Show active metric alerts."""
        return self._record("get_alerts", {}, self._get("GetAlerts"))

    # ---- helpers -----------------------------------------------------------

    @staticmethod
    def _canonical(args: dict) -> str:
        return json.dumps(args, sort_keys=True)

    def _get(self, tool: str, **args) -> object:
        try:
            return self._index[(tool, self._canonical(args))]
        except KeyError:
            raise ToolError(f"No recorded data for {tool} with {args}.") from None

    def _resources(self, kind: str) -> object:
        return self._get("GetResources", resource_type=kind, name="", namespace=self.incident.namespace)

    def _record(self, tool: str, args: dict, value: object) -> Evidence:
        text = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
        return self.evidence.add(tool, args, text.strip() or "(empty)")


def service_of(pod_name: str) -> str:
    """adservice-645c94d6-9jrbk -> adservice; ts-db-mysql-0 -> ts-db-mysql."""
    name = re.sub(r"-[a-z0-9]{6,10}-[a-z0-9]{5}$", "", pod_name)
    return name if name != pod_name else re.sub(r"-\d+$", "", pod_name)


def clip(text: str, limit: int = MAX_CHARS) -> str:
    """Shorten long output for a model, keeping the start and the end (events)."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n... [{len(text) - limit} characters hidden] ...\n{text[-half:]}"
