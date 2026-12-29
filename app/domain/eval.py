# ruff: noqa: RUF001 - Chinese error/report copy keeps its native punctuation.
"""Eval 2.0 persistence helpers: serialization, runs, summary and disagreements."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.models import (
    EvalDisagreement,
    EvalRun,
    Project,
    ProviderConfig,
    Version,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import iso
from app.eval.metrics import evaluate_gates, suite_gate_status
from app.eval.runner import MOCK_MODEL, MOCK_PROVIDER
from app.eval.suites import (
    SUITE_DEFS,
    dataset_case_ids,
    get_suite,
)

RUN_STATUSES = frozenset({"queued", "running", "succeeded", "failed", "cancelled"})
DISAGREEMENT_STATUSES = frozenset({"open", "resolved"})
DISAGREEMENT_LABELS = frozenset({"pass", "fail", "uncertain"})
TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
EVAL_CLI_OWNER_TOKEN_HASH = hashlib.sha256(b"super-atoms:eval-cli").hexdigest()


def now_utc() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- #
# Serializers
# --------------------------------------------------------------------------- #
def eval_run_dict(run: EvalRun, *, include_cases: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(run.id),
        "suite": run.suite,
        "suite_kind": run.suite_kind,
        "status": run.status,
        "project_id": str(run.project_id) if run.project_id else None,
        "provider_config_id": (
            str(run.provider_config_id) if run.provider_config_id else None
        ),
        "provider": run.provider,
        "model": run.model,
        "metrics": dict(run.metrics or {}),
        "summary": run.summary,
        "case_count": int(run.case_count or 0),
        "passed": int(run.passed or 0),
        "failed": int(run.failed or 0),
        "uncertain": int(run.uncertain or 0),
        "limitations": list(run.limitations or []),
        "cancel_requested": bool(run.cancel_requested),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "created_at": iso(run.created_at),
    }
    if include_cases:
        data["cases"] = list(run.cases or [])
    return data


def eval_run_event_summary(run: EvalRun) -> dict[str, Any]:
    """Compact SSE payload for ``eval.updated`` (docs/api/10 §3.7)."""
    return {
        "id": str(run.id),
        "suite": run.suite,
        "suite_kind": run.suite_kind,
        "status": run.status,
        "project_id": str(run.project_id) if run.project_id else None,
        "provider": run.provider,
        "model": run.model,
        "metrics": dict(run.metrics or {}),
        "summary": run.summary,
        "case_count": int(run.case_count or 0),
        "passed": int(run.passed or 0),
        "failed": int(run.failed or 0),
        "uncertain": int(run.uncertain or 0),
        "cancel_requested": bool(run.cancel_requested),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "created_at": iso(run.created_at),
    }


def eval_disagreement_dict(disagreement: EvalDisagreement) -> dict[str, Any]:
    return {
        "id": str(disagreement.id),
        "eval_run_id": str(disagreement.eval_run_id),
        "suite": disagreement.suite,
        "case_id": disagreement.case_id,
        "labels": dict(disagreement.labels or {}),
        "reason": disagreement.reason,
        "status": disagreement.status,
        "resolved_label": disagreement.resolved_label,
        "note": disagreement.note,
        "created_at": iso(disagreement.created_at),
        "resolved_at": iso(disagreement.resolved_at),
    }


def emit_eval_updated(session: Session, run: EvalRun) -> None:
    if run.project_id is None:
        return
    append_event(
        session,
        run.project_id,
        "eval.updated",
        data={"eval_run": eval_run_event_summary(run)},
    )


# --------------------------------------------------------------------------- #
# Provider resolution (O(owner) -> system default, no secrets logged)
# --------------------------------------------------------------------------- #
def _secret_configured(api_key_ref: str) -> bool:
    ref = str(api_key_ref or "").strip()
    if not ref:
        return False
    if os.environ.get(ref, "").strip():
        return True
    try:
        settings = get_settings()
    except Exception:
        return False
    if ref == settings.system_llm_api_key_ref and settings.system_llm_api_key is not None:
        return bool(settings.system_llm_api_key.get_secret_value().strip())
    return False


def resolve_eval_provider(
    session: Session,
    owner_token_hash: str,
    *,
    provider_config_id: str | None,
    model: str | None,
    mock: bool,
) -> tuple[Any | None, str, str]:
    if mock:
        return None, MOCK_PROVIDER, MOCK_MODEL
    provider: ProviderConfig | None = None
    if provider_config_id is not None:
        parsed = parse_uuid(provider_config_id)
        if parsed is None:
            raise AppError(
                "validation_error",
                "Invalid provider_config_id",
                status_code=422,
                details={"field": "provider_config_id"},
            )
        provider = session.scalar(
            select(ProviderConfig).where(
                ProviderConfig.id == parsed,
                ProviderConfig.kind == "llm",
                or_(
                    ProviderConfig.scope == "system",
                    ProviderConfig.owner_token_hash == owner_token_hash,
                ),
            )
        )
        if provider is None:
            raise AppError("provider_not_found", "Provider not found", status_code=404)
    else:
        provider = session.scalar(
            select(ProviderConfig).where(
                ProviderConfig.kind == "llm",
                ProviderConfig.scope == "owner",
                ProviderConfig.owner_token_hash == owner_token_hash,
                ProviderConfig.is_default.is_(True),
            )
        )
        if provider is None:
            provider = session.scalar(
                select(ProviderConfig).where(
                    ProviderConfig.kind == "llm",
                    ProviderConfig.scope == "system",
                    ProviderConfig.is_default.is_(True),
                )
            )
        if provider is None:
            raise AppError(
                "provider_not_configured",
                "No LLM provider configured for evaluation",
                status_code=503,
            )
    if not provider.enabled:
        raise AppError(
            "validation_error",
            "Provider is disabled",
            status_code=422,
            details={"field": "provider_config_id"},
        )
    model_name = str(model or provider.default_model or "").strip()
    if not model_name:
        raise AppError(
            "validation_error",
            "Model is required",
            status_code=422,
            details={"field": "model"},
        )
    if len(model_name) > 120:
        raise AppError(
            "validation_error",
            "Model name is too long",
            status_code=422,
            details={"field": "model"},
        )
    if not _secret_configured(str(provider.api_key_ref)):
        raise AppError(
            "provider_not_configured",
            "Provider secret is not configured",
            status_code=503,
        )
    return provider.id, str(provider.adapter), model_name


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #
def get_eval_run_for_owner(
    session: Session, owner_token_hash: str, run_id: str
) -> EvalRun:
    parsed = parse_uuid(run_id)
    if parsed is None:
        raise AppError("eval_run_not_found", "Eval run not found", status_code=404)
    run = session.scalar(
        select(EvalRun)
        .outerjoin(Project, Project.id == EvalRun.project_id)
        .where(
            EvalRun.id == parsed,
            or_(
                EvalRun.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            ),
        )
    )
    if run is None:
        raise AppError("eval_run_not_found", "Eval run not found", status_code=404)
    return run


def require_eval_run_writable(run: EvalRun, owner_token_hash: str) -> None:
    """Global runs are readable by all owners but writable only by their creator."""
    if run.owner_token_hash == owner_token_hash:
        return
    if owner_token_hash == EVAL_CLI_OWNER_TOKEN_HASH:
        return
    raise AppError("eval_run_not_found", "Eval run not found", status_code=404)


def get_project_for_owner(
    session: Session, owner_token_hash: str, project_id: str
) -> Project:
    parsed = parse_uuid(project_id)
    if parsed is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    project = session.scalar(
        select(Project).where(
            Project.id == parsed,
            Project.owner_token_hash == owner_token_hash,
        )
    )
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def _validate_sample_ids(suite_id: str, sample_ids: list[str] | None) -> list[str] | None:
    if sample_ids is None:
        return None
    if not isinstance(sample_ids, list):
        raise AppError(
            "validation_error",
            "sample_ids must be a list",
            status_code=422,
            details={"field": "sample_ids"},
        )
    if not sample_ids:
        raise AppError(
            "validation_error",
            "sample_ids must not be empty",
            status_code=422,
            details={"field": "sample_ids"},
        )
    known = dataset_case_ids(suite_id)
    deduped: list[str] = []
    unknown: list[str] = []
    for raw in sample_ids:
        item = str(raw)
        if item not in known:
            unknown.append(item)
        elif item not in deduped:
            deduped.append(item)
    if unknown:
        raise AppError(
            "validation_error",
            "Unknown sample_ids",
            status_code=422,
            details={"field": "sample_ids", "unknown": unknown[:5]},
        )
    return deduped


def _validate_version_for_run(
    session: Session,
    owner_token_hash: str,
    project: Project | None,
    suite_kind: str,
    version_id: str | None,
) -> Any | None:
    if version_id is None:
        return None
    if suite_kind != "build":
        raise AppError(
            "validation_error",
            "version_id is only supported for build suites",
            status_code=422,
            details={"field": "version_id"},
        )
    parsed = parse_uuid(version_id)
    if parsed is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    version = session.scalar(
        select(Version)
        .join(Project, Project.id == Version.project_id)
        .where(Version.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if version is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    if project is not None and version.project_id != project.id:
        raise AppError("version_not_found", "Version not found", status_code=404)
    return version.id


def create_eval_run(
    session: Session,
    owner_token_hash: str,
    *,
    suite_id: str,
    project_id: str | None = None,
    provider_config_id: str | None = None,
    model: str | None = None,
    version_id: str | None = None,
    sample_ids: list[str] | None = None,
    mock: bool = False,
) -> EvalRun:
    suite = get_suite(suite_id)
    if suite is None:
        raise AppError(
            "validation_error",
            "Unknown suite",
            status_code=422,
            details={"field": "suite", "suite": suite_id},
        )
    if suite.get("status") != "ready":
        raise AppError(
            "suite_not_ready",
            f"Suite {suite_id} is not ready",
            status_code=409,
            details={"suite": suite_id},
        )
    project = (
        get_project_for_owner(session, owner_token_hash, project_id)
        if project_id is not None
        else None
    )
    validated_samples = _validate_sample_ids(str(suite["id"]), sample_ids)
    validated_version_id = _validate_version_for_run(
        session,
        owner_token_hash,
        project,
        str(suite["kind"]),
        version_id,
    )
    resolved_provider_id, provider_name, model_name = resolve_eval_provider(
        session,
        owner_token_hash,
        provider_config_id=provider_config_id,
        model=model,
        mock=mock,
    )
    run = EvalRun(
        owner_token_hash=owner_token_hash,
        project_id=project.id if project is not None else None,
        suite=str(suite["id"]),
        suite_kind=str(suite["kind"]),
        status="queued",
        provider_config_id=resolved_provider_id,
        provider=provider_name,
        model=model_name,
        version_id=validated_version_id,
        sample_ids=validated_samples,
        metrics={},
        case_count=0,
        passed=0,
        failed=0,
        uncertain=0,
        limitations=[],
        cases=[],
        cancel_requested=False,
    )
    session.add(run)
    session.flush()
    session.refresh(run)
    if project is not None:
        emit_eval_updated(session, run)
    return run


def list_eval_runs(
    session: Session,
    owner_token_hash: str,
    *,
    suite: str | None = None,
    status: str | None = None,
    project_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[EvalRun], str | None]:
    if status is not None and status not in RUN_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid status filter",
            status_code=422,
            details={"field": "status"},
        )
    bounded_limit = min(max(int(limit), 1), 200)
    cursor_payload = decode_cursor(cursor)
    raw_offset = cursor_payload.get("offset", 0)
    try:
        offset = int(raw_offset)
        if offset < 0:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc

    query = select(EvalRun).outerjoin(Project, Project.id == EvalRun.project_id)
    if project_id is not None:
        project = get_project_for_owner(session, owner_token_hash, project_id)
        query = query.where(EvalRun.project_id == project.id)
    else:
        query = query.where(
            or_(
                EvalRun.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            )
        )
    if suite:
        query = query.where(EvalRun.suite == suite)
    if status:
        query = query.where(EvalRun.status == status)
    rows = list(
        session.scalars(
            query.order_by(EvalRun.created_at.desc(), EvalRun.id.desc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    items = rows[:bounded_limit]
    next_cursor = (
        encode_cursor({"offset": offset + bounded_limit}) if has_more else None
    )
    return items, next_cursor


def cancel_eval_run(session: Session, run: EvalRun) -> tuple[int, EvalRun]:
    if run.status == "cancelled":
        return 200, run
    if run.status in {"succeeded", "failed"}:
        raise AppError(
            "eval_run_not_cancellable",
            "Eval run is already terminal",
            status_code=409,
        )
    if run.status == "queued":
        run.status = "cancelled"
        run.cancel_requested = True
        run.finished_at = now_utc()
        if not run.summary:
            run.summary = "Cancelled before start"
        session.flush()
        if run.project_id is not None:
            emit_eval_updated(session, run)
        return 202, run
    if run.status == "running":
        run.cancel_requested = True
        session.flush()
        if run.project_id is not None:
            emit_eval_updated(session, run)
        return 202, run
    raise AppError(
        "eval_run_not_cancellable",
        "Eval run cannot be cancelled",
        status_code=409,
    )


# --------------------------------------------------------------------------- #
# Summary / gates
# --------------------------------------------------------------------------- #
def eval_summary(
    session: Session, owner_token_hash: str, *, project_id: str | None = None
) -> dict[str, Any]:
    project: Project | None = None
    if project_id is not None:
        project = get_project_for_owner(session, owner_token_hash, project_id)
    query = select(EvalRun).outerjoin(Project, Project.id == EvalRun.project_id)
    if project is not None:
        query = query.where(EvalRun.project_id == project.id)
    else:
        query = query.where(
            or_(
                EvalRun.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            )
        )
    runs = list(
        session.scalars(
            query.order_by(EvalRun.created_at.desc(), EvalRun.id.desc())
        ).all()
    )
    latest_by_suite: dict[str, EvalRun] = {}
    for run in runs:
        if run.suite not in latest_by_suite:
            latest_by_suite[run.suite] = run

    suites_payload: list[dict[str, Any]] = []
    all_gates: list[dict[str, Any]] = []
    for suite_def in SUITE_DEFS:
        suite_id = str(suite_def["id"])
        latest = latest_by_suite.get(suite_id)
        latest_dict = eval_run_dict(latest, include_cases=False) if latest else None
        if (
            latest is not None
            and latest.status == "succeeded"
            and isinstance(latest.metrics, dict)
            and latest.metrics
        ):
            metrics = dict(latest.metrics)
            gates = evaluate_gates(suite_def, metrics, run_id=str(latest.id))
        else:
            metrics = {}
            gates = evaluate_gates(suite_def, {}, run_id=None)
        all_gates.extend(gates)
        suites_payload.append(
            {
                "suite": suite_id,
                "latest_run": latest_dict,
                "gate_status": suite_gate_status(gates),
                "metrics": metrics,
            }
        )

    disagreement_query = (
        select(func.count())
        .select_from(EvalDisagreement)
        .outerjoin(Project, Project.id == EvalDisagreement.project_id)
        .where(EvalDisagreement.status == "open")
    )
    if project is not None:
        disagreement_query = disagreement_query.where(
            EvalDisagreement.project_id == project.id
        )
    else:
        disagreement_query = disagreement_query.where(
            or_(
                EvalDisagreement.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            )
        )
    disagreements_open = int(session.scalar(disagreement_query) or 0)
    return {
        "suites": suites_payload,
        "gates": all_gates,
        "disagreements_open": disagreements_open,
    }


def record_gate_failures(run: EvalRun, gates: list[dict[str, Any]]) -> list[str]:
    """Append threshold failure reasons to the run summary (CLI audit trail)."""
    failed = [gate for gate in gates if gate.get("status") == "fail"]
    if not failed:
        return []
    reasons = [
        f"{gate['name']}（value={gate.get('value')}, threshold={gate.get('threshold')}）"
        for gate in failed
    ]
    note = "门禁未通过：" + "；".join(reasons)
    base = (run.summary or "").strip()
    if note not in base:
        run.summary = ((base + "；" + note) if base else note)[:2000]
    return reasons


# --------------------------------------------------------------------------- #
# Disagreements
# --------------------------------------------------------------------------- #
def list_eval_disagreements(
    session: Session,
    owner_token_hash: str,
    *,
    status: str | None = "open",
    suite: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[EvalDisagreement], str | None]:
    active_status = status or "open"
    if active_status not in DISAGREEMENT_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid status filter",
            status_code=422,
            details={"field": "status"},
        )
    bounded_limit = min(max(int(limit), 1), 200)
    cursor_payload = decode_cursor(cursor)
    raw_offset = cursor_payload.get("offset", 0)
    try:
        offset = int(raw_offset)
        if offset < 0:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
    query = (
        select(EvalDisagreement)
        .outerjoin(Project, Project.id == EvalDisagreement.project_id)
        .where(
            EvalDisagreement.status == active_status,
            or_(
                EvalDisagreement.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            ),
        )
    )
    if suite:
        query = query.where(EvalDisagreement.suite == suite)
    rows = list(
        session.scalars(
            query.order_by(EvalDisagreement.created_at.desc(), EvalDisagreement.id.desc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    items = rows[:bounded_limit]
    next_cursor = (
        encode_cursor({"offset": offset + bounded_limit}) if has_more else None
    )
    return items, next_cursor


def get_disagreement_for_owner(
    session: Session, owner_token_hash: str, disagreement_id: str
) -> EvalDisagreement:
    parsed = parse_uuid(disagreement_id)
    if parsed is None:
        raise AppError("disagreement_not_found", "Disagreement not found", status_code=404)
    disagreement = session.scalar(
        select(EvalDisagreement)
        .outerjoin(Project, Project.id == EvalDisagreement.project_id)
        .where(
            EvalDisagreement.id == parsed,
            or_(
                EvalDisagreement.project_id.is_(None),
                Project.owner_token_hash == owner_token_hash,
            ),
        )
    )
    if disagreement is None:
        raise AppError("disagreement_not_found", "Disagreement not found", status_code=404)
    return disagreement


def require_eval_disagreement_writable(
    disagreement: EvalDisagreement, owner_token_hash: str
) -> None:
    """Global disagreements are readable by all owners but resolvable by their creator."""
    if disagreement.owner_token_hash == owner_token_hash:
        return
    if owner_token_hash == EVAL_CLI_OWNER_TOKEN_HASH:
        return
    raise AppError("disagreement_not_found", "Disagreement not found", status_code=404)


def resolve_eval_disagreement(
    session: Session,
    disagreement: EvalDisagreement,
    *,
    resolved_label: str,
    note: str | None = None,
) -> EvalDisagreement:
    if resolved_label not in DISAGREEMENT_LABELS:
        raise AppError(
            "validation_error",
            "Invalid resolved_label",
            status_code=422,
            details={"field": "resolved_label"},
        )
    if note is not None and len(note) > 4000:
        raise AppError(
            "validation_error",
            "note must be at most 4000 characters",
            status_code=422,
            details={"field": "note"},
        )
    if disagreement.status == "resolved":
        if disagreement.resolved_label == resolved_label:
            return disagreement
        raise AppError(
            "disagreement_already_resolved",
            "Disagreement already resolved with a different label",
            status_code=409,
        )
    disagreement.status = "resolved"
    disagreement.resolved_label = resolved_label
    disagreement.note = note
    disagreement.resolved_at = now_utc()
    session.flush()
    return disagreement
