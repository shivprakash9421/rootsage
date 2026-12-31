import pytest

pytest.importorskip("langgraph")

from rootsage import team  # noqa: E402
from rootsage.case import DATA_ROOT, Incident, load_case  # noqa: E402
from rootsage.evaluate import evaluate, judge  # noqa: E402
from rootsage.llm import LLMError  # noqa: E402
from rootsage.retriever import Retriever  # noqa: E402
from rootsage.tools import Toolbox  # noqa: E402
from test_rag import DOCS, _blame  # noqa: E402
from test_rootsage import ScriptedModel  # noqa: E402

ERROR = "ERROR Port 80 is already in use"
ROW = "payment-7595dc65b4-ks62n 0/1 Running"
ASSIGN = ("assign", {"cluster": "check payment", "logs": "check payment"})
LOGS = ("get_error_logs", {"service": "payment"})
RIGHT = _blame("payment", "service_sidecar_port_conflict", "E4", ERROR)


def shop():
    listing = 'GetResources:{{"resource_type":"{}","name":"","namespace":"shop"}}'
    return Toolbox(Incident("t/9", "shop", "Service down.", {
        listing.format("pods"): f"NAME READY STATUS RESTARTS AGE\n{ROW} 3 (1m ago) 5m\nmysql-0 1/1 Running 0 5m",
        listing.format("deployments"): "NAME READY\npayment 0/1",
        "GetAlerts:{}": {"alerts": []},
        'GetErrorLogs:{"namespace":"shop","service_name":"payment"}': ERROR,
    }))


def report(evidence_id="", quote=""):
    return ("report", {"findings": [{"evidence_id": evidence_id, "quote": quote, "meaning": "abnormal"}] if quote else []})


def seen_by(model):
    return "\n".join(str(m["content"]) for m in model.seen)


def test_team_solves_an_incident_and_hands_findings_over():
    model = ScriptedModel(ASSIGN, report("E1", ROW), LOGS, report("E4", ERROR), RIGHT)
    result = team.investigate(shop(), model, knowledge=Retriever(DOCS))
    assert result.diagnosis.root_cause == "service_sidecar_port_conflict"
    assert result.retrieved[0] == "runbook/port"
    assert f'(logs) [E4] payment: "{ERROR}"' in seen_by(model) and "[K1] Port taken" in seen_by(model)


def test_invented_quotes_never_reach_a_colleague():
    fake = "ERROR the disk is on fire"
    model = ScriptedModel(ASSIGN, report(), LOGS, report("E4", fake), report("E4", ERROR), RIGHT)
    assert team.investigate(shop(), model).diagnosis
    assert fake not in seen_by(model) and ERROR in seen_by(model)


def test_specialist_cannot_use_a_tool_of_another_role():
    box = shop()
    model = ScriptedModel(ASSIGN, LOGS, report(), LOGS, report("E4", ERROR), RIGHT)  # first LOGS comes from cluster
    result = team.investigate(box, model)
    assert result.diagnosis and [s for s in result.steps if "get_error_logs" in s] == ["[logs] E4 get_error_logs(payment)"]


def test_diagnoser_can_send_a_specialist_back():
    ask = ("ask_specialist", {"specialist": "logs", "question": "What does payment log?"})
    model = ScriptedModel(ASSIGN, report("E1", ROW), report(), ask, LOGS, report("E4", ERROR), RIGHT)
    assert team.investigate(shop(), model).diagnosis


def test_questions_and_rounds_are_limited():
    ask = ("ask_specialist", {"specialist": "logs", "question": "Again?"})
    calls = [ASSIGN, report(), report()] + [ask, report()] * team.MAX_QUESTIONS + [ask] * team.DIAGNOSER_TURNS
    result = team.investigate(shop(), ScriptedModel(*calls))
    assert result.escalated and "rounds" in result.escalation_reason


def test_team_uses_the_same_final_gate_as_the_single_agent():
    wrong = _blame("payment", "service_sidecar_port_conflict", "E4", "this text was made up")
    result = team.investigate(shop(), ScriptedModel(ASSIGN, report(), LOGS, report(), wrong, wrong, wrong))
    assert result.escalated and len(result.rejected) == 3


def test_blaming_a_probe_shows_unread_logs_first():
    probe = _blame("payment", "readiness_probe_incorrect_port", "E1", ROW)
    result = team.investigate(shop(), ScriptedModel(ASSIGN, report("E1", ROW), report(), probe, RIGHT))
    assert result.diagnosis.root_cause == "service_sidecar_port_conflict"


class Silent:
    def chat(self, messages, tools):
        return {"content": "I think it is the network."}


def test_a_model_that_never_calls_tools_ends_in_an_escalation():
    assert team.investigate(shop(), Silent()).escalated


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_api_errors_stop_an_evaluation_cleanly():
    class Down:
        def chat(self, messages, tools):
            raise LLMError("limit reached")

    score, rows = evaluate(["trainticket/runtime/81"], lambda b: team.investigate(b, Down()))
    assert score.total == 0 and rows == []


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_team_works_on_a_real_incident():
    incident, truth = load_case("trainticket/runtime/81")
    clue = "Port 18885 was already in use"
    model = ScriptedModel(
        ("assign", {"cluster": "ts-cancel-service", "logs": "ts-cancel-service"}),
        ("describe_pod", {"service": "ts-cancel-service"}), report("E4", "Readiness probe failed: Get"),
        ("get_error_logs", {"service": "ts-cancel-service"}), report("E5", clue),
        _blame("ts-cancel-service", "service_sidecar_port_conflict", "E5", clue))
    assert judge(team.investigate(Toolbox(incident), model), truth) == "correct"


def test_error_lines_are_not_lost_when_a_specialist_reports_nothing():
    model = ScriptedModel(ASSIGN, report("E1", ROW), LOGS, report(), RIGHT)
    result = team.investigate(shop(), model, knowledge=Retriever(DOCS))
    assert ERROR in seen_by(model) and "added by code" in " ".join(result.steps)
    assert result.retrieved[0] == "runbook/port"
