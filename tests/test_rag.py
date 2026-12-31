import io
import json
from urllib.error import HTTPError

import pytest

from rootsage import agent
from rootsage.case import DATA_ROOT, Incident, load_case
from rootsage.evaluate import evaluate
from rootsage.knowledge import ROOT, Document, _benchmark_runbook, _own_runbook, load_documents, load_split
from rootsage.llm import ChatClient, LLMError
from rootsage.retriever import EmbeddingCache, Retriever, fuse, tokenize
from rootsage.signals import clean, error_lines, failing_now, fingerprint
from rootsage.taxonomy import ROOT_CAUSES
from rootsage.tools import Toolbox, service_of
from test_rootsage import LOOK, ScriptedModel, box, submit  # noqa: F401

needs_data = pytest.mark.skipif(not (DATA_ROOT / "benchmark").is_dir(), reason="benchmark data not downloaded")
DOCS = [
    Document("runbook/password", "Wrong password", "Access denied for user", "mysql_invalid_credentials"),
    Document("runbook/port", "Port taken", "PortInUseException: port already in use", "service_sidecar_port_conflict"),
    Document("incident/t/1", "Past incident", "Access denied for user, password wrong", "mysql_invalid_credentials"),
]


def fake_embed(text):
    """Two made-up meanings: login trouble, port trouble."""
    words = set(tokenize(text))
    return [float(bool(words & {"password", "access", "login", "denied"})), float(bool(words & {"port"})), 0.01]


def ids(hits):
    return [h.document.id for h in hits]


# ---- search ----------------------------------------------------------------

def test_tokenizer_splits_java_names_and_drops_numbers():
    assert tokenize("PortInUseException: Port 18885") == ["port", "use", "exception", "port"]


def test_keyword_search_finds_exact_error_text():
    assert ids(Retriever(DOCS).search("Port 18885 is already in use", 1)) == ["runbook/port"]


def test_vector_search_finds_meaning_that_keywords_miss():
    assert Retriever(DOCS).search("login trouble") == []
    assert "runbook/password" in ids(Retriever(DOCS, fake_embed, "vector").search("login trouble", 2))


def test_an_incident_cannot_find_itself():
    found = ids(Retriever(DOCS).search("Access denied for user", 3, exclude="t/1"))
    assert found == ["runbook/password"]


def test_fusion_prefers_documents_that_both_searches_like():
    scores = fuse([[0, 1, 2], [1, 2, 0]])
    assert max(scores, key=scores.get) == 1


def test_embeddings_are_cached_on_disk(tmp_path):
    calls = []
    embed = lambda text: calls.append(text) or [1.0, 2.0]  # noqa: E731
    path = tmp_path / "cache.json"
    assert EmbeddingCache(embed, "m", path)("hello") == EmbeddingCache(embed, "m", path)("hello")
    assert calls == ["hello"]
    EmbeddingCache(embed, "other-model", path)("hello")
    assert len(calls) == 2


def test_client_embeds_through_the_api(monkeypatch):
    client = ChatClient("http://x/v1", "m", "k")
    client.embed_model = "e1"
    monkeypatch.setattr(client, "_post", lambda path, body, interval: {"data": [{"embedding": [1, 2]}]}
                        if (path, body) == ("embeddings", {"model": "e1", "input": "hi"}) else {})
    assert client.embed("hi") == [1.0, 2.0]


# ---- signals ---------------------------------------------------------------

def test_old_restarts_are_not_reported_as_failing():
    table = "NAME READY STATUS RESTARTS AGE\ndb-0 3/3 Running 1 (8d ago) 8d\napi-645c94d6f7-9jrbk 1/2 Running 3 (47s ago) 5m"
    assert [name for name, _, _ in failing_now(table)] == ["api"]


def test_signals_hide_names_addresses_and_times():
    text = clean("2026-03-17T00:31:32.730+08:00 cart-645c94d6f7-9jrbk cannot reach 10.0.0.1", {"cart"})
    assert text.strip() == "<service> cannot reach <ip>"


def test_long_java_lines_keep_the_reason_at_the_end():
    line = "ERROR " + "x" * 500 + " Port 80 is already in use"
    assert error_lines(json.dumps({"app": [line]}))[0].endswith("Port 80 is already in use")


# ---- knowledge -------------------------------------------------------------

def test_own_runbooks_name_a_known_root_cause():
    paths = list((ROOT / "runbooks").glob("*.md"))
    assert len(paths) == 6 and all(_own_runbook(p).cause in ROOT_CAUSES for p in paths)


