"""Offer RootSage's tools through MCP (Model Context Protocol).

MCP is a common plug for AI tools. Any app that supports it can now investigate
an incident with the same read-only tools, the same evidence ids and the same
verifier as our own agent. The tools themselves still live in tools.py.
"""
from __future__ import annotations

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError
from mcp.types import ToolAnnotations

from .taxonomy import ROOT_CAUSES
from .tools import Toolbox, ToolError, clip, service_of
from .verifier import Citation, Diagnosis, verify

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WITHOUT_SERVICE = ("list_pods", "list_deployments", "get_alerts")
WITH_SERVICE = ("describe_pod", "get_error_logs", "get_app_yaml", "get_dependencies")


def build_server(box: Toolbox) -> MCPServer:
    """One server serves one recorded incident. The true answer is never loaded into it."""
    server = MCPServer(
        "rootsage",
        instructions=f"Investigate a Kubernetes incident. Namespace: {box.incident.namespace}. "
                     f"Symptom: {box.incident.symptom} Every result has an evidence id such as E1. "
                     "Check your conclusion with check_diagnosis before you report it.",
        log_level="WARNING",
    )

    def run(name: str, *args: str) -> str:
        try:
            evidence = getattr(box, name)(*args)
        except ToolError as error:
            raise MCPToolError(str(error)) from error  # a clear message for the model, not a crash
        return f"[{evidence.id}]\n{clip(evidence.output)}"

    def add_plain(name: str) -> None:
        def tool() -> str:
            return run(name)
        server.add_tool(tool, name=name, description=getattr(Toolbox, name).__doc__, annotations=READ_ONLY)

    def add_for_service(name: str) -> None:
        def tool(service: str) -> str:
            return run(name, service_of(service))
        server.add_tool(tool, name=name, description=getattr(Toolbox, name).__doc__, annotations=READ_ONLY)

    for name in WITHOUT_SERVICE:
        add_plain(name)
    for name in WITH_SERVICE:
        add_for_service(name)

    def check_diagnosis(component: str, root_cause: str, evidence_ids: list[str], quotes: list[str]) -> str:
        if len(evidence_ids) != len(quotes):
            raise MCPToolError("Give exactly one quote for each evidence id.")
        citations = tuple(Citation(i, q) for i, q in zip(evidence_ids, quotes))
        verdict = verify(Diagnosis(service_of(component), root_cause, "", citations), box.evidence)
        if verdict.accepted:
            return "ACCEPTED: the proof is real. This does not guarantee that the conclusion is right."
        return "REJECTED: " + " ".join(verdict.problems)

    server.add_tool(
        check_diagnosis, annotations=READ_ONLY,
        description="Check that every quote is real evidence about the blamed component. Quotes must be exact. "
                    "Known root causes: " + ", ".join(ROOT_CAUSES),
    )
    return server
