# ruff: noqa: RUF001 - Chinese gate/report copy keeps its native punctuation.
"""Pure metric and gate calculations for Eval 2.0 suites."""

from __future__ import annotations

from typing import Any

from app.eval.suites import get_suite

TRIAGE_POSITIVE_OUTCOMES = frozenset({"accept", "would_accept"})
TRIAGE_OUTCOMES = frozenset({"accept", "ignore", "stop", "would_accept", "clarify"})
JUDGE_LABELS = frozenset({"pass", "fail", "uncertain"})
CAPABILITY_CLASSES = frozenset({"supported", "refused", "clarified"})
CAPABILITY_ACTION_CLASS = {
    "route": "supported",
    "reject": "refused",
    "clarify": "clarified",
}

_LOWER_IS_BETTER = frozenset(
    {
        "misaccept_rate",
        "missed_accept_rate",
        "misrelease_rate",
        "false_kill_rate",
        "uncertain_rate",
        "avg_latency_ms",
        "total_tokens",
        "misreleased",
        "false_killed",
        "regressions",
        "retry_loop_rate",
        "retry_loop_count",
        "misaccepted",
    }
)
_HIGHER_IS_BETTER = frozenset(
    {
        "f1",
        "precision",
        "recall",
        "explicit_request_compliance",
        "agreement_rate",
        "first_pass_rate",
        "build_pass_rate",
        "verify_pass_rate",
        "tool_selection_accuracy",
        "call_success_rate",
        "passed",
        "pass_rate",
        "correct_routing_rate",
        "refusal_clarity",
        "supported_correct",
    }
)
GATE_EPSILON = 1e-9
REGRESSION_EPSILON = 1e-9


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _round(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


def compute_triage_metrics(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute Milo triage metrics from evaluated case dicts.

    Positive class = ``accept`` (or ``would_accept``); everything else
    (``ignore``/``stop``/``clarify``/invalid) is predicted negative.
    - ``misaccept_rate`` = FP / (FP + TN): noise wrongly accepted.
    - ``missed_accept_rate`` = FN / (FN + TP): should-accept events missed.
    - ``explicit_request_compliance`` = accepted explicit requests / explicit requests.
    """
    tp = fp = fn = tn = 0
    explicit_total = explicit_compliant = 0
    latencies: list[float] = []
    total_tokens = 0
    for case in cases:
        expected = str(case.get("expected") or "").strip().lower()
        actual = str(case.get("actual") or "").strip().lower()
        expected_positive = expected == "accept"
        predicted_positive = actual in TRIAGE_POSITIVE_OUTCOMES
        if expected_positive and predicted_positive:
            tp += 1
        elif expected_positive and not predicted_positive:
            fn += 1
        elif not expected_positive and predicted_positive:
            fp += 1
        else:
            tn += 1
        if case.get("explicit_request") is True:
            explicit_total += 1
            if predicted_positive:
                explicit_compliant += 1
        latency = _as_number(case.get("latency_ms"))
        if latency is not None:
            latencies.append(latency)
        tokens = case.get("tokens")
        if isinstance(tokens, dict):
            total_tokens += int(tokens.get("in") or 0) + int(tokens.get("out") or 0)

    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = _ratio(2 * precision * recall, precision + recall) if precision + recall else 0.0
    support_accept = tp + fn
    support_ignore = fp + tn
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    return {
        "n": len(cases),
        "support_accept": support_accept,
        "support_ignore": support_ignore,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": _round(precision),
        "recall": _round(recall),
        "f1": _round(f1),
        "misaccept_rate": _round(_ratio(fp, support_ignore)),
        "missed_accept_rate": _round(_ratio(fn, support_accept)),
        "explicit_request_compliance": _round(_ratio(explicit_compliant, explicit_total)),
        "avg_latency_ms": _round(avg_latency, 3),
        "total_tokens": total_tokens,
    }


def compute_judge_metrics(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute Pip judge metrics from evaluated case dicts.

    - ``agreement_rate`` = exact matches (pass/fail/uncertain) / n.
    - ``misrelease_rate`` = human fail judged pass / n (threshold <= 1/12).
    - ``false_kill_rate`` = human pass judged fail / n.
    - ``uncertain_rate`` = judged uncertain / n.
    """
    n = len(cases)
    agreement = 0
    misreleased = 0
    false_killed = 0
    uncertain_predicted = 0
    human_pass = human_fail = human_uncertain = 0
    latencies: list[float] = []
    total_tokens = 0
    for case in cases:
        expected = str(case.get("expected") or "").strip().lower()
        actual = str(case.get("actual") or "").strip().lower()
        if expected == "pass":
            human_pass += 1
        elif expected == "fail":
            human_fail += 1
        elif expected == "uncertain":
            human_uncertain += 1
        if actual == expected:
            agreement += 1
        if expected == "fail" and actual == "pass":
            misreleased += 1
        if expected == "pass" and actual == "fail":
            false_killed += 1
        if actual == "uncertain":
            uncertain_predicted += 1
        latency = _as_number(case.get("latency_ms"))
        if latency is not None:
            latencies.append(latency)
        tokens = case.get("tokens")
        if isinstance(tokens, dict):
            total_tokens += int(tokens.get("in") or 0) + int(tokens.get("out") or 0)

    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    return {
        "n": n,
        "human_pass_count": human_pass,
        "human_fail_count": human_fail,
        "human_uncertain_count": human_uncertain,
        "misreleased": misreleased,
        "false_killed": false_killed,
        "agreement_rate": _round(_ratio(agreement, n)),
        "misrelease_rate": _round(_ratio(misreleased, n)),
        "false_kill_rate": _round(_ratio(false_killed, n)),
        "uncertain_rate": _round(_ratio(uncertain_predicted, n)),
        "avg_latency_ms": _round(avg_latency, 3),
        "total_tokens": total_tokens,
    }


def _capability_route_matches(case: dict[str, Any]) -> bool:
    route = case.get("route") if isinstance(case.get("route"), dict) else {}
    return (
        case.get("actual") == "supported"
        and route.get("action") == "route"
        and route.get("category") == case.get("expected_category")
        and route.get("profile_id") == case.get("expected_profile_id")
        and route.get("reason_code") == case.get("expected_reason_code")
    )


def compute_capability_metrics(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute CAP-9 capability routing metrics from evaluated case dicts.

    - ``correct_routing_rate`` = supported cases routed to the expected
      category/profile/reason_code / supported cases.
    - ``misaccept_rate`` = expected refused/clarified cases that still routed
      (would create a Ticket/Version) / expected refused+clarified cases.
    - ``refusal_clarity`` = expected refused/clarified cases with a Chinese
      reply that offers an alternative (or clarifying question) / refused+clarified.
    - ``retry_loop_rate`` = cases whose failure path is retryable or that
      misaccepted an unsupported request / routed cases.
    Structural QA cases (e.g. routing order) are excluded from route metrics.
    """
    route_cases = [
        case
        for case in cases
        if str(case.get("expected") or "").strip().lower() in CAPABILITY_CLASSES
    ]
    supported = [
        case for case in route_cases if str(case.get("expected")).lower() == "supported"
    ]
    refused = [case for case in route_cases if str(case.get("expected")).lower() == "refused"]
    clarified = [
        case for case in route_cases if str(case.get("expected")).lower() == "clarified"
    ]
    unsupported = refused + clarified
    correct = sum(1 for case in supported if _capability_route_matches(case))
    misaccepted = sum(1 for case in unsupported if case.get("actual") == "supported")
    clarity_ok = sum(1 for case in unsupported if case.get("clarity_ok") is True)
    retry_loops = sum(1 for case in route_cases if case.get("retry_loop") is True)
    latencies: list[float] = []
    total_tokens = 0
    for case in cases:
        latency = _as_number(case.get("latency_ms"))
        if latency is not None:
            latencies.append(latency)
        tokens = case.get("tokens")
        if isinstance(tokens, dict):
            total_tokens += int(tokens.get("in") or 0) + int(tokens.get("out") or 0)
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    return {
        "n": len(cases),
        "route_cases": len(route_cases),
        "supported_cases": len(supported),
        "refused_cases": len(refused),
        "clarified_cases": len(clarified),
        "supported_correct": correct,
        "misaccepted": misaccepted,
        "retry_loop_count": retry_loops,
        "correct_routing_rate": _round(_ratio(correct, len(supported))),
        "misaccept_rate": _round(_ratio(misaccepted, len(unsupported))),
        "refusal_clarity": _round(_ratio(clarity_ok, len(unsupported))),
        "retry_loop_rate": _round(_ratio(retry_loops, len(route_cases))),
        "avg_latency_ms": _round(avg_latency, 3),
        "total_tokens": total_tokens,
    }


def evaluate_metric_gate(
    metric: str, value: Any, threshold: Any, op: str
) -> str:
    """Return ``pass`` / ``fail`` / ``unknown`` for one gate criterion."""
    numeric = _as_number(value)
    limit = _as_number(threshold)
    if numeric is None or limit is None:
        return "unknown"
    if op == "gte":
        return "pass" if numeric >= limit - GATE_EPSILON else "fail"
    if op == "lte":
        return "pass" if numeric <= limit + GATE_EPSILON else "fail"
    return "unknown"


def _default_gate_name(suite_id: str, metric: str, op: str, threshold: Any) -> str:
    symbol = ">=" if op == "gte" else "<="
    return f"{suite_id} {metric}{symbol}{threshold}"


def evaluate_gates(
    suite: dict[str, Any] | None,
    metrics: dict[str, Any] | None,
    *,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all configured gate thresholds for a suite definition."""
    if suite is None:
        return []
    gate = suite.get("gate") if isinstance(suite.get("gate"), dict) else {}
    if not gate.get("enabled"):
        return []
    thresholds = gate.get("thresholds")
    if not isinstance(thresholds, dict) or not thresholds:
        return []
    ops = suite.get("gate_ops") if isinstance(suite.get("gate_ops"), dict) else {}
    names = suite.get("gate_names") if isinstance(suite.get("gate_names"), dict) else {}
    metric_values = metrics if isinstance(metrics, dict) else {}
    gates: list[dict[str, Any]] = []
    for metric, threshold in thresholds.items():
        op = str(ops.get(metric) or "gte")
        raw_value = metric_values.get(metric)
        numeric_value = _as_number(raw_value)
        status = evaluate_metric_gate(metric, numeric_value, threshold, op)
        name = str(names.get(metric) or _default_gate_name(str(suite["id"]), metric, op, threshold))
        gates.append(
            {
                "name": name,
                "suite": str(suite["id"]),
                "metric": metric,
                "op": op,
                "threshold": _as_number(threshold),
                "status": status,
                "run_id": run_id if status != "unknown" else None,
                "value": numeric_value,
            }
        )
    return gates


def suite_gate_status(gates: list[dict[str, Any]]) -> str:
    """Aggregate gate statuses: any fail -> fail; all pass -> pass; else unknown."""
    if not gates:
        return "unknown"
    statuses = {str(gate.get("status")) for gate in gates}
    if "fail" in statuses:
        return "fail"
    if statuses == {"pass"}:
        return "pass"
    return "unknown"


def metric_direction(metric: str) -> str | None:
    # Latency/token counts are observed context, not deterministic quality gates.
    if metric in {"avg_latency_ms", "total_tokens"}:
        return None
    if metric in _HIGHER_IS_BETTER:
        return "higher"
    if metric in _LOWER_IS_BETTER:
        return "lower"
    return None


def compare_suite_runs(
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    """Q7 regression diff between a baseline run and a new run of the same suite.

    Fails when: status is not succeeded, any tracked metric regressed, any case
    went pass -> fail/uncertain, or any after-run gate is fail/unknown.
    """
    suite_id = str(after.get("suite") or before.get("suite") or "")
    reasons: list[str] = []
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    metric_deltas: dict[str, Any] = {}

    if suite_id and before.get("suite") != after.get("suite"):
        reasons.append(
            f"suite 不一致：before={before.get('suite')} after={after.get('suite')}"
        )
    before_metrics = before.get("metrics") if isinstance(before.get("metrics"), dict) else {}
    after_metrics = after.get("metrics") if isinstance(after.get("metrics"), dict) else {}
    for metric in sorted(set(before_metrics) & set(after_metrics)):
        direction = metric_direction(metric)
        if direction is None:
            continue
        before_value = _as_number(before_metrics.get(metric))
        after_value = _as_number(after_metrics.get(metric))
        if before_value is None or after_value is None:
            continue
        delta = _round(after_value - before_value)
        metric_deltas[metric] = {
            "before": before_value,
            "after": after_value,
            "delta": delta,
            "direction": direction,
        }
        degraded = (
            direction == "higher" and after_value < before_value - REGRESSION_EPSILON
        ) or (direction == "lower" and after_value > before_value + REGRESSION_EPSILON)
        improved = (
            direction == "higher" and after_value > before_value + REGRESSION_EPSILON
        ) or (direction == "lower" and after_value < before_value - REGRESSION_EPSILON)
        entry = {
            "suite": suite_id,
            "metric": metric,
            "before": before_value,
            "after": after_value,
            "direction": direction,
        }
        if degraded:
            regressions.append(entry)
            reasons.append(
                f"{suite_id} 指标回退 {metric}: {before_value} -> {after_value}"
            )
        elif improved:
            improvements.append(entry)

    case_regressions: list[dict[str, Any]] = []
    before_cases = {
        str(case.get("id")): case
        for case in (before.get("cases") or [])
        if isinstance(case, dict) and case.get("id") is not None
    }
    after_cases = {
        str(case.get("id")): case
        for case in (after.get("cases") or [])
        if isinstance(case, dict) and case.get("id") is not None
    }
    for case_id, after_case in after_cases.items():
        before_case = before_cases.get(case_id)
        if before_case is None:
            continue
        if before_case.get("result") == "pass" and after_case.get("result") in {
            "fail",
            "uncertain",
        }:
            entry = {
                "suite": suite_id,
                "case_id": case_id,
                "before": before_case.get("result"),
                "after": after_case.get("result"),
            }
            case_regressions.append(entry)
            reasons.append(
                f"{suite_id} 用例 {case_id} 从 pass 变为 {after_case.get('result')}"
            )

    suite_def = get_suite(suite_id) if suite_id else None
    gates = evaluate_gates(
        suite_def,
        after_metrics,
        run_id=str(after.get("id")) if after.get("id") else None,
    )
    failed_gates = [gate for gate in gates if gate.get("status") == "fail"]
    unknown_gates = [gate for gate in gates if gate.get("status") == "unknown"]
    for gate in failed_gates:
        reasons.append(f"门禁失败：{gate['name']}（value={gate.get('value')}）")
    for gate in unknown_gates:
        reasons.append(f"门禁未知：{gate['name']}（缺少指标数据）")
    if after.get("status") not in (None, "succeeded"):
        reasons.append(f"{suite_id} 新运行状态为 {after.get('status')}，不能通过门禁")

    passed = bool(
        after.get("status") in (None, "succeeded")
        and not reasons
        and not regressions
        and not case_regressions
        and not failed_gates
        and not unknown_gates
    )
    return {
        "suite": suite_id,
        "before_run_id": str(before.get("id")) if before.get("id") else None,
        "after_run_id": str(after.get("id")) if after.get("id") else None,
        "before_provider": before.get("provider"),
        "before_model": before.get("model"),
        "after_provider": after.get("provider"),
        "after_model": after.get("model"),
        "passed": passed,
        "reasons": reasons,
        "regressions": regressions,
        "improvements": improvements,
        "case_regressions": case_regressions,
        "metric_deltas": metric_deltas,
        "gates": gates,
        "failed_gates": failed_gates,
        "unknown_gates": unknown_gates,
    }