def test_benchmark_runbook_keeps_prose_and_drops_snippets(tmp_path):
    path = tmp_path / "oom_killed.yaml"
    path.write_text('---\ngeneral_description: |\n  Memory is too small.\ncases:\n  - id: 1\n    minimal_yaml_snippet:\n'
                    '      spec:\n        memory: 5Mi\n    trigger_condition: Limit exceeded\n', encoding="utf-8")
    document = _benchmark_runbook(path)
    assert document.cause == "container_memory_limit_too_low"
    assert "Memory is too small." in document.text and "Limit exceeded" in document.text and "5Mi" not in document.text


# ---- no answers may leak -----------------------------------------------------

def test_splits_do_not_overlap():
    split = load_split()
    cases = [c for part in split.values() for c in part]
    assert len(cases) == len(set(cases)) == 141


def test_past_incidents_come_only_from_the_memory_split():
    records = json.loads((ROOT / "incidents.json").read_text(encoding="utf-8"))
    assert {r["id"].removeprefix("incident/") for r in records} == set(load_split()["memory"])


@needs_data
def test_knowledge_covers_every_root_cause_and_names_no_faulty_service():
    documents = load_documents("all")
    assert {d.cause for d in load_documents("runbooks")} - {None} == set(ROOT_CAUSES)
    split = load_split()
    services = {load_case(c)[1].component for c in split["dev"] + split["test"]}
    past = " ".join(d.text for d in documents if d.id.startswith("incident/"))
    assert not [s for s in services if s in past]


@needs_data
def test_signals_never_contain_the_answer():
    for case_id in load_split()["dev"]:
        incident, truth = load_case(case_id)
        assert truth.root_cause not in fingerprint(Toolbox(incident))


# ---- agent -------------------------------------------------------------------

def test_agent_reads_hints_but_proves_with_evidence(box):  # noqa: F811
    seen = []
    model = ScriptedModel(*LOOK, ("search_knowledge", {"query": "port in use"}), submit())
    result = agent.investigate(box, model, knowledge=Retriever(DOCS), on_step=seen.append)
    assert not result.escalated and result.retrieved == ["runbook/port"]
    assert "[K1] Port taken" in model.seen[-1]["content"]
    assert seen == result.steps and len(seen) == 3


def test_a_hint_is_not_accepted_as_proof(box):  # noqa: F811
    cite_hint = submit("PortInUseException: port already in use", "K1")
    model = ScriptedModel(*LOOK, ("search_knowledge", {"query": "port in use"}), cite_hint, cite_hint, cite_hint)
    result = agent.investigate(box, model, knowledge=Retriever(DOCS))
    assert result.escalated and "not proof from this incident" in result.rejected[0]


def test_agent_without_knowledge_has_no_search_tool(box):  # noqa: F811
    names = [t["function"]["name"] for t in agent.tool_schemas()]
    assert "search_knowledge" not in names
    model = ScriptedModel(("search_knowledge", {"query": "x"}), *LOOK, submit())
    assert not agent.investigate(box, model).retrieved


@needs_data
def test_evaluation_reports_each_case_as_it_finishes():
    seen = []
    cases = load_split()["dev"][:2]
    evaluate(cases, lambda b: agent.investigate(b, ScriptedModel(("escalate", {"reason": "?"}))), seen.append)
    assert [row["case"] for row in seen] == cases


@needs_data
def test_interrupted_evaluation_continues_where_it_stopped():
    seen = []
    cases = load_split()["dev"][:2]
    earlier = [{"case": cases[0], "outcome": "correct"}]
    give_up = lambda b: agent.investigate(b, ScriptedModel(("escalate", {"reason": "?"})))  # noqa: E731
    score, rows = evaluate(cases, give_up, seen.append, earlier)
    assert [row["case"] for row in seen] == cases[1:] and len(rows) == 2
    assert (score.correct, score.escalated) == (1, 1)


