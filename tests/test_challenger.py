import pytest

from rootsage import agent
from rootsage.case import DATA_ROOT, load_case
from rootsage.challenger import Challenger
from rootsage.evaluate import judge
from rootsage.knowledge import load_documents
from rootsage.retriever import Retriever
from rootsage.tools import Toolbox
from test_rag import READ_ONLY, _blame, _shop
from test_rootsage import ScriptedModel

DB_ROW = "mysql-0 1/1 Running"
VICTIM = _blame("payment", "db_readonly_mode", "E2", READ_ONLY)
DATABASE = ("submit_diagnosis", {"component": "mysql", "root_cause": "db_readonly_mode", "explanation": "x", "citations": [
    {"evidence_id": "E2", "quote": READ_ONLY}, {"evidence_id": "E1", "quote": DB_ROW}]})
START = (("list_pods", {}), ("get_error_logs", {"service": "payment"}))


def verdict(objection, evidence_id="", quote="", reason="payment only reports the fault of the database"):
    return ("verdict", {"objection": objection, "reason": reason, "evidence_id": evidence_id, "quote": quote})


def run(agent_calls, reviewer_calls, knowledge=None):
    model, reviewer = ScriptedModel(*agent_calls), ScriptedModel(*reviewer_calls)
    result = agent.investigate(_shop({"payment": READ_ONLY}), model, challenger=Challenger(reviewer, knowledge))
    return result, model, reviewer


def test_no_objection_lets_the_diagnosis_through():
    result, _, _ = run([*START, DATABASE], [verdict(False)])
    assert result.diagnosis.component == "mysql" and result.challenges == []


def test_a_proven_objection_makes_the_agent_reconsider():
    result, model, _ = run([*START, VICTIM, DATABASE], [verdict(True, "E2", READ_ONLY), verdict(False)])
    assert result.diagnosis.component == "mysql" and len(result.challenges) == 1
    assert "CHALLENGED" in model.seen[-1]["content"] and READ_ONLY in model.seen[-1]["content"]


def test_an_objection_with_invented_proof_is_dropped():
    fake = verdict(True, "E2", "ERROR the network cable is unplugged")
    result, model, _ = run([*START, DATABASE], [fake] * 4)
    assert result.diagnosis.component == "mysql" and result.challenges == []
    assert "CHALLENGED" not in str(model.seen)


def test_lasting_disagreement_goes_to_a_human():
    result, _, _ = run([*START, VICTIM, VICTIM], [verdict(True, "E2", READ_ONLY)] * 2)
    assert result.escalated and "still disagrees" in result.escalation_reason


def test_reviewer_may_look_for_new_evidence():
    result, _, _ = run([("list_pods", {}), _blame("payment", "mysql_invalid_port", "E1", "payment-7595dc65b4-ks62n 0/1"), DATABASE],
                       [("get_error_logs", {"service": "payment"}), verdict(True, "E2", READ_ONLY), verdict(False)])
    assert result.diagnosis.component == "mysql"
    assert "[challenger] E2 get_error_logs(payment)" in result.steps


def test_reviewer_sees_the_claim_but_not_the_reasoning():
    call = _blame("mysql", "db_readonly_mode", "E1", DB_ROW)
    call[1]["explanation"] = "my secret reasoning"
    _, _, reviewer = run([("list_pods", {}), call], [verdict(False)])
    file = reviewer.seen[1]["content"]
    assert "component: mysql" in file and DB_ROW in file and "secret" not in file


class Silent:
    def chat(self, messages, tools):
        return {"content": "Looks fine to me."}


def test_a_silent_reviewer_does_not_block_the_diagnosis():
    result = agent.investigate(_shop({"payment": READ_ONLY}), ScriptedModel(*START, DATABASE), challenger=Challenger(Silent()))
    assert result.diagnosis and "stands" in result.steps[-1]


def test_an_invented_workload_name_is_explained():
    result, _, _ = run([*START, _blame("database", "db_readonly_mode", "E2", READ_ONLY), DATABASE], [verdict(False)])
    assert result.diagnosis and "'database' is not the name of a workload here" in result.rejected[0]


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_real_case_9_is_corrected_and_the_reviewer_gets_the_right_runbook():
    incident, truth = load_case("trainticket/runtime/9")
    error = "The MySQL server is running with the --read-only option"
    right = ("submit_diagnosis", {"component": "tsdb-mysql", "root_cause": "db_readonly_mode", "explanation": "", "citations": [
        {"evidence_id": "E2", "quote": error}, {"evidence_id": "E1", "quote": "tsdb-mysql-0 3/3 Running"}]})
    model = ScriptedModel(("list_pods", {}), ("get_error_logs", {"service": "ts-payment-service"}),
                          _blame("ts-payment-service", "db_readonly_mode", "E2", error), right)
    reviewer = ScriptedModel(verdict(True, "E2", error), verdict(False))
    result = agent.investigate(Toolbox(incident), model, challenger=Challenger(reviewer, Retriever(load_documents("runbooks"))))
    assert judge(result, truth) == "correct"
    assert "The database workload, not the service that returned HTTP 500." in reviewer.seen[1]["content"]
