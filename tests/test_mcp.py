import asyncio

import pytest

pytest.importorskip("mcp")
from mcp import Client  # noqa: E402

from rootsage.case import DATA_ROOT, load_case  # noqa: E402
from rootsage.mcp_client import explore, server_command  # noqa: E402
from rootsage.mcp_server import build_server  # noqa: E402
from rootsage.tools import Toolbox  # noqa: E402
from test_rootsage import PROOF, box  # noqa: E402, F401


def session(box, *calls):  # noqa: F811
    """Call tools through a real MCP client, connected in memory."""
    async def run():
        async with Client(build_server(box)) as client:
            tools = (await client.list_tools()).tools
            return tools, [await client.call_tool(name, args) for name, args in calls]
    return asyncio.run(run())


def text(result):
    return result.content[0].text


def test_all_tools_are_offered_and_marked_read_only(box):  # noqa: F811
    tools, _ = session(box)
    assert {t.name for t in tools} == {"list_pods", "list_deployments", "get_alerts", "describe_pod", "get_error_logs",
                                       "get_app_yaml", "get_dependencies", "check_diagnosis"}
    assert all(t.annotations.read_only_hint for t in tools)


def test_results_carry_evidence_ids_and_are_stored(box):  # noqa: F811
    _, (pods, pod) = session(box, ("list_pods", {}), ("describe_pod", {"service": "payment"}))
    assert text(pods).startswith("[E1]") and text(pod).startswith("[E2]")
    assert list(box.evidence.items) == ["E1", "E2"]


def test_unknown_service_is_a_readable_error(box):  # noqa: F811
    _, (result,) = session(box, ("describe_pod", {"service": "ghost"}))
    assert result.is_error and "No pod found" in text(result)


def test_verifier_works_through_mcp(box):  # noqa: F811
    claim = {"component": "payment", "root_cause": "liveness_probe_incorrect_port", "evidence_ids": ["E1"]}
    _, (_, good, bad) = session(box, ("describe_pod", {"service": "payment"}),
                                ("check_diagnosis", {**claim, "quotes": [PROOF]}),
                                ("check_diagnosis", {**claim, "quotes": ["this text was made up"]}))
    assert text(good).startswith("ACCEPTED") and text(bad).startswith("REJECTED")


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_real_server_program_answers_and_never_sends_the_answer():
    case = "trainticket/runtime/84"
    truth = load_case(case)[1]
    seen = []
    assert asyncio.run(explore(server_command(case), "get_error_logs", truth.component, seen.append))
    assert "already in use" in seen[0]
    server = build_server(Toolbox(load_case(case)[0]))
    assert truth.component not in server.instructions and truth.root_cause not in server.instructions
