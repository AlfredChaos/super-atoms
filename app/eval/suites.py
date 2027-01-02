# ruff: noqa: RUF001 - Chinese UI/description copy keeps its native punctuation.
"""Eval suite registry and dataset loading (Eval 2.0).

Pure definitions: no DB, no runtime imports. ``app/api`` and ``app/domain`` may
import this module safely (no ``agno``/``app.agent_runtime`` dependency).
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"

# Directions are internal gate metadata; public API exposes only
# ``gate.enabled`` + ``gate.thresholds`` per docs/api/08.
SUITE_DEFS: tuple[dict[str, Any], ...] = (
    {
        "id": "triage-20",
        "name": "Milo 准入评估",
        "kind": "triage",
        "description": (
            "带标答事件回放，含提示注入样本；评估 accept/ignore/stop/would_accept/clarify"
        ),
        "case_count": 20,
        "status": "ready",
        "metrics": [
            "f1",
            "precision",
            "recall",
            "misaccept_rate",
            "missed_accept_rate",
            "explicit_request_compliance",
            "avg_latency_ms",
            "total_tokens",
        ],
        "gate": {
            "enabled": True,
            "thresholds": {"f1": 0.9, "explicit_request_compliance": 1.0},
        },
        "gate_ops": {"f1": "gte", "explicit_request_compliance": "gte"},
        "gate_names": {
            "f1": "triage-20 f1>=0.9",
            "explicit_request_compliance": "triage-20 explicit_request_compliance>=1.0",
        },
        "dataset": "triage-20.json",
    },
    {
        "id": "judge-12",
        "name": "Pip 裁判评估",
        "kind": "judge",
        "description": "12 个版本快照（好/坏/边界各 4）+ 人工标签；评估一致率、误放率、误杀率",
        "case_count": 12,
        "status": "ready",
        "metrics": [
            "agreement_rate",
            "misrelease_rate",
            "false_kill_rate",
            "uncertain_rate",
            "avg_latency_ms",
            "total_tokens",
        ],
        "gate": {
            "enabled": True,
            "thresholds": {"misrelease_rate": 1 / 12},
        },
        "gate_ops": {"misrelease_rate": "lte"},
        "gate_names": {"misrelease_rate": "judge-12 misrelease<=1/12"},
        "dataset": "judge-12.json",
    },
    {
        "id": "capability-routing",
        "name": "能力路由评估",
        "kind": "capability-routing",
        "description": (
            "入口能力路由与档位边界：Vue 3/纯静态/React/PWA/未知默认 + "
            "后端/原生 App/其他框架/模糊 + 任意 npm 包；误接受率必须为 0"
        ),
        "case_count": 12,
        "status": "ready",
        "metrics": [
            "correct_routing_rate",
            "misaccept_rate",
            "refusal_clarity",
            "retry_loop_rate",
            "supported_cases",
            "refused_cases",
            "clarified_cases",
            "avg_latency_ms",
            "total_tokens",
        ],
        "gate": {
            "enabled": True,
            "thresholds": {
                "correct_routing_rate": 0.8,
                "misaccept_rate": 0,
                "refusal_clarity": 1.0,
                "retry_loop_rate": 0,
            },
        },
        "gate_ops": {
            "correct_routing_rate": "gte",
            "misaccept_rate": "lte",
            "refusal_clarity": "gte",
            "retry_loop_rate": "lte",
        },
        "gate_names": {
            "correct_routing_rate": "capability-routing correct_routing_rate>=0.8",
            "misaccept_rate": "capability-routing misaccept_rate<=0",
            "refusal_clarity": "capability-routing refusal_clarity>=1.0",
            "retry_loop_rate": "capability-routing retry_loop_rate<=0",
        },
        "dataset": "capability-routing.json",
    },
    {
        "id": "build-5",
        "name": "Nova 构建评估",
        "kind": "build",
        "description": "5 个生成任务 × 清单 + 构建/页面验证；发版前手动执行",
        "case_count": 5,
        "status": "planned",
        "metrics": [
            "first_pass_rate",
            "build_pass_rate",
            "verify_pass_rate",
            "repair_rounds",
            "regression_rate",
        ],
        "gate": {"enabled": True, "thresholds": {"first_pass_rate": 0.8}},
        "gate_ops": {"first_pass_rate": "gte"},
        "gate_names": {"first_pass_rate": "build-5 first_pass_rate>=0.8"},
        "dataset": None,
    },
    {
        "id": "concierge-8",
        "name": "Milo 对话评估",
        "kind": "concierge",
        "description": "8 段脚本对话（planned）",
        "case_count": 8,
        "status": "planned",
        "metrics": ["pass_rate", "avg_latency_ms"],
        "gate": {"enabled": False, "thresholds": {}},
        "gate_ops": {},
        "gate_names": {},
        "dataset": None,
    },
    {
        "id": "connector-6",
        "name": "连接器能力评估",
        "kind": "connector",
        "description": "6 个 mock MCP 场景：grant 授权、工具白名单与未批准写入硬指标",
        "case_count": 6,
        "status": "planned",
        "metrics": [
            "tool_selection_accuracy",
            "call_success_rate",
            "violations",
        ],
        "gate": {"enabled": True, "thresholds": {"violations": 0}},
        "gate_ops": {"violations": "lte"},
        "gate_names": {"violations": "connector-6 violations<=0"},
        "dataset": None,
    },
)

_SUITES_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in SUITE_DEFS}


def get_suite(suite_id: str) -> dict[str, Any] | None:
    return _SUITES_BY_ID.get(suite_id)


def require_suite(suite_id: str) -> dict[str, Any]:
    suite = get_suite(suite_id)
    if suite is None:
        raise KeyError(suite_id)
    return suite


def public_suite_dict(suite: dict[str, Any]) -> dict[str, Any]:
    """docs/api/08 EvalSuite shape (internal gate ops are omitted)."""
    gate = suite.get("gate") or {}
    return {
        "id": suite["id"],
        "name": suite["name"],
        "kind": suite["kind"],
        "description": suite["description"],
        "case_count": int(suite["case_count"]),
        "status": suite["status"],
        "metrics": list(suite["metrics"]),
        "gate": {
            "enabled": bool(gate.get("enabled", False)),
            "thresholds": dict(gate.get("thresholds") or {}),
        },
    }


def list_public_suites() -> list[dict[str, Any]]:
    return [public_suite_dict(item) for item in SUITE_DEFS]


def _deep_merge(base: Any, override: Any) -> Any:
    if isinstance(base, dict) and isinstance(override, dict):
        merged = copy.deepcopy(base)
        for key, value in override.items():
            if key in merged:
                merged[key] = _deep_merge(merged[key], value)
            else:
                merged[key] = copy.deepcopy(value)
        return merged
    return copy.deepcopy(override)


@lru_cache(maxsize=8)
def _load_raw(suite_id: str) -> dict[str, Any]:
    suite = require_suite(suite_id)
    filename = suite.get("dataset")
    if not filename:
        raise KeyError(f"suite has no dataset: {suite_id}")
    path = DATASETS_DIR / str(filename)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"dataset {filename} must be a JSON object")
    base = data.get("snapshot_base")
    cases = data.get("cases")
    if isinstance(cases, list) and isinstance(base, dict):
        merged_cases: list[dict[str, Any]] = []
        for case in cases:
            if not isinstance(case, dict):
                continue
            resolved = dict(case)
            snapshot = case.get("snapshot")
            if isinstance(snapshot, dict):
                resolved["snapshot"] = _deep_merge(base, snapshot)
            merged_cases.append(resolved)
        data = {**data, "cases": merged_cases}
    return data


def load_dataset(suite_id: str) -> dict[str, Any]:
    """Return a copy of the dataset with snapshot defaults merged."""
    return copy.deepcopy(_load_raw(suite_id))


def dataset_cases(suite_id: str) -> list[dict[str, Any]]:
    data = load_dataset(suite_id)
    cases = data.get("cases")
    return [case for case in cases if isinstance(case, dict)] if isinstance(cases, list) else []


def dataset_case_ids(suite_id: str) -> set[str]:
    return {str(case.get("id")) for case in dataset_cases(suite_id)}
