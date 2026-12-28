
"""Project policy GET/PATCH and validation (docs/api/02 §3).

Policy changes never retroactively re-evaluate existing decisions/events; they
only affect Inbox events processed after the update. ``quota_enforcement`` is
``enforced``: ``daily_token_budget`` (when set) caps the owner's UTC-day token
usage as checked before each run (docs/engineering/limits.md).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.models import SOURCES, Policy, Project
from app.domain.workspace import create_default_policy

ACCEPT_MODES = ("observe", "auto")
ALLOWED_RULE_TYPES = ("always_allow",)
MAX_RULES = 100
MAX_RULES_BYTES = 32 * 1024


def ensure_policy(session: Session, project: Project) -> Policy:
    policy = session.scalar(
        select(Policy)
        .where(Policy.project_id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if policy is not None:
        return policy
    return create_default_policy(session, project)


def policy_dict(policy: Policy) -> dict[str, Any]:
    allowed = policy.allowed_sources if isinstance(policy.allowed_sources, list) else []
    rules = policy.rules if isinstance(policy.rules, list) else []
    return {
        "accept_mode": policy.accept_mode,
        "allowed_sources": [str(item) for item in allowed],
        "paused": bool(policy.paused),
        "rules": rules,
        "daily_token_budget": policy.daily_token_budget,
        "quota_enforcement": "enforced",
    }


def _validate_accept_mode(value: Any) -> str:
    if not isinstance(value, str) or value not in ACCEPT_MODES:
        raise AppError(
            "validation_error",
            "Invalid accept_mode",
            status_code=422,
            details={"field": "accept_mode", "allowed": list(ACCEPT_MODES)},
        )
    return value


def _validate_allowed_sources(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise AppError(
            "validation_error",
            "allowed_sources must be an array",
            status_code=422,
            details={"field": "allowed_sources"},
        )
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in SOURCES:
            raise AppError(
                "validation_error",
                "Invalid source in allowed_sources",
                status_code=422,
                details={
                    "field": "allowed_sources",
                    "value": item if isinstance(item, str) else None,
                },
            )
        if item not in result:
            result.append(item)
    return result


def _validate_daily_token_budget(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AppError(
            "validation_error",
            "daily_token_budget must be a non-negative integer or null",
            status_code=422,
            details={"field": "daily_token_budget"},
        )
    return value


def _validate_rules(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise AppError(
            "validation_error",
            "rules must be an array",
            status_code=422,
            details={"field": "rules"},
        )
    if len(value) > MAX_RULES:
        raise AppError(
            "validation_error",
            f"At most {MAX_RULES} rules are allowed",
            status_code=422,
            details={"field": "rules"},
        )
    cleaned: list[dict[str, Any]] = []
    for index, rule in enumerate(value):
        if not isinstance(rule, dict):
            raise AppError(
                "validation_error",
                "Each rule must be an object",
                status_code=422,
                details={"field": f"rules[{index}]"},
            )
        rule_type = rule.get("type")
        if not isinstance(rule_type, str) or rule_type not in ALLOWED_RULE_TYPES:
            raise AppError(
                "validation_error",
                "Unsupported rule type",
                status_code=422,
                details={"field": f"rules[{index}].type"},
            )
        cleaned.append(rule)
    try:
        encoded = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AppError(
            "validation_error",
            "rules must be JSON serializable",
            status_code=422,
            details={"field": "rules"},
        ) from exc
    if len(encoded) > MAX_RULES_BYTES:
        raise AppError(
            "validation_error",
            "rules payload is too large",
            status_code=422,
            details={"field": "rules"},
        )
    return cleaned


def get_policy(session: Session, project: Project) -> Policy:
    policy = session.scalar(select(Policy).where(Policy.project_id == project.id))
    if policy is None:
        policy = create_default_policy(session, project)
        session.flush()
    return policy


def update_policy(
    session: Session,
    project: Project,
    *,
    accept_mode_set: bool = False,
    accept_mode: Any = None,
    allowed_sources_set: bool = False,
    allowed_sources: Any = None,
    paused_set: bool = False,
    paused: Any = None,
    rules_set: bool = False,
    rules: Any = None,
    daily_token_budget_set: bool = False,
    daily_token_budget: Any = None,
) -> Policy:
    policy = ensure_policy(session, project)
    if accept_mode_set:
        policy.accept_mode = _validate_accept_mode(accept_mode)
    if allowed_sources_set:
        policy.allowed_sources = _validate_allowed_sources(allowed_sources)
    if paused_set:
        if not isinstance(paused, bool):
            raise AppError(
                "validation_error",
                "paused must be a boolean",
                status_code=422,
                details={"field": "paused"},
            )
        policy.paused = paused
    if rules_set:
        policy.rules = _validate_rules(rules)
    if daily_token_budget_set:
        policy.daily_token_budget = _validate_daily_token_budget(daily_token_budget)
    policy.updated_at = datetime.now(UTC)
    session.flush()
    return policy
