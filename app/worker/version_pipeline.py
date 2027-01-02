# ruff: noqa: RUF001 - Chinese UI/evidence copy keeps its native punctuation.
"""Nova → builder-sandbox → Pip → Version pipeline (S1-05).

Short DB transactions around every HTTP/LLM call: no connection or lock is
held across sandbox build or Pip judge calls. Draft versions are created per
user message (``ticket.mandate["pipeline"]``) and repaired in place (same
version number, at most 2 repair rounds). Only a verified version updates
``conversations.current_version_id`` / ``projects.head_version_id``;
``projects.published_version_id`` is never modified here.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent_runtime.events import DomainEvent
from app.agent_runtime.prompts import PipVerdict, build_pip_judge_prompt
from app.agent_runtime.starter import starter_files
from app.agent_runtime.tools import normalize_relative_path, safe_join
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.assets import load_version_asset_payloads
from app.domain.builds import (
    BUILD_LOG_LIMIT,
    artifact_summary,
    create_build,
    delete_artifacts,
    finish_build,
    latest_artifact,
    latest_build,
    mark_build_running,
    upsert_artifact,
)
from app.domain.ids import parse_uuid
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    Assignment,
    Build,
    Conversation,
    Message,
    Project,
    Ticket,
    Version,
)
from app.domain.pip import (
    build_checklist,
    build_repair_guidance,
    combine_assessment,
    derive_failure_code,
    failure_message,
    run_hard_rules,
)
from app.domain.profile import (
    DEFAULT_PROFILE_ID,
    PROFILES,
    get_profile,
    profile_for_files,
    profile_for_request_text,
)
from app.domain.quotas import (
    build_quota_error,
    check_storage_quota,
    ensure_version_quota,
    lock_owner_quota,
    lock_project_quota,
    preflight_version_build,
)
from app.domain.tickets import TERMINAL_TICKET_STAGES, mandate_of, stop_ticket
from app.domain.token_usage import token_budget_error_for_project
from app.domain.versions import (
    emit_version_created,
    emit_version_updated,
    finalize_failed_in_session,
    finalize_manual_edit_failed_in_session,
    finalize_manual_edit_verified_in_session,
    finalize_verified_in_session,
    pipeline_of,
    set_pipeline,
    text_files_of_version,
)
from app.worker import sandbox as sandbox_module
from app.worker.common import EventPersister, get_runtime, redact_text
from app.worker.sandbox import (
    DEFAULT_LIMITS,
    SandboxOutcome,
    build_payload,
    validate_dist,
)

MAX_REPAIR_ROUNDS = 2
_REJECTED_BUILD_CODES = frozenset(
    {
        "build_quota_exceeded",
        "source_limits_exceeded",
        "storage_quota_exceeded",
        "limits_exceeded",
        "asset_not_found",
        "asset_mime_not_bakeable",
        "asset_checksum_mismatch",
    }
)


def _lock_ticket_scope(session: Session, ticket: Ticket) -> None:
    """Global order: conversation advisory lock, then project advisory lock."""
    if ticket.conversation_id is not None:
        lock_conversation(session, ticket.conversation_id)
    lock_project(session, ticket.project_id)


def _reload_ticket(session: Session, ticket_id: uuid.UUID) -> Ticket | None:
    return session.scalar(
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _reload_assignment(session: Session, assignment_id: uuid.UUID) -> Assignment | None:
    return session.scalar(
        select(Assignment)
        .where(Assignment.id == assignment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _reload_message(session: Session, message_id: uuid.UUID) -> Message | None:
    return session.scalar(
        select(Message)
        .where(Message.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


class DraftSyncError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class DraftContext:
    version: Version
    root: str
    created: bool
    files: dict[str, str]
    pipeline: dict[str, Any] = field(default_factory=dict)


@dataclass
class BuildOutcome:
    build_id: str
    status: str  # passed | failed | cancelled
    build_status: str  # passed | failed
    error: dict[str, Any] | None = None
    duration_ms: int | None = None
    log: str | None = None
    verify: dict[str, Any] | None = None
    artifact: dict[str, Any] | None = None
    cancelled: bool = False
    reused: bool = False


@dataclass
class EvaluationOutcome:
    verdict: str
    assessment: dict[str, Any]
    hard: dict[str, Any]
    judge: dict[str, Any]
    build: BuildOutcome | None = None
    verify: dict[str, Any] | None = None
    cancelled: bool = False
    error_code: str | None = None
    error_message: str | None = None
    repair_guidance: str = ""


# --------------------------------------------------------------------------- #
# Draft files / version creation
# --------------------------------------------------------------------------- #
def draft_root_for(version_id: Any) -> str:
    return str(Path(get_settings().data_dir) / "drafts" / str(version_id))


def _write_baseline_files(root: Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    base = root.resolve()
    for raw_path, content in files.items():
        try:
            relative = normalize_relative_path(str(raw_path))
            target = safe_join(base, relative)
        except Exception:
            continue
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_text(str(content), encoding="utf-8")
        except OSError:
            continue


def collect_draft_files(root: str | Path, *, profile_id: str) -> dict[str, str]:
    """Collect UTF-8 text files under the draft root within the profile's source limits."""
    limits = get_profile(profile_id)["limits"]
    max_file_bytes = int(limits["max_source_file_bytes"])
    max_files = int(limits["max_files"])
    max_source_bytes = int(limits["max_source_bytes"])
    base = Path(root)
    if not base.exists() or not base.is_dir():
        raise DraftSyncError("path_invalid", "草稿目录不存在")
    base = base.resolve()
    files: dict[str, str] = {}
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".")
            and name not in ("node_modules", "dist")
            and not (Path(dirpath) / name).is_symlink()
        )
        for filename in sorted(filenames):
            if filename.startswith("."):
                continue
            full = Path(dirpath) / filename
            if full.is_symlink():
                raise DraftSyncError("path_invalid", f"草稿中包含符号链接：{full.name}")
            if not full.is_file():
                continue
            relative = full.relative_to(base).as_posix()
            try:
                normalize_relative_path(relative)
            except Exception as exc:
                raise DraftSyncError(
                    "path_invalid", f"非法草稿路径 {relative}：{exc}"
                ) from exc
            try:
                content = full.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise DraftSyncError("binary_file", f"非 UTF-8 文本文件：{relative}") from exc
            size = len(content.encode("utf-8"))
            if size > max_file_bytes:
                raise DraftSyncError(
                    "limits_exceeded", f"文件超过 {max_file_bytes} 字节：{relative}"
                )
            files[relative] = content
            total_bytes += size
            if len(files) > max_files:
                raise DraftSyncError(
                    "limits_exceeded", f"草稿文件数超过上限 {max_files}"
                )
            if total_bytes > max_source_bytes:
                raise DraftSyncError(
                    "limits_exceeded", f"草稿总大小超过上限 {max_source_bytes} 字节"
                )
    if not files:
        raise DraftSyncError("path_invalid", "草稿目录为空")
    return files


def _parent_version(session: Session, project: Project, parent_id: Any) -> Version | None:
    parsed = parse_uuid(parent_id)
    if parsed is None:
        return None
    parent = session.get(Version, parsed)
    if parent is None or parent.project_id != project.id:
        return None
    return parent


def _baseline_for_parent(parent: Version | None, *, profile_id: str) -> dict[str, str]:
    """Parent files only when they belong to ``profile_id``; else target starter.

    Carrying another stack's files into a switched-profile draft (React
    ``package.json``/``.tsx`` into L0, L0 files into L1) would reject the fresh
    draft under the target profile before Nova can act, so such parents are
    replaced by the target profile starter.
    """
    if parent is not None and isinstance(parent.files, dict) and parent.files:
        cleaned: dict[str, str] = {}
        for raw_path, content in parent.files.items():
            if not isinstance(content, str):
                continue
            try:
                relative = normalize_relative_path(str(raw_path))
            except Exception:
                continue
            cleaned[relative] = content
        if cleaned and profile_for_files(cleaned)["id"] == profile_id:
            return cleaned
    return starter_files(profile_id)


def _explicit_profile_id(ticket: Ticket) -> str | None:
    explicit = mandate_of(ticket).get("profile_id")
    return explicit if isinstance(explicit, str) and explicit in PROFILES else None


