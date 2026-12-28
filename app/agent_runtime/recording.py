"""Tool/LLM call auditing shared by file tools, MCP hooks, and the runtime.

Records match ``tool_calls`` / ``llm_calls`` columns (docs/api/12, architecture
§5.4.5). Summaries are redacted and truncated; secrets and full payloads never
enter audit rows.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.agent_runtime.models import ResolvedProvider

logger = logging.getLogger("super_atoms.agent_runtime.recording")

MAX_SUMMARY_LEN = 200
_SENSITIVE_KEYS = frozenset(
    {
        "body",
        "text",
        "content",
        "message",
        "token",
        "api_key",
        "password",
        "authorization",
        "secret",
        "session_id",
        "session_token",
        "api_key_ref",
    }
)


def _redact(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "<truncated>"
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        return value if len(value) <= MAX_SUMMARY_LEN else value[:MAX_SUMMARY_LEN]
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in _SENSITIVE_KEYS:
                redacted[key_text] = "<redacted>"
            else:
                redacted[key_text] = _redact(item, depth=depth + 1)
        return redacted
    if isinstance(value, (list, tuple, set)):
        return [_redact(item, depth=depth + 1) for item in list(value)[:20]]
    if hasattr(value, "model_dump"):
        return _redact(value.model_dump(), depth=depth + 1)
    return str(value)[:MAX_SUMMARY_LEN]


def summarize_payload(value: Any, *, max_len: int = MAX_SUMMARY_LEN) -> str:
    """Compact, redacted, bounded JSON summary for audit columns."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            parsed = value
        safe = _redact(parsed)
        if isinstance(safe, str):
            return safe[:max_len]
        text = json.dumps(safe, ensure_ascii=False, sort_keys=True, default=str)
        return text[:max_len]
    safe = _redact(value)
    return json.dumps(safe, ensure_ascii=False, sort_keys=True, default=str)[:max_len]


@dataclass
class ToolCallRecord:
    run_id: str | None
    agent_definition_id: str | None
    tool_name: str
    ok: bool = False
    summary: str | None = None
    decision: str | None = "allow"
    approved_by: str | None = None
    tool_kind: str | None = None
    project_id: str | None = None
    ticket_id: str | None = None
    assignment_id: str | None = None
    connector_account_id: str | None = None
    toolkit: str | None = None
    mock: bool = False
    arguments_summary: str | None = None
    result_summary: str | None = None
    error_summary: str | None = None


@dataclass
class MemoryToolCallRecorder:
    """In-memory recorder for tests and offline runs."""

    records: list[ToolCallRecord] = field(default_factory=list)

    def record(self, record: ToolCallRecord) -> None:
        self.records.append(record)

    def for_run(self, run_id: str) -> list[ToolCallRecord]:
        return [record for record in self.records if record.run_id == run_id]

    def clear(self) -> None:
        self.records.clear()


@dataclass
class MemoryLlmCallRecorder:
    records: list[dict[str, Any]] = field(default_factory=list)

    def record(self, record: dict[str, Any]) -> None:
        self.records.append(record)

    def for_run(self, run_id: str) -> list[dict[str, Any]]:
        return [record for record in self.records if record.get("run_id") == run_id]

    def clear(self) -> None:
        self.records.clear()


def _maybe_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


class DbToolCallRecorder:
    """Writes ``tool_calls`` rows using a short-lived session per record."""

    def __init__(self, session_factory: Any) -> None:
        self.session_factory = session_factory

    def record(self, record: ToolCallRecord) -> None:
        from app.domain.models import ToolCall

        try:
            with self.session_factory() as session:
                session.add(
                    ToolCall(
                        project_id=_maybe_uuid(record.project_id),
                        ticket_id=_maybe_uuid(record.ticket_id),
                        assignment_id=_maybe_uuid(record.assignment_id),
                        run_id=record.run_id,
                        agent_definition_id=_maybe_uuid(record.agent_definition_id),
                        connector_account_id=_maybe_uuid(record.connector_account_id),
                        toolkit=record.toolkit,
                        tool_name=record.tool_name,
                        tool_kind=record.tool_kind,
                        mock=bool(record.mock),
                        arguments_summary=record.arguments_summary,
                        result_summary=record.result_summary,
                        decision=record.decision,
                        approved_by=record.approved_by,
                        ok=bool(record.ok),
                        error_summary=record.error_summary,
                    )
                )
                session.commit()
        except Exception:
            logger.warning("tool_call_record_failed", extra={"tool": record.tool_name})


