import pytest

from rootsage import agent
from rootsage.case import DATA_ROOT, load_case
from rootsage.challenge_eval import claims, evaluate_challenger, report
from rootsage.challenger import Challenger
from rootsage.evaluate import judge
from rootsage.knowledge import load_documents, load_split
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


def run(agent_calls, reviewer_calls, knowledge=None, style="ask"):
    model, reviewer = ScriptedModel(*agent_calls), ScriptedModel(*reviewer_calls)
    result = agent.investigate(_shop({"payment": READ_ONLY}), model, challenger=Challenger(reviewer, knowledge, style))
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
    result = agent.investigate(Toolbox(incident), model, challenger=Challenger(reviewer, Retriever(load_documents("runbooks")), "ask"))
    assert judge(result, truth) == "correct"
    assert "The database workload, not the service that returned HTTP 500." in reviewer.seen[1]["content"]


# ---- blind style: the reviewer does not know the claim ---------------------------

def opinion(component, cause="db_readonly_mode", evidence_id="E2", quote=READ_ONLY):
    return ("opinion", {"symptom_seen_in": "payment", "error_is_about": "the database", "component": component,
                        "root_cause": cause, "reason": "the database refuses writes", "evidence_id": evidence_id, "quote": quote})


def test_blind_reviewer_is_not_told_the_claim():
    _, _, reviewer = run([*START, DATABASE], [opinion("mysql")], style="blind")
    told = str(reviewer.seen)
    assert "CLAIM" not in told and READ_ONLY in told


def test_blind_agreement_lets_the_diagnosis_through():
    result, _, _ = run([*START, DATABASE], [opinion("mysql")], style="blind")
    assert result.diagnosis.component == "mysql" and "independently agrees" in result.steps[-1]


def test_blind_disagreement_corrects_a_blamed_victim_with_one_review():
    result, model, _ = run([*START, VICTIM, DATABASE], [opinion("mysql")], style="blind")
    assert result.diagnosis.component == "mysql" and len(result.challenges) == 1
    assert "was not told your answer, concludes mysql: db_readonly_mode" in model.seen[-1]["content"]


def test_blind_opinion_must_name_a_real_workload_and_a_real_quote():
    bad = [opinion("the database"), opinion("mysql", quote="ERROR invented by the reviewer"), opinion("mysql"), opinion("mysql")]
    result, _, _ = run([*START, VICTIM, DATABASE], bad[:3], style="blind")
    assert len(result.challenges) == 1 and result.diagnosis.component == "mysql"


def test_similar_names_are_suggested_for_an_invented_one():
    result, _, _ = run([*START, _blame("MySQL Database", "db_readonly_mode", "E2", READ_ONLY), DATABASE], [opinion("mysql")], style="blind")
    assert "Similar names: mysql." in result.rejected[0]


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_every_dev_case_gives_a_true_and_a_wrong_claim():
    for case_id in load_split()["dev"]:
        truth = load_case(case_id)[1]
        _, both = claims(case_id)
        assert (both["true"].component, both["true"].root_cause) == (truth.component, truth.root_cause)
        assert (both["wrong"].component, both["wrong"].root_cause) != (truth.component, truth.root_cause)


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_challenger_score_counts_catches_and_false_alarms():
    right = opinion("tsdb-mysql", "db_readonly_mode", "E1", "tsdb-mysql-0 3/3 Running")
    rows = evaluate_challenger(["trainticket/runtime/9"], Challenger(ScriptedModel(right)))
    assert [(r["claim"], r["ok"]) for r in rows] == [("wrong", True), ("true", True)]
    yes_man = Challenger(ScriptedModel(verdict(False), verdict(False)), style="ask")
    rows = evaluate_challenger(["trainticket/runtime/9"], yes_man)
    assert "caught       0 of 1" in report(rows) and "False alarms              0 of 1" in report(rows)


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_blind_input_never_contains_the_true_diagnosis_as_a_claim():
    evidence, both = claims("trainticket/runtime/9")
    texts = {k: Challenger(None)._case_file(evidence(), c) for k, c in both.items()}
    assert texts["true"] == texts["wrong"] and "db_readonly_mode" not in texts["true"]


@pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
def test_blind_reviewer_is_shown_services_without_pods():
    evidence, both = claims("trainticket/runtime/30")
    file = Challenger(None)._case_file(evidence(), both["true"])
    assert "ts-train-service 0/0 0 0 6m" in file.split("SERVICES WITHOUT ANY POD")[1][:200]
    other, both = claims("trainticket/runtime/9")
    assert "SERVICES WITHOUT ANY POD" not in Challenger(None)._case_file(other(), both["true"])