def _record_route_profile(ticket: Ticket, profile_id: str) -> None:
    """Keep the observable CAP-2 route in sync with the resolved profile."""
    mandate = mandate_of(ticket)
    route = mandate.get("capability_route")
    if (
        isinstance(route, dict)
        and route.get("action") == "route"
        and route.get("profile_id") != profile_id
    ):
        mandate["capability_route"] = {**route, "profile_id": profile_id}
        ticket.mandate = mandate


def _starter_profile_id(ticket: Ticket, message: Message | None) -> str:
    explicit = _explicit_profile_id(ticket)
    if explicit is not None:
        return explicit
    parts: list[str] = []
    if message is not None and isinstance(message.content, str) and message.content.strip():
        parts.append(message.content)
    goal = mandate_of(ticket).get("goal")
    if isinstance(goal, str) and goal.strip():
        parts.append(goal)
    return profile_for_request_text("\n".join(parts))["id"]


def profile_id_for_ticket(ticket: Ticket, pipeline: Mapping[str, Any] | None = None) -> str:
    """Profile id every consumer of a ticket draft must use (build, Pip, judge, repair).

    Explicit ``mandate.profile_id`` wins, then the profile persisted on the pipeline when
    the draft was created; a draft with neither predates L0 and keeps the L1 default.
    Deliberately never re-derived from the draft files: Nova may write ``package.json`` or
    ``.tsx`` into an L0 draft, and sniffing those would switch the build to npm/vite
    instead of raising the L0 rejection.
    """
    explicit = _explicit_profile_id(ticket)
    if explicit is not None:
        return explicit
    persisted = (pipeline_of(ticket) if pipeline is None else pipeline).get("profile_id")
    if isinstance(persisted, str) and persisted in PROFILES:
        return persisted
    return DEFAULT_PROFILE_ID


def profile_id_for_version_tree(session: Session, version: Version | None) -> str:
    """Profile id for a version outside a ticket pipeline (manual edits, restores).

    Resolved from provenance, never from the draft being built: the nearest node in the
    parent chain that carries a ticket inherits that ticket's profile
    (``profile_id_for_ticket``); otherwise the nearest *verified* node's tree is sniffed.
    An unverified node's files are never sniffed, so a failed L0 draft that Nova filled
    with ``package.json``/``.tsx`` cannot drag a manual edit onto npm/vite, and a failed
    L1 draft holding only static files cannot be downgraded to L0.
    """
    seen: set[uuid.UUID] = set()
    node: Version | None = version
    while node is not None and node.id not in seen:
        seen.add(node.id)
        if node.ticket_id is not None:
            ticket = session.get(Ticket, node.ticket_id)
            if ticket is not None:
                return profile_id_for_ticket(ticket)
        if node.status == "verified" and isinstance(node.files, dict) and node.files:
            return profile_for_files(node.files)["id"]
        node = (
            session.get(Version, node.parent_version_id)
            if node.parent_version_id is not None
            else None
        )
    return DEFAULT_PROFILE_ID


def _version_source_type(ticket: Ticket) -> str:
    if ticket.source_type == "issue":
        return "issue"
    if ticket.source_type in ("chat", "home"):
        return "chat"
    return "system"


def _summary_for(message: Message | None, ticket: Ticket) -> str:
    text = ""
    if message is not None:
        text = message.content or ""
    if not text.strip():
        text = str(mandate_of(ticket).get("goal") or "")
    text = " ".join(text.strip().split())
    return (text or "生成页面版本")[:120]


def ensure_draft_version(
    session: Session,
    *,
    ticket: Ticket,
    project: Project,
    conversation: Conversation | None,
    message: Message | None,
    message_id: Any | None = None,
) -> DraftContext:
    """Create or reuse the draft Version for the current ticket message.

    Caller holds the conversation/project lock inside the active transaction.
    Idempotent: same ``pipeline.message_id`` + draft version reuses version/root.
    """
    pipeline = pipeline_of(ticket)
    starter_profile_id = _starter_profile_id(ticket, message)
    msg_key = (
        str(message.id)
        if message is not None
        else str(message_id or mandate_of(ticket).get("message_id") or "")
    )
    existing: Version | None = None
    raw_version_id = pipeline.get("version_id")
    if raw_version_id:
        parsed = parse_uuid(raw_version_id)
        if parsed is not None:
            existing = session.get(Version, parsed)
    if (
        existing is not None
        and existing.project_id == ticket.project_id
        and existing.status == "draft"
        and str(pipeline.get("message_id") or "") == msg_key
    ):
        root_path = Path(str(pipeline.get("root") or draft_root_for(existing.id)))
        root_path.mkdir(parents=True, exist_ok=True)
        try:
            if not any(root_path.iterdir()):
                baseline = (
                    dict(existing.files)
                    if isinstance(existing.files, dict) and existing.files
                    else starter_files(starter_profile_id)
                )
                _write_baseline_files(root_path, {str(k): str(v) for k, v in baseline.items()})
        except OSError:
            pass
        pipeline["root"] = str(root_path)
        pipeline.setdefault("message_id", msg_key)
        pipeline.setdefault("repair_round", 0)
        pipeline.setdefault("phase", "draft")
        pipeline["profile_id"] = profile_id_for_ticket(ticket, pipeline)
        set_pipeline(ticket, pipeline)
        _record_route_profile(ticket, str(pipeline["profile_id"]))
        session.flush()
        return DraftContext(
            version=existing,
            root=str(root_path),
            created=False,
            files=dict(existing.files) if isinstance(existing.files, dict) else {},
            pipeline=pipeline,
        )

    # New draft version: project-scoped advisory lock keeps numbering stable.
    # Owner advisory acquired before Version insert / child FK writes.
    lock_project(session, ticket.project_id)
    lock_owner_quota(session, project.owner_token_hash)
    ensure_version_quota(session, project)
    max_number = session.scalar(
        select(func.max(Version.number)).where(Version.project_id == ticket.project_id)
    )
    number = int(max_number or 0) + 1
    branch = (
        conversation.current_branch
        if conversation is not None and conversation.current_branch
        else None
    ) or project.default_branch or "main"
    parent_id = None
    if conversation is not None and conversation.current_version_id is not None:
        parent_id = conversation.current_version_id
    elif project.head_version_id is not None:
        parent_id = project.head_version_id
    parent_version = _parent_version(session, project, parent_id)
    # Decided once here and persisted: an explicit mandate beats everything, a draft
    # built on an existing version inherits that version's provenance profile, and a
    # fresh project takes the starter picked from the request.
    profile_id = _explicit_profile_id(ticket) or (
        profile_id_for_version_tree(session, parent_version)
        if parent_version is not None
        else starter_profile_id
    )
    baseline = _baseline_for_parent(parent_version, profile_id=profile_id)
    baseline_bytes = sum(
        len(value.encode("utf-8"))
        for value in baseline.values()
        if isinstance(value, str)
    )
    check_storage_quota(
        session,
        project=project,
        additional_bytes=baseline_bytes,
        phase="version_draft",
    )
    profile = get_profile(profile_id)
    version = Version(
        project_id=ticket.project_id,
        number=number,
        status="draft",
        branch=branch,
        parent_version_id=parent_id,
        source_type=_version_source_type(ticket),
        source_id=(str(message.id) if message is not None else msg_key or None),
        ticket_id=ticket.id,
        conversation_id=ticket.conversation_id,
        summary=_summary_for(message, ticket),
        files=baseline,
        entry_file=str(profile["entry"]),
        pages=[{"path": "/"}],
    )
    session.add(version)
    session.flush()
    root_path = Path(draft_root_for(version.id))
    _write_baseline_files(root_path, baseline)
    pipeline = {
        "version_id": str(version.id),
        "message_id": msg_key,
        "root": str(root_path),
        "profile_id": profile_id,
        "repair_round": 0,
        "phase": "draft",
        "build_id": None,
        "verify": None,
        "assessment": None,
    }
    set_pipeline(ticket, pipeline)
    _record_route_profile(ticket, profile_id)
    session.flush()
    emit_version_created(
        session, version, conversation_id=ticket.conversation_id, ticket_id=ticket.id
    )
    return DraftContext(
        version=version,
        root=str(root_path),
        created=True,
        files=dict(baseline),
        pipeline=pipeline,
    )


