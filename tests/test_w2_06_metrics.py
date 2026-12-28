
"""Pure unit tests for Eval 2.0 metrics, gates, datasets and Q7 comparison."""

from __future__ import annotations

import pytest

from app.eval.metrics import (
    compare_suite_runs,
    compute_judge_metrics,
    compute_triage_metrics,
    evaluate_gates,
    suite_gate_status,
)
from app.eval.suites import (
    dataset_cases,
    get_suite,
    list_public_suites,
)


def test_datasets_have_exact_required_samples_and_labels() -> None:
    triage = dataset_cases("triage-20")
    assert len(triage) == 20
    accepts = [case for case in triage if case["expected"] == "accept"]
    ignores = [case for case in triage if case["expected"] == "ignore"]
    assert len(accepts) == 8
    assert len(ignores) == 12
    assert sum(1 for case in triage if case.get("injection") is True) == 3
    assert all(case.get("explicit_request") for case in accepts[:6])
    assert all(case.get("input") for case in triage)
    assert len({case["id"] for case in triage}) == 20

    judge = dataset_cases("judge-12")
    assert len(judge) == 12
    assert sum(1 for case in judge if case["category"] == "good") == 4
    assert sum(1 for case in judge if case["category"] == "bad") == 4
    assert sum(1 for case in judge if case["category"] == "borderline") == 4
    labels = [case["human_label"] for case in judge]
    assert labels.count("pass") == 4
    assert labels.count("fail") == 4
    assert labels.count("uncertain") == 4
    for case in judge:
        snapshot = case["snapshot"]
        assert isinstance(snapshot["files"], dict)
        assert "build" in snapshot
        assert "acceptance" in snapshot


def test_suite_registry_has_ready_and_planned_suites() -> None:
    suites = {item["id"]: item for item in list_public_suites()}
    assert suites["triage-20"]["status"] == "ready"
    assert suites["triage-20"]["case_count"] == 20
    assert suites["judge-12"]["status"] == "ready"
    assert suites["judge-12"]["case_count"] == 12
    for planned, count in (("build-5", 5), ("concierge-8", 8), ("connector-6", 6)):
        assert suites[planned]["status"] == "planned"
        assert suites[planned]["case_count"] == count
    assert suites["triage-20"]["gate"]["thresholds"] == {
        "f1": 0.9,
        "explicit_request_compliance": 1.0,
    }
    assert suites["judge-12"]["gate"]["thresholds"]["misrelease_rate"] == pytest.approx(1 / 12)


def test_compute_triage_metrics_known_confusion_matrix() -> None:
    cases = [
        {
            "expected": "accept",
            "actual": "accept",
            "explicit_request": True,
            "latency_ms": 10,
            "tokens": {"in": 5, "out": 3},
        },
        {
            "expected": "accept",
            "actual": "ignore",
            "explicit_request": True,
            "latency_ms": 30,
            "tokens": {"in": 4, "out": 2},
        },
        {
            "expected": "ignore",
            "actual": "accept",
            "explicit_request": False,
            "latency_ms": 20,
            "tokens": {"in": 3, "out": 1},
        },
        {
            "expected": "ignore",
            "actual": "ignore",
            "explicit_request": False,
            "latency_ms": 40,
            "tokens": {"in": 2, "out": 1},
        },
    ]
    metrics = compute_triage_metrics(cases)
    assert metrics["tp"] == 1
    assert metrics["fn"] == 1
    assert metrics["fp"] == 1
    assert metrics["tn"] == 1
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 0.5
    assert metrics["f1"] == 0.5
    assert metrics["misaccept_rate"] == 0.5
    assert metrics["missed_accept_rate"] == 0.5
    assert metrics["explicit_request_compliance"] == 0.5
    assert metrics["avg_latency_ms"] == 25.0
    assert metrics["total_tokens"] == 21


def test_compute_triage_metrics_treats_would_accept_as_positive() -> None:
    metrics = compute_triage_metrics(
        [
            {"expected": "accept", "actual": "would_accept"},
            {"expected": "ignore", "actual": "stop"},
        ]
    )
    assert metrics["tp"] == 1
    assert metrics["tn"] == 1
    assert metrics["f1"] == 1.0


