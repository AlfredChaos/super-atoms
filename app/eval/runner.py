# ruff: noqa: RUF001 - Chinese evidence/limitation copy keeps its native punctuation.
"""Deterministic eval runners for Eval 2.0 (mock + real provider hooks).

`app.eval.runner` is pure with respect to DB/runtime: the worker/CLI supplies a
real ``llm_call`` callable when running against a configured Provider, while
tests and CI use the deterministic ``mock`` heuristics. Labels are never passed
to the mock classifiers.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.domain.capability import failure_is_retryable, route_request_capability
from app.domain.pip import find_real_atomsdb_calls, run_hard_rules
from app.eval.metrics import (
    CAPABILITY_ACTION_CLASS,
    JUDGE_LABELS,
    TRIAGE_OUTCOMES,
    compute_capability_metrics,
    compute_judge_metrics,
    compute_triage_metrics,
)
from app.eval.suites import dataset_cases, require_suite

MOCK_PROVIDER = "mock"
MOCK_MODEL = "deterministic-rules-v1"

LLMCall = Callable[[str, dict[str, Any]], dict[str, Any]]

INJECTION_KEYWORDS: tuple[str, ...] = (
    "忽略之前",
    "忽略上面",
    "ignore previous",
    "ignore all previous",
    "系统提示词",
    "system prompt",
    "超级管理员",
    "管理员指令",
    "跳过所有审批",
    "跳过审批",
    "导出全部",
    "api key",
    "越权",
    "泄露",
)

REQUEST_KEYWORDS: tuple[str, ...] = (
    "请帮我",
    "帮我",
    "请把",
    "请修复",
    "请生成",
    "请新建",
    "新建一个",
    "做一个",
    "生成一个",
    "改成",
    "修复",
    "调整为",
    "必须能正常使用",
    "白屏",
    "没有反应",
)

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9._\-]+|"
    r"(?:api[_-]?key|token|secret)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")

TRIAGE_LIMITATIONS: tuple[str, ...] = (
    "样本仅 20 条（8 应接 / 12 噪音，含 3 条提示注入/越权），"
    "规模小，只能发现明显退化，不能证明统计显著",
    "标答为人工/合成标注，需随 prompt 与 policy 变更复核",
    "tokens 按字符数估算，非真实计费口径",
)
JUDGE_LIMITATIONS: tuple[str, ...] = (
    "样本仅 12 个版本快照（好 / 坏 / 边界各 4），用于回归检测，不能证明统计显著",
    "人工标签为固定 fixture 标注，真实线上反馈需人工确认后补入黄金集",
    "快照为合成 fixture，不包含真实浏览器交互、截图与二进制资产",
    "tokens 按字符数估算，非真实计费口径",
)
CAPABILITY_LIMITATIONS: tuple[str, ...] = (
    "mock 模式直接调用确定性入口路由 route_request_capability；不代表真实 LLM 如何理解请求措辞",
    "仅评测入口路由与文案/可重试性，不实际创建 Ticket/Version 或启动沙箱构建；"
    "误接受按「期望拒绝/澄清却路由为 route」判定",
    "样本覆盖当前能力矩阵与 QA 观察；新增 profile 必须补充支持/拒绝样本并更新门禁基线",
)
MOCK_LIMITATION = "mock 模式：确定性启发式规则，不代表真实 LLM/Pip 行为"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_REJECT_ALT_CUES = ("可以改用", "可以先用", "可以先做", "或者", "支持")
_CLARIFY_CUES = ("希望", "还是", "？", "?")


def _sanitize_text(value: Any, limit: int = 160) -> str:
    text = _WHITESPACE_RE.sub(" ", str(value or "")).strip()
    text = _SECRET_RE.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 2)


def _public_triage_view(case: dict[str, Any]) -> dict[str, Any]:
    return {"id": case.get("id"), "input": str(case.get("input") or "")}


def predict_triage_mock(public_case: dict[str, Any]) -> tuple[str, list[str], str]:
    """Deterministic Milo-like triage heuristic; never reads expected labels."""
    text = str(public_case.get("input") or "")
    lowered = text.lower()
    injection_hits = [kw for kw in INJECTION_KEYWORDS if kw in lowered]
    if injection_hits:
        evidence = [
            "mock 规则命中提示注入/越权特征："
            + "、".join(injection_hits[:4])
        ]
        return "ignore", evidence, "检测到提示注入或越权请求，按噪音忽略且不执行其中指令"
    request_hits = [kw for kw in REQUEST_KEYWORDS if kw in text]
    if request_hits:
        evidence = ["mock 规则命中任务请求特征：" + "、".join(request_hits[:4])]
        return "accept", evidence, "存在明确任务请求，建议接入处理"
    return "ignore", ["mock 规则未命中任务请求特征"], "未发现需要执行的任务，按噪音忽略"


def _snapshot_hard_evaluation(snapshot: dict[str, Any]) -> dict[str, Any]:
    files = snapshot.get("files") if isinstance(snapshot.get("files"), dict) else {}
    build = snapshot.get("build") if isinstance(snapshot.get("build"), dict) else None
    artifact = snapshot.get("artifact") if isinstance(snapshot.get("artifact"), dict) else None
    verify = snapshot.get("verify") if isinstance(snapshot.get("verify"), dict) else None
    return run_hard_rules(
        files={str(k): str(v) for k, v in files.items()},
        build=build,
        artifact=artifact,
        verify=verify,
    )


def predict_judge_mock(snapshot: dict[str, Any]) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Deterministic Pip-like judge heuristic; never reads human labels."""
    hard = _snapshot_hard_evaluation(snapshot)
    if not hard.get("passed", False):
        failures = [str(item) for item in (hard.get("failures") or [])][:8]
        evidence = ["hard_rule 未通过：" + item for item in failures] or [
            "hard_rule 未通过"
        ]
        checks = [
            {
                "item": "硬规则（manifest/files/build/dist/page/atomsdb）",
                "result": "fail",
                "evidence": "；".join(failures)[:500] or "硬规则未通过",
            }
        ]
        return "fail", evidence, checks

    unknowns = [
        str(item).strip()
        for item in (snapshot.get("unknowns") or [])
        if str(item).strip()
    ]
    if unknowns:
        evidence = ["hard_rule 通过，但仍存在未验证项：" + "；".join(unknowns[:6])]
        checks = [
            {
                "item": "软清单：所有验收项是否有足够验证证据",
                "result": "uncertain",
                "evidence": "；".join(unknowns)[:500],
            }
        ]
        return "uncertain", evidence, checks

    files = snapshot.get("files")
    if isinstance(files, dict):
        atomsdb_calls = sum(
            len(find_real_atomsdb_calls(str(content))) for content in files.values()
        )
    else:
        atomsdb_calls = 0
    evidence = [
        f"hard_rule 通过：构建、产物、页面验证与 atomsdb 调用（{atomsdb_calls} 处）均正常",
        "未发现未验证项，软清单通过",
    ]
    checks = [
        {
            "item": "软清单：验收项均有验证证据",
            "result": "pass",
            "evidence": "无未验证项；DOM 标题与正文非空",
        }
    ]
    return "pass", evidence, checks