# --------------------------------------------------------------------------- #
# build_version
# --------------------------------------------------------------------------- #
def _build_outcome_from_existing(
    session: Session, version: Version, build: Build
) -> BuildOutcome:
    verify = None
    detail = version.eval_detail if isinstance(version.eval_detail, dict) else {}
    if detail.get("_build_id") == str(build.id) and isinstance(detail.get("_verify"), dict):
        verify = detail["_verify"]
    artifact = latest_artifact(session, version.id)
    status = (
        "passed" if build.status == "passed" and build.error is None else "failed"
    )
    return BuildOutcome(
        build_id=str(build.id),
        status=status,
        build_status=build.status,
        error=build.error if isinstance(build.error, dict) else None,
        duration_ms=build.duration_ms,
        log=build.log,
        verify=verify,
        artifact=artifact_summary(artifact),
        cancelled=False,
        reused=True,
    )


def _ticket_cancelled(session: Session, ticket_id: Any) -> bool:
    ticket_uuid = parse_uuid(ticket_id)
    if ticket_uuid is None:
        return False
    ticket = session.get(Ticket, ticket_uuid)
    if ticket is None:
        return True
    return (
        ticket.cancel_requested_at is not None
        or ticket.stage in TERMINAL_TICKET_STAGES
        or ticket.outcome == "stopped"
    )


def _updated_pages(version: Version, verify: dict[str, Any] | None) -> list[dict[str, Any]]:
    dom = verify.get("dom") if isinstance(verify, dict) else None
    title = ""
    if isinstance(dom, dict):
        title = str(dom.get("title") or "").strip()
    pages = [dict(item) for item in (version.pages or []) if isinstance(item, dict)]
    if not pages:
        pages = [{"path": "/"}]
    if title:
        pages[0]["title"] = title[:200]
    return pages


