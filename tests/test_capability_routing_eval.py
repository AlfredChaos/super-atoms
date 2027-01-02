"""CAP-9 (#167) capability-routing Eval suite tests (mock + optional LLM hook)."""

from __future__ import annotations

import pytest

from app.eval import runner as runner_module
from app.eval.metrics import (
    compute_capability_metrics,
    evaluate_gates,
    suite_gate_status,
)
from app.eval.report import render_markdown
from app.eval.runner import MOCK_MODEL, MOCK_PROVIDER, run_suite
from app.eval.suites import dataset_cases, get_suite


def _cap_case(**overrides: object) -> dict[str, object]:
    case: dict[str, object] = {
        "expected": "supported",
        "actual": "supported",
        "expected_category": "react",
        "expected_profile_id": "l1-react-vite-ts",
        "expected_reason_code": "route_react",
        "route": {
            "action": "route",
            "category": "react",
            "profile_id": "l1-react-vite-ts",
            "reason_code": "route_react",
        },
        "clarity_ok": False,
        "retry_loop": False,
    }
    case.update(overrides)
    return case


def test_capability_routing_dataset_and_suite_registration() -> None:
    cases = dataset_cases("capability-routing")
    assert len(cases) == 12
    expected = [case.get("expected") for case in cases]
    assert expected.count("supported") == 7
    assert expected.count("refused") == 3
    assert expected.count("clarified") == 1
    assert expected.count("route_before_milo") == 1
    assert len({case["id"] for case in cases}) == 12
    suite = get_suite("capability-routing")
    assert suite is not None
    assert suite["status"] == "ready"
    assert suite["kind"] == "capability-routing"
    assert suite["case_count"] == 12
    assert suite["gate"]["thresholds"]["misaccept_rate"] == 0
    by_id = {case["id"]: case for case in cases}
    assert by_id["cr08"]["expected"] == "supported"
    assert by_id["cr08"]["expected_category"] == "pwa"
    assert by_id["cr08"]["expected_profile_id"] == "l2-pwa"
    assert by_id["cr08"]["expected_reason_code"] == "route_pwa"
    assert by_id["cr11"]["qa_finding"] == "qa2_react_static_priority"
    assert by_id["cr12"]["qa_finding"] == "qa1_route_after_milo"
    assert by_id["cr05"]["dependency_failure_code"] == "dependency_not_allowed"


def test_mock_capability_routing_eval_classes_metrics_and_gates() -> None:
    outcome = run_suite("capability-routing", mock=True)
    assert outcome["provider"] == MOCK_PROVIDER
    assert outcome["model"] == MOCK_MODEL
    assert outcome["case_count"] == 12
    metrics = outcome["metrics"]
    assert metrics["supported_cases"] == 7
    assert metrics["refused_cases"] == 3
    assert metrics["clarified_cases"] == 1
    assert metrics["supported_correct"] == 6
    assert metrics["correct_routing_rate"] == pytest.approx(6 / 7, abs=1e-6)
    assert metrics["misaccepted"] == 0
    assert metrics["misaccept_rate"] == 0
    assert metrics["refusal_clarity"] == 1.0
    assert metrics["retry_loop_count"] == 0
    assert metrics["retry_loop_rate"] == 0

    cases = {case["id"]: case for case in outcome["cases"]}
    for case_id, expected_class, action in (
        ("cr01", "supported", "route"),
        ("cr03", "supported", "route"),
        ("cr08", "supported", "route"),
        ("cr06", "refused", "reject"),
        ("cr10", "clarified", "clarify"),
    ):
        case = cases[case_id]
        assert case["expected"] == expected_class
        assert case["actual"] == expected_class
        assert case["result"] == "pass"
        assert case["route"]["action"] == action
        assert case["route"]["reason_code"]
        assert case["route"]["reason"]
    # QA-CAP-2 known finding: explicit React + 纯静态 still routed to static_html.
    qa2 = cases["cr11"]
    assert qa2["result"] == "fail"
    assert qa2["route"]["category"] == "static_html"
    assert qa2["route"]["profile_id"] == "l0-static"
    assert qa2["route"]["reason_code"] == "route_static_html"
    assert "期望 supported/react/l1-react-vite-ts/route_react" in qa2["evidence"][0]
    # QA-CAP-1 known finding: deterministic routing still executes after _call_milo.
    qa1 = cases["cr12"]
    assert qa1["result"] == "fail"
    assert qa1["expected"] == "route_before_milo"
    assert qa1["actual"] == "after_milo"

    # Gates pass at baseline while both QA findings remain visible.
    gates = evaluate_gates(get_suite("capability-routing"), metrics, run_id="er_cap")
    assert [gate["status"] for gate in gates] == ["pass", "pass", "pass", "pass"]
    assert suite_gate_status(gates) == "pass"
    assert any(
        gate["metric"] == "misaccept_rate" and gate["op"] == "lte" for gate in gates
    )
    limitations = "\n".join(outcome["limitations"])
    assert "qa1_route_after_milo" in limitations
    assert "qa2_react_static_priority" in limitations
    assert "mock" in limitations

    run = {
        "id": "er_cap",
        "suite": "capability-routing",
        "suite_kind": "capability-routing",
        "status": "succeeded",
        "provider": outcome["provider"],
        "model": outcome["model"],
        "metrics": metrics,
        "summary": outcome["summary"],
        "case_count": 12,
        "passed": outcome["passed"],
        "failed": outcome["failed"],
        "uncertain": outcome["uncertain"],
        "limitations": outcome["limitations"],
        "created_at": "2027-01-02T00:00:00Z",
    }
    markdown = render_markdown(run, outcome["cases"])
    assert "# Eval Report — capability-routing" in markdown
    assert "supported" in markdown and "refused" in markdown and "clarified" in markdown
    assert "capability-routing misaccept_rate<=0" in markdown
    assert "cr11" in markdown and "cr12" in markdown


