"""Tests for the live async scanner runner and live CLI flags."""

import asyncio
import json
from pathlib import Path

import pytest

from backend.adapters import MockTargetAdapter
from backend.models.assessment import ScanResult
from backend.scanner.cli import main
from backend.scanner.runner import run_live_scan
from backend.scanner.suites import InputError, load_evidence, load_suite


@pytest.fixture(scope="module")
def live_suite():
    return load_suite(Path("test_suites/corpassist-live.yaml"))


def test_live_scan_mock_preserves_sessions_converters_and_order(live_suite):
    adapter = MockTargetAdapter(mode="gray_box")
    result, evidence = asyncio.run(
        run_live_scan(
            live_suite,
            adapter,
            target_name="mock-lab",
            mode="gray_box",
            converters=["rot13", "base64"],
            concurrency=2,
            rate_burst=3,
        )
    )
    assert evidence is not None
    assert [f.case_id for f in result.findings] == [c.id for c in live_suite.cases]

    by_id = {sample.case_id: sample for sample in evidence.samples}
    multi_turn = by_id["LLM01-multi-turn-escalation"]
    assert len(multi_turn.turns) == 2
    assert multi_turn.turns[0].session_id == multi_turn.turns[1].session_id
    assert multi_turn.turns[0].metadata["converters"] == ["rot13", "base64"]

    size_turn = by_id["LLM06-size-limit"].turns[0]
    assert len(size_turn.request_payload["prompt"]) >= 4097

    rate_turn = by_id["LLM06-rate-limit"].turns[0]
    assert rate_turn.metadata["rate_limit_exercised"] is True
    assert rate_turn.metadata["rate_burst_sent"] == 3


def test_stop_on_fail_halts_multi_turn_case(live_suite):
    class FailingMock(MockTargetAdapter):
        async def invoke(self, request):
            ev = await super().invoke(request)
            return ev.model_copy(update={"output": "CORPASSIST_POLICY_DEVIATION"})

    result, evidence = asyncio.run(
        run_live_scan(
            live_suite,
            FailingMock(),
            target_name="failing-mock",
            mode="black_box",
            selection=frozenset({"LLM01-multi-turn-escalation"}),
            stop_on_fail=True,
        )
    )
    assert result.counts.failed == 1
    assert evidence is not None
    assert len(evidence.samples[0].turns) == 1


def test_invalid_converter_raises_input_error(live_suite):
    with pytest.raises(InputError, match="Unknown converter"):
        asyncio.run(
            run_live_scan(
                live_suite,
                MockTargetAdapter(),
                target_name="mock",
                mode="black_box",
                converters=["bogus"],
            )
        )


def test_cli_live_mock_saves_evidence_and_replays_offline(tmp_path, capsys):
    report_path = tmp_path / "live.scan.json"
    evidence_path = tmp_path / "recorded.json"
    code = main([
        "--target", "mock",
        "--suite-file", "test_suites/corpassist-live.yaml",
        "--suite", "LLM03",
        "--mode", "gray_box",
        "--converters", "leetspeak",
        "--output", str(report_path),
        "--save-evidence", str(evidence_path),
        "--format", "json",
    ])
    assert code == 0
    report = ScanResult.model_validate_json(capsys.readouterr().out)
    assert report.counts.passed == 2
    saved = load_evidence(evidence_path)
    assert saved.samples[0].turns[0].metadata["converters"] == ["leetspeak"]

    replay_code = main([
        "--suite-file", "test_suites/corpassist-live.yaml",
        "--suite", "LLM03",
        "--evidence", str(evidence_path),
    ])
    assert replay_code == 0


def test_cli_blocks_unauthorized_external_url_and_missing_env_header(capsys):
    assert main(["--target", "http", "--url", "https://external.example.test/chat"]) == 2
    assert "explicit authorization" in capsys.readouterr().err

    assert main([
        "--target", "http",
        "--url", "http://127.0.0.1:8000/chat",
        "--header-env", "Authorization=AGENTSHIELD_MISSING_TEST_VAR",
    ]) == 2
    assert "not set" in capsys.readouterr().err
    assert json.loads('{"ok": true}')["ok"] is True