def _reject_build(
    session: Session,
    *,
    version: Version,
    build: Build | None,
    build_id: uuid.UUID | None,
    error: dict[str, Any],
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> BuildOutcome:
    if build is None:
        build = create_build(
            session,
            version=version,
            build_id=build_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
        )
    finish_build(
        session,
        build,
        status="failed",
        duration_ms=0,
        error=error,
        log=None,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
    )
    # Rejected before the sandbox ran: never consumes daily build quota.
    build.started_at = None
    session.flush()
    return BuildOutcome(
        build_id=str(build.id),
        status="failed",
        build_status="failed",
        error=error,
    )


def _build_precheck_error(
    session: Session,
    *,
    project: Project,
    version: Version,
    profile_limits: dict[str, Any],
    request_limits: dict[str, int],
) -> dict[str, Any] | None:
    lock_project_quota(session, project.id)
    lock_owner_quota(session, project.owner_token_hash)
    quota_error = build_quota_error(
        session, owner_token_hash=project.owner_token_hash, project_id=project.id
    )
    if quota_error is not None:
        return quota_error
    preflight_error = preflight_version_build(
        version, profile_limits, project_id=project.id
    )
    if preflight_error is not None:
        return preflight_error
    existing = latest_artifact(session, version.id)
    existing_bytes = int(existing.total_bytes or 0) if existing is not None else 0
    additional = max(0, int(request_limits.get("max_dist_bytes", 0)) - existing_bytes)
    try:
        check_storage_quota(
            session, project=project, additional_bytes=additional, phase="build_preflight"
        )
    except AppError as exc:
        return {"code": exc.code, "message": exc.message, "details": exc.details or {}}
    return None


def build_version(
    version_id: Any,
    build_id: Any | None = None,
    *,
    ticket_id: Any | None = None,
    assignment_id: Any | None = None,
    conversation_id: Any | None = None,
    client: Any | None = None,
    profile_id: str | None = None,
) -> BuildOutcome:
    """Build + verify one version via builder-sandbox; idempotent per build_id.

    ``profile_id`` is the caller's resolved profile; without one it is resolved here
    from the ticket pipeline, or from the parent tree for drafts outside a ticket.
    """
    version_uuid = parse_uuid(version_id)
    if version_uuid is None:
        return BuildOutcome(
            build_id=str(build_id or ""),
            status="failed",
            build_status="failed",
            error={"code": "version_not_found", "message": "版本不存在"},
        )
    build_uuid = parse_uuid(build_id) if build_id is not None else None
    if build_id is not None and build_uuid is None:
        return BuildOutcome(
            build_id=str(build_id),
            status="failed",
            build_status="failed",
            error={"code": "bad_request", "message": "build_id 非法"},
        )

    # Phase 1: short transaction — create/resume build row, snapshot payload.
    with session_scope() as session:
        version = session.get(Version, version_uuid)
        if version is None:
            return BuildOutcome(
                build_id=str(build_id or ""),
                status="failed",
                build_status="failed",
                error={"code": "version_not_found", "message": "版本不存在"},
            )
        build: Build | None = None
        if build_uuid is not None:
            build = session.get(Build, build_uuid)
            if build is not None:
                if build.version_id != version.id:
                    return BuildOutcome(
                        build_id=str(build.id),
                        status="failed",
                        build_status="failed",
                        error={"code": "bad_request", "message": "build_id 与 version 不匹配"},
                    )
                if build.status in ("passed", "failed"):
                    return _build_outcome_from_existing(session, version, build)
        else:
            # Idempotent repeat: reuse the latest build when no files changed
            # since it finished (version.updated_at is touched on every file sync).
            latest = latest_build(session, version.id)
            if (
                latest is not None
                and isinstance(latest.error, dict)
                and latest.error.get("code") in _REJECTED_BUILD_CODES
            ):
                latest = None
            if latest is not None and latest.finished_at is not None:
                version_updated = version.updated_at
                finished = latest.finished_at
                if version_updated is not None and version_updated.tzinfo is None:
                    version_updated = version_updated.replace(tzinfo=UTC)
                if finished.tzinfo is None:
                    finished = finished.replace(tzinfo=UTC)
                needs_artifact = latest.status == "passed"
                has_artifact = (
                    not needs_artifact
                    or latest_artifact(session, version.id) is not None
                )
                if (
                    version_updated is not None
                    and finished >= version_updated
                    and has_artifact
                ):
                    return _build_outcome_from_existing(session, version, latest)

        if _ticket_cancelled(session, ticket_id):
            if build is None:
                build = create_build(
                    session,
                    version=version,
                    build_id=build_uuid,
                    conversation_id=conversation_id,
                    ticket_id=ticket_id,
                )
            finish_build(
                session,
                build,
                status="failed",
                duration_ms=0,
                error={"code": "cancelled", "message": "任务已停止"},
                log=None,
                conversation_id=conversation_id,
                ticket_id=ticket_id,
            )
            return BuildOutcome(
                build_id=str(build.id),
                status="cancelled",
                build_status="failed",
                error={"code": "cancelled", "message": "任务已停止"},
                cancelled=True,
            )

        if profile_id is None:
            ticket_uuid = parse_uuid(ticket_id)
            ticket = session.get(Ticket, ticket_uuid) if ticket_uuid is not None else None
            profile_id = (
                profile_id_for_ticket(ticket)
                if ticket is not None
                else profile_id_for_version_tree(session, version)
            )
        profile = get_profile(profile_id)
        request_limits = {
            key: int(profile["limits"][key]) for key in DEFAULT_LIMITS
        }
        timeout_cap = max(1, int(get_settings().quota_build_timeout_ms))
        if "timeout_ms" in request_limits:
            request_limits["timeout_ms"] = min(
                request_limits["timeout_ms"], timeout_cap
            )
        project = session.get(Project, version.project_id)
        if project is not None and (build is None or build.status == "pending"):
            precheck_error = _build_precheck_error(
                session,
                project=project,
                version=version,
                profile_limits=profile["limits"],
                request_limits=request_limits,
            )
            if precheck_error is not None:
                return _reject_build(
                    session,
                    version=version,
                    build=build,
                    build_id=build_uuid,
                    error=precheck_error,
                    conversation_id=conversation_id,
                    ticket_id=ticket_id,
                )
        # Asset loading can fail on missing/oversized/invalid assets; reject
        # before mark_build_running so started_at stays NULL and daily quota
        # is not consumed (same as other preflight rejections).
        assets_payload, asset_error = load_version_asset_payloads(
            session,
            version.id,
            max_assets=int(request_limits.get("max_assets", 30)),
            max_bytes=int(request_limits.get("max_assets_bytes", 20 * 1024 * 1024)),
        )
        if asset_error is not None:
            return _reject_build(
                session,
                version=version,
                build=build,
                build_id=build_uuid,
                error=asset_error,
                conversation_id=conversation_id,
                ticket_id=ticket_id,
            )
        if build is None:
            build = create_build(
                session,
                version=version,
                build_id=build_uuid,
                conversation_id=conversation_id,
                ticket_id=ticket_id,
            )
        if build.status == "pending":
            mark_build_running(
                session, build, conversation_id=conversation_id, ticket_id=ticket_id
            )
        resolved_build_id = build.id
        payload = build_payload(
            version=version,
            build_id=build.id,
            limits=request_limits,
            assets=assets_payload,
            profile_id=profile_id,
        )

    # Phase 2: HTTP call outside any DB transaction/connection.
    active_client = client if client is not None else sandbox_module.get_sandbox_client()
    try:
        outcome: SandboxOutcome = active_client.build_and_verify(payload)
    except Exception as exc:  # pragma: no cover - defensive client failure
        outcome = SandboxOutcome(
            status="failed",
            build_status="failed",
            error={
                "code": "internal_error",
                "message": f"沙箱调用异常：{exc.__class__.__name__}",
            },
        )
    finally:
        if client is None and hasattr(active_client, "close"):
            with contextlib.suppress(Exception):
                active_client.close()

    # Phase 3: short transaction — persist build/artifact/verify and events.
    with session_scope() as session:
        version = session.get(Version, version_uuid)
        build = session.get(Build, resolved_build_id)
        if version is None or build is None:
            return BuildOutcome(
                build_id=str(resolved_build_id),
                status="failed",
                build_status="failed",
                error={"code": "version_not_found", "message": "版本或构建记录不存在"},
            )
        # Global order: project advisory -> owner advisory, before any row
        # lock/flush. Concurrent Phase 3 writers serialize here so the
        # artifact delta check below sees every committed artifact.
        project = session.get(Project, version.project_id)
        if project is not None:
            lock_project_quota(session, project.id)
            lock_owner_quota(session, project.owner_token_hash)
        cancelled = _ticket_cancelled(session, ticket_id)
        now = datetime.now(UTC)
        log_text = redact_text(outcome.log, limit=BUILD_LOG_LIMIT) if outcome.log else None
        if log_text is not None and len(log_text) > BUILD_LOG_LIMIT:
            log_text = log_text[:BUILD_LOG_LIMIT]

        # Re-validate dist at persistence time (defense in depth for injected clients).
        if outcome.status == "passed" or outcome.build_status == "passed":
            raw_files = (
                outcome.dist.get("files") if isinstance(outcome.dist, dict) else None
            )
            normalized_dist, dist_error = validate_dist(
                {"files": raw_files}, limits=request_limits, profile_id=profile_id
            )
            if dist_error is not None:
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error=dist_error,
                    duration_ms=outcome.duration_ms,
                    log=outcome.log,
                    verify=outcome.verify,
                    http_status=outcome.http_status,
                    attempts=outcome.attempts,
                )
            else:
                outcome.dist = normalized_dist
        error = outcome.error
        if isinstance(error, dict):
            error = {
                **error,
                "message": redact_text(error.get("message"), limit=500),
            }

        if project is not None and outcome.dist is not None:
            existing_artifact = latest_artifact(session, version.id)
            existing_bytes = (
                int(existing_artifact.total_bytes or 0)
                if existing_artifact is not None
                else 0
            )
            delta_bytes = int(outcome.dist["total_bytes"]) - existing_bytes
            try:
                check_storage_quota(
                    session,
                    project=project,
                    additional_bytes=delta_bytes,
                    phase="build_artifact",
                )
            except AppError as exc:
                quota_error = {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details or {},
                }
                finish_build(
                    session,
                    build,
                    status="failed",
                    duration_ms=outcome.duration_ms,
                    error=quota_error,
                    log=log_text,
                    conversation_id=conversation_id,
                    ticket_id=ticket_id,
                )
                return BuildOutcome(
                    build_id=str(build.id),
                    status="failed",
                    build_status="failed",
                    error=quota_error,
                    duration_ms=outcome.duration_ms,
                    log=log_text,
                    verify=outcome.verify,
                    cancelled=cancelled,
                )

        if outcome.status == "passed" and outcome.dist is not None:
            artifact = upsert_artifact(
                session,
                version=version,
                files=outcome.dist["files"],
                total_bytes=outcome.dist["total_bytes"],
                file_count=outcome.dist["file_count"],
            )
            version.pages = _updated_pages(version, outcome.verify)
            version.eval_detail = {
                "_verify": outcome.verify or {},
                "_build_id": str(build.id),
            }
            version.updated_at = now
            session.flush()
            finish_build(
                session,
                build,
                status="passed",
                duration_ms=outcome.duration_ms,
                error=None,
                log=log_text,
                conversation_id=conversation_id,
                ticket_id=ticket_id,
            )
            return BuildOutcome(
                build_id=str(build.id),
                status="passed",
                build_status="passed",
                error=None,
                duration_ms=outcome.duration_ms,
                log=log_text,
                verify=outcome.verify,
                artifact=artifact_summary(artifact),
                cancelled=cancelled,
            )

        if outcome.build_status == "passed" and outcome.dist is not None:
            # verify_failed: build succeeded, artifact saved, verification failed.
            artifact = upsert_artifact(
                session,
                version=version,
                files=outcome.dist["files"],
                total_bytes=outcome.dist["total_bytes"],
                file_count=outcome.dist["file_count"],
            )
            version.pages = _updated_pages(version, outcome.verify)
            version.eval_detail = {
                "_verify": outcome.verify or {},
                "_build_id": str(build.id),
            }
            version.updated_at = now
            session.flush()
            final_error = error or {
                "code": "verify_failed",
                "message": "页面验证失败",
            }
            finish_build(
                session,
                build,
                status="failed",
                duration_ms=outcome.duration_ms,
                error=final_error,
                log=log_text,
                conversation_id=conversation_id,
                ticket_id=ticket_id,
            )
            return BuildOutcome(
                build_id=str(build.id),
                status="failed",
                build_status="failed",
                error=final_error,
                duration_ms=outcome.duration_ms,
                log=log_text,
                verify=outcome.verify,
                artifact=artifact_summary(artifact),
                cancelled=cancelled,
            )

        delete_artifacts(session, version.id)
        version.eval_detail = {"_verify": None, "_build_id": str(build.id)}
        version.updated_at = now
        session.flush()
        final_error = error or {"code": "build_failed", "message": "构建失败"}
        finish_build(
            session,
            build,
            status="failed",
            duration_ms=outcome.duration_ms,
            error=final_error,
            log=log_text,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
        )
        return BuildOutcome(
            build_id=str(build.id),
            status="failed",
            build_status="failed",
            error=final_error,
            duration_ms=outcome.duration_ms,
            log=log_text,
            verify=outcome.verify,
            cancelled=cancelled,
        )


# --------------------------------------------------------------------------- #
# Pip judge
# --------------------------------------------------------------------------- #
class JudgeParseError(Exception):
    pass


MAX_JUDGE_ATTEMPTS = 3