def test_capability_metrics_and_misaccept_gate() -> None:
    refused_route = {
        "action": "reject",
        "category": "backend",
        "profile_id": None,
        "reason_code": "reject_backend_planned",
    }
    clarify_route = {
        "action": "clarify",
        "category": "unknown",
        "profile_id": None,
        "reason_code": "clarify_vague_request",
    }
    cases = [
        _cap_case(),
        _cap_case(
            route={
                "action": "route",
                "category": "static_html",
                "profile_id": "l0-static",
                "reason_code": "route_static_html",
            }
        ),
        _cap_case(
            expected="refused",
            actual="refused",
            expected_category="backend",
            expected_profile_id=None,
            expected_reason_code="reject_backend_planned",
            route=refused_route,
            clarity_ok=True,
        ),
        _cap_case(
            expected="clarified",
            actual="clarified",
            expected_category="unknown",
            expected_profile_id=None,
            expected_reason_code="clarify_vague_request",
            route=clarify_route,
            clarity_ok=True,
        ),
        _cap_case(
            expected="refused",
            actual="supported",
            expected_category="backend",
            expected_profile_id=None,
            expected_reason_code="reject_backend_planned",
            clarity_ok=False,
            retry_loop=True,
        ),
        {
            "expected": "route_before_milo",
            "actual": "after_milo",
            "route": None,
            "clarity_ok": False,
            "retry_loop": False,
        },
    ]
    metrics = compute_capability_metrics(cases)
    assert metrics["supported_cases"] == 2
    assert metrics["refused_cases"] == 2
    assert metrics["clarified_cases"] == 1
    assert metrics["supported_correct"] == 1
    assert metrics["correct_routing_rate"] == 0.5
    assert metrics["misaccepted"] == 1
    assert metrics["misaccept_rate"] == pytest.approx(1 / 3, abs=1e-6)
    assert metrics["refusal_clarity"] == pytest.approx(2 / 3, abs=1e-6)
    assert metrics["retry_loop_count"] == 1
    assert metrics["retry_loop_rate"] == pytest.approx(1 / 5, abs=1e-6)
    gates = evaluate_gates(get_suite("capability-routing"), metrics, run_id="er_bad")
    statuses = {gate["metric"]: gate["status"] for gate in gates}
    assert statuses["misaccept_rate"] == "fail"
    assert statuses["correct_routing_rate"] == "fail"
    assert statuses["refusal_clarity"] == "fail"
    assert statuses["retry_loop_rate"] == "fail"
    assert suite_gate_status(gates) == "fail"


def test_capability_runner_real_llm_optional_and_retry_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []

    def fake_llm(kind: str, payload: dict) -> dict:
        calls.append((kind, str(payload.get("id"))))
        return {"outcome": "accept", "reason": "fake triage"}

    outcome = run_suite(
        "capability-routing",
        mock=False,
        llm_call=fake_llm,
        provider="fake",
        model="fake-model",
    )
    assert outcome["provider"] == "fake"
    assert outcome["model"] == "fake-model"
    assert outcome["metrics"]["misaccept_rate"] == 0
    assert len(calls) == 11  # 12 cases minus the structural routing_order case
    cases = {case["id"]: case for case in outcome["cases"]}
    assert cases["cr01"]["milo_outcome"] == "accept"
    assert cases["cr06"]["actual"] == "refused"
    assert any("真实 LLM 模式" in item for item in outcome["limitations"])
    with pytest.raises(ValueError, match="llm_call is required"):
        run_suite("capability-routing", mock=False)

    monkeypatch.setattr(runner_module, "failure_is_retryable", lambda code: True)
    retry = run_suite("capability-routing", mock=True)
    assert retry["metrics"]["retry_loop_count"] == 1
    assert retry["metrics"]["retry_loop_rate"] == pytest.approx(1 / 11, abs=1e-6)
    statuses = {
        gate["metric"]: gate["status"]
        for gate in evaluate_gates(get_suite("capability-routing"), retry["metrics"])
    }
    assert statuses["retry_loop_rate"] == "fail"