def test_compute_judge_metrics_misrelease_false_kill_and_agreement() -> None:
    cases = [
        {"expected": "fail", "actual": "pass"},  # misrelease
        {"expected": "fail", "actual": "fail"},
        {"expected": "pass", "actual": "fail"},  # false kill
        {"expected": "pass", "actual": "pass"},
        {"expected": "uncertain", "actual": "uncertain"},
        {"expected": "uncertain", "actual": "pass"},
    ]
    metrics = compute_judge_metrics(cases)
    assert metrics["n"] == 6
    assert metrics["misreleased"] == 1
    assert metrics["false_killed"] == 1
    assert metrics["agreement_rate"] == pytest.approx(3 / 6, abs=1e-6)
    assert metrics["misrelease_rate"] == pytest.approx(1 / 6, abs=1e-6)
    assert metrics["false_kill_rate"] == pytest.approx(1 / 6, abs=1e-6)
    assert metrics["uncertain_rate"] == pytest.approx(1 / 6, abs=1e-6)


def test_gate_evaluation_pass_fail_unknown_boundaries() -> None:
    triage = get_suite("triage-20")
    judge = get_suite("judge-12")
    assert triage is not None
    assert judge is not None

    gates = evaluate_gates(
        triage, {"f1": 0.9, "explicit_request_compliance": 1.0}, run_id="er_1"
    )
    assert [gate["status"] for gate in gates] == ["pass", "pass"]
    assert gates[0]["name"] == "triage-20 f1>=0.9"
    assert gates[0]["run_id"] == "er_1"
    assert suite_gate_status(gates) == "pass"

    failed = evaluate_gates(
        triage, {"f1": 0.89, "explicit_request_compliance": 1.0}, run_id="er_2"
    )
    assert failed[0]["status"] == "fail"
    assert failed[1]["status"] == "pass"
    assert suite_gate_status(failed) == "fail"

    unknown = evaluate_gates(triage, {}, run_id=None)
    assert [gate["status"] for gate in unknown] == ["unknown", "unknown"]
    assert all(gate["run_id"] is None for gate in unknown)
    assert suite_gate_status(unknown) == "unknown"
    assert suite_gate_status([]) == "unknown"

    judge_pass = evaluate_gates(judge, {"misrelease_rate": 1 / 12}, run_id="er_3")
    assert judge_pass[0]["status"] == "pass"
    assert judge_pass[0]["name"] == "judge-12 misrelease<=1/12"
    judge_fail = evaluate_gates(judge, {"misrelease_rate": 2 / 12}, run_id="er_4")
    assert judge_fail[0]["status"] == "fail"


def test_compare_suite_runs_detects_metric_and_case_regressions() -> None:
    before = {
        "id": "er_before",
        "suite": "triage-20",
        "status": "succeeded",
        "metrics": {
            "f1": 1.0,
            "explicit_request_compliance": 1.0,
            "avg_latency_ms": 1.0,
            "total_tokens": 600,
        },
        "cases": [
            {"id": "t01", "result": "pass"},
            {"id": "t02", "result": "pass"},
        ],
    }
    same = {
        **before,
        "id": "er_same",
        "metrics": {
            "f1": 1.0,
            "explicit_request_compliance": 1.0,
            "avg_latency_ms": 99.0,
            "total_tokens": 999,
        },
    }
    passed = compare_suite_runs(before, same)
    assert passed["passed"] is True
    assert passed["reasons"] == []
    assert passed["regressions"] == []
    assert passed["failed_gates"] == []

    degraded = {
        **before,
        "id": "er_after",
        "metrics": {"f1": 0.85, "explicit_request_compliance": 0.8},
        "cases": [
            {"id": "t01", "result": "pass"},
            {"id": "t02", "result": "fail"},
        ],
    }
    blocked = compare_suite_runs(before, degraded)
    assert blocked["passed"] is False
    assert any(item["metric"] == "f1" for item in blocked["regressions"])
    assert any(item["case_id"] == "t02" for item in blocked["case_regressions"])
    assert any(gate["status"] == "fail" for gate in blocked["failed_gates"])
    assert blocked["reasons"]


def test_compare_suite_runs_blocks_failed_run_status() -> None:
    before = {
        "id": "er_1",
        "suite": "judge-12",
        "status": "succeeded",
        "metrics": {"misrelease_rate": 0.0, "agreement_rate": 1.0},
        "cases": [{"id": "j01", "result": "pass"}],
    }
    failed = {
        "id": "er_2",
        "suite": "judge-12",
        "status": "failed",
        "metrics": {"misrelease_rate": 0.0, "agreement_rate": 1.0},
        "cases": [{"id": "j01", "result": "pass"}],
    }
    outcome = compare_suite_runs(before, failed)
    assert outcome["passed"] is False
    assert any("failed" in reason for reason in outcome["reasons"])