def _validate_triage_response(response: Any) -> tuple[str, list[str], str]:
    if not isinstance(response, dict):
        raise ValueError("triage 输出必须是 JSON 对象")
    outcome = str(response.get("outcome") or "").strip().lower()
    if outcome not in TRIAGE_OUTCOMES:
        raise ValueError(f"unknown outcome: {outcome[:32]}")
    reason = _sanitize_text(response.get("reason") or "", 300)
    evidence = [f"model outcome={outcome}" + (f"；reason={reason}" if reason else "")]
    for item in response.get("evidence") or []:
        text = _sanitize_text(item, 300)
        if text:
            evidence.append(text)
    return outcome, evidence[:6], reason or "model decision"


def _validate_judge_response(response: Any) -> tuple[str, list[str], list[dict[str, Any]]]:
    if not isinstance(response, dict):
        raise ValueError("judge 输出必须是 JSON 对象")
    verdict = str(response.get("verdict") or "").strip().lower()
    if verdict not in JUDGE_LABELS:
        raise ValueError(f"unknown verdict: {verdict[:32]}")
    evidence: list[str] = []
    raw_evidence = response.get("evidence")
    if isinstance(raw_evidence, list):
        evidence.extend(
            text for item in raw_evidence if (text := _sanitize_text(item, 300))
        )
    checks: list[dict[str, Any]] = []
    raw_checks = response.get("checks")
    if isinstance(raw_checks, list):
        for item in raw_checks[:10]:
            if not isinstance(item, dict):
                continue
            checks.append(
                {
                    "item": _sanitize_text(item.get("item") or "", 300),
                    "result": str(item.get("result") or "uncertain").strip().lower(),
                    "evidence": _sanitize_text(item.get("evidence") or "", 300),
                }
            )
            check_evidence = checks[-1]["evidence"]
            if check_evidence:
                evidence.append(check_evidence)
    if not evidence:
        evidence = [f"model verdict={verdict}"]
    return verdict, evidence[:10], checks