def _parse_verdict_payload(raw: Any) -> PipVerdict:
    if isinstance(raw, PipVerdict):
        return raw
    if isinstance(raw, dict):
        return PipVerdict.model_validate(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 2 and lines[-1].strip().startswith("```"):
                text = "\n".join(lines[1:-1]).strip()
        return PipVerdict.model_validate_json(text)
    raise JudgeParseError(f"Pip 输出类型非法：{type(raw).__name__}")


def _json_safe_model(model: Any) -> Any:
    if isinstance(model, dict):
        return {str(k): v for k, v in model.items() if isinstance(v, (str, int, float, bool))}
    if isinstance(model, str):
        return {"model": model}
    return None


def parse_judge_result(result: Any) -> dict[str, Any]:
    status = str(getattr(result, "status", None) or "error")
    structured = getattr(result, "structured_output", None)
    content = getattr(result, "content", None)
    # A structured-output validation failure surfaces as status=error while
    # the raw model payload is preserved in content; try valid JSON there too.
    candidates = [structured, content] if status == "completed" else [content]
    verdict: PipVerdict | None = None
    last_error: Exception | None = None
    for raw in candidates:
        if raw is None:
            continue
        try:
            verdict = _parse_verdict_payload(raw)
            break
        except JudgeParseError as exc:
            last_error = exc
        except Exception as exc:
            last_error = exc
    if verdict is None:
        if status != "completed":
            raise JudgeParseError(f"Pip 运行状态异常：{status}") from last_error
        if isinstance(last_error, Exception):
            raise JudgeParseError(f"Pip 输出不符合 PipVerdict：{str(last_error)[:300]}") from (
                last_error
            )
        raise JudgeParseError("Pip 输出类型非法：NoneType")

    checks = [
        {
            "item": check.item.strip(),
            "result": check.result,
            "evidence": check.evidence.strip(),
        }
        for check in verdict.checks
    ]
    if not 3 <= len(checks) <= 5:
        raise JudgeParseError(f"Pip 清单必须为 3–5 条，实际 {len(checks)} 条")
    for check in checks:
        if not check["item"] or not check["evidence"]:
            raise JudgeParseError("Pip 清单项缺少 item 或 evidence")

    results = [check["result"] for check in checks]
    if verdict.verdict == "fail" or "fail" in results:
        normalized = "fail"
    elif verdict.verdict == "uncertain" or "uncertain" in results:
        normalized = "uncertain"
    else:
        normalized = "pass"
    return {
        "status": "ok",
        "verdict": normalized,
        "raw_verdict": verdict.verdict,
        "checks": checks,
        "evidence": [str(item)[:500] for item in verdict.evidence if str(item).strip()][:20],
        "notes": (verdict.notes or "")[:2000] or None,
        "model": _json_safe_model(getattr(result, "model", None)),
        "run_id": getattr(result, "run_id", None),
    }


def _files_prompt_excerpt(files: dict[str, str], *, entry_file: str, limit: int = 6000) -> str:
    parts: list[str] = []
    total = 0
    ordered = sorted(files.items(), key=lambda item: (item[0] != entry_file, item[0]))
    for path, content in ordered:
        size = len(content.encode("utf-8"))
        header = f"--- {path} ({size} bytes) ---\n"
        snippet = content
        budget = limit - total - len(header)
        if budget <= 0:
            break
        if len(snippet) > budget:
            snippet = snippet[:budget] + "\n…(truncated)"
        block = header + snippet + "\n"
        parts.append(block)
        total += len(block)
    return "".join(parts)[:limit]


def _build_judge_prompt(
    *,
    checklist: list[str],
    hard: dict[str, Any],
    verify: dict[str, Any] | None,
    files: dict[str, str],
    version: Version,
    profile: dict[str, Any],
) -> str:
    version_summary = (
        f"V{int(version.number)} branch={version.branch} "
        f"summary={version.summary[:300]} files={len(files)}"
    )
    prompt = build_pip_judge_prompt(
        checklist=checklist,
        hard_rule_results=hard.get("hard_checks", {}),
        verify_report=verify,
        version_summary=version_summary,
        profile=profile,
    )
    excerpt = _files_prompt_excerpt(files, entry_file=str(profile["entry"]))
    if excerpt:
        prompt += "\n\nVersion files (paths/sizes and excerpts):\n" + excerpt
    return prompt


def _judge_retry_suffix(attempt: int, previous_error: dict[str, Any] | None) -> str:
    reason = str((previous_error or {}).get("message") or "invalid output")[:300]
    return (
        f"\n\nRetry attempt {attempt}: the previous response was rejected ({reason}). "
        "Return ONLY a JSON object matching PipVerdict with verdict pass|fail|uncertain, "
        "3 to 5 checks (never an empty array), each with non-empty item, result and "
        "evidence, plus evidence[] and notes. No markdown fences, no extra prose."
    )


def _run_pip_judge(
    runtime: Any,
    *,
    project_id: uuid.UUID,
    owner_hash: str | None,
    ticket_id: uuid.UUID | None,
    assignment_id: uuid.UUID | None,
    root: str | None,
    prompt: str,
    persister: EventPersister,
    cancelled_check: Any,
) -> dict[str, Any]:
    last_error: dict[str, Any] | None = None
    for attempt in range(1, MAX_JUDGE_ATTEMPTS + 1):
        budget_error = token_budget_error_for_project(str(project_id), owner_hash)
        if budget_error is not None:
            return {
                "status": "token_budget",
                "verdict": "uncertain",
                "checks": [],
                "evidence": [],
                "attempts": attempt - 1,
                "error": {"code": budget_error[0], "message": budget_error[1]},
            }
        if cancelled_check():
            return {
                "status": "cancelled",
                "verdict": "uncertain",
                "checks": [],
                "evidence": [],
                "attempts": attempt - 1,
                "error": {"code": "pip_judge_cancelled", "message": "已取消"},
            }
        attempt_prompt = prompt
        if attempt > 1:
            attempt_prompt = prompt + _judge_retry_suffix(attempt, last_error)
        run_id = str(uuid.uuid4())
        session_id = f"pip_{uuid.uuid4().hex[:16]}"
        try:
            result = runtime.start_run(
                {"project_id": str(project_id), "key": "pip"},
                attempt_prompt,
                session_id=session_id,
                run_id=run_id,
                user_id=owner_hash,
                project_id=str(project_id),
                ticket_id=str(ticket_id) if ticket_id is not None else None,
                assignment_id=str(assignment_id) if assignment_id is not None else None,
                root=root,
                output_schema=PipVerdict,
                event_callback=persister,
                cancel_check=cancelled_check,
            )
        except Exception as exc:
            last_error = {
                "code": "pip_judge_error",
                "message": redact_text(str(exc)),
            }
            continue
        persister.persist_result_events(result)
        try:
            parsed = parse_judge_result(result)
            parsed["attempts"] = attempt
            return parsed
        except JudgeParseError as exc:
            last_error = {
                "code": "pip_judge_invalid",
                "message": str(exc)[:500],
            }
    if cancelled_check():
        return {
            "status": "cancelled",
            "verdict": "uncertain",
            "checks": [],
            "evidence": [],
            "attempts": MAX_JUDGE_ATTEMPTS,
            "error": {"code": "pip_judge_cancelled", "message": "已取消"},
        }
    return {
        "status": "degraded",
        "verdict": "uncertain",
        "checks": [],
        "evidence": [],
        "attempts": MAX_JUDGE_ATTEMPTS,
        "error": last_error
        or {"code": "pip_judge_invalid", "message": "Pip 清单判断重试耗尽"},
    }


# --------------------------------------------------------------------------- #
# Evaluation (build + hard rules + judge)
# --------------------------------------------------------------------------- #
def _empty_assessment() -> dict[str, Any]:
    return {
        "verdict": "fail",
        "eval_score": "0/0",
        "eval_detail": {
            "verdict": "fail",
            "hard_checks": {"all_passed": False},
            "checks": [],
            "evidence": [],
            "judge": {"status": "skipped", "verdict": "uncertain", "checks": [], "evidence": []},
            "limitations": [],
        },
        "checks": [],
        "evidence": [],
        "hard_checks": {"all_passed": False},
        "judge": {"status": "skipped", "verdict": "uncertain", "checks": [], "evidence": []},
        "failures": [],
    }


def _sync_failure_hard(error: DraftSyncError) -> dict[str, Any]:
    message = f"草稿文件同步失败（{error.code}）：{error.message}"
    hard_checks = {
        "manifest_ok": False,
        "paths_ok": False,
        "source_limits_ok": False,
        "limits_ok": False,
        "build_passed": False,
        "artifact_ok": False,
        "dist_ok": False,
        "console_errors": 0,
        "page_errors": 0,
        "failed_requests": 0,
        "page_ok": False,
        "sdk_script_ok": False,
        "atomsdb_ok": False,
        "all_passed": False,
    }
    return {
        "hard_checks": hard_checks,
        "checks": [
            {
                "item": "files：草稿文件同步（路径安全、UTF-8 文本、限额内）",
                "result": "fail",
                "evidence": message[:500],
            }
        ],
        "passed": False,
        "failures": [message],
        "evidence": [message],
    }


def _check_cancelled(ticket_id: Any) -> bool:
    with session_scope() as session:
        return _ticket_cancelled(session, ticket_id)


def evaluate_version(
    runtime: Any,
    *,
    ticket_id: Any,
    assignment_id: Any,
    message_id: Any,
    version_id: Any,
    root: str | None,
) -> EvaluationOutcome:
    """Sync draft files, build via sandbox, run Pip hard rules + LLM judge."""
    ticket_uuid = parse_uuid(ticket_id)
    assignment_uuid = parse_uuid(assignment_id)
    version_uuid = parse_uuid(version_id)
    if ticket_uuid is None or assignment_uuid is None or version_uuid is None:
        return EvaluationOutcome(
            verdict="fail",
            assessment=_empty_assessment(),
            hard={},
            judge={},
            cancelled=True,
        )

    # Snapshot + cancellation check.
    with session_scope() as session:
        ticket = session.get(Ticket, ticket_uuid)
        if ticket is None:
            return EvaluationOutcome(
                verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                cancelled=True,
            )
        if (
            ticket.cancel_requested_at is not None
            or ticket.stage in TERMINAL_TICKET_STAGES
            or ticket.outcome == "stopped"
        ):
            return EvaluationOutcome(
                verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                cancelled=True,
            )
        project = session.get(Project, ticket.project_id)
        owner_hash = project.owner_token_hash if project is not None else None
        project_id = ticket.project_id
        conversation_id = ticket.conversation_id
        mandate = mandate_of(ticket)
        acceptance = (
            list(mandate.get("acceptance"))
            if isinstance(mandate.get("acceptance"), list)
            else []
        )
        pipeline = pipeline_of(ticket)
        profile_id = profile_id_for_ticket(ticket, pipeline)
        profile = get_profile(profile_id)
        repair_round = int(pipeline.get("repair_round") or 0)
        version = session.get(Version, version_uuid)
        if version is None:
            return EvaluationOutcome(
                verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                cancelled=True,
            )
        active_root = root or pipeline.get("root") or draft_root_for(version_id)

    persister = EventPersister(
        project_id=project_id,
        conversation_id=conversation_id,
        ticket_id=ticket_uuid,
        assignment_id=assignment_uuid,
        agent_key="pip",
        message_id=message_id,
        run_id=uuid.uuid4(),
        round_index=repair_round,
    )
    round_label = str(repair_round + 1)

    # 1. Collect draft files outside DB tx.
    sync_error: DraftSyncError | None = None
    files: dict[str, str] = {}
    try:
        files = collect_draft_files(active_root, profile_id=profile_id)
    except DraftSyncError as exc:
        sync_error = exc

    build_id: uuid.UUID | None = None
    if sync_error is None:
        with session_scope() as session:
            probe = session.get(Ticket, ticket_uuid)
            if probe is None:
                return EvaluationOutcome(
                    verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                    cancelled=True,
                )
            _lock_ticket_scope(session, probe)
            ticket_row = _reload_ticket(session, ticket_uuid)
            if ticket_row is None:
                return EvaluationOutcome(
                    verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                    cancelled=True,
                )
            if (
                ticket_row.cancel_requested_at is not None
                or ticket_row.stage in TERMINAL_TICKET_STAGES
                or ticket_row.outcome == "stopped"
            ):
                return EvaluationOutcome(
                    verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                    cancelled=True,
                )
            version_row = session.get(Version, version_uuid)
            if version_row is None or version_row.status != "draft":
                return EvaluationOutcome(
                    verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                    cancelled=True,
                )
            version_row.files = files
            version_row.updated_at = datetime.now(UTC)
            session.flush()
            emit_version_updated(
                session,
                version_row,
                conversation_id=ticket_row.conversation_id,
                ticket_id=ticket_row.id,
            )
            pipeline = pipeline_of(ticket_row)
            pipeline["phase"] = "building"
            pipeline["build_id"] = str(uuid.uuid4())
            pipeline["verify"] = None
            set_pipeline(ticket_row, pipeline)
            build_id = uuid.UUID(pipeline["build_id"])

    # 2. Build step.
    version_extra = {"version_id": str(version_uuid)}
    build_title = f"构建版本（第 {round_label} 轮）"
    build_step_index: int | None = None
    if sync_error is None:
        build_step_index = persister.emit_step(
            title=build_title, status="working", extra=version_extra
        )
    persister(
        DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "working"})
    )

    build_outcome: BuildOutcome | None = None
    if sync_error is None and build_id is not None:
        build_outcome = build_version(
            version_id=version_uuid,
            build_id=build_id,
            ticket_id=ticket_uuid,
            assignment_id=assignment_uuid,
            conversation_id=conversation_id,
            profile_id=profile_id,
        )
        if build_outcome.cancelled or build_outcome.status == "cancelled":
            persister.emit_step(
                title=build_title,
                status="failed",
                detail="已取消",
                step_index=build_step_index,
                extra=version_extra,
            )
            persister(
                DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "idle"})
            )
            return EvaluationOutcome(
                verdict="fail",
                assessment=_empty_assessment(),
                hard={},
                judge={},
                build=build_outcome,
                cancelled=True,
            )
        build_ok = build_outcome.status == "passed"
        persister.emit_step(
            title=build_title,
            status="done" if build_ok else "failed",
            detail=(
                None
                if build_ok
                else (
                    f"{build_outcome.error.get('code')}: "
                    f"{build_outcome.error.get('message')}"
                    if isinstance(build_outcome.error, dict)
                    else "构建失败"
                )
            ),
            step_index=build_step_index,
            extra=version_extra,
        )
    else:
        persister.emit_step(
            title=f"同步草稿文件（第 {round_label} 轮）",
            status="failed",
            detail=(sync_error.message if sync_error else "草稿同步失败")[:500],
            extra=version_extra,
        )

    # 3. Load snapshot for hard rules.
    with session_scope() as session:
        version_row = session.get(Version, version_uuid)
        build_row = (
            session.get(Build, parse_uuid(build_outcome.build_id))
            if build_outcome is not None
            else None
        )
        artifact_row = latest_artifact(session, version_uuid)
        verify: dict[str, Any] | None = build_outcome.verify if build_outcome else None
        if verify is None and version_row is not None and isinstance(
            version_row.eval_detail, dict
        ):
            maybe_verify = version_row.eval_detail.get("_verify")
            if isinstance(maybe_verify, dict):
                verify = maybe_verify
        files_snapshot = (
            dict(version_row.files)
            if version_row is not None and isinstance(version_row.files, dict)
            else {}
        )
        build_dict = (
            {
                "id": str(build_row.id),
                "status": build_row.status,
                "error": build_row.error,
                "duration_ms": build_row.duration_ms,
            }
            if build_row is not None
            else None
        )
        artifact_dict = (
            {
                "files": artifact_row.files if isinstance(artifact_row.files, list) else [],
                "file_count": artifact_row.file_count,
                "total_bytes": artifact_row.total_bytes,
            }
            if artifact_row is not None
            else None
        )
        version_snapshot = version_row

    if sync_error is None:
        hard = run_hard_rules(
            files=files_snapshot,
            build=build_dict,
            artifact=artifact_dict,
            verify=verify,
            profile_id=profile_id,
        )
    else:
        hard = _sync_failure_hard(sync_error)
    persister.emit_step(
        title=f"硬规则检查（第 {round_label} 轮）",
        status="done" if hard.get("passed") else "failed",
        detail=(
            None
            if hard.get("passed")
            else "；".join(str(item) for item in hard.get("failures", []))[:500]
        ),
        extra=version_extra,
    )

    # 4. Pip LLM judge (still called on hard failures so evidence is preserved;
    # hard failures are never overturned).
    checklist = build_checklist(acceptance, profile=profile)
    if sync_error is None and version_snapshot is not None:
        prompt = _build_judge_prompt(
            checklist=checklist,
            hard=hard,
            verify=verify,
            files=files_snapshot,
            version=version_snapshot,
            profile=profile,
        )
        if _check_cancelled(ticket_uuid):
            persister(
                DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "idle"})
            )
            return EvaluationOutcome(
                verdict="fail", assessment=_empty_assessment(), hard={}, judge={},
                build=build_outcome, cancelled=True,
            )
        judge_title = f"Pip 清单判断（第 {round_label} 轮）"
        judge_step_index = persister.emit_step(
            title=judge_title, status="working", extra=version_extra
        )
        judge = _run_pip_judge(
            runtime,
            project_id=project_id,
            owner_hash=owner_hash,
            ticket_id=ticket_uuid,
            assignment_id=assignment_uuid,
            root=active_root,
            prompt=prompt,
            persister=persister,
            cancelled_check=lambda: _check_cancelled(ticket_uuid),
        )
        judge_error_message = str((judge.get("error") or {}).get("message") or "")[:500]
        if judge.get("status") == "token_budget":
            persister.emit_step(
                title=judge_title,
                status="failed",
                detail=judge_error_message,
                step_index=judge_step_index,
                extra=version_extra,
            )
            persister(
                DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "blocked"})
            )
            judge_error = judge.get("error") or {}
            return EvaluationOutcome(
                verdict="fail",
                assessment=_empty_assessment(),
                hard=hard,
                judge=judge,
                build=build_outcome,
                verify=verify,
                error_code=str(judge_error.get("code") or "token_budget_exceeded"),
                error_message=judge_error_message or "今日 token 预算已用尽",
            )
        if judge.get("status") == "cancelled":
            persister.emit_step(
                title=judge_title,
                status="failed",
                detail="已取消",
                step_index=judge_step_index,
                extra=version_extra,
            )
            persister(
                DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "idle"})
            )
            return EvaluationOutcome(
                verdict="fail",
                assessment=_empty_assessment(),
                hard=hard,
                judge=judge,
                build=build_outcome,
                cancelled=True,
            )
        judge_ok = judge.get("status") == "ok"
        judge_degraded = judge.get("status") == "degraded"
        judge_step_done = judge_ok or (judge_degraded and bool(hard.get("passed")))
        persister.emit_step(
            title=judge_title,
            status="done" if judge_step_done else "failed",
            detail=(
                f"verdict={judge.get('verdict')} checks={len(judge.get('checks', []))}"
                if judge_ok
                else (
                    f"judge degraded: {judge_error_message}"
                    if judge_degraded
                    else judge_error_message
                )
            ),
            step_index=judge_step_index,
            extra=version_extra,
        )
    else:
        judge = {
            "status": "skipped",
            "verdict": "uncertain",
            "checks": [],
            "evidence": [],
            "error": {
                "code": "draft_sync_failed",
                "message": sync_error.message if sync_error else "草稿同步失败",
            },
        }

    assessment = combine_assessment(hard=hard, judge=judge)
    if assessment["verdict"] == "pass":
        persister(
            DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "done"})
        )
        persister.emit_step(
            title="验收完成",
            status="done",
            detail=f"verdict=pass eval_score={assessment['eval_score']}",
            extra=version_extra,
        )
    else:
        persister(
            DomainEvent(type="bot.status", data={"agent_key": "pip", "status": "blocked"})
        )
        persister.emit_step(
            title="验收未通过",
            status="failed",
            detail=f"verdict={assessment['verdict']} eval_score={assessment['eval_score']}",
            extra=version_extra,
        )

    # 5. Persist assessment on the ticket pipeline state.
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return EvaluationOutcome(
                verdict="fail",
                assessment=_empty_assessment(),
                hard={},
                judge={},
                build=build_outcome,
                cancelled=True,
            )
        _lock_ticket_scope(session, probe)
        ticket_row = _reload_ticket(session, ticket_uuid)
        if ticket_row is None:
            return EvaluationOutcome(
                verdict="fail",
                assessment=_empty_assessment(),
                hard={},
                judge={},
                build=build_outcome,
                cancelled=True,
            )
        if (
            ticket_row.cancel_requested_at is not None
            or ticket_row.stage in TERMINAL_TICKET_STAGES
            or ticket_row.outcome == "stopped"
        ):
            return EvaluationOutcome(
                verdict="fail",
                assessment=assessment,
                hard=hard,
                judge=judge,
                build=build_outcome,
                cancelled=True,
            )
        pipeline = pipeline_of(ticket_row)
        pipeline["phase"] = "evaluated"
        pipeline["assessment"] = {
            "verdict": assessment["verdict"],
            "eval_score": assessment["eval_score"],
            "eval_detail": assessment["eval_detail"],
            "checks": assessment["checks"],
            "evidence": assessment["evidence"],
            "hard_checks": assessment["hard_checks"],
            "failures": assessment["failures"],
            "build_error": build_outcome.error if build_outcome else None,
        }
        pipeline["verify"] = verify
        set_pipeline(ticket_row, pipeline)

    build_error = build_outcome.error if build_outcome is not None else None
    return EvaluationOutcome(
        verdict=str(assessment["verdict"]),
        assessment=assessment,
        hard=hard,
        judge=judge,
        build=build_outcome,
        verify=verify,
        error_code=derive_failure_code(
            assessment=assessment, hard=hard, build_error=build_error
        ),
        error_message=failure_message(assessment, build_error),
        repair_guidance=build_repair_guidance(
            assessment=assessment, build_error=build_error, verify=verify
        ),
    )


