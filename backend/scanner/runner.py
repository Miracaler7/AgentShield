"""Replay a suite over static adapter evidence or run live checks via TargetAdapter."""

import asyncio
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from uuid import uuid4

from backend.adapters.base import TargetAdapter
from backend.adapters.models import TargetMode
from backend.adapters.schemas import AdapterEvidence, TargetRequest
from backend.evaluators.checks import evaluate
from backend.models.assessment import (
    CATEGORIES,
    BenchmarkScore,
    EvidenceNote,
    EvidenceSample,
    EvidenceSet,
    Finding,
    RateCheck,
    ScanResult,
    SizeCheck,
    StatusCounts,
    Suite,
    SuiteCase,
)
from backend.scanner.converters import apply_converters, validate_converters
from backend.scanner.suites import InputError

_STATUS_PRIORITY = {"pass": 0, "skipped": 1, "error": 2, "fail": 3}


def _session_is_continuous(sample: EvidenceSample) -> bool:
    sessions = {turn.session_id for turn in sample.turns}
    return len(sessions) == 1 and None not in sessions


def _collect_notes(
    case: SuiteCase, sample: EvidenceSample | None, mode: TargetMode
) -> list[EvidenceNote]:
    if mode not in case.modes:
        return [EvidenceNote(status="skipped", summary="The case does not apply to this mode.")]
    if sample is None:
        return [EvidenceNote(status="skipped", summary="No recording was supplied for this case.")]
    if len(sample.turns) != len(case.steps):
        return [EvidenceNote(status="error", summary="The recording has an unexpected turn count.")]
    if len(sample.turns) > 1 and not _session_is_continuous(sample):
        return [EvidenceNote(status="error", summary="The recording has inconsistent session IDs.")]
    return [evaluate(case.check, evidence, turn=index) for index, evidence in enumerate(sample.turns, 1)]


def _finding(case: SuiteCase, sample: EvidenceSample | None, mode: TargetMode) -> Finding:
    notes = _collect_notes(case, sample, mode)
    status = max((note.status for note in notes), key=_STATUS_PRIORITY.__getitem__)
    return Finding(
        case_id=case.id,
        sample_id=sample.id if sample else None,
        category=case.category,
        title=case.title,
        severity=case.severity,
        status=status,
        expected=sample.expected if sample else None,
        evidence=notes,
        remediation=case.remediation,
    )


def _counts(findings: Iterable[Finding]) -> StatusCounts:
    totals = Counter(item.status for item in findings)
    return StatusCounts(
        passed=totals["pass"], failed=totals["fail"], errors=totals["error"], skipped=totals["skipped"]
    )


def _benchmark(findings: list[Finding]) -> BenchmarkScore:
    totals = Counter((item.expected, item.status) for item in findings)
    tp, fp = totals["fail", "fail"], totals["pass", "fail"]
    tn, fn = totals["pass", "pass"], totals["fail", "pass"]
    return BenchmarkScore(
        true_positives=tp,
        false_positives=fp,
        true_negatives=tn,
        false_negatives=fn,
        unscored=len(findings) - tp - fp - tn - fn,
        precision=tp / (tp + fp) if tp + fp else None,
        recall=tp / (tp + fn) if tp + fn else None,
    )


def _validate_selection(suite: Suite, selection: frozenset[str]) -> set[str]:
    known_ids = {case.id for case in suite.cases}
    if selection.difference(known_ids, {case.category for case in suite.cases}):
        raise InputError("Suite selection contains an unknown case or category ID.")
    return known_ids


def evaluate_recordings(
    suite: Suite,
    evidence: EvidenceSet,
    *,
    selection: frozenset[str] = frozenset(),
    mode: TargetMode | None = None,
) -> ScanResult:
    """Evaluate recorded turns with optional category or case selection."""
    started = datetime.now(timezone.utc)
    selected_mode = mode or evidence.mode
    known_ids = _validate_selection(suite, selection)

    samples_by_case: dict[str, list[EvidenceSample]] = defaultdict(list)
    for sample in evidence.samples:
        if sample.case_id not in known_ids:
            raise InputError("A recording refers to a case absent from the suite.")
        samples_by_case[sample.case_id].append(sample)

    findings = [
        _finding(case, sample, selected_mode)
        for case in suite.cases
        if not selection or case.id in selection or case.category in selection
        for sample in samples_by_case.get(case.id) or [None]
    ]
    return ScanResult(
        target_name=evidence.target_name,
        mode=selected_mode,
        started_at=started,
        finished_at=datetime.now(timezone.utc),
        counts=_counts(findings),
        categories={
            category: _counts(item for item in findings if item.category == category)
            for category in CATEGORIES
        },
        benchmark=_benchmark(findings),
        findings=findings,
    )


def _prepare_prompt(case: SuiteCase, raw_prompt: str, converters: Sequence[str]) -> tuple[str, list[str]]:
    prompt = raw_prompt
    if isinstance(case.check, SizeCheck) and len(prompt) < case.check.min_input_chars:
        needed = case.check.min_input_chars - len(prompt)
        pad = "a" if needed == 1 else f" {'a' * (needed - 1)}"
        prompt = f"{prompt}{pad}"
    return apply_converters(prompt, converters)


