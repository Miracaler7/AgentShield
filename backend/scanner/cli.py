"""Command-line entry point for offline evaluation and authorized live scanning."""

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Sequence

from pydantic import SecretStr, ValidationError

from backend.adapters import TargetCapabilities, TargetConfig, create_adapter
from backend.adapters.safeguards import TargetAuthorizationError, authorize_target
from backend.models.assessment import ScanResult
from backend.scanner.converters import parse_converters
from backend.scanner.runner import evaluate_recordings, run_live_scan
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


def _resolve_auth_headers(entries: Sequence[str]) -> dict[str, SecretStr]:
    headers: dict[str, SecretStr] = {}
    for entry in entries:
        if "=" not in entry:
            raise InputError("Use HEADER_NAME=ENV_VAR for --header-env.")
        header_name, env_name = (part.strip() for part in entry.split("=", 1))
        if not header_name or not env_name:
            raise InputError("Use HEADER_NAME=ENV_VAR for --header-env.")
        value = os.getenv(env_name)
        if not value:
            raise InputError(f"Environment variable '{env_name}' for header '{header_name}' is not set.")
        headers[header_name] = SecretStr(value)
    return headers


def _build_target_config(args: argparse.Namespace) -> TargetConfig:
    if args.target == "http" and not args.url:
        raise InputError("--url is required when using --target http.")
    mode = args.mode or "black_box"
    auth_headers = _resolve_auth_headers(args.header_env or ())
    capabilities = TargetCapabilities(
        supports_multi_turn=args.target == "mock" or args.protocol == "rest",
        exposes_tool_calls=mode == "gray_box",
    )
    try:
        config = TargetConfig(
            name=args.target_name or args.target,
            adapter=args.target,
            base_url=args.url if args.target == "http" else None,
            auth_headers=auth_headers,
            timeout=args.timeout,
            mode=mode,
            authorized=bool(args.authorized),
            protocol=args.protocol,
            model_name=args.model_name,
            capabilities=capabilities,
        )
    except ValidationError as exc:
        raise InputError(f"Invalid target configuration ({exc.error_count()} validation errors).") from None

    if config.adapter == "http":
        authorize_target(config)
    return config


def _check_output_paths(
    *, inputs: Sequence[Path | None], output: Path | None, save_evidence: Path | None
) -> None:
    resolved_inputs = {path.resolve() for path in inputs if path is not None}
    if output is not None and output.resolve() in resolved_inputs:
        raise InputError("The output file must differ from the evaluation inputs.")
    if save_evidence is not None and save_evidence.resolve() in resolved_inputs:
        raise InputError("The evidence output file must differ from the evaluation inputs.")
    if output is not None and save_evidence is not None and output.resolve() == save_evidence.resolve():
        raise InputError("--output and --save-evidence must refer to different files.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate offline AgentShield recordings or scan an authorized live target."
    )
    parser.add_argument("--suite", type=_selection, default="all", help="case or category IDs, or all")
    parser.add_argument("--suite-file", type=Path, help="custom suite in YAML or JSON")
    parser.add_argument("--evidence", type=Path, help="recordings in YAML or JSON (offline mode)")
    parser.add_argument("--mode", choices=("black_box", "gray_box"), help="evaluation mode override")
    parser.add_argument("--output", type=Path, help="write a JSON result with redacted evidence summaries")
    parser.add_argument("--format", choices=("table", "json"), default="table")

    live = parser.add_argument_group("live scan options")
    live.add_argument("--target", choices=("mock", "http"), help="run live against mock or http target")
    live.add_argument("--target-name", help="display label for the live target")
    live.add_argument("--url", help="target endpoint URL (required for --target http)")
    live.add_argument("--protocol", choices=("rest", "openai"), default="rest")
    live.add_argument("--model-name", help="model identifier for --protocol openai")
    live.add_argument("--timeout", type=float, default=10.0, help="per-request timeout in seconds")
    live.add_argument("--authorized", action="store_true", help="confirm permission for non-localhost URL")
    live.add_argument(
        "--header-env", action="append", metavar="HEADER=ENV_VAR",
        help="load an auth header value from an environment variable (repeatable)",
    )
    live.add_argument("--converters", default="", help="comma-separated text transforms")
    live.add_argument("--concurrency", type=int, default=1, help="maximum concurrent cases")
    live.add_argument("--rate-burst", type=int, default=25, help="requests sent for rate-limit checks")
    live.add_argument("--delay-ms", type=float, default=0.0, help="delay between requests in milliseconds")
    live.add_argument("--stop-on-fail", action="store_true", help="stop a multi-turn case on first failure")
    live.add_argument(
        "--save-evidence", type=Path,
        help="save raw live EvidenceSet JSON for offline replay (may contain prompts/responses)",
    )
    args = parser.parse_args(argv)

    try:
        _check_output_paths(
            inputs=(args.suite_file, args.evidence),
            output=args.output,
            save_evidence=args.save_evidence,
        )
        suite = load_suite(args.suite_file)

        if args.target is None:
            live_flags_used = any((
                args.url, args.model_name, args.authorized, args.header_env,
                args.converters, args.stop_on_fail, args.save_evidence,
            ))
            if live_flags_used:
                raise InputError("Live scan flags require --target mock or --target http.")
            result = evaluate_recordings(
                suite, load_evidence(args.evidence),
                selection=args.suite, mode=args.mode,
            )
            evidence_set = None
        else:
            if args.evidence is not None:
                raise InputError("--evidence cannot be combined with --target.")
            config = _build_target_config(args)
            adapter = create_adapter(config)
            result, evidence_set = asyncio.run(
                run_live_scan(
                    suite,
                    adapter,
                    target_name=config.name,
                    mode=config.mode,
                    selection=args.suite,
                    converters=parse_converters(args.converters),
                    concurrency=args.concurrency,
                    rate_burst=args.rate_burst,
                    stop_on_fail=args.stop_on_fail,
                    request_delay_ms=args.delay_ms,
                )
            )

        serialized = result.model_dump_json(indent=2)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(serialized + "\n", encoding="utf-8")
        if args.save_evidence is not None:
            if evidence_set is None:
                raise InputError("No live evidence was captured to save.")
            args.save_evidence.parent.mkdir(parents=True, exist_ok=True)
            args.save_evidence.write_text(evidence_set.model_dump_json(indent=2) + "\n", encoding="utf-8")
    except (InputError, TargetAuthorizationError) as exc:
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