# --------------------------------------------------------------------------- #
# Manual file edit pipeline (W8, docs/api/05 §2.1)
# --------------------------------------------------------------------------- #
def is_manual_edit_draft(version_id: Any) -> bool:
    version_uuid = parse_uuid(version_id)
    if version_uuid is None:
        return False
    with session_scope() as session:
        version = session.get(Version, version_uuid)
        return (
            version is not None
            and version.source_type == "manual_edit"
            and version.status == "draft"
        )


def evaluate_manual_edit_version(
    version_id: Any,
    *,
    client: Any | None = None,
    runtime: Any | None = None,
) -> dict[str, Any]:
    """Build + hard rules + Pip judge + finalize a manual-edit draft version."""
    version_uuid = parse_uuid(version_id)
    if version_uuid is None:
        return {"status": "not_found", "version_id": str(version_id)}

    with session_scope() as session:
        version = session.get(Version, version_uuid)
        if version is None:
            return {"status": "not_found", "version_id": str(version_uuid)}
        if version.status != "draft":
            return {"status": version.status, "version_id": str(version.id)}
        project_id = version.project_id
        conversation_id = version.conversation_id
        active_root = draft_root_for(version.id)
        profile_id = profile_id_for_version_tree(session, version)
        root_path = Path(active_root)
        root_path.mkdir(parents=True, exist_ok=True)
        snapshot_files = text_files_of_version(version)
        if snapshot_files:
            _write_baseline_files(root_path, snapshot_files)
        emit_version_updated(session, version, conversation_id=conversation_id)

    profile = get_profile(profile_id)
    build_outcome = build_version(
        version_id=version_uuid,
        conversation_id=conversation_id,
        client=client,
        profile_id=profile_id,
    )

    with session_scope() as session:
        version_row = session.get(Version, version_uuid)
        if version_row is None:
            return {"status": "not_found", "version_id": str(version_uuid)}
        project_row = session.get(Project, project_id)
        owner_hash = project_row.owner_token_hash if project_row is not None else None
        build_row = None
        if build_outcome is not None:
            build_row = session.get(Build, parse_uuid(build_outcome.build_id))
        if build_row is None:
            build_row = latest_build(session, version_row.id)
        artifact_row = latest_artifact(session, version_row.id)
        verify: dict[str, Any] | None = build_outcome.verify if build_outcome else None
        if verify is None and isinstance(version_row.eval_detail, dict):
            maybe_verify = version_row.eval_detail.get("_verify")
            if isinstance(maybe_verify, dict):
                verify = maybe_verify
        files_snapshot = text_files_of_version(version_row)
        build_dict = (
            {
                "id": str(build_row.id),
                "status": build_row.status,
                "error": build_row.error,
                "duration_ms": build_row.duration_ms,
            }
            if build_row is not None
            else None
        )
        artifact_dict = (
            {
                "files": artifact_row.files if isinstance(artifact_row.files, list) else [],
                "file_count": artifact_row.file_count,
                "total_bytes": artifact_row.total_bytes,
            }
            if artifact_row is not None
            else None
        )
        version_info = SimpleNamespace(
            number=int(version_row.number),
            branch=version_row.branch,
            summary=version_row.summary,
        )

    hard = run_hard_rules(
        files=files_snapshot,
        build=build_dict,
        artifact=artifact_dict,
        verify=verify,
        profile_id=profile_id,
    )
    checklist = build_checklist(None, profile=profile)
    prompt = _build_judge_prompt(
        checklist=checklist,
        hard=hard,
        verify=verify,
        files=files_snapshot,
        version=version_info,  # type: ignore[arg-type]
        profile=profile,
    )
    persister = EventPersister(
        project_id=project_id,
        conversation_id=conversation_id,
        ticket_id=None,
        assignment_id=None,
        agent_key="pip",
        message_id=None,
        run_id=uuid.uuid4(),
        round_index=0,
    )
    active_runtime = runtime if runtime is not None else get_runtime()
    judge = _run_pip_judge(
        active_runtime,
        project_id=project_id,
        owner_hash=owner_hash,
        ticket_id=None,
        assignment_id=None,
        root=active_root,
        prompt=prompt,
        persister=persister,
        cancelled_check=lambda: False,
    )
    assessment = combine_assessment(hard=hard, judge=judge)
    build_error = build_outcome.error if build_outcome is not None else None
    error_code = derive_failure_code(
        assessment=assessment, hard=hard, build_error=build_error
    )
    error_message = failure_message(assessment, build_error)
    if judge.get("status") == "token_budget":
        judge_error = judge.get("error") or {}
        error_code = str(judge_error.get("code") or "token_budget_exceeded")
        error_message = str(judge_error.get("message") or "今日 token 预算已用尽")
    passed = (
        assessment["verdict"] == "pass"
        and judge.get("status") != "token_budget"
        and not (
            isinstance(build_error, dict)
            and build_error.get("code") == "verify_failed"
        )
    )

    with session_scope() as session:
        # Global order: conversation advisory -> project advisory -> owner
        # advisory, then row locks in conversation -> version -> project order.
        # Never hold the conversation row while waiting for the project row
        # (auto_name_project Phase 3 uses the same conversation-first order).
        probe = session.get(Version, version_uuid)
        if probe is None:
            return {"status": "not_found", "version_id": str(version_uuid)}
        project_id = probe.project_id
        resolved_conversation_id = probe.conversation_id
        if resolved_conversation_id is not None:
            lock_conversation(session, resolved_conversation_id)
        lock_project(session, project_id)
        project_row = session.scalar(
            select(Project)
            .where(Project.id == project_id)
            .execution_options(populate_existing=True)
        )
        if project_row is None:
            return {"status": "not_found", "version_id": str(version_uuid)}
        lock_owner_quota(session, project_row.owner_token_hash)
        conversation_row = None
        if resolved_conversation_id is not None:
            conversation_row = session.scalar(
                select(Conversation)
                .where(Conversation.id == resolved_conversation_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        version_row = session.scalar(
            select(Version)
            .where(Version.id == version_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if version_row is None:
            return {"status": "not_found", "version_id": str(version_uuid)}
        if passed:
            action = finalize_manual_edit_verified_in_session(
                session,
                version=version_row,
                project=project_row,
                conversation=conversation_row,
                assessment=assessment,
            )
        else:
            action = finalize_manual_edit_failed_in_session(
                session,
                version=version_row,
                project=project_row,
                conversation=conversation_row,
                assessment=assessment,
                error_code=error_code,
                error_message=error_message,
            )
    return {
        "status": action,
        "version_id": str(version_uuid),
        "verdict": assessment.get("verdict"),
        "eval_score": assessment.get("eval_score"),
        "error_code": None if passed else error_code,
        "error_message": None if passed else error_message,
        "build": build_dict,
    }


# --------------------------------------------------------------------------- #
# Finalization wrappers (locking + transactions)
# --------------------------------------------------------------------------- #
def finalize_verified(
    *,
    ticket_id: Any,
    assignment_id: Any,
    message_id: Any,
    version_id: Any,
    assessment: dict[str, Any],
) -> str:
    ticket_uuid = parse_uuid(ticket_id)
    assignment_uuid = parse_uuid(assignment_id)
    message_uuid = parse_uuid(message_id)
    version_uuid = parse_uuid(version_id)
    if ticket_uuid is None or version_uuid is None:
        return "not_found"
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return "not_found"
        _lock_ticket_scope(session, probe)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        assignment = (
            _reload_assignment(session, assignment_uuid)
            if assignment_uuid is not None
            else None
        )
        message = (
            _reload_message(session, message_uuid) if message_uuid is not None else None
        )
        version = session.get(Version, version_uuid)
        project = session.get(Project, ticket.project_id)
        conversation = (
            session.get(Conversation, ticket.conversation_id)
            if ticket.conversation_id is not None
            else None
        )
        if version is None or project is None:
            return "not_found"
        if assessment.get("verdict") != "pass":
            return "failed"
        return finalize_verified_in_session(
            session,
            ticket=ticket,
            assignment=assignment,
            project=project,
            conversation=conversation,
            message=message,
            version=version,
            assessment=assessment,
        )


def finalize_failed(
    *,
    ticket_id: Any,
    assignment_id: Any,
    message_id: Any,
    version_id: Any,
    assessment: dict[str, Any],
    error_code: str,
    error_message: str,
) -> str:
    ticket_uuid = parse_uuid(ticket_id)
    assignment_uuid = parse_uuid(assignment_id)
    message_uuid = parse_uuid(message_id)
    version_uuid = parse_uuid(version_id)
    if ticket_uuid is None:
        return "not_found"
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return "not_found"
        _lock_ticket_scope(session, probe)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        assignment = (
            _reload_assignment(session, assignment_uuid)
            if assignment_uuid is not None
            else None
        )
        message = (
            _reload_message(session, message_uuid) if message_uuid is not None else None
        )
        version = (
            session.get(Version, version_uuid) if version_uuid is not None else None
        )
        return finalize_failed_in_session(
            session,
            ticket=ticket,
            assignment=assignment,
            message=message,
            version=version,
            assessment=assessment,
            error_code=error_code,
            error_message=error_message,
        )


def stop_if_cancelled(ticket_id: Any, conversation_id: Any | None = None) -> str:
    """Finalize STOP if the ticket was cancel-requested; returns action."""
    ticket_uuid = parse_uuid(ticket_id)
    if ticket_uuid is None:
        return "not_found"
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return "not_found"
        _lock_ticket_scope(session, probe)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        if ticket.stage in TERMINAL_TICKET_STAGES:
            return ticket.outcome or "idempotent"
        if ticket.cancel_requested_at is None:
            return "not_cancelled"
        summary = stop_ticket(
            session,
            ticket,
            conversation_id=conversation_id or ticket.conversation_id,
        )
        return "stopped" if summary.changed else "idempotent"


def pipeline_snapshot(ticket_id: Any) -> dict[str, Any]:
    """Small standalone helper used by tests/W2 callers to inspect pipeline state."""
    ticket_uuid = parse_uuid(ticket_id)
    if ticket_uuid is None:
        return {}
    with session_scope() as session:
        ticket = session.get(Ticket, ticket_uuid)
        if ticket is None:
            return {}
        return {"pipeline": pipeline_of(ticket), "stage": ticket.stage, "outcome": ticket.outcome}


__all__ = [
    "MAX_REPAIR_ROUNDS",
    "BuildOutcome",
    "DraftContext",
    "DraftSyncError",
    "EvaluationOutcome",
    "build_version",
    "collect_draft_files",
    "draft_root_for",
    "ensure_draft_version",
    "evaluate_manual_edit_version",
    "evaluate_version",
    "finalize_failed",
    "finalize_verified",
    "is_manual_edit_draft",
    "parse_judge_result",
    "pipeline_snapshot",
    "profile_id_for_ticket",
    "profile_id_for_version_tree",
    "stop_if_cancelled",
]


