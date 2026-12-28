"""Daily token budgets and accounting (W7-PLATFORM, docs/engineering/limits.md).

Token counts are aggregated per UTC day in ``token_usage_daily``:

- one ``global`` row (``subject='*'``) protects the whole site quota;
- one ``owner`` row per ``owners.token_hash`` protects each anonymous owner.

Accounting uses a single atomic ``INSERT ... ON CONFLICT DO UPDATE`` per row,
so concurrent worker/runtime processes never lose increments. Budget checks
run before an agent/LLM run starts; usage is recorded when the run's LLM calls
complete (post-hoc), which leaves a small in-flight overshoot window documented
in ``docs/engineering/limits.md``.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.domain.models import Policy

logger = logging.getLogger("super_atoms.token_usage")

GLOBAL_SCOPE = "global"
OWNER_SCOPE = "owner"
GLOBAL_SUBJECT = "*"


@dataclass(frozen=True)
class TokenUsage:
    """Aggregated token counters for one day and scope."""

    day: date
    tokens_in: int = 0
    tokens_out: int = 0
    calls: int = 0

    @property
    def total(self) -> int:
        return self.tokens_in + self.tokens_out


class TokenBudgetExceeded(Exception):
    """Stable budget rejection carrying an API-ready code/message/details."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any],
        retry_after_seconds: int,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
        self.retry_after_seconds = retry_after_seconds

    def to_app_error(self) -> Any:
        from app.core.errors import AppError

        return AppError(
            self.code,
            self.message,
            status_code=429,
            details=dict(self.details),
            headers={"Retry-After": str(max(1, int(self.retry_after_seconds)))},
        )


