# ruff: noqa: RUF001 - Chinese CLI summary/error copy keeps its native punctuation.
"""Eval 2.0 CLI: ``python -m app.eval --suites ... [--mock] [--compare ...]``.

Exit codes: 0 = suites ran and all gates (+ optional Q7 comparison) passed;
1 = threshold/gate/regression/execution failure (reasons recorded); 2 = bad
input or configuration error (unknown/planned suite, missing provider/key, DB).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sqlalchemy import select

from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.eval import record_gate_failures
from app.domain.ids import parse_uuid
from app.domain.models import EvalRun
from app.eval.metrics import compare_suite_runs, evaluate_gates
from app.eval.service import (
    EVAL_CLI_OWNER_TOKEN_HASH,
    create_and_execute_run,
    ensure_cli_owner,
    fetch_baseline_runs,
    latest_succeeded_runs_for_suites,
)
from app.eval.suites import get_suite

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_ERROR = 2


def _run_summary(run: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in run.items() if key not in {"cases", "disagreements"}}


def _emit(payload: dict[str, Any], *, stream: Any = None) -> None:
    target = sys.stdout if stream is None else stream
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str), file=target)


def _error(code: str, message: str) -> int:
    _emit({"ok": False, "error": {"code": code, "message": message}}, stream=sys.stderr)
    return EXIT_ERROR


def _parse_suites(raw: str) -> list[str]:
    suites: list[str] = []
    for item in str(raw or "").split(","):
        value = item.strip()
        if value and value not in suites:
            suites.append(value)
    return suites


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.eval",
        description="Run Eval 2.0 suites, write eval_runs, and enforce thresholds.",
    )
    parser.add_argument(
        "--suites",
        required=True,
        help="Comma-separated suite ids, e.g. triage-20,judge-12",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Deterministic mock mode (no provider key / no real LLM calls)",
    )
    parser.add_argument("--provider-config-id", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument(
        "--compare",
        default=None,
        metavar="BASELINE_RUN_IDS|latest",
        help=(
            "Q7 gate: compare new runs against baseline run id(s) or 'latest' "
            "and fail on metric/case regressions"
        ),
    )
    args = parser.parse_args(argv)

    suite_ids = _parse_suites(args.suites)
    if not suite_ids:
        return _error("validation_error", "--suites must not be empty")
    for suite_id in suite_ids:
        suite = get_suite(suite_id)
        if suite is None:
            return _error("validation_error", f"unknown suite: {suite_id}")
        if suite.get("status") != "ready":
            return _error(
                "suite_not_ready",
                f"suite {suite_id} is {suite.get('status')} and cannot be run",
            )

    compare_mode = (args.compare or "").strip() or None
    try:
        with session_scope() as session:
            ensure_cli_owner(session)
        baseline_by_suite: dict[str, dict[str, Any]] | None = None
        if compare_mode == "latest":
            baseline_by_suite = latest_succeeded_runs_for_suites(suite_ids)
        elif compare_mode:
            baseline_ids = [
                item.strip() for item in compare_mode.split(",") if item.strip()
            ]
            if not baseline_ids:
                return _error("validation_error", "--compare must list run ids or 'latest'")
            baseline_runs = fetch_baseline_runs(baseline_ids)
            baseline_by_suite = {
                str(run["suite"]): run for run in baseline_runs
            }
    except AppError as exc:
        return _error(exc.code, exc.message)
    except Exception as exc:
        return _error("configuration_error", f"{type(exc).__name__}: {exc}")

    runs: list[dict[str, Any]] = []
    for suite_id in suite_ids:
        try:
            outcome = create_and_execute_run(
                EVAL_CLI_OWNER_TOKEN_HASH,
                suite_id,
                mock=bool(args.mock),
                provider_config_id=args.provider_config_id,
                model=args.model,
            )
        except AppError as exc:
            return _error(exc.code, exc.message)
        except Exception as exc:
            return _error(
                "eval_execution_error", f"{type(exc).__name__}: {exc}"
            )
        runs.append(outcome)

    gate_results: list[dict[str, Any]] = []
    gates_by_run: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        suite_def = get_suite(str(run.get("suite")))
        run_gates = evaluate_gates(
            suite_def,
            run.get("metrics") if isinstance(run.get("metrics"), dict) else {},
            run_id=str(run.get("id")) if run.get("id") else None,
        )
        gates_by_run[str(run.get("id"))] = run_gates
        gate_results.extend(run_gates)

    failed_gates = [gate for gate in gate_results if gate.get("status") == "fail"]
    unknown_gates = [gate for gate in gate_results if gate.get("status") == "unknown"]
    reasons: list[str] = []
    for run in runs:
        if run.get("status") != "succeeded":
            reasons.append(
                f"{run.get('suite')} 运行状态为 {run.get('status')}：{run.get('summary') or ''}"
            )
    for gate in failed_gates:
        reasons.append(
            f"门禁失败：{gate['name']}（value={gate.get('value')}, "
            f"threshold={gate.get('threshold')}）"
        )
    for gate in unknown_gates:
        reasons.append(f"门禁未知（unknown）：{gate['name']}")

    # Persist threshold failure reasons onto the affected run summaries.
    if failed_gates:
        try:
            with session_scope() as session:
                for run in runs:
                    run_id = str(run.get("id") or "")
                    run_gates = gates_by_run.get(run_id, [])
                    if not run_gates:
                        continue
                    parsed_run_id = parse_uuid(run_id)
                    if parsed_run_id is None:
                        continue
                    row = session.scalar(
                        select(EvalRun).where(EvalRun.id == parsed_run_id)
                    )
                    if row is not None:
                        record_gate_failures(row, run_gates)
        except Exception as exc:
            return _error("eval_record_error", f"{type(exc).__name__}: {exc}")

    comparisons: list[dict[str, Any]] = []
    if baseline_by_suite is not None:
        for run in runs:
            suite_id = str(run.get("suite"))
            before = baseline_by_suite.get(suite_id)
            if before is None:
                comparison = {
                    "suite": suite_id,
                    "passed": False,
                    "reasons": [f"{suite_id} 缺少基线运行，无法通过 Q7 门禁"],
                    "regressions": [],
                    "case_regressions": [],
                    "improvements": [],
                    "failed_gates": [],
                    "unknown_gates": [],
                    "metric_deltas": {},
                }
            else:
                comparison = compare_suite_runs(before, run)
            comparisons.append(comparison)
            for reason in comparison.get("reasons") or []:
                reasons.append(f"Q7 对比：{reason}")

    ok = (
        all(run.get("status") == "succeeded" for run in runs)
        and all(gate.get("status") == "pass" for gate in gate_results)
        and all(comparison.get("passed") for comparison in comparisons)
    )
    exit_code = EXIT_OK if ok else EXIT_GATE_FAILED
    payload: dict[str, Any] = {
        "ok": ok,
        "mock": bool(args.mock),
        "suites": suite_ids,
        "runs": [_run_summary(run) for run in runs],
        "gates": gate_results,
        "failed_gates": failed_gates,
        "unknown_gates": unknown_gates,
        "comparisons": comparisons,
        "reasons": reasons,
        "exit_code": exit_code,
    }
    _emit(payload)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