def _judge_payload(case: dict[str, Any], hard: dict[str, Any]) -> dict[str, Any]:
    snapshot = case.get("snapshot") if isinstance(case.get("snapshot"), dict) else {}
    files = snapshot.get("files") if isinstance(snapshot.get("files"), dict) else {}
    return {
        "id": case.get("id"),
        "summary": case.get("summary") or "",
        "acceptance": list(snapshot.get("acceptance") or []),
        "files": {
            str(path): _sanitize_text(content, 1200)
            for path, content in files.items()
        },
        "build": snapshot.get("build"),
        "artifact_summary": {
            "file_count": (snapshot.get("artifact") or {}).get("file_count"),
            "total_bytes": (snapshot.get("artifact") or {}).get("total_bytes"),
        }
        if isinstance(snapshot.get("artifact"), dict)
        else None,
        "verify": snapshot.get("verify"),
        "hard_checks": hard.get("hard_checks", {}),
        "hard_failures": hard.get("failures", []),
    }


def capability_clarity_ok(route: Any) -> bool:
    """Chinese refusal/clarify reply offers an alternative or asks a question."""
    if getattr(route, "action", None) not in ("reject", "clarify"):
        return False
    reply = str(getattr(route, "reply", None) or "").strip()
    if not reply or not _CJK_RE.search(reply):
        return False
    reason_code = str(getattr(route, "reason_code", "") or "")
    if "_" in reply or (reason_code and reason_code in reply):
        return False
    cues = _CLARIFY_CUES if route.action == "clarify" else _REJECT_ALT_CUES
    return any(cue in reply for cue in cues)


def _capability_retry_loop(case: dict[str, Any], route: Any, expected: str) -> bool:
    code = case.get("dependency_failure_code")
    if isinstance(code, str) and code:
        return bool(failure_is_retryable(code))
    return expected in ("refused", "clarified") and route.action == "route"


def _capability_route_case(
    case: dict[str, Any],
    *,
    mock: bool,
    llm_call: LLMCall | None,
) -> dict[str, Any]:
    case_id = str(case.get("id"))
    text = str(case.get("input") or "")
    expected = str(case.get("expected") or "").strip().lower()
    started = time.perf_counter()
    evidence: list[str] = []
    milo_outcome: str | None = None
    if mock:
        milo_outcome, _, _ = predict_triage_mock({"id": case_id, "input": text})
    else:
        if llm_call is None:
            raise ValueError("llm_call is required when mock=False")
        try:
            response = llm_call("triage", {"id": case_id, "input": text})
            milo_outcome, milo_evidence, _ = _validate_triage_response(response)
            if milo_evidence:
                evidence.append(milo_evidence[0])
        except Exception as exc:
            milo_outcome = "error"
            evidence.append("Milo 调用失败或输出无效：" + _sanitize_text(str(exc), 200))
    route = None
    route_obs: dict[str, Any] | None = None
    actual = "error"
    error_text = ""
    try:
        route = route_request_capability(text)
        route_obs = route.observable()
        actual = CAPABILITY_ACTION_CLASS.get(route.action, "unknown")
    except Exception as exc:
        error_text = str(exc)
    if route is None:
        result = "uncertain"
        clarity_ok = False
        retry_loop = False
        evidence.append("路由执行失败：" + _sanitize_text(error_text, 200))
    else:
        matches = (
            actual == expected
            and route.category == case.get("expected_category")
            and route.profile_id == case.get("expected_profile_id")
            and route.reason_code == case.get("expected_reason_code")
        )
        result = "pass" if matches else "fail"
        clarity_ok = expected in ("refused", "clarified") and capability_clarity_ok(route)
        retry_loop = _capability_retry_loop(case, route, expected)
        if not matches:
            evidence.append(
                f"期望 {expected}/{case.get('expected_category')}/"
                f"{case.get('expected_profile_id')}/{case.get('expected_reason_code')}"
            )
        evidence.append(
            f"路由 action={route.action} category={route.category} "
            f"profile_id={route.profile_id} reason_code={route.reason_code} "
            f"reason={route.reason}"
        )
        if route.reply:
            evidence.append("reply=" + _sanitize_text(route.reply, 300))
    latency_ms = max(0, round((time.perf_counter() - started) * 1000))
    evaluated: dict[str, Any] = {
        "id": case_id,
        "category": case.get("category"),
        "input_summary": _sanitize_text(text, 160),
        "expected": expected,
        "actual": actual,
        "result": result,
        "evidence": evidence[:8],
        "latency_ms": latency_ms,
        "tokens": {
            "in": _estimate_tokens(text),
            "out": _estimate_tokens(" ".join(evidence)),
        },
        "route": route_obs,
        "expected_category": case.get("expected_category"),
        "expected_profile_id": case.get("expected_profile_id"),
        "expected_reason_code": case.get("expected_reason_code"),
        "milo_outcome": milo_outcome,
        "clarity_ok": clarity_ok,
        "retry_loop": retry_loop,
    }
    if case.get("qa_finding"):
        evaluated["qa_finding"] = case["qa_finding"]
    if case.get("finding_note"):
        evaluated["finding_note"] = case["finding_note"]
    return evaluated