def test_client_survives_a_long_busy_period_and_a_timeout(monkeypatch):
    replies = [TimeoutError()] + [HTTPError("u", 503, "busy", {}, io.BytesIO(b"")) for _ in range(7)] + [io.BytesIO(b'{"ok": 1}')]
    waits, messages = [], []

    def urlopen(request, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr("rootsage.llm.urllib.request.urlopen", urlopen)
    monkeypatch.setattr("rootsage.llm.time.sleep", waits.append)
    client = ChatClient("http://x/v1", "m", "k")
    client.on_wait = messages.append
    assert client._post("x", {}, 0) == {"ok": 1}
    assert max(waits) == 60 and len(messages) == 8


def _refuse(monkeypatch, window):
    """Answer every request like Gemini does when a free limit is reached."""
    body = json.dumps([{"error": {"code": 429, "message": "You exceeded your current quota", "details": [
        {"violations": [{"quotaId": f"GenerateRequests{window}PerProjectPerModel-FreeTier", "quotaValue": "20"}]},
        {"retryDelay": "31s"}]}}], indent=2).encode()
    waits = []

    def urlopen(request, timeout):
        raise HTTPError("u", 429, "quota", {}, io.BytesIO(body))

    monkeypatch.setattr("rootsage.llm.urllib.request.urlopen", urlopen)
    monkeypatch.setattr("rootsage.llm.time.sleep", waits.append)
    monkeypatch.setenv('LLM_MIN_SECONDS', '0')
    return ChatClient("http://x/v1", "some-model", "k"), waits


def test_daily_limit_stops_at_once_with_a_clear_message(monkeypatch):
    client, waits = _refuse(monkeypatch, "PerDay")
    with pytest.raises(LLMError, match=r"free limit for some-model \(20 requests\) is used up"):
        client.chat([], [])
    assert waits == [] and client.requests == 1


def test_minute_limit_waits_as_long_as_the_server_asks(monkeypatch):
    client, waits = _refuse(monkeypatch, "PerMinute")
    with pytest.raises(LLMError, match="You exceeded your current quota$"):
        client.chat([], [])
    assert set(waits) == {32}


# ---- guards added after the first measured runs ----------------------------------

def _shop(logs):
    pods = ("NAME READY STATUS RESTARTS AGE\npayment-7595dc65b4-ks62n 0/1 Running 3 (1m ago) 5m\n"
            "mysql-0 1/1 Running 0 5m")
    cache = {'GetResources:{"resource_type":"pods","name":"","namespace":"shop"}': pods}
    for service, text in logs.items():
        cache[f'GetErrorLogs:{{"namespace":"shop","service_name":"{service}"}}'] = text
    return Toolbox(Incident("t/1", "shop", "Service down.", cache))


def _blame(component, cause, evidence_id, quote):
    return ("submit_diagnosis", {"component": component, "root_cause": cause, "explanation": "x",
                                 "citations": [{"evidence_id": evidence_id, "quote": quote}]})


READ_ONLY = "ERROR server is running with the --read-only option"


def test_agent_may_not_switch_blame_only_to_please_the_verifier():
    shop = _shop({"payment": READ_ONLY})
    model = ScriptedModel(
        ("list_pods", {}), ("get_error_logs", {"service": "payment"}),
        _blame("mysql", "db_readonly_mode", "E2", READ_ONLY),    # right, but the quote does not name mysql
        _blame("payment", "db_readonly_mode", "E2", READ_ONLY),  # wrong, but the old verifier accepted it
        _blame("mysql", "db_readonly_mode", "E1", "mysql-0 1/1 Running"))
    result = agent.investigate(shop, model)
    assert result.diagnosis.component == "mysql"
    assert "add this line from E1: 'mysql-0 1/1 Running 0 5m'" in result.rejected[0] and "without new evidence" in result.rejected[1]


def test_blame_may_change_after_new_evidence():
    shop = _shop({"payment": READ_ONLY})
    model = ScriptedModel(
        ("list_pods", {}), _blame("mysql", "db_readonly_mode", "E1", "payment-7595dc65b4-ks62n 0/1"),
        ("get_error_logs", {"service": "payment"}), _blame("payment", "mysql_invalid_port", "E2", READ_ONLY))
    assert agent.investigate(shop, model).diagnosis.component == "payment"


def test_pod_names_count_as_their_service():
    model = ScriptedModel(("list_pods", {}), _blame("mysql-0", "db_readonly_mode", "E1", "mysql-0 1/1 Running"))
    assert agent.investigate(_shop({}), model).diagnosis.component == "mysql"


def test_logs_are_shown_before_a_probe_is_blamed():
    row = "payment-7595dc65b4-ks62n 0/1 Running"
    error = "ERROR Port 80 is already in use"
    model = ScriptedModel(("list_pods", {}), _blame("payment", "readiness_probe_incorrect_port", "E1", row),
                          _blame("payment", "service_sidecar_port_conflict", "E2", error))
    result = agent.investigate(_shop({"payment": error}), model)
    assert result.diagnosis.root_cause == "service_sidecar_port_conflict"
    assert result.rejected == [] and "added by code" in result.steps[-1]


def test_probe_can_be_blamed_at_once_when_the_logs_are_clean():
    blame = _blame("payment", "readiness_probe_incorrect_port", "E1", "payment-7595dc65b4-ks62n 0/1 Running")
    assert agent.investigate(_shop({"payment": "[]"}), ScriptedModel(("list_pods", {}), blame)).diagnosis


@needs_data
def test_cleaning_pod_names_never_damages_a_service_name():
    names = {load_case(c)[1].component for part in load_split().values() for c in part}
    assert all(service_of(name) == name for name in names)


def test_vector_search_is_the_default_only_with_an_embedding_model():
    assert Retriever(DOCS).method == "keyword"
    assert Retriever(DOCS, fake_embed).method == "vector"
