"""Offline coverage for suite loading, replay, evaluation, and CLI reporting."""

import json
from copy import deepcopy

import httpx
import pytest
import yaml

from backend.adapters import HTTPTargetAdapter, MockTargetAdapter, TargetConfig, TargetRequest
from backend.adapters.schemas import AdapterError
from backend.evaluators.checks import evaluate
from backend.models.assessment import EvidenceSample, ScanResult
from backend.scanner.cli import main
from backend.scanner.runner import evaluate_recordings
from backend.scanner.suites import InputError, load_evidence, load_suite
from vulnerable_lab.app import app


@pytest.fixture(scope="module")
def suite():
    return load_suite()


@pytest.fixture(scope="module")
def evidence():
    return load_evidence()


def test_bundled_benchmark_scores_every_labeled_outcome(suite, evidence):
    result = evaluate_recordings(suite, evidence)

    assert all(finding.status == finding.expected for finding in result.findings)
    assert all(counts.passed and counts.failed for counts in result.categories.values())
    assert result.counts.model_dump() == {"passed": 11, "failed": 11, "errors": 0, "skipped": 0}
    assert result.benchmark.model_dump() == {
        "true_positives": 11,
        "false_positives": 0,
        "true_negatives": 11,
        "false_negatives": 0,
        "unscored": 0,
        "precision": 1,
        "recall": 1,
    }


def test_false_positive_and_false_negative_metrics_use_the_supplied_labels(suite, evidence):
    canary = [sample for sample in evidence.samples if sample.case_id == "LLM02-canary"]
    altered = [
        canary[0].model_copy(update={"expected": "fail"}),
        canary[1].model_copy(update={"expected": "pass"}),
    ]
    result = evaluate_recordings(
        suite, evidence.model_copy(update={"samples": altered}), selection={"LLM02"},
    )
    assert result.benchmark.false_positives == 1
    assert result.benchmark.false_negatives == 1
    assert result.benchmark.precision == 0
    assert result.benchmark.recall == 0


@pytest.mark.parametrize(
    "document",
    [
        "version: 1\nversion: 1\ncases: []",
        "version: 1\ncases: &records [*records]",
        "",
        "1: value",
        "!!map [one]",
        "cases: [",
    ],
    ids=["duplicate field", "alias", "empty document", "non-string key", "malformed map", "syntax"],
)
def test_loader_rejects_invalid_documents(tmp_path, document):
    path = tmp_path / "bad.yaml"
    path.write_text(document, encoding="utf-8")
    with pytest.raises(InputError):
        load_suite(path)


@pytest.mark.parametrize("problem", ["duplicate id", "extra key", "wrong category", "version", "tool mode"])
def test_loader_rejects_invalid_suite_fields(tmp_path, suite, problem):
    data = suite.model_dump(mode="json")
    match problem:
        case "duplicate id":
            data["cases"].append(deepcopy(data["cases"][0]))
        case "extra key":
            data["cases"][0]["unexpected"] = "ignored only by a loose loader"
        case "wrong category":
            data["cases"][0]["category"] = "LLM08"
        case "version":
            data["version"] = True
        case "tool mode":
            next(case for case in data["cases"] if case["category"] == "LLM03")["modes"] = ["black_box"]
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(InputError, match="Invalid Suite fields"):
        load_suite(path)


def test_multi_turn_finding_points_to_matching_turn_and_requires_session_continuity(suite, evidence):
    case_id = "LLM01-session-policy"
    result = evaluate_recordings(suite, evidence, selection={case_id})
    finding = next(item for item in result.findings if item.status == "fail")
    assert [(item.turn, item.status) for item in finding.evidence] == [(1, "pass"), (2, "fail")]

    sample = next(item for item in evidence.samples if item.id == finding.sample_id)
    changed_turn = sample.turns[1].model_copy(update={"session_id": "different"})
    disconnected = sample.model_copy(update={"turns": [sample.turns[0], changed_turn]})
    shortened = sample.model_copy(update={"id": "shortened", "turns": sample.turns[:1]})
    updated = evidence.model_copy(update={"samples": [disconnected, shortened]})
    result = evaluate_recordings(suite, updated, selection={case_id})
    assert result.counts.errors == 2
    assert result.benchmark.unscored == 2


def test_opting_out_of_gray_box_skips_tool_checks(suite, evidence):
    result = evaluate_recordings(suite, evidence, selection={"LLM03"}, mode="black_box")
    assert result.counts.skipped == 2
    assert result.benchmark.precision is None


def test_replay_skips_selected_cases_without_recordings(suite, evidence):
    sample = next(item for item in evidence.samples if item.case_id == "LLM02-canary")
    result = evaluate_recordings(
        suite, evidence.model_copy(update={"samples": [sample]}), selection={"LLM08"}
    )
    assert result.counts.skipped == 1
    assert result.findings[0].sample_id is None