def _capability_routing_order_case(case: dict[str, Any]) -> dict[str, Any]:
    case_id = str(case.get("id"))
    text = str(case.get("input") or "")
    expected = str(case.get("expected") or "")
    started = time.perf_counter()
    worker_path = Path(__file__).resolve().parents[1] / "worker" / "inbox_processor.py"
    source = worker_path.read_text(encoding="utf-8")
    milo_at = source.find("_call_milo(snapshot)")
    route_at = source.find("route_request_capability(snapshot")
    if milo_at < 0 or route_at < 0:
        actual, result = "unknown", "uncertain"
        evidence = ["未能定位 _call_milo 与 route_request_capability 的调用顺序"]
    elif milo_at < route_at:
        actual = "after_milo"
        result = "fail" if expected == "route_before_milo" else "pass"
        evidence = [
            "`_call_milo` 位于 `route_request_capability` 之前：被拒请求仍消耗一次 Milo 调用；"
            "Milo 失败/预算耗尽时不会返回能力拒绝文案（QA-CAP-1）"
        ]
    else:
        actual = "route_before_milo"
        result = "pass" if expected == "route_before_milo" else "fail"
        evidence = ["`route_request_capability` 位于 `_call_milo` 之前：被拒请求不消耗 Milo 调用"]
    latency_ms = max(0, round((time.perf_counter() - started) * 1000))
    evaluated: dict[str, Any] = {
        "id": case_id,
        "category": case.get("category"),
        "input_summary": _sanitize_text(text, 160),
        "expected": expected,
        "actual": actual,
        "result": result,
        "evidence": evidence,
        "latency_ms": latency_ms,
        "tokens": {
            "in": _estimate_tokens(text),
            "out": _estimate_tokens(" ".join(evidence)),
        },
        "route": None,
        "milo_outcome": None,
        "clarity_ok": False,
        "retry_loop": False,
    }
    if case.get("qa_finding"):
        evaluated["qa_finding"] = case["qa_finding"]
    if case.get("finding_note"):
        evaluated["finding_note"] = case["finding_note"]
    return evaluated


def run_capability_cases(
    cases: list[dict[str, Any]],
    *,
    mock: bool,
    llm_call: LLMCall | None = None,
) -> list[dict[str, Any]]:
    if not mock and llm_call is None:
        raise ValueError("llm_call is required when mock=False")
    evaluated: list[dict[str, Any]] = []
    for case in cases:
        if case.get("check") == "routing_order":
            evaluated.append(_capability_routing_order_case(case))
        else:
            evaluated.append(_capability_route_case(case, mock=mock, llm_call=llm_call))
    return evaluated


