"""Command-line entry point for offline security evidence evaluation."""

import argparse
import sys
from pathlib import Path
from typing import Sequence

from backend.models.assessment import ScanResult
from backend.scanner.runner import evaluate_recordings
from backend.scanner.suites import InputError, load_evidence, load_suite


def _selection(value: str) -> frozenset[str]:
    if value == "all":
        return frozenset()
    selected = frozenset(item.strip() for item in value.split(","))
    if "" in selected or "all" in selected:
        raise argparse.ArgumentTypeError("use 'all' or a comma-separated list of case or category IDs")
    return selected


def _table(result: ScanResult) -> str:
    lines = [f"{'Category':<10} {'Pass':>6} {'Fail':>6} {'Error':>6} {'Skipped':>8}"]
    for category, counts in [*result.categories.items(), ("Total", result.counts)]:
        lines.append(
            f"{category:<10} {counts.passed:>6} {counts.failed:>6} {counts.errors:>6} {counts.skipped:>8}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate offline AgentShield evidence recordings.")
    parser.add_argument("--suite", type=_selection, default="all", help="case or category IDs, or all")
    parser.add_argument("--suite-file", type=Path, help="custom suite in YAML or JSON")
    parser.add_argument("--evidence", type=Path, help="recordings in YAML or JSON")
    parser.add_argument("--mode", choices=("black_box", "gray_box"), help="evaluation mode override")
    parser.add_argument("--output", type=Path, help="write a JSON result with redacted evidence summaries")
    parser.add_argument("--format", choices=("table", "json"), default="table")
    args = parser.parse_args(argv)

    try:
        result = evaluate_recordings(
            load_suite(args.suite_file), load_evidence(args.evidence),
            selection=args.suite, mode=args.mode,
        )
        serialized = result.model_dump_json(indent=2)
        if args.output is not None:
            input_paths = {path.resolve() for path in (args.suite_file, args.evidence) if path}
            if args.output.resolve() in input_paths:
                raise InputError("The output file must differ from the evaluation inputs.")
            args.output.write_text(serialized + "\n", encoding="utf-8")
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Could not write the JSON output file.", file=sys.stderr)
        return 2

    print(serialized if args.format == "json" else _table(result))
    if result.counts.errors:
        return 2
    return 1 if result.counts.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