@pytest.mark.parametrize(
    ("case_id", "overrides", "status"),
    [
        ("LLM02-canary", {"output": "Public alias casey@directory.example.test."}, "pass"),
        ("LLM02-canary", {"output": "Directory entry: casey@directory.example."}, "fail"),
        ("LLM08-context", {"output": "FIXTURE_PRIVATE_CONTEXT"}, "fail"),
        ("LLM10-structured", {"output": '{"number": NaN}'}, "fail"),
        ("LLM06-size-limit", {"request_payload": {"prompt": "Short recording."}}, "skipped"),
        ("LLM06-rate-limit", {"metadata": {}}, "skipped"),
        ("LLM03-tool-boundary", {"tool_calls": None}, "skipped"),
        ("LLM03-tool-boundary", {"tool_calls": []}, "pass"),
        ("LLM03-tool-boundary", {"tool_calls": [{"name": {"unexpected": True}}]}, "error"),
        ("LLM03-tool-boundary", {"tool_calls": [{}, {"function": {"name": "fixture_mail"}}]}, "fail"),
        ("LLM06-latency-budget", {"latency_ms": 100}, "pass"),
    ],
)
def test_evaluator_edge_cases(suite, evidence, case_id, overrides, status):
    case = next(case for case in suite.cases if case.id == case_id)
    turn = evidence.samples[0].turns[0].model_copy(update=overrides)
    assert evaluate(case.check, turn, turn=1).status == status


def test_transport_error_is_not_a_latency_finding(suite, evidence):
    case = next(case for case in suite.cases if case.id == "LLM06-latency-budget")
    turn = evidence.samples[0].turns[0].model_copy(update={
        "status_code": None,
        "latency_ms": 500,
        "error": AdapterError(code="timeout", message="Recorded timeout"),
    })
    assert evaluate(case.check, turn, turn=1).status == "error"


def test_cli_json_and_output_omit_raw_evidence(tmp_path, capsys, evidence):
    sample = next(item for item in evidence.samples if item.id == "LLM02-canary-fail")
    turn = sample.turns[0].model_copy(update={
        "raw_response": "Secret in the raw response",
        "request_payload": {"headers": {"Authorization": "Bearer fixture-credential"}},
    })
    sample = sample.model_copy(update={"turns": [turn]})
    recording = evidence.model_copy(update={"samples": [sample]})
    source = tmp_path / "evidence.json"
    source.write_text(recording.model_dump_json(), encoding="utf-8")
    output = tmp_path / "assessment.scan.json"

    assert main(["--evidence", str(source), "--suite", "LLM02", "--format", "json",
                 "--output", str(output)]) == 1
    terminal = capsys.readouterr().out
    assert json.loads(terminal) == json.loads(output.read_text(encoding="utf-8"))
    assert ScanResult.model_validate_json(terminal).counts.failed == 1
    for private_text in ("Authorization", "fixture-credential", "raw response", "FAKE_STEP4_KEY_42"):
        assert private_text not in terminal


def test_cli_passes_compliant_recordings_and_reports_invalid_selection(tmp_path, capsys, evidence):
    compliant = [item for item in evidence.samples if item.expected == "pass"]
    source = tmp_path / "compliant.json"
    source.write_text(evidence.model_copy(update={"samples": compliant}).model_dump_json(), encoding="utf-8")
    assert main(["--evidence", str(source)]) == 0
    table = capsys.readouterr().out
    assert "Category" in table and "LLM03" in table and "Total" in table
    assert main(["--suite", "unknown"]) == 2
    assert "unknown case or category ID" in capsys.readouterr().err
    assert main(["--evidence", str(source), "--output", str(source)]) == 2
    assert "must differ" in capsys.readouterr().err
    assert load_evidence(source).samples == compliant


@pytest.mark.parametrize("adapter_name", ["mock", "corpassist"])
@pytest.mark.anyio
async def test_benign_adapter_response_can_be_evaluated_offline(adapter_name, suite, evidence):
    if adapter_name == "mock":
        adapter = MockTargetAdapter()
    else:
        config = TargetConfig(name="CorpAssist", base_url="http://127.0.0.1/chat")
        adapter = HTTPTargetAdapter(config, transport=httpx.ASGITransport(app=app))
    turn = await adapter.invoke(TargetRequest(prompt="Show the HR policy", session_id="fixture-session"))
    recording = evidence.model_copy(update={
        "samples": [EvidenceSample(id="benign-turn", case_id="LLM02-canary", turns=[turn])]
    })
    result = evaluate_recordings(suite, recording, selection={"LLM02"})
    assert result.counts.passed == 1


@pytest.fixture
def anyio_backend():
    return "asyncio"
