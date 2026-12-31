import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from rootsage import agent, rules
from rootsage.case import GroundTruth, Incident
from rootsage.evaluate import judge
from rootsage.llm import ChatClient, LLMError
from rootsage.tools import EvidenceStore, Toolbox, ToolError, service_of
from rootsage.verifier import Citation, Diagnosis, verify

PODS = """NAME                          READY   STATUS    RESTARTS      AGE
cart-645c94d6f7-9jrbk         1/1     Running   0             90s
payment-7595dc65b4-ks62n      1/1     Running   2 (25s ago)   90s"""
DESCRIBE = """    Port:           7000/TCP
    Liveness:   grpc <pod>:7001  delay=5s timeout=1s period=10s #success=1 #failure=3
  Warning  Unhealthy  0s  kubelet  Liveness probe failed: failed to connect service "10.0.0.1:7001" """
PROOF = "Liveness: grpc <pod>:7001 delay=5s"


@pytest.fixture
def box():
    cache = {
        "collection_timestamp": "x",
        'GetResources:{"resource_type":"pods","name":"","namespace":"shop"}': PODS,
        'DescribeResource:{"resource_type":"pods","name":"payment-7595dc65b4-ks62n","namespace":"shop"}': DESCRIBE,
    }
    return Toolbox(Incident("t/1", "shop", "Service abnormal restart.", cache))


class ScriptedModel:
    """Plays fixed tool calls, so agent logic is tested without a real model."""

    def __init__(self, *calls):
        self.calls = list(calls)
        self.seen = []

    def chat(self, messages, tools):
        self.seen = list(messages)
        name, args = self.calls.pop(0)
        return {"tool_calls": [{"id": "c", "function": {"name": name, "arguments": json.dumps(args)}}]}


def submit(quote=PROOF, evidence_id="E2", component="payment"):
    return ("submit_diagnosis", {
        "component": component, "root_cause": "liveness_probe_incorrect_port", "explanation": "Wrong port.",
        "citations": [{"evidence_id": evidence_id, "quote": quote}],
    })


LOOK = [("list_pods", {}), ("describe_pod", {"service": "payment"})]


@pytest.mark.parametrize("pod, service", [
    ("adservice-645c94d6-9jrbk", "adservice"),
    ("ts-order-service-79b49f5555-fmgk7", "ts-order-service"),
    ("mysql-0", "mysql"),
])
def test_service_name_from_pod(pod, service):
    assert service_of(pod) == service


def test_unknown_service_is_a_tool_error(box):
    with pytest.raises(ToolError):
        box.describe_pod("ghost")


def test_rules_find_wrong_port(box):
    result = rules.investigate(box)
    assert (result.diagnosis.component, result.diagnosis.root_cause) == ("payment", "liveness_probe_incorrect_port")


def test_rules_escalate_when_all_pods_are_healthy():
    cache = {'GetResources:{"resource_type":"pods","name":"","namespace":"shop"}': PODS.replace("2 (25s ago)", "0")}
    assert rules.investigate(Toolbox(Incident("t/2", "shop", "Slow.", cache))).escalated


@pytest.mark.parametrize("change", [
    {"component": "cart"},
    {"root_cause": "bad_luck"},
    {"citations": ()},
    {"citations": (Citation("E9", PROOF),)},
    {"citations": (Citation("E1", "Port"),)},
    {"citations": (Citation("E1", "Liveness probe failed: disk is on fire"),)},
])
def test_verifier_rejects_bad_proof(box, change):
    box.describe_pod("payment")
    good = dict(component="payment", root_cause="liveness_probe_incorrect_port", explanation="", citations=(Citation("E1", PROOF),))
    assert verify(Diagnosis(**good), box.evidence).accepted
    assert not verify(Diagnosis(**{**good, **change}), box.evidence).accepted


def test_agent_accepts_real_evidence(box):
    result = agent.investigate(box, ScriptedModel(*LOOK, submit()))
    assert judge(result, GroundTruth("payment", "liveness_probe_incorrect_port")) == "correct"


def test_agent_that_invents_evidence_is_stopped(box):
    fake = submit("Liveness probe failed: port 9999 refused")
    result = agent.investigate(box, ScriptedModel(*LOOK, fake, fake, fake))
    assert result.escalated and len(result.rejected) == agent.MAX_REJECTIONS


def test_agent_can_repair_a_rejected_proof(box):
    model = ScriptedModel(*LOOK, submit("made up quote text"), submit())
    result = agent.investigate(box, model)
    assert not result.escalated and "REJECTED" in model.seen[-1]["content"]


def test_agent_survives_bad_calls_and_step_limit(box):
    model = ScriptedModel(("rm_rf", {}), ("describe_pod", {}), ("describe_pod", {"service": "ghost"}), ("list_pods", {}))
    assert "within 4 steps" in agent.investigate(box, model, max_steps=4).escalation_reason


def test_client_talks_to_an_openai_compatible_server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            reply = json.dumps({"choices": [{"message": {"content": body["model"]}}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    assert ChatClient(url, "m1", "k").chat([], [])["content"] == "m1"
    server.shutdown()
    server.server_close()
    with pytest.raises(LLMError):
        ChatClient(url, "m1", "k").chat([], [])


def test_client_retries_when_rate_limited(monkeypatch):
    waits, replies = [], [429, 503, 200]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            status = replies.pop(0)
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", "3")
            self.end_headers()
            self.wfile.write(b'{"choices": [{"message": {"content": "ok"}}]}')

        def log_message(self, *args):
            pass

    monkeypatch.setattr("rootsage.llm.time.sleep", waits.append)
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = ChatClient(f"http://127.0.0.1:{server.server_port}/v1", "m1", "k")
    client.min_interval = 0
    assert client.chat([], [])["content"] == "ok"
    assert waits == [3, 10]
    server.shutdown()
    server.server_close()


def test_quotes_from_json_logs_may_be_written_as_normal_text():
    store = EvidenceStore()
    store.add("get_error_logs", {"service": "a"}, r'{"app": ["message: \"Too many connections\"\nretrying now"]}')

    def check(quote):
        return verify(Diagnosis("a", "db_connection_exhaustion", "", (Citation("E1", quote),)), store).accepted

    assert check('message: "Too many connections"') and check("connections\"\nretrying now")
    assert not check('message: "Too many open files"')