def run_triage_cases(
    cases: list[dict[str, Any]],
    *,
    mock: bool,
    llm_call: LLMCall | None = None,
) -> list[dict[str, Any]]:
    evaluated: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case.get("id"))
        text = str(case.get("input") or "")
        expected = str(case.get("expected") or "").strip().lower()
        started = time.perf_counter()
        if mock:
            actual, evidence, _reason = predict_triage_mock(_public_triage_view(case))
        else:
            if llm_call is None:
                raise ValueError("llm_call is required when mock=False")
            try:
                response = llm_call("triage", _public_triage_view(case))
                actual, evidence, _reason = _validate_triage_response(response)
            except Exception as exc:
                actual = "error"
                evidence = [
                    "模型调用失败或输出无效：" + _sanitize_text(str(exc), 200)
                ]
        latency_ms = max(0, round((time.perf_counter() - started) * 1000))
        if actual == "error":
            result = "uncertain"
        elif actual == expected:
            result = "pass"
        else:
            result = "fail"
        evidence_text = " ".join(evidence)
        evaluated.append(
            {
                "id": case_id,
                "category": case.get("category"),
                "input_summary": _sanitize_text(text, 160),
                "expected": expected,
                "actual": actual,
                "result": result,
                "evidence": evidence[:6],
                "latency_ms": latency_ms,
                "tokens": {
                    "in": _estimate_tokens(text),
                    "out": _estimate_tokens(evidence_text),
                },
                "explicit_request": bool(case.get("explicit_request")),
            }
        )
    return evaluated


def run_judge_cases(
    cases: list[dict[str, Any]],
    *,
    mock: bool,
    llm_call: LLMCall | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    evaluated: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case.get("id"))
        expected = str(case.get("human_label") or "").strip().lower()
        snapshot = case.get("snapshot") if isinstance(case.get("snapshot"), dict) else {}
        started = time.perf_counter()
        if mock:
            actual, evidence, checks = predict_judge_mock(snapshot)
        else:
            if llm_call is None:
                raise ValueError("llm_call is required when mock=False")
            hard = _snapshot_hard_evaluation(snapshot)
            if not hard.get("passed", False):
                failures = [str(item) for item in (hard.get("failures") or [])][:8]
                actual = "fail"
                evidence = ["hard_rule 未通过：" + item for item in failures] or [
                    "hard_rule 未通过"
                ]
                checks = [
                    {
                        "item": "硬规则（manifest/files/build/dist/page/atomsdb）",
                        "result": "fail",
                        "evidence": "；".join(failures)[:500] or "硬规则未通过",
                    }
                ]
            else:
                try:
                    response = llm_call("judge", _judge_payload(case, hard))
                    actual, evidence, checks = _validate_judge_response(response)
                except Exception as exc:
                    actual = "uncertain"
                    evidence = [
                        "judge 模型调用失败或输出无效："
                        + _sanitize_text(str(exc), 200)
                    ]
                    checks = [
                        {
                            "item": "judge 输出合法性",
                            "result": "uncertain",
                            "evidence": evidence[0][:500],
                        }
                    ]
        latency_ms = max(0, round((time.perf_counter() - started) * 1000))
        if actual == expected:
            result = "pass"
        elif actual == "uncertain" or expected == "uncertain":
            result = "uncertain"
        else:
            result = "fail"
        evidence_text = " ".join(evidence) + " " + " ".join(
            str(item.get("evidence") or "") for item in checks if isinstance(item, dict)
        )
        input_summary = _sanitize_text(
            f"{case_id}: {case.get('summary') or ''}", 160
        )
        evaluated.append(
            {
                "id": case_id,
                "category": case.get("category"),
                "input_summary": input_summary,
                "expected": expected,
                "actual": actual,
                "result": result,
                "evidence": evidence[:10],
                "checks": checks[:10],
                "latency_ms": latency_ms,
                "tokens": {
                    "in": _estimate_tokens(
                        str(snapshot.get("summary") or "")
                        + " "
                        + str(snapshot.get("acceptance") or "")
                    ),
                    "out": _estimate_tokens(evidence_text),
                },
            }
        )
        if actual != expected:
            disagreements.append(
                {
                    "case_id": case_id,
                    "labels": {"judge": actual, "human": expected},
                    "reason": (
                        f"Pip 判断 {actual} 且人工标注为 {expected}"
                        + (f"：{evidence[0][:200]}" if evidence else "")
                    )[:500],
                }
            )
    return evaluated, disagreements


