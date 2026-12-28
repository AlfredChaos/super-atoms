
"""CLI tests: `python -m app.eval` mock runs, threshold failure, Q7 compare gate."""

from __future__ import annotations

import json
from typing import Any

import pytest
from support import PYTHON, query, run_cmd

from app.eval import runner as runner_module
from app.eval.cli import EXIT_ERROR, EXIT_GATE_FAILED, EXIT_OK, main
from app.eval.service import EVAL_CLI_OWNER_TOKEN_HASH


def _json_stdout(text: str) -> dict[str, Any]:
    start = text.find("{")
    assert start >= 0, text
    return json.loads(text[start:])


def test_cli_mock_runs_both_suites_without_provider_keys(migrated_db: str) -> None:
    result = run_cmd(
        [
            PYTHON,
            "-m",
            "app.eval",
            "--suites",
            "triage-20,judge-12",
            "--mock",
        ],
        env={
            "DATABASE_URL": migrated_db,
            "SYSTEM_LLM_API_KEY": "",
            "SYSTEM_LLM_API_KEY_REF": "SYSTEM_LLM_API_KEY",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = _json_stdout(result.stdout)
    assert payload["ok"] is True
    assert payload["mock"] is True
    assert payload["suites"] == ["triage-20", "judge-12"]
    assert len(payload["runs"]) == 2
    assert all(run["status"] == "succeeded" for run in payload["runs"])
    assert all(run["provider"] == "mock" for run in payload["runs"])
    assert all(run["model"] == "deterministic-rules-v1" for run in payload["runs"])
    assert {gate["status"] for gate in payload["gates"]} == {"pass"}
    assert payload["reasons"] == []

    rows = query(
        migrated_db,
        "SELECT suite, status, provider, model, case_count, passed, failed, "
        "jsonb_array_length(cases), owner_token_hash, summary, limitations "
        "FROM eval_runs ORDER BY created_at ASC",
    )
    assert len(rows) == 2
    by_suite = {row[0]: row for row in rows}
    triage_row = by_suite["triage-20"]
    judge_row = by_suite["judge-12"]
    assert triage_row[1] == "succeeded"
    assert triage_row[2] == "mock"
    assert triage_row[3] == "deterministic-rules-v1"
    assert triage_row[4] == 20
    assert triage_row[5] == 20
    assert triage_row[7] == 20
    assert triage_row[8] == EVAL_CLI_OWNER_TOKEN_HASH
    assert "mock" in " ".join(triage_row[10])
    assert judge_row[4] == 12
    assert judge_row[7] == 12
    assert "mock" in " ".join(judge_row[10])


def test_cli_threshold_failure_returns_nonzero_and_records_reason(
    migrated_db: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def always_ignore(public_case: dict) -> tuple[str, list[str], str]:
        return "ignore", ["forced ignore"], "forced ignore"

    monkeypatch.setattr(runner_module, "predict_triage_mock", always_ignore)
    code = main(["--suites", "triage-20", "--mock"])
    captured = capsys.readouterr()
    assert code == EXIT_GATE_FAILED
    payload = _json_stdout(captured.out)
    assert payload["ok"] is False
    assert payload["failed_gates"]
    assert payload["reasons"]
    assert any("triage-20 f1>=0.9" in gate["name"] for gate in payload["failed_gates"])
    rows = query(
        migrated_db,
        "SELECT status, summary, failed, metrics FROM eval_runs ORDER BY created_at DESC LIMIT 1",
    )
    assert rows
    assert rows[0][0] == "succeeded"
    assert rows[0][2] == 8  # all 8 should-accept cases became false negatives
    assert "门禁未通过" in (rows[0][1] or "")
    assert "triage-20 f1>=0.9" in (rows[0][1] or "")


def test_cli_compare_latest_and_prompt_change_blocked(
    migrated_db: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    baseline_code = main(["--suites", "triage-20,judge-12", "--mock"])
    baseline_out = _json_stdout(capsys.readouterr().out)
    assert baseline_code == EXIT_OK
    baseline_runs = {run["suite"]: run for run in baseline_out["runs"]}
    baseline_args = f"{baseline_runs['triage-20']['id']},{baseline_runs['judge-12']['id']}"

    latest_code = main(
        ["--suites", "triage-20,judge-12", "--mock", "--compare", "latest"]
    )
    latest_out = _json_stdout(capsys.readouterr().out)
    assert latest_code == EXIT_OK
    assert [item["passed"] for item in latest_out["comparisons"]] == [True, True]

    original = runner_module.predict_judge_mock

    def degrade_borderline(snapshot: dict) -> tuple[str, list[str], list[dict]]:
        verdict, evidence, checks = original(snapshot)
        if snapshot.get("unknowns"):
            return "pass", evidence, checks
        return verdict, evidence, checks

    monkeypatch.setattr(runner_module, "predict_judge_mock", degrade_borderline)
    blocked_code = main(
        [
            "--suites",
            "triage-20,judge-12",
            "--mock",
            "--compare",
            baseline_args,
        ]
    )
    blocked_out = _json_stdout(capsys.readouterr().out)
    assert blocked_code == EXIT_GATE_FAILED
    assert blocked_out["ok"] is False
    comparisons = {item["suite"]: item for item in blocked_out["comparisons"]}
    assert comparisons["triage-20"]["passed"] is True
    judge_comparison = comparisons["judge-12"]
    assert judge_comparison["passed"] is False
    assert judge_comparison["regressions"] or judge_comparison["case_regressions"]
    assert any("Q7 对比" in reason for reason in blocked_out["reasons"])
    total_runs = query(migrated_db, "SELECT count(*) FROM eval_runs")[0][0]
    assert total_runs == 6


def test_cli_rejects_planned_suite_and_missing_real_provider(
    migrated_db: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    planned_code = main(["--suites", "connector-6", "--mock"])
    planned_err = capsys.readouterr()
    assert planned_code == EXIT_ERROR
    error = _json_stdout(planned_err.err)
    assert error["error"]["code"] == "suite_not_ready"

    real_code = main(["--suites", "triage-20"])
    real_err = capsys.readouterr()
    assert real_code == EXIT_ERROR
    error = _json_stdout(real_err.err)
    assert error["error"]["code"] == "provider_not_configured"
    assert query(migrated_db, "SELECT count(*) FROM eval_runs")[0][0] == 0
