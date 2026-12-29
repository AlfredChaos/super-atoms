# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""Synchronous lightweight routing for POST /api/home/messages (W9-A, issue #90).

Runs one small Milo structured call with the owner's project list and the raw
message. Any LLM/parse failure falls back to ``new_project``; token budget
rejections propagate unchanged.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.domain.home_router import HomeRouteDecision, build_home_route_prompt
from app.domain.token_usage import check_token_budget
from app.worker.common import get_runtime, redact_text

logger = logging.getLogger("super_atoms.worker.home_router")


def _fallback(reason: str) -> HomeRouteDecision:
    return HomeRouteDecision(
        target="new_project",
        project_id=None,
        project_name=None,
        reason=reason[:500],
    )


def parse_home_route_decision(result: Any) -> HomeRouteDecision | None:
    """Extract HomeRouteDecision from a RunResult-like object or raw payload."""
    structured = getattr(result, "structured_output", None)
    if isinstance(structured, HomeRouteDecision):
        return structured
    if isinstance(structured, dict):
        try:
            return HomeRouteDecision.model_validate(structured)
        except Exception:
            return None
    if isinstance(structured, str):
        try:
            return HomeRouteDecision.model_validate_json(structured)
        except Exception:
            return None
    content = getattr(result, "content", None)
    if isinstance(content, str):
        try:
            return HomeRouteDecision.model_validate_json(content)
        except Exception:
            return None
    if isinstance(content, dict):
        try:
            return HomeRouteDecision.model_validate(content)
        except Exception:
            return None
    return None


def route_home_message(
    session: Session,
    *,
    owner_token_hash: str,
    default_project_id: str,
    projects: list[dict[str, Any]],
    content: str,
) -> HomeRouteDecision:
    """Route a new home message; raises TokenBudgetExceeded before the LLM call."""
    check_token_budget(
        session,
        owner_token_hash=owner_token_hash,
        project_id=default_project_id,
    )
    prompt = build_home_route_prompt(projects=projects, content=content)
    try:
        runtime = get_runtime()
        result = runtime.start_run(
            {"project_id": str(default_project_id), "key": "milo"},
            prompt,
            project_id=str(default_project_id),
            output_schema=HomeRouteDecision,
            use_json_mode=True,
        )
    except Exception as exc:
        logger.warning("home route failed: %s", redact_text(str(exc), 300))
        return _fallback("路由判定调用失败，回退新建项目")

    status = getattr(result, "status", None)
    if status != "completed":
        error = getattr(result, "error", None)
        detail = error if isinstance(error, dict) else {}
        logger.warning(
            "home route unsuccessful: status=%s code=%s",
            status,
            redact_text(detail.get("code"), 80),
        )
        return _fallback("路由判定未成功，回退新建项目")

    decision = parse_home_route_decision(result)
    if decision is None:
        return _fallback("路由判定输出不合法，回退新建项目")
    if decision.target == "existing_project" and not decision.project_id:
        return _fallback("路由判定缺少 project_id，回退新建项目")
    return decision