class DbLlmCallRecorder:
    """Writes ``llm_calls`` rows and accumulates daily token usage.

    Accounting happens in the same short-lived session/transaction as the audit
    row (via an atomic upsert savepoint) so every completed LLM call is counted
    for both the owner and the global scope even under concurrent workers.
    """

    def __init__(self, session_factory: Any) -> None:
        self.session_factory = session_factory

    def record(self, record: dict[str, Any]) -> None:
        from sqlalchemy import select

        from app.domain.models import LlmCall, Project
        from app.domain.token_usage import record_token_usage

        try:
            with self.session_factory() as session:
                project_id = _maybe_uuid(record.get("project_id"))
                tokens_in = int(record.get("tokens_in") or 0)
                tokens_out = int(record.get("tokens_out") or 0)
                session.add(
                    LlmCall(
                        project_id=project_id,
                        ticket_id=_maybe_uuid(record.get("ticket_id")),
                        assignment_id=_maybe_uuid(record.get("assignment_id")),
                        run_id=record.get("run_id"),
                        provider_config_id=_maybe_uuid(record.get("provider_config_id")),
                        provider=record.get("provider"),
                        adapter=record.get("adapter") or "unknown",
                        model=record.get("model") or "unknown",
                        source=record.get("source"),
                        capabilities=record.get("capabilities") or {},
                        required_capabilities=record.get("required_capabilities") or [],
                        ok=bool(record.get("ok", True)),
                        latency_ms=record.get("latency_ms"),
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                        error=record.get("error"),
                    )
                )
                session.flush()
                owner_token_hash = record.get("owner_token_hash")
                if owner_token_hash is None and project_id is not None:
                    owner_token_hash = session.scalar(
                        select(Project.owner_token_hash).where(Project.id == project_id)
                    )
                try:
                    with session.begin_nested():
                        record_token_usage(
                            session,
                            owner_token_hash=owner_token_hash,
                            tokens_in=tokens_in,
                            tokens_out=tokens_out,
                        )
                except Exception:
                    logger.warning(
                        "token_usage_record_failed", extra={"model": record.get("model")}
                    )
                session.commit()
        except Exception:
            logger.warning("llm_call_record_failed", extra={"model": record.get("model")})


def build_llm_call_payload(
    resolved: ResolvedProvider,
    *,
    run_id: str | None,
    project_id: str | None = None,
    ticket_id: str | None = None,
    assignment_id: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    latency_ms: int | None = None,
    ok: bool = True,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "project_id": project_id,
        "ticket_id": ticket_id,
        "assignment_id": assignment_id,
        "provider_config_id": resolved.provider.id,
        "provider": resolved.provider.label,
        "adapter": resolved.adapter,
        "model": resolved.model,
        "source": resolved.source,
        "capabilities": dict(resolved.capabilities),
        "required_capabilities": list(resolved.required_capabilities),
        "ok": ok,
        "latency_ms": latency_ms,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "error": error,
    }


def read_records_from_session(session: Session, run_id: str) -> tuple[list[Any], list[Any]]:
    """Test/worker helper: fetch tool_calls and llm_calls for a run_id."""
    from sqlalchemy import select

    from app.domain.models import LlmCall, ToolCall

    tools = list(session.scalars(select(ToolCall).where(ToolCall.run_id == run_id)).all())
    llms = list(session.scalars(select(LlmCall).where(LlmCall.run_id == run_id)).all())
    return tools, llms