def _normalize_utc(now: datetime | None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def utc_day(now: datetime | None = None) -> date:
    """Return the UTC calendar day used for daily budgets."""
    return _normalize_utc(now).date()


def seconds_until_utc_midnight(now: datetime | None = None) -> int:
    """Seconds until the next UTC day starts (minimum 1 for Retry-After)."""
    current = _normalize_utc(now)
    midnight = datetime.combine(current.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    return max(1, int((midnight - current).total_seconds()))


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def resolve_owner_daily_budget(
    session: Session,
    *,
    project_id: Any,
    settings: Settings | None = None,
) -> tuple[int, str]:
    """Return ``(budget, source)`` for an owner's daily token limit.

    The project policy's ``daily_token_budget`` wins when set; otherwise the
    process default ``DEMO_DAILY_TOKEN_BUDGET`` applies. ``0`` disables the
    check for that source (documented as "unlimited").
    """
    parsed = _coerce_uuid(project_id)
    if parsed is not None:
        policy = session.scalar(select(Policy).where(Policy.project_id == parsed))
        if policy is not None and policy.daily_token_budget is not None:
            return max(0, int(policy.daily_token_budget)), "policy"
    active = settings or get_settings()
    return max(0, int(active.demo_daily_token_budget)), "env_default"


def _usage_rows(
    session: Session,
    *,
    day: date,
    owner_token_hash: str | None,
) -> tuple[TokenUsage, TokenUsage]:
    owner_usage = TokenUsage(day=day)
    global_usage = TokenUsage(day=day)
    if owner_token_hash:
        rows = session.execute(
            text(
                "SELECT scope, subject, tokens_in, tokens_out, calls "
                "FROM token_usage_daily WHERE day = :day AND ("
                "(scope = 'global' AND subject = '*') OR "
                "(scope = 'owner' AND subject = :owner))"
            ),
            {"day": day, "owner": owner_token_hash},
        ).all()
    else:
        rows = session.execute(
            text(
                "SELECT scope, subject, tokens_in, tokens_out, calls "
                "FROM token_usage_daily WHERE day = :day AND scope = 'global' AND subject = '*'"
            ),
            {"day": day},
        ).all()
    for scope, _subject, tokens_in, tokens_out, calls in rows:
        entry = TokenUsage(
            day=day,
            tokens_in=int(tokens_in or 0),
            tokens_out=int(tokens_out or 0),
            calls=int(calls or 0),
        )
        if scope == GLOBAL_SCOPE:
            global_usage = entry
        elif scope == OWNER_SCOPE:
            owner_usage = entry
    return owner_usage, global_usage


def record_token_usage(
    session: Session,
    *,
    owner_token_hash: str | None,
    tokens_in: int,
    tokens_out: int,
    now: datetime | None = None,
) -> None:
    """Atomically accumulate one completed LLM call into the daily counters."""
    tin = max(0, int(tokens_in or 0))
    tout = max(0, int(tokens_out or 0))
    day = utc_day(now)
    if owner_token_hash:
        session.execute(
            text(
                "INSERT INTO token_usage_daily "
                "(day, scope, subject, tokens_in, tokens_out, calls, updated_at) "
                "VALUES "
                "(:day, 'global', '*', :tin, :tout, 1, now()), "
                "(:day, 'owner', :owner, :tin, :tout, 1, now()) "
                "ON CONFLICT (day, scope, subject) DO UPDATE SET "
                "tokens_in = token_usage_daily.tokens_in + EXCLUDED.tokens_in, "
                "tokens_out = token_usage_daily.tokens_out + EXCLUDED.tokens_out, "
                "calls = token_usage_daily.calls + EXCLUDED.calls, "
                "updated_at = now()"
            ),
            {"day": day, "tin": tin, "tout": tout, "owner": owner_token_hash},
        )
    else:
        session.execute(
            text(
                "INSERT INTO token_usage_daily "
                "(day, scope, subject, tokens_in, tokens_out, calls, updated_at) "
                "VALUES (:day, 'global', '*', :tin, :tout, 1, now()) "
                "ON CONFLICT (day, scope, subject) DO UPDATE SET "
                "tokens_in = token_usage_daily.tokens_in + EXCLUDED.tokens_in, "
                "tokens_out = token_usage_daily.tokens_out + EXCLUDED.tokens_out, "
                "calls = token_usage_daily.calls + EXCLUDED.calls, "
                "updated_at = now()"
            ),
            {"day": day, "tin": tin, "tout": tout},
        )


def check_token_budget(
    session: Session,
    *,
    owner_token_hash: str | None,
    project_id: Any = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> None:
    """Raise :class:`TokenBudgetExceeded` when today's daily cap is spent."""
    active = settings or get_settings()
    day = utc_day(now)
    retry_after = seconds_until_utc_midnight(now)
    resets_at = (datetime.now(UTC) + timedelta(seconds=retry_after)).isoformat()
    owner_usage, global_usage = _usage_rows(
        session, day=day, owner_token_hash=owner_token_hash
    )

    global_budget = max(0, int(active.demo_global_daily_token_budget))
    if global_budget > 0 and global_usage.total >= global_budget:
        raise TokenBudgetExceeded(
            "global_token_budget_exceeded",
            "Site-wide daily token budget is exhausted; retry after the UTC day resets",
            details={
                "scope": "global_daily_tokens",
                "day": day.isoformat(),
                "limit": global_budget,
                "used": global_usage.total,
                "tokens_in": global_usage.tokens_in,
                "tokens_out": global_usage.tokens_out,
                "resets_at": resets_at,
                "retry_after_seconds": retry_after,
            },
            retry_after_seconds=retry_after,
        )

    if not owner_token_hash:
        return
    owner_budget, source = resolve_owner_daily_budget(
        session, project_id=project_id, settings=active
    )
    if owner_budget > 0 and owner_usage.total >= owner_budget:
        raise TokenBudgetExceeded(
            "token_budget_exceeded",
            "Daily token budget is exhausted; retry after the UTC day resets",
            details={
                "scope": "owner_daily_tokens",
                "day": day.isoformat(),
                "limit": owner_budget,
                "used": owner_usage.total,
                "tokens_in": owner_usage.tokens_in,
                "tokens_out": owner_usage.tokens_out,
                "budget_source": source,
                "resets_at": resets_at,
                "retry_after_seconds": retry_after,
            },
            retry_after_seconds=retry_after,
        )


def token_budget_error(
    session: Session,
    *,
    owner_token_hash: str | None,
    project_id: Any = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> tuple[str, str] | None:
    """Session-bound check returning ``(code, message)`` instead of raising."""
    try:
        check_token_budget(
            session,
            owner_token_hash=owner_token_hash,
            project_id=project_id,
            now=now,
            settings=settings,
        )
    except TokenBudgetExceeded as exc:
        return exc.code, exc.message
    return None


def token_budget_error_for_project(
    project_id: Any,
    owner_token_hash: str | None = None,
    *,
    now: datetime | None = None,
) -> tuple[str, str] | None:
    """Worker-friendly budget check using its own short-lived session.

    Database errors fail open (logged) so an accounting-store outage cannot
    turn every chat into a hard failure; see docs/engineering/limits.md.
    """
    from app.core.db import session_scope

    started = time.perf_counter()
    try:
        with session_scope() as session:
            return token_budget_error(
                session,
                owner_token_hash=owner_token_hash,
                project_id=project_id,
                now=now,
            )
    except Exception:
        logger.warning(
            "token budget check failed; allowing run (fail-open)",
            extra={"action": "token_budget_check_failed", "project_id": str(project_id)},
            exc_info=True,
        )
        return None
    finally:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if elapsed_ms > 100:
            logger.warning(
                "token budget check slow",
                extra={
                    "action": "token_budget_check_slow",
                    "project_id": str(project_id),
                    "duration_ms": elapsed_ms,
                },
            )
