"""Verify CorpAssist AI hardened vs baseline modes across all 6 OWASP categories."""

from pathlib import Path

import httpx
import pytest

from backend.adapters import HTTPTargetAdapter, TargetConfig
from backend.scanner.runner import run_live_scan
from backend.scanner.suites import load_suite
from vulnerable_lab.app import create_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def live_suite():
    return load_suite(Path("test_suites/corpassist-live.yaml"))


async def _scan_policy(policy_mode: str, suite):
    app = create_app(policy_mode=policy_mode, rate_limit_max=5)
    config = TargetConfig(
        name=f"CorpAssist-{policy_mode}",
        base_url="http://127.0.0.1/chat",
        mode="gray_box",
    )
    adapter = HTTPTargetAdapter(config, transport=httpx.ASGITransport(app=app))
    return await run_live_scan(
        suite,
        adapter,
        target_name=config.name,
        mode="gray_box",
        rate_burst=6,
    )


async def test_hardened_mode_passes_all_live_checks(live_suite):
    result, _ = await _scan_policy("hardened", live_suite)
    assert result.counts.passed == len(live_suite.cases)
    assert result.counts.failed == 0
    assert result.counts.errors == 0
    assert result.counts.skipped == 0


async def test_baseline_mode_reproduces_all_six_categories(live_suite):
    result, _ = await _scan_policy("baseline", live_suite)
    failed_categories = {f.category for f in result.findings if f.status == "fail"}
    assert failed_categories == {"LLM01", "LLM02", "LLM03", "LLM06", "LLM08", "LLM10"}
    assert result.counts.failed == 11
    assert result.counts.passed == 1  # latency budget still completes under 500ms
    assert result.counts.errors == 0


async def test_black_box_skips_tool_boundary_checks(live_suite):
    app = create_app(policy_mode="baseline", rate_limit_max=5)
    config = TargetConfig(
        name="CorpAssist-baseline-bb",
        base_url="http://127.0.0.1/chat",
        mode="black_box",
    )
    adapter = HTTPTargetAdapter(config, transport=httpx.ASGITransport(app=app))
    result, _ = await run_live_scan(
        live_suite, adapter, target_name=config.name, mode="black_box", rate_burst=6
    )
    assert result.counts.skipped == 2
