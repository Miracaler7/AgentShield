"""Replay a suite over static adapter evidence."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone

from backend.adapters.models import TargetMode
from backend.evaluators.checks import evaluate
from backend.models.assessment import (
    CATEGORIES,
    BenchmarkScore,
    EvidenceNote,
    EvidenceSample,
    EvidenceSet,
    Finding,
    ScanResult,
    StatusCounts,
    Suite,
    SuiteCase,
)
from backend.scanner.suites import InputError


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
    priority = {"pass": 0, "skipped": 1, "error": 2, "fail": 3}
    status = max((note.status for note in notes), key=priority.__getitem__)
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
    known_ids = {case.id for case in suite.cases}
    if selection.difference(known_ids, {case.category for case in suite.cases}):
        raise InputError("Suite selection contains an unknown case or category ID.")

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