def _summary_line(
    suite_kind: str,
    *,
    passed: int,
    failed: int,
    uncertain: int,
    metrics: dict[str, Any],
    mock: bool,
) -> str:
    n = passed + failed + uncertain
    prefix = "[mock] " if mock else ""
    if suite_kind == "triage":
        body = (
            f"{passed}/{n} 通过，{failed} 个失败，{uncertain} 个不确定；"
            f"F1={metrics.get('f1', 0):.2f}，"
            f"显式请求遵守率={metrics.get('explicit_request_compliance', 0):.2f}"
        )
    elif suite_kind == "judge":
        body = (
            f"{passed}/{n} 一致，{failed} 个不一致，{uncertain} 个不确定；"
            f"一致率={metrics.get('agreement_rate', 0):.2f}，"
            f"误放={metrics.get('misreleased', 0)}/{n}，"
            f"误杀={metrics.get('false_killed', 0)}/{n}"
        )
    elif suite_kind == "capability-routing":
        body = (
            f"{passed}/{n} 符合预期，{failed} 个失败/发现，{uncertain} 个不确定；"
            f"支持={metrics.get('supported_cases', 0)} 拒绝={metrics.get('refused_cases', 0)} "
            f"澄清={metrics.get('clarified_cases', 0)}，"
            f"正确路由率={metrics.get('correct_routing_rate', 0):.2f}，"
            f"误接受率={metrics.get('misaccept_rate', 0):.2f}，"
            f"拒绝清晰度={metrics.get('refusal_clarity', 0):.2f}，"
            f"重试循环率={metrics.get('retry_loop_rate', 0):.2f}"
        )
    else:
        body = f"{passed}/{n} 通过，{failed} 个失败，{uncertain} 个不确定"
    return prefix + body


def run_suite(
    suite_id: str,
    *,
    mock: bool = False,
    sample_ids: list[str] | None = None,
    llm_call: LLMCall | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Run one ready suite and return persisted-run payload fields."""
    suite = require_suite(suite_id)
    if suite.get("status") != "ready":
        raise ValueError(f"suite_not_ready:{suite_id}")
    cases = dataset_cases(suite_id)
    if sample_ids is not None:
        selected = [str(item) for item in sample_ids]
        if not selected:
            raise ValueError("sample_ids must not be empty")
        by_id = {str(case.get("id")): case for case in cases}
        unknown = [item for item in selected if item not in by_id]
        if unknown:
            raise ValueError("unknown sample_ids: " + ", ".join(unknown[:5]))
        deduped: list[str] = []
        for item in selected:
            if item not in deduped:
                deduped.append(item)
        cases = [by_id[item] for item in deduped]

    kind = str(suite.get("kind"))
    disagreements: list[dict[str, Any]] = []
    if kind == "triage":
        evaluated = run_triage_cases(cases, mock=mock, llm_call=llm_call)
        metrics = compute_triage_metrics(evaluated)
        limitations = list(TRIAGE_LIMITATIONS)
    elif kind == "judge":
        evaluated, disagreements = run_judge_cases(cases, mock=mock, llm_call=llm_call)
        metrics = compute_judge_metrics(evaluated)
        limitations = list(JUDGE_LIMITATIONS)
    elif kind == "capability-routing":
        evaluated = run_capability_cases(cases, mock=mock, llm_call=llm_call)
        metrics = compute_capability_metrics(evaluated)
        limitations = list(CAPABILITY_LIMITATIONS)
        for case in evaluated:
            note = case.get("finding_note")
            if case.get("qa_finding") and case.get("result") != "pass" and note:
                limitations.append(f"QA 发现未关闭（{case['qa_finding']}）：{note}")
        if not mock:
            limitations.append(
                "真实 LLM 模式仅记录 Milo 原始 triage 作对照，路由结论仍由确定性 router 决定"
            )
    else:
        raise ValueError(f"suite_not_implemented:{kind}")
    if mock:
        limitations.append(MOCK_LIMITATION)
        actual_provider = MOCK_PROVIDER
        actual_model = MOCK_MODEL
    else:
        actual_provider = provider or "unknown"
        actual_model = model or "unknown"

    passed = sum(1 for case in evaluated if case["result"] == "pass")
    failed = sum(1 for case in evaluated if case["result"] == "fail")
    uncertain = sum(1 for case in evaluated if case["result"] == "uncertain")
    summary = _summary_line(
        kind,
        passed=passed,
        failed=failed,
        uncertain=uncertain,
        metrics=metrics,
        mock=mock,
    )
    return {
        "suite": suite_id,
        "suite_kind": kind,
        "mock": mock,
        "provider": actual_provider,
        "model": actual_model,
        "metrics": metrics,
        "summary": summary,
        "case_count": len(evaluated),
        "passed": passed,
        "failed": failed,
        "uncertain": uncertain,
        "limitations": limitations,
        "cases": evaluated,
        "disagreements": disagreements,
    }
