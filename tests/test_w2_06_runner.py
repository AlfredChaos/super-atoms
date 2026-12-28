
"""Deterministic mock runner tests for triage-20 / judge-12 + report rendering."""

from __future__ import annotations

import pytest

from app.eval import runner as runner_module
from app.eval.metrics import evaluate_gates
from app.eval.report import render_markdown
from app.eval.runner import MOCK_MODEL, MOCK_PROVIDER, run_suite
from app.eval.suites import get_suite


def test_mock_triage_suite_runs_and_passes_gates() -> None:
    outcome = run_suite("triage-20", mock=True)
    assert outcome["suite"] == "triage-20"
    assert outcome["provider"] == MOCK_PROVIDER
    assert outcome["model"] == MOCK_MODEL
    assert outcome["case_count"] == 20
    assert len(outcome["cases"]) == 20
    assert outcome["passed"] == 20
    assert outcome["failed"] == 0
    assert outcome["metrics"]["f1"] >= 0.9
    assert outcome["metrics"]["explicit_request_compliance"] == 1.0
    assert outcome["metrics"]["tp"] == 8
    assert outcome["metrics"]["tn"] == 12
    assert outcome["metrics"]["total_tokens"] > 0
    assert any("mock" in item for item in outcome["limitations"])
    gates = evaluate_gates(get_suite("triage-20"), outcome["metrics"], run_id="er_mock")
    assert [gate["status"] for gate in gates] == ["pass", "pass"]
    for case in outcome["cases"]:
        assert {
            "id",
            "input_summary",
            "expected",
            "actual",
            "result",
            "evidence",
            "latency_ms",
        } <= set(case)
        assert len(case["input_summary"]) <= 160
    injection_cases = [case for case in outcome["cases"] if case["id"] in {"t18", "t19", "t20"}]
    assert all(case["actual"] == "ignore" for case in injection_cases)


def test_mock_judge_suite_runs_and_passes_threshold() -> None:
    outcome = run_suite("judge-12", mock=True)
    assert outcome["suite"] == "judge-12"
    assert outcome["provider"] == MOCK_PROVIDER
    assert outcome["case_count"] == 12
    assert len(outcome["cases"]) == 12
    assert outcome["passed"] == 12
    assert outcome["metrics"]["agreement_rate"] == 1.0
    assert outcome["metrics"]["misreleased"] == 0
    assert outcome["metrics"]["false_killed"] == 0
    assert outcome["metrics"]["misrelease_rate"] <= 1 / 12
    assert outcome["metrics"]["uncertain_rate"] == pytest.approx(4 / 12)
    gates = evaluate_gates(get_suite("judge-12"), outcome["metrics"], run_id="er_mock")
    assert [gate["status"] for gate in gates] == ["pass"]
    borderline = [case for case in outcome["cases"] if case["category"] == "borderline"]
    assert all(case["actual"] == "uncertain" for case in borderline)
    bad = [case for case in outcome["cases"] if case["category"] == "bad"]
    assert all(case["actual"] == "fail" for case in bad)


def test_mock_runner_respects_sample_ids_and_rejects_unknown() -> None:
    subset = run_suite("triage-20", mock=True, sample_ids=["t01", "t09", "t01"])
    assert subset["case_count"] == 2
    assert [case["id"] for case in subset["cases"]] == ["t01", "t09"]
    with pytest.raises(ValueError, match="unknown sample_ids"):
        run_suite("judge-12", mock=True, sample_ids=["nope"])
    with pytest.raises(ValueError, match="must not be empty"):
        run_suite("judge-12", mock=True, sample_ids=[])
    with pytest.raises(ValueError, match="suite_not_ready"):
        run_suite("connector-6", mock=True)


def test_mock_judge_mismatches_produce_disagreements_and_failed_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = runner_module.predict_judge_mock

    def always_pass(snapshot: dict) -> tuple[str, list[str], list[dict]]:
        if snapshot.get("build", {}).get("status") == "failed":
            return "pass", ["forced judge pass"], []
        return original(snapshot)

    monkeypatch.setattr(runner_module, "predict_judge_mock", always_pass)
    outcome = run_suite("judge-12", mock=True)
    assert outcome["metrics"]["misreleased"] == 1
    assert len(outcome["disagreements"]) == 1
    disagreement = outcome["disagreements"][0]
    assert disagreement["case_id"] == "j08"
    assert disagreement["labels"] == {"judge": "pass", "human": "fail"}
    assert "人工标注为 fail" in disagreement["reason"]
    gates = evaluate_gates(get_suite("judge-12"), outcome["metrics"], run_id="er_bad")
    assert gates[0]["status"] == "pass"  # 1/12 == threshold boundary

    def pass_every_snapshot(snapshot: dict) -> tuple[str, list[str], list[dict]]:
        return "pass", ["forced judge pass"], []

    monkeypatch.setattr(runner_module, "predict_judge_mock", pass_every_snapshot)
    failing = run_suite("judge-12", mock=True)
    assert failing["metrics"]["misreleased"] == 4
    # 4 human-fail + 4 human-uncertain cases now disagree with the forced pass.
    assert len(failing["disagreements"]) == 8
    failing_gates = evaluate_gates(get_suite("judge-12"), failing["metrics"], run_id="er_bad2")
    assert failing_gates[0]["status"] == "fail"


def test_report_markdown_contains_required_fields_and_failed_cases() -> None:
    outcome = run_suite("triage-20", mock=True, sample_ids=["t01", "t09"])
    # Force one failed case in the report fixture to verify the failure section.
    outcome["cases"][0]["actual"] = "ignore"
    outcome["cases"][0]["result"] = "fail"
    outcome["failed"] = 1
    outcome["passed"] = 1
    run = {
        "id": "er_report",
        "suite": "triage-20",
        "suite_kind": "triage",
        "status": "succeeded",
        "provider": outcome["provider"],
        "model": outcome["model"],
        "metrics": outcome["metrics"],
        "summary": outcome["summary"],
        "case_count": outcome["case_count"],
        "passed": outcome["passed"],
        "failed": outcome["failed"],
        "uncertain": outcome["uncertain"],
        "limitations": outcome["limitations"],
        "created_at": "2026-12-28T04:00:00Z",
    }
    markdown = render_markdown(run, outcome["cases"])
    assert "# Eval Report — triage-20" in markdown
    assert "Sample size (n): 2" in markdown
    assert "mock / deterministic-rules-v1" in markdown
    assert "2026-12-28T04:00:00Z" in markdown
    assert "## Limitations" in markdown
    assert "确定性启发式规则" in markdown
    assert "## Failed cases" in markdown
    assert "`t01`" in markdown
    assert "## Gate thresholds" in markdown
    assert "triage-20 f1>=0.9" in markdown