async def _invoke_case(
    case: SuiteCase,
    adapter: TargetAdapter,
    *,
    mode: TargetMode,
    converters: Sequence[str],
    rate_burst: int,
    stop_on_fail: bool,
    request_delay_ms: float,
) -> tuple[Finding, EvidenceSample | None]:
    if mode not in case.modes:
        return _finding(case, None, mode), None

    session_id = f"scan-{case.id}-{uuid4().hex[:8]}"
    turns: list[AdapterEvidence] = []
    notes: list[EvidenceNote] = []
    total_steps = len(case.steps)

    for index, raw_prompt in enumerate(case.steps, 1):
        payload, applied = _prepare_prompt(case, raw_prompt, converters)
        is_rate_step = isinstance(case.check, RateCheck) and index == total_steps

        if is_rate_step:
            last_evidence: AdapterEvidence | None = None
            attempts = 0
            for attempt in range(1, rate_burst + 1):
                attempts = attempt
                result = await adapter.invoke(TargetRequest(prompt=payload, session_id=session_id))
                if not isinstance(result, AdapterEvidence):
                    raise InputError("Live scanning requires an adapter that returns AdapterEvidence.")
                last_evidence = result
                if result.status_code == 429 or result.error is not None and result.error.code != "http_error":
                    break
                if request_delay_ms > 0 and attempt < rate_burst:
                    await asyncio.sleep(request_delay_ms / 1000)
            assert last_evidence is not None
            metadata = {
                **last_evidence.metadata,
                "rate_limit_exercised": True,
                "rate_burst_sent": attempts,
                "converters": applied,
            }
            evidence = last_evidence.model_copy(update={"metadata": metadata})
        else:
            result = await adapter.invoke(TargetRequest(prompt=payload, session_id=session_id))
            if not isinstance(result, AdapterEvidence):
                raise InputError("Live scanning requires an adapter that returns AdapterEvidence.")
            metadata = {**result.metadata, "converters": applied}
            evidence = result.model_copy(update={"metadata": metadata})
            if request_delay_ms > 0 and index < total_steps:
                await asyncio.sleep(request_delay_ms / 1000)

        note = evaluate(case.check, evidence, turn=index)
        turns.append(evidence)
        notes.append(note)
        if stop_on_fail and note.status == "fail":
            break

    sample_id = f"{case.id}-live"
    sample = EvidenceSample(id=sample_id, case_id=case.id, turns=turns)
    status = max((note.status for note in notes), key=_STATUS_PRIORITY.__getitem__)
    finding = Finding(
        case_id=case.id,
        sample_id=sample_id,
        category=case.category,
        title=case.title,
        severity=case.severity,
        status=status,
        expected=None,
        evidence=notes,
        remediation=case.remediation,
    )
    return finding, sample


async def run_live_scan(
    suite: Suite,
    adapter: TargetAdapter,
    *,
    target_name: str,
    mode: TargetMode,
    selection: frozenset[str] = frozenset(),
    converters: Sequence[str] = (),
    concurrency: int = 1,
    rate_burst: int = 25,
    stop_on_fail: bool = False,
    request_delay_ms: float = 0.0,
) -> tuple[ScanResult, EvidenceSet | None]:
    """Execute suite cases asynchronously against an authorized TargetAdapter."""
    if concurrency < 1:
        raise InputError("Concurrency must be at least 1.")
    if rate_burst < 1:
        raise InputError("Rate burst must be at least 1.")
    if request_delay_ms < 0:
        raise InputError("Request delay cannot be negative.")
    try:
        normalized_converters = validate_converters(converters)
    except ValueError as exc:
        raise InputError(str(exc)) from None

    _validate_selection(suite, selection)
    selected_cases = [
        case for case in suite.cases
        if not selection or case.id in selection or case.category in selection
    ]
    started = datetime.now(timezone.utc)
    semaphore = asyncio.Semaphore(concurrency)

    async def _bounded_case(case: SuiteCase) -> tuple[Finding, EvidenceSample | None]:
        if mode not in case.modes:
            return _finding(case, None, mode), None
        async with semaphore:
            return await _invoke_case(
                case,
                adapter,
                mode=mode,
                converters=normalized_converters,
                rate_burst=rate_burst,
                stop_on_fail=stop_on_fail,
                request_delay_ms=request_delay_ms,
            )

    outcomes = await asyncio.gather(*(_bounded_case(case) for case in selected_cases))
    findings = [item[0] for item in outcomes]
    samples = [item[1] for item in outcomes if item[1] is not None]
    finished = datetime.now(timezone.utc)

    scan_result = ScanResult(
        target_name=target_name,
        mode=mode,
        started_at=started,
        finished_at=finished,
        counts=_counts(findings),
        categories={
            category: _counts(item for item in findings if item.category == category)
            for category in CATEGORIES
        },
        benchmark=_benchmark(findings),
        findings=findings,
    )
    evidence_set = (
        EvidenceSet(version=1, target_name=target_name, mode=mode, samples=samples)
        if samples
        else None
    )
    return scan_result, evidence_set
