# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""Nova ticket attempts and HITL resume (S1-04).

Generation pipeline extension point (S1-05): ``_apply_nova_result`` handles the
completed branch and creates the bot reply message before
``_drain_followups_and_finalize`` marks the ticket ``done/delivered``. S1-05
should insert version/build/Pip orchestration before that final transition,
using the ticket's draft root (mandate ``runtime.root``) and the same
assignment/run ids.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.errors import RequestResolutionError
from app.agent_runtime.hitl import (
    create_requests_from_requirements,
    resume_from_request,
)
from app.agent_runtime.prompts import build_nova_instruction_prompt
from app.agent_runtime.types import RunResult
from app.core.db import get_session_factory, session_scope
from app.core.errors import AppError
from app.core.ratelimit import (
    RUN_GLOBAL_KEY,
    ConcurrencyLimiter,
    load_rate_limit_config,
    run_owner_key,
)
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.inbox import mark_follow_up_status, pending_follow_ups
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    Assignment,
    Card,
    Conversation,
    Message,
    Project,
    Request,
    Ticket,
    Version,
)
from app.domain.profile import (
    ACTIVE_PROFILE,
    dependency_policies,
    get_profile,
)
from app.domain.quotas import lock_owner_quota
from app.domain.serialize import message_dict
from app.domain.tickets import (
    TERMINAL_TICKET_STAGES,
    assignment_summary,
    clear_active_run,
    fail_attempt,
    mandate_of,
    mark_attempt_done,
    record_pause,
    save_run_refs,
    start_attempt,
    stop_ticket,
)
from app.domain.token_usage import (
    TokenBudgetExceeded,
    check_token_budget,
    token_budget_error_for_project,
)
from app.domain.versions import (
    mark_version_failed_for_error,
    pipeline_of,
    set_pipeline,
)
from app.worker.common import (
    EventPersister,
    error_from_result,
    error_pair,
    get_runtime,
    redact_text,
)
from app.worker.version_pipeline import (
    MAX_REPAIR_ROUNDS,
    ensure_draft_version,
    evaluate_version,
    finalize_failed,
    finalize_verified,
    profile_id_for_ticket,
    stop_if_cancelled,
)

logger = logging.getLogger("super_atoms.worker.attempt")

# In-process admission slots for active agent runs (single worker replica today;
# multi-replica path documented in docs/engineering/limits.md).
_WORKER_RUN_LIMITER = ConcurrencyLimiter()


DEFAULT_RUN_LEASE_SECONDS = 1800


def _run_lease_seconds() -> int:
    raw = os.environ.get("WATCHDOG_RUN_TIMEOUT_SECONDS", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_RUN_LEASE_SECONDS


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _active_run_claim(ticket: Ticket) -> dict[str, Any] | None:
    runtime = _runtime_meta(ticket)
    claim = runtime.get("active_run")
    return claim if isinstance(claim, dict) else None


def _claim_is_fresh(claim: dict[str, Any] | None, now: datetime | None = None) -> bool:
    if not claim:
        return False
    current = now or datetime.now(UTC)
    expires_at = _parse_iso(claim.get("expires_at"))
    if expires_at is None:
        started_at = _parse_iso(claim.get("started_at"))
        if started_at is None:
            return False
        expires_at = started_at + timedelta(seconds=_run_lease_seconds())
    return expires_at > current


def _set_active_run(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
    run_id: str,
    now: datetime | None = None,
    resumed: bool = False,
) -> None:
    """Record the DB-visible run claim/lease on the ticket mandate.

    Duplicate deliveries reload the ticket under the conversation/project lock
    and see a fresh claim -> ``already_running``; expired claims are reclaimed.
    """
    current = now or datetime.now(UTC)
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    runtime["active_run"] = {
        "run_id": run_id,
        "assignment_id": str(assignment.id),
        "started_at": current.isoformat(),
        "expires_at": (
            current + timedelta(seconds=_run_lease_seconds())
        ).isoformat(),
    }
    if resumed:
        runtime["resumed_at"] = current.isoformat()
    mandate["runtime"] = runtime
    ticket.mandate = mandate
    ticket.updated_at = current
    session.flush()


def _lock_project_and_owner(session: Session, project_id: uuid.UUID) -> None:
    """Global order: project advisory -> owner quota advisory, before any rows."""
    lock_project(session, project_id)
    with session.no_autoflush:
        owner_hash = session.scalar(
            select(Project.owner_token_hash).where(Project.id == project_id)
        )
    if owner_hash is not None:
        lock_owner_quota(session, owner_hash)


def _lock_scope(session: Session, ticket: Ticket) -> None:
    """Global order: conversation -> project -> owner advisory, before row locks.

    Attempt/drain transactions write project_events (FK KEY SHARE on projects)
    and later call ensure_draft_version/publish which take the project and
    owner advisory locks; acquire them up front so no row lock/FK is held
    before the advisory locks.
    """
    if ticket.conversation_id is not None:
        lock_conversation(session, ticket.conversation_id)
    _lock_project_and_owner(session, ticket.project_id)


def _enqueue_auto_name(project_id: Any, conversation_id: Any) -> None:
    """Best-effort: schedule async naming after a draft version exists."""
    try:
        from app.worker import tasks

        tasks.enqueue_auto_name(
            project_id=str(project_id),
            conversation_id=str(conversation_id) if conversation_id is not None else None,
        )
    except Exception as exc:  # queue optional in tests/CLI
        logger.warning("failed to enqueue auto_name: %s", redact_text(str(exc)))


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


def _reload_message(session: Session, message_id: Any) -> Message | None:
    parsed = parse_uuid(message_id)
    if parsed is None:
        return None
    return session.scalar(
        select(Message)
        .where(Message.id == parsed)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _runtime_meta(ticket: Ticket) -> dict[str, Any]:
    mandate = mandate_of(ticket)
    runtime = mandate.get("runtime")
    return dict(runtime) if isinstance(runtime, dict) else {}


def _current_message_id(ticket: Ticket) -> uuid.UUID | None:
    runtime = _runtime_meta(ticket)
    raw = runtime.get("current_message_id") or mandate_of(ticket).get("message_id")
    return parse_uuid(raw)


def _status_from_result(
    result: RunResult | None, call_error: tuple[str, str] | None
) -> tuple[str, str, str]:
    if call_error is not None:
        return "error", call_error[0], call_error[1]
    if result is None:
        return "error", "run_failed", "运行失败"
    status = str(getattr(result, "status", "error") or "error")
    if status == "error":
        code, message_text = error_from_result(result)
        return "error", code, message_text
    return status, "", ""


def _nova_task_text(ticket: Ticket, message: Message | None) -> str:
    mandate = mandate_of(ticket)
    goal = str(mandate.get("goal") or "").strip()
    content = message.content.strip() if message is not None else ""
    if content and goal and content != goal:
        return f"Project goal:\n{goal}\n\nNew request:\n{content}"
    return content or goal or "Complete the ticket."


def _cancelled_check(ticket_id: uuid.UUID):
    def _check() -> bool:
        with session_scope() as session:
            flag = session.scalar(
                select(Ticket.cancel_requested_at).where(Ticket.id == ticket_id)
            )
            return flag is not None

    return _check


def _nova_constraints(
    feedback: str | None = None, *, profile_id: str | None = None
) -> list[str]:
    profile = get_profile(profile_id) if profile_id else ACTIVE_PROFILE
    pwa = profile.get("pwa")
    if isinstance(pwa, dict):
        limits = profile["limits"]
        max_mb = max(1, int(limits["max_source_bytes"]) // (1024 * 1024))
        entry = profile["entry"]
        manifest = pwa["manifest"]
        sw = pwa["service_worker"]
        icons = ", ".join(f"./{icon['src']}" for icon in pwa["icons"])
        constraints = [
            "Work only through file tools in the draft tree.",
            "Do not run shell commands or deploy.",
            "Build a pure static L2 PWA HTML/CSS/JS app (no npm, no package.json, no build step).",
            f"{entry} must reference local CSS/JS with relative paths (e.g. ./styles.css, "
            f'./app.js), link the manifest with <link rel="manifest" href="./{manifest}">, '
            "and keep window.isSecureContext service worker registration.",
            f"Keep {manifest} (name, short_name, start_url, scope, display={pwa['display']}, "
            f"theme_color={pwa['theme_color']}, background_color={pwa['background_color']}, "
            f"icons {icons}) and {sw} with an offline shell cache (precache ./{entry}, CSS, JS, "
            "manifest and icons; install addAll + skipWaiting; activate clients.claim; fetch only "
            "same-origin GET, navigation falls back to cached index.html, otherwise cache-first).",
            f"Register ./{sw} from app.js via navigator.serviceWorker.register('./{sw}'). "
            "The build generates the PNG icons from profile.pwa.icons; do not add package.json "
            "or binary icons to the draft.",
            "No backend/API/SSR/server files (e.g. server.py, requirements.txt, Express, "
            "FastAPI); backend capabilities need a later tier. Do not create package.json, "
            "package-lock.json, node_modules, or TypeScript/JSX/Vue files. No external "
            "network requests.",
            'Persist data with localStorage, or optionally include <script src="/sdk.js">'
            "</script> and use window.atomsdb (the platform host provides /sdk.js: do not "
            'create public/sdk.js). Example: await window.atomsdb.set("todos:" + id, row); '
            'const rows = await window.atomsdb.list("todos:").',
            f"All files are UTF-8 text at relative paths (<={limits['max_files']} files, "
            f"<={max_mb}MB total); entry file is {entry}; do not add node_modules/dist.",
            "Keep the app compact: build the minimum reasonable file set; do not create "
            "unnecessary modules, libraries, or abstractions.",
            "Do not re-read files you just wrote or already read in this run; read only "
            "files you need to change.",
            "Write each file completely in one tool call when practical; avoid piecemeal "
            "edits or rewrites.",
            "Budget total tool calls to <=30; prefer finishing the implementation over "
            "exhaustive reading or extra polish.",
        ]
        if feedback:
            constraints.append(
                "Previous attempt failed verification. Fix these problems:\n" + feedback
            )
        return constraints
    if profile["build"]["kind"] == "static":
        limits = profile["limits"]
        max_mb = max(1, int(limits["max_source_bytes"]) // (1024 * 1024))
        entry = profile["entry"]
        constraints = [
            "Work only through file tools in the draft tree.",
            "Do not run shell commands or deploy.",
            "Build a pure static L0 HTML/CSS/JS app (no npm, no package.json, no build step).",
            f"{entry} must reference local CSS/JS with relative paths "
            "(e.g. ./styles.css, ./app.js).",
            "No backend/API/SSR/server files (e.g. server.py, requirements.txt, Express, "
            "FastAPI); backend capabilities need a later tier. Do not create package.json, "
            "package-lock.json, node_modules, or TypeScript/JSX/Vue files. No external "
            "network requests.",
            'Persist data with localStorage, or optionally include <script src="/sdk.js">'
            "</script> and use window.atomsdb (the platform host provides /sdk.js: do not "
            'create public/sdk.js). Example: await window.atomsdb.set("todos:" + id, row); '
            'const rows = await window.atomsdb.list("todos:").',
            f"All files are UTF-8 text at relative paths (<={limits['max_files']} files, "
            f"<={max_mb}MB total); entry file is {entry}; do not add node_modules/dist.",
            "Keep the app compact: build the minimum reasonable file set; do not create "
            "unnecessary modules, libraries, or abstractions.",
            "Do not re-read files you just wrote or already read in this run; read only "
            "files you need to change.",
            "Write each file completely in one tool call when practical; avoid piecemeal "
            "edits or rewrites.",
            "Budget total tool calls to <=30; prefer finishing the implementation over "
            "exhaustive reading or extra polish.",
        ]
        if feedback:
            constraints.append(
                "Previous attempt failed verification. Fix these problems:\n" + feedback
            )
        return constraints
    policies = dependency_policies(profile)
    allowed = ", ".join(
        f"{name}@{policy['pinned']}"
        for name, policy in sorted(policies.items())
    )
    allowed_ranges = ", ".join(
        f"{name} {policy['range']}"
        for name, policy in sorted(policies.items())
    )
    limits = profile["limits"]
    max_mb = max(1, int(limits["max_source_bytes"]) // (1024 * 1024))
    constraints = [
        "Work only through file tools in the draft tree.",
        "Do not run shell commands or deploy.",
        f"Build a static {profile['display_name']} app; allowed dependencies only "
        f"(cached pinned versions): {allowed}. Allowed semver ranges: {allowed_ranges}. "
        "Versions outside the cached pins are rejected before build.",
        "No backend, no external network requests, no extra npm packages.",
        f"{profile['entry']} must include "
        '<script src="/sdk.js"></script>; /sdk.js is provided by the '
        "platform host: do not create public/sdk.js and do not implement window.atomsdb "
        "yourself. window.atomsdb is a key/value store with async methods get(key), "
        "set(key, value), remove(key), list(prefix), batch(ops) — never collection/id "
        'signatures. Example: await window.atomsdb.set("bookings:" + id, row); '
        'const rows = await window.atomsdb.list("bookings:"). Do not fake persistence '
        "with in-memory state or static HTML.",
        f"All files are UTF-8 text at relative paths (<={limits['max_files']} files, "
        f"<={max_mb}MB total); entry file is {profile['entry']}; do not add node_modules/dist.",
        "Keep the app compact: build the minimum reasonable file set; do not create "
        "unnecessary modules, hooks, libraries, or abstractions.",
        "Do not re-read files you just wrote or already read in this run; read only files "
        "you need to change.",
        "Write each file completely in one tool call when practical; avoid piecemeal "
        "edits or rewrites.",
        "Budget total tool calls to <=30; prefer finishing the implementation over "
        "exhaustive reading or extra polish.",
    ]
    if profile["id"] == "l1-vue-vite-ts":
        constraints[4:4] = [
            "Use Vue 3 single-file components (src/App.vue with <script setup lang=\"ts\">), "
            "src/main.ts mounting createApp(App) on #app, and @vitejs/plugin-vue in "
            "vite.config.ts; build script is vue-tsc -b && vite build.",
            "Do not import React/ReactDOM/@vitejs/plugin-react or create .tsx/.jsx/React "
            "components; mixing React and Vue is rejected.",
        ]
    if feedback:
        constraints.append(
            "Previous attempt failed verification. Fix these problems:\n" + feedback
        )
    return constraints


def _invoke_nova(
    runtime: Any,
    *,
    project: Project | None,
    ticket: Ticket,
    assignment: Assignment,
    task_text: str,
    acceptance: list[str] | None,
    root: str | None,
    session_id: str | None,
    run_id: str | None = None,
    version_id: str | None = None,
    baseline_files: list[str] | None = None,
    feedback: str | None = None,
    profile_id: str | None = None,
    persister: EventPersister,
) -> tuple[RunResult | None, tuple[str, str] | None]:
    project_context = None
    if project is not None:
        project_context = {
            "id": str(project.id),
            "key": project.key,
            "name": project.name,
            "description": project.description or "",
            "status": project.status,
            "priority": project.priority,
            "tags": [str(tag)[:32] for tag in (project.tags or [])[:20]],
        }
    prompt = build_nova_instruction_prompt(
        task=task_text,
        acceptance=acceptance,
        starter_files=baseline_files,
        constraints=_nova_constraints(feedback, profile_id=profile_id),
        project=project_context,
        profile_id=profile_id,
    )
    budget_error = token_budget_error_for_project(
        str(ticket.project_id),
        project.owner_token_hash if project is not None else None,
    )
    if budget_error is not None:
        logger.warning(
            "Nova run blocked by token budget",
            extra={
                "action": "nova_token_budget_blocked",
                "ticket_id": str(ticket.id),
                "code": budget_error[0],
            },
        )
        return None, budget_error
    owner_hash = project.owner_token_hash if project is not None else None
    try:
        result = runtime.start_run(
            {"project_id": str(ticket.project_id), "key": "nova"},
            prompt,
            session_id=session_id,
            run_id=run_id,
            user_id=owner_hash,
            project_id=str(ticket.project_id),
            ticket_id=str(ticket.id),
            assignment_id=str(assignment.id),
            root=root,
            version_id=version_id,
            event_callback=persister,
            cancel_check=_cancelled_check(ticket.id),
        )
    except Exception as exc:
        return None, error_pair("nova_failed", redact_text(str(exc)))
    persister.persist_result_events(result)
    return result, None


def _signal_cancels(runtime: Any, refs: list[tuple[str, str | None]]) -> None:
    for run_id, session_id in refs:
        try:
            runtime.cancel(run_id, session_id=session_id)
        except Exception as exc:  # cancellation is best effort
            logger.warning("failed to signal runtime cancel: %s", redact_text(str(exc)))


def _apply_nova_result(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
    message_id: uuid.UUID | None,
    result: RunResult | None,
    call_error: tuple[str, str] | None,
    persister: EventPersister,
) -> str:
    status, error_code, error_message = _status_from_result(result, call_error)
    if status == "paused" and result is not None and not result.requirements:
        status = "error"
        error_code = "paused_without_requirements"
        error_message = "运行暂停但未返回需要处理的请求"

    terminal_status = status
    if terminal_status not in ("completed", "paused", "cancelled"):
        terminal_status = "error"
    terminal_extra: dict[str, Any] | None = None
    if terminal_status == "paused" and result is not None:
        summaries: list[dict[str, Any]] = []
        for requirement in result.requirements:
            if hasattr(requirement, "to_dict"):
                summaries.append(requirement.to_dict())
            elif isinstance(requirement, dict):
                summaries.append(dict(requirement))
            else:
                summaries.append({"requirement_id": str(getattr(requirement, "id", ""))})
        terminal_extra = {"requirements": summaries}
    persister.ensure_terminal_events(
        terminal_status,
        detail=error_message if terminal_status in ("error", "cancelled") else None,
        extra=terminal_extra,
    )

    with session_scope() as session:
        probe = session.get(Ticket, ticket_id)
        if probe is None:
            return "not_found"
        _lock_scope(session, probe)
        ticket = _reload_ticket(session, ticket_id)
        if ticket is None:
            return "not_found"
        assignment = _reload_assignment(session, assignment_id)
        if assignment is None:
            return "not_found"
        conversation_id = ticket.conversation_id
        message = _reload_message(session, message_id)

        if ticket.stage in TERMINAL_TICKET_STAGES or ticket.outcome == "stopped":
            if ticket.outcome == "stopped" or ticket.cancel_requested_at is not None:
                if message is not None and message.status in ("processing", "queued"):
                    now = datetime.now(UTC)
                    message.status = "cancelled"
                    message.error = {"code": "stopped", "message": "运行已停止"}
                    message.updated_at = now
                    session.flush()
                    append_event(
                        session,
                        ticket.project_id,
                        "message.updated",
                        conversation_id=message.conversation_id,
                        ticket_id=ticket.id,
                        data={
                            "message": message_dict(session, message),
                            "summary": "消息因停止而取消",
                        },
                    )
                return "stopped"
            return "failed"
        if ticket.cancel_requested_at is not None or status == "cancelled":
            stop_ticket(session, ticket, conversation_id=conversation_id)
            return "stopped"

        if status == "error":
            if message is not None:
                mark_follow_up_status(ticket, message.id, "failed")
            mark_version_failed_for_error(
                session,
                ticket=ticket,
                message=message,
                error_code=error_code,
                error_message=error_message,
            )
            fail_attempt(
                session,
                ticket=ticket,
                assignment=assignment,
                message=message,
                error_code=error_code,
                error_message=error_message,
            )
            return "failed"

        assert result is not None
        project = session.get(Project, ticket.project_id)
        owner_hash = project.owner_token_hash if project is not None else None

        if status == "paused":
            save_run_refs(
                session,
                ticket=ticket,
                assignment=assignment,
                run_id=result.run_id,
                session_id=result.session_id,
                root=result.root,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                current_message_id=message_id,
                state="paused",
            )
            pipeline = pipeline_of(ticket)
            pipeline["phase"] = "paused"
            set_pipeline(ticket, pipeline)
            created = create_requests_from_requirements(
                session,
                project_id=ticket.project_id,
                requirements=result.requirements,
                run_id=result.run_id,
                session_id=result.session_id,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                ticket_id=ticket.id,
                conversation_id=conversation_id,
                root=result.root,
            )
            pairs: list[tuple[Request, Card]] = []
            request_ids: list[str] = []
            for item in created:
                request = session.get(Request, uuid.UUID(item.request_id))
                card = session.get(Card, uuid.UUID(item.card_id))
                if request is not None and card is not None:
                    pairs.append((request, card))
                    request_ids.append(item.request_id)
            record_pause(
                session,
                ticket=ticket,
                assignment=assignment,
                created=pairs,
                pending_request_ids=request_ids,
            )
            return "paused"

        if status == "completed":
            save_run_refs(
                session,
                ticket=ticket,
                assignment=assignment,
                run_id=result.run_id,
                session_id=result.session_id,
                root=result.root,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                current_message_id=message_id,
                state="running",
            )
            pipeline = pipeline_of(ticket)
            pipeline["phase"] = "evaluating"
            set_pipeline(ticket, pipeline)
            append_event(
                session,
                ticket.project_id,
                "assignment.updated",
                conversation_id=conversation_id,
                ticket_id=ticket.id,
                data={
                    "assignment": assignment_summary(assignment),
                    "summary": "Nova 运行完成，进入构建与验收",
                },
            )
            return "completed"

        # Unknown status is a failure, never silently accepted.
        if message is not None:
            mark_follow_up_status(ticket, message.id, "failed")
        mark_version_failed_for_error(
            session,
            ticket=ticket,
            message=message,
            error_code="unknown_status",
            error_message=f"未知运行状态：{status}",
        )
        fail_attempt(
            session,
            ticket=ticket,
            assignment=assignment,
            message=message,
            error_code="unknown_status",
            error_message=f"未知运行状态：{status}",
        )
        return "failed"


def _handle_nova_outcome(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
    message_id: uuid.UUID | None,
    result: RunResult | None,
    call_error: tuple[str, str] | None,
    persister: EventPersister,
) -> str:
    """Apply a Nova result and, when completed, run build + Pip + finalize."""
    action = _apply_nova_result(
        runtime,
        ticket_id=ticket_id,
        assignment_id=assignment_id,
        message_id=message_id,
        result=result,
        call_error=call_error,
        persister=persister,
    )
    if action != "completed":
        return action
    return _run_generation_pipeline(
        runtime,
        ticket_id=ticket_id,
        assignment_id=assignment_id,
        message_id=message_id,
        persister=persister,
    )


def _verify_failed_outcome(outcome: Any) -> bool:
    build = getattr(outcome, "build", None)
    error = getattr(build, "error", None) if build is not None else None
    return getattr(outcome, "error_code", None) == "verify_failed" or (
        isinstance(error, dict) and error.get("code") == "verify_failed"
    )


def _run_generation_pipeline(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
    message_id: uuid.UUID | None,
    persister: EventPersister,
) -> str:
    """Build → Pip → finalize loop with at most 2 Nova repair rounds."""
    for _ in range(MAX_REPAIR_ROUNDS + 1):
        with session_scope() as session:
            probe = session.get(Ticket, ticket_id)
            if probe is None:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_id)
            if ticket is None:
                return "not_found"
            if ticket.stage in TERMINAL_TICKET_STAGES:
                return ticket.outcome or "idempotent"
            if ticket.cancel_requested_at is not None:
                stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
                return "stopped"
            pipeline = pipeline_of(ticket)
            version_id = pipeline.get("version_id")
            root = pipeline.get("root")
            conversation_id = ticket.conversation_id
        if not version_id:
            return "failed"

        outcome = evaluate_version(
            runtime,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            message_id=message_id,
            version_id=version_id,
            root=root,
        )
        if outcome.cancelled:
            action = stop_if_cancelled(ticket_id, conversation_id)
            if action == "failed" or action == "not_found":
                return action
            return "stopped" if action in ("stopped", "not_cancelled") else "idempotent"

        if outcome.error_code in (
            "token_budget_exceeded",
            "global_token_budget_exceeded",
            "build_quota_exceeded",
            "source_limits_exceeded",
            "storage_quota_exceeded",
        ):
            default_message = (
                "今日 token 预算已用尽"
                if outcome.error_code
                in ("token_budget_exceeded", "global_token_budget_exceeded")
                else "配额或构建预检未通过，请调整输入后重试"
            )
            action = finalize_failed(
                ticket_id=ticket_id,
                assignment_id=assignment_id,
                message_id=message_id,
                version_id=version_id,
                assessment=outcome.assessment,
                error_code=outcome.error_code,
                error_message=outcome.error_message or default_message,
            )
            return "stopped" if action == "stopped" else "failed"

        if outcome.verdict == "pass" and _verify_failed_outcome(outcome):
            # Defensive: a verify_failed build must never reach finalize_verified,
            # even if a caller supplied a pass judge assessment.
            outcome.verdict = "fail"
            assessment = dict(outcome.assessment)
            assessment["verdict"] = "fail"
            failures = list(assessment.get("failures") or [])
            if not failures:
                failures.append("页面验证失败（verify_failed），需要修复后再验收")
            assessment["failures"] = failures
            outcome.assessment = assessment
            if not outcome.error_code:
                outcome.error_code = "verify_failed"
            if not outcome.error_message:
                outcome.error_message = "页面验证失败，需要修复"
        if outcome.verdict == "pass":
            action = finalize_verified(
                ticket_id=ticket_id,
                assignment_id=assignment_id,
                message_id=message_id,
                version_id=version_id,
                assessment=outcome.assessment,
            )
            if action in ("verified", "idempotent"):
                return "completed"
            return action

        repair_snapshot: dict[str, Any] | None = None
        with session_scope() as session:
            probe = session.get(Ticket, ticket_id)
            if probe is None:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_id)
            if ticket is None:
                return "not_found"
            if ticket.stage in TERMINAL_TICKET_STAGES:
                return ticket.outcome or "idempotent"
            if ticket.cancel_requested_at is not None:
                stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
                return "stopped"
            pipeline = pipeline_of(ticket)
            repair_round = int(pipeline.get("repair_round") or 0)
            if repair_round < MAX_REPAIR_ROUNDS:
                repair_round += 1
                pipeline["repair_round"] = repair_round
                pipeline["phase"] = "repairing"
                pipeline["assessment"] = {
                    "verdict": outcome.assessment.get("verdict"),
                    "eval_score": outcome.assessment.get("eval_score"),
                    "eval_detail": outcome.assessment.get("eval_detail"),
                    "checks": outcome.assessment.get("checks", []),
                    "evidence": outcome.assessment.get("evidence", []),
                    "hard_checks": outcome.assessment.get("hard_checks", {}),
                    "failures": outcome.assessment.get("failures", []),
                }
                set_pipeline(ticket, pipeline)
                project = session.get(Project, ticket.project_id)
                assignment = _reload_assignment(session, assignment_id)
                if assignment is None:
                    return "not_found"
                message = _reload_message(session, message_id)
                mandate = mandate_of(ticket)
                acceptance = (
                    list(mandate.get("acceptance"))
                    if isinstance(mandate.get("acceptance"), list)
                    else None
                )
                runtime_meta = _runtime_meta(ticket)
                session_id = (
                    runtime_meta.get("session_id")
                    or assignment.session_id
                    or f"sess_{uuid.uuid4().hex[:16]}"
                )
                run_id = str(uuid.uuid4())
                root = pipeline.get("root")
                version_id = pipeline.get("version_id")
                version_row = session.get(Version, uuid.UUID(str(version_id)))
                baseline_files = (
                    sorted(version_row.files.keys())
                    if version_row is not None and isinstance(version_row.files, dict)
                    else None
                )
                repair_profile_id = profile_id_for_ticket(ticket, pipeline)
                save_run_refs(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                    session_id=session_id,
                    root=root,
                    agent_key="nova",
                    agent_definition_id=assignment.agent_definition_id,
                    user_id=project.owner_token_hash if project is not None else None,
                    current_message_id=message_id,
                    state="running",
                )
                _set_active_run(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                )
                repair_snapshot = {
                    "project": project,
                    "ticket": ticket,
                    "assignment": assignment,
                    "task_text": _nova_task_text(ticket, message),
                    "acceptance": acceptance,
                    "root": root,
                    "session_id": session_id,
                    "run_id": run_id,
                    "version_id": version_id,
                    "baseline_files": baseline_files,
                    "profile_id": repair_profile_id,
                    "feedback": outcome.repair_guidance,
                    "project_id": ticket.project_id,
                    "conversation_id": ticket.conversation_id,
                    "repair_round": repair_round,
                }

        if repair_snapshot is None:
            action = finalize_failed(
                ticket_id=ticket_id,
                assignment_id=assignment_id,
                message_id=message_id,
                version_id=version_id,
                assessment=outcome.assessment,
                error_code=outcome.error_code or "eval_failed",
                error_message=outcome.error_message or "版本验收未通过",
            )
            if action == "stopped":
                return "stopped"
            return "failed"

        repair_persister = EventPersister(
            project_id=repair_snapshot["project_id"],
            conversation_id=repair_snapshot["conversation_id"],
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            agent_key="nova",
            message_id=message_id,
            run_id=repair_snapshot["run_id"],
            round_index=repair_snapshot["repair_round"],
        )
        repair_result, repair_error = _invoke_nova(
            runtime,
            project=repair_snapshot["project"],
            ticket=repair_snapshot["ticket"],
            assignment=repair_snapshot["assignment"],
            task_text=repair_snapshot["task_text"],
            acceptance=repair_snapshot["acceptance"],
            root=repair_snapshot["root"],
            session_id=repair_snapshot["session_id"],
            run_id=repair_snapshot["run_id"],
            version_id=repair_snapshot["version_id"],
            baseline_files=repair_snapshot["baseline_files"],
            feedback=repair_snapshot["feedback"],
            profile_id=repair_snapshot["profile_id"],
            persister=repair_persister,
        )
        action = _apply_nova_result(
            runtime,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            message_id=message_id,
            result=repair_result,
            call_error=repair_error,
            persister=repair_persister,
        )
        if action != "completed":
            return action
    return "failed"


def _drain_followups_and_finalize(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
) -> str:
    for followup_index in range(100):
        with session_scope() as session:
            probe = session.get(Ticket, ticket_id)
            if probe is None:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_id)
            if ticket is None:
                return "not_found"
            assignment = _reload_assignment(session, assignment_id)
            if assignment is None:
                return "not_found"
            conversation_id = ticket.conversation_id
            if ticket.stage in TERMINAL_TICKET_STAGES:
                return ticket.outcome or "idempotent"
            if ticket.cancel_requested_at is not None:
                summary = stop_ticket(session, ticket, conversation_id=conversation_id)
                refs = summary.run_refs
                action_stopped = True
            else:
                action_stopped = False
                pending = pending_follow_ups(ticket)
                if not pending:
                    mark_attempt_done(session, ticket=ticket, assignment=assignment)
                    return "completed"
                entry = pending[0]
                entry_message_id = parse_uuid(entry.get("message_id"))
                follow_message = _reload_message(session, entry_message_id)
                if follow_message is None or follow_message.status == "cancelled":
                    mark_follow_up_status(ticket, entry.get("message_id"), "cancelled")
                    session.flush()
                    continue
                mark_follow_up_status(ticket, entry_message_id, "processing")
                if follow_message.status == "queued":
                    follow_message.status = "processing"
                    follow_message.error = None
                    follow_message.updated_at = datetime.now(UTC)
                    session.flush()
                    append_event(
                        session,
                        ticket.project_id,
                        "message.updated",
                        conversation_id=follow_message.conversation_id,
                        ticket_id=ticket.id,
                        data={
                            "message": message_dict(session, follow_message),
                            "summary": "开始处理追问",
                        },
                    )
                project = session.get(Project, ticket.project_id)
                runtime_meta = _runtime_meta(ticket)
                mandate = mandate_of(ticket)
                conversation = (
                    session.get(Conversation, ticket.conversation_id)
                    if ticket.conversation_id is not None
                    else None
                )
                try:
                    draft = ensure_draft_version(
                        session,
                        ticket=ticket,
                        project=project,
                        conversation=conversation,
                        message=follow_message,
                        message_id=entry_message_id,
                    )
                except AppError as exc:
                    fail_attempt(
                        session,
                        ticket=ticket,
                        assignment=assignment,
                        message=follow_message,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                    return "failed"
                root = draft.root
                previous_session = runtime_meta.get("session_id")
                run_id = str(uuid.uuid4())
                session_id = previous_session or f"sess_{uuid.uuid4().hex[:16]}"
                owner_hash = project.owner_token_hash if project is not None else None
                save_run_refs(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                    session_id=session_id,
                    root=root,
                    agent_key="nova",
                    agent_definition_id=assignment.agent_definition_id,
                    user_id=owner_hash,
                    current_message_id=entry_message_id,
                    state="running",
                )
                _set_active_run(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                )
                task_text = _nova_task_text(ticket, follow_message)
                acceptance = (
                    list(mandate.get("acceptance"))
                    if isinstance(mandate.get("acceptance"), list)
                    else None
                )
                project_id = ticket.project_id
                message_id = entry_message_id
                ticket_snapshot = ticket
                assignment_snapshot = assignment
                project_snapshot = project
                version_id = str(draft.version.id)
                baseline_files = sorted(draft.files.keys())
                profile_id = profile_id_for_ticket(ticket, draft.pipeline)
                draft_created = draft.created
                draft_number = int(draft.version.number)
                session.flush()

        if action_stopped:
            _signal_cancels(runtime, refs)
            return "stopped"

        persister = EventPersister(
            project_id=project_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            agent_key="nova",
            message_id=message_id,
            run_id=run_id,
            round_index=followup_index,
        )
        if draft_created:
            _enqueue_auto_name(project_id, conversation_id)
            persister.emit_step(
                title=f"创建草稿版本 V{draft_number}",
                status="done",
                extra={"version_id": version_id},
            )
        result, call_error = _invoke_nova(
            runtime,
            project=project_snapshot,
            ticket=ticket_snapshot,
            assignment=assignment_snapshot,
            task_text=task_text,
            acceptance=acceptance,
            root=root,
            session_id=session_id,
            run_id=run_id,
            version_id=version_id,
            baseline_files=baseline_files,
            profile_id=profile_id,
            persister=persister,
        )
        action = _handle_nova_outcome(
            runtime,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            message_id=message_id,
            result=result,
            call_error=call_error,
            persister=persister,
        )
        if action != "completed":
            return action
    return "max_followups"


def _ticket_admission_context(
    ticket_id: uuid.UUID, assignment_id: uuid.UUID | None
) -> dict[str, Any] | None:
    """Return owner hash + whether this job would actually start/continue a run.

    Every path that can enter ``_run_ticket_attempt`` and start a Nova run —
    including ``working`` recovery deliveries — must acquire the run slots.
    Pure drain/stop/waiting deliveries return ``runnable=False`` because they
    never start a run (so skipping the limiter cannot bypass admission).
    """
    with session_scope() as session:
        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            return None
        project = session.get(Project, ticket.project_id)
        owner_hash = project.owner_token_hash if project is not None else None
        if ticket.stage in TERMINAL_TICKET_STAGES or ticket.stage in (
            "awaiting_answer",
            "awaiting_review",
        ):
            return {"owner_token_hash": owner_hash, "runnable": False}
        if ticket.cancel_requested_at is not None:
            return {"owner_token_hash": owner_hash, "runnable": False}
        if _claim_is_fresh(_active_run_claim(ticket)):
            return {"owner_token_hash": owner_hash, "runnable": False}
        if assignment_id is not None:
            assignment = session.get(Assignment, assignment_id)
            active = (
                assignment is not None
                and assignment.ticket_id == ticket_id
                and assignment.status in ("queued", "running")
            )
        else:
            active = (
                session.scalar(
                    select(Assignment.id)
                    .where(
                        Assignment.ticket_id == ticket_id,
                        Assignment.status.in_(("queued", "running")),
                    )
                    .limit(1)
                )
                is not None
            )
        if not active:
            return {"owner_token_hash": owner_hash, "runnable": False}
        mandate = mandate_of(ticket)
        raw_message_id = mandate.get("message_id")
        message_uuid = parse_uuid(raw_message_id)
        if message_uuid is not None:
            message = session.get(Message, message_uuid)
            if message is not None and message.status in ("cancelled", "completed"):
                return {"owner_token_hash": owner_hash, "runnable": False}
        return {"owner_token_hash": owner_hash, "runnable": True}


def run_ticket_attempt(ticket_id_str: str, assignment_id_str: str | None = None) -> str:
    """Admission wrapper enforcing per-owner/global active-run concurrency.

    When over the cap the ticket stays queued and the job is re-deferred after
    ``RATE_LIMIT_ACTIVE_RUN_RETRY_DELAY_SECONDS`` (queue backpressure, not a
    failure). Default limits are high enough for existing sequential tests.
    """
    ticket_uuid = parse_uuid(ticket_id_str)
    if ticket_uuid is None:
        return "invalid_ticket_id"
    config = load_rate_limit_config()
    assignment_uuid = parse_uuid(assignment_id_str)
    context = _ticket_admission_context(ticket_uuid, assignment_uuid)
    if context is None or not context["runnable"]:
        return _run_ticket_attempt(ticket_id_str, assignment_id_str)
    owner_hash = context.get("owner_token_hash")
    failed_key, release = _WORKER_RUN_LIMITER.acquire_many(
        [
            (run_owner_key(owner_hash), config.max_active_runs_per_owner),
            (RUN_GLOBAL_KEY, config.max_active_runs_global),
        ]
    )
    if failed_key is not None:
        scope = "runs_owner" if failed_key.startswith("run:owner:") else "runs_global"
        delay = max(1, config.active_run_retry_delay_seconds)
        logger.warning(
            "agent run deferred by concurrency limit",
            extra={
                "action": "run_admission_deferred",
                "ticket_id": str(ticket_uuid),
                "assignment_id": assignment_id_str,
                "scope": scope,
                "delay_seconds": delay,
            },
        )
        try:
            from app.worker import tasks

            tasks.enqueue_run_ticket_attempt(
                ticket_id=str(ticket_uuid),
                assignment_id=assignment_id_str,
                delay_seconds=delay,
            )
        except Exception as exc:  # queue optional in tests/CLI
            logger.warning(
                "failed to defer run_ticket_attempt retry: %s",
                redact_text(str(exc)),
            )
        return f"deferred:{scope}"
    try:
        return _run_ticket_attempt(ticket_id_str, assignment_id_str)
    finally:
        if release is not None:
            release()


def _run_ticket_attempt(ticket_id_str: str, assignment_id_str: str | None = None) -> str:
    ticket_uuid = parse_uuid(ticket_id_str)
    if ticket_uuid is None:
        return "invalid_ticket_id"
    assignment_filter = parse_uuid(assignment_id_str)
    runtime = get_runtime()
    run_meta: dict[str, Any] | None = None
    stopped_refs: list[tuple[str, str | None]] = []

    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return "not_found"
        _lock_scope(session, probe)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        if ticket.stage in TERMINAL_TICKET_STAGES:
            return ticket.outcome or "idempotent"
        if ticket.stage in ("awaiting_answer", "awaiting_review"):
            return "waiting"
        if assignment_filter is not None:
            assignment = _reload_assignment(session, assignment_filter)
        else:
            assignment = session.scalar(
                select(Assignment)
                .where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status.in_(("queued", "running")),
                )
                .order_by(Assignment.attempt.desc())
                .limit(1)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if assignment is None:
                assignment = session.scalar(
                    select(Assignment)
                    .where(Assignment.ticket_id == ticket.id)
                    .order_by(Assignment.attempt.desc())
                    .limit(1)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
        if assignment is None or assignment.project_id != ticket.project_id:
            return "no_assignment"
        if assignment.status in ("done", "failed", "cancelled"):
            return "idempotent"
        if ticket.cancel_requested_at is not None:
            summary = stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
            stopped_refs = summary.run_refs
        else:
            mandate = mandate_of(ticket)
            primary_message = _reload_message(session, mandate.get("message_id"))
            if primary_message is not None and primary_message.status == "cancelled":
                summary = stop_ticket(
                    session, ticket, conversation_id=ticket.conversation_id
                )
                stopped_refs = summary.run_refs
            elif primary_message is not None and primary_message.status == "completed":
                # Result already applied before a crash; only finish/drain.
                clear_active_run(ticket)
                run_meta = None
            else:
                active_claim = _active_run_claim(ticket)
                if _claim_is_fresh(active_claim):
                    return "already_running"
                if active_claim is not None:
                    # Old lease expired (worker crashed mid-run): reclaim it.
                    clear_active_run(ticket)
                project = session.get(Project, ticket.project_id)
                owner_hash = project.owner_token_hash if project is not None else None
                try:
                    check_token_budget(
                        session,
                        owner_token_hash=owner_hash,
                        project_id=ticket.project_id,
                    )
                except TokenBudgetExceeded as exc:
                    logger.warning(
                        "ticket attempt blocked by token budget",
                        extra={
                            "action": "run_token_budget_blocked",
                            "ticket_id": str(ticket.id),
                            "code": exc.code,
                        },
                    )
                    fail_attempt(
                        session,
                        ticket=ticket,
                        assignment=assignment,
                        message=primary_message,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                    return "failed"
                runtime_meta = _runtime_meta(ticket)
                mandate = mandate_of(ticket)
                conversation = (
                    session.get(Conversation, ticket.conversation_id)
                    if ticket.conversation_id is not None
                    else None
                )
                try:
                    draft = ensure_draft_version(
                        session,
                        ticket=ticket,
                        project=project,
                        conversation=conversation,
                        message=primary_message,
                    )
                except AppError as exc:
                    fail_attempt(
                        session,
                        ticket=ticket,
                        assignment=assignment,
                        message=primary_message,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                    return "failed"
                run_id = str(uuid.uuid4())
                session_id = runtime_meta.get("session_id") or f"sess_{uuid.uuid4().hex[:16]}"
                root = draft.root
                save_run_refs(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                    session_id=session_id,
                    root=root,
                    agent_key="nova",
                    agent_definition_id=assignment.agent_definition_id,
                    user_id=owner_hash,
                    current_message_id=(
                        primary_message.id if primary_message is not None else None
                    ),
                    state="running",
                )
                _set_active_run(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                )
                start_attempt(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    message=primary_message,
                )
                run_meta = {
                    "project": project,
                    "ticket": ticket,
                    "assignment": assignment,
                    "task_text": _nova_task_text(ticket, primary_message),
                    "acceptance": (
                        list(mandate.get("acceptance"))
                        if isinstance(mandate.get("acceptance"), list)
                        else None
                    ),
                    "root": root,
                    "session_id": session_id,
                    "run_id": run_id,
                    "message_id": primary_message.id if primary_message is not None else None,
                    "conversation_id": ticket.conversation_id,
                    "project_id": ticket.project_id,
                    "version_id": str(draft.version.id),
                    "baseline_files": sorted(draft.files.keys()),
                    "profile_id": profile_id_for_ticket(ticket, draft.pipeline),
                    "draft_created": draft.created,
                    "draft_number": int(draft.version.number),
                }

    if stopped_refs:
        _signal_cancels(runtime, stopped_refs)
        return "stopped"

    if run_meta is not None:
        if run_meta.get("draft_created"):
            _enqueue_auto_name(
                run_meta["project_id"], run_meta["conversation_id"]
            )
        persister = EventPersister(
            project_id=run_meta["project_id"],
            conversation_id=run_meta["conversation_id"],
            ticket_id=ticket_uuid,
            assignment_id=assignment.id,
            agent_key="nova",
            message_id=run_meta["message_id"],
            run_id=run_meta["run_id"],
            round_index=0,
        )
        if run_meta.get("draft_created"):
            persister.emit_step(
                title=f"创建草稿版本 V{run_meta['draft_number']}",
                status="done",
                extra={"version_id": run_meta["version_id"]},
            )
        result, call_error = _invoke_nova(
            runtime,
            project=run_meta["project"],
            ticket=run_meta["ticket"],
            assignment=run_meta["assignment"],
            task_text=run_meta["task_text"],
            acceptance=run_meta["acceptance"],
            root=run_meta["root"],
            session_id=run_meta["session_id"],
            run_id=run_meta["run_id"],
            version_id=run_meta["version_id"],
            baseline_files=run_meta["baseline_files"],
            profile_id=run_meta["profile_id"],
            persister=persister,
        )
        action = _handle_nova_outcome(
            runtime,
            ticket_id=ticket_uuid,
            assignment_id=assignment.id,
            message_id=run_meta["message_id"],
            result=result,
            call_error=call_error,
            persister=persister,
        )
        if action != "completed":
            return action
    return _drain_followups_and_finalize(
        runtime,
        ticket_id=ticket_uuid,
        assignment_id=assignment.id,
    )


def resume_requirement(request_id_str: str) -> str:
    request_uuid = parse_uuid(request_id_str)
    if request_uuid is None:
        return "invalid_request_id"
    runtime = get_runtime()
    session = get_session_factory()()
    resumed: Any = None
    context: dict[str, Any] = {}
    persister: EventPersister | None = None
    resume_budget_error: tuple[str, str] | None = None
    try:
        pre_request = session.get(Request, request_uuid)
        if pre_request is None:
            session.rollback()
            return "not_found"
        pre_ticket = (
            session.get(Ticket, pre_request.ticket_id)
            if pre_request.ticket_id is not None
            else None
        )
        if pre_ticket is not None:
            if pre_ticket.conversation_id is not None:
                lock_conversation(session, pre_ticket.conversation_id)
            _lock_project_and_owner(session, pre_ticket.project_id)
        request = session.scalar(
            select(Request)
            .where(Request.id == request_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if request is None:
            session.rollback()
            return "not_found"
        if request.status != "answered":
            session.rollback()
            return "skipped"
        payload = dict(request.payload) if isinstance(request.payload, dict) else {}
        runtime_meta = dict(payload.get("_runtime") or {})
        if runtime_meta.get("worker_resume_claimed"):
            session.rollback()
            return "idempotent"
        ticket = session.get(Ticket, request.ticket_id) if request.ticket_id else None
        if ticket is None:
            session.rollback()
            return "no_ticket"
        if ticket.cancel_requested_at is not None or ticket.outcome == "stopped":
            session.rollback()
            return "stopped"
        if ticket.stage in TERMINAL_TICKET_STAGES:
            session.rollback()
            return "idempotent"
        assignment = session.scalar(
            select(Assignment)
            .where(Assignment.ticket_id == ticket.id)
            .order_by(Assignment.attempt.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if assignment is None or assignment.status in ("cancelled", "failed"):
            session.rollback()
            return "skipped"
        if not request.action:
            session.rollback()
            return "skipped"
        claim_now = datetime.now(UTC)
        runtime_meta["worker_resume_claimed"] = {
            "at": claim_now.isoformat(),
            "request_id": str(request.id),
        }
        payload["_runtime"] = runtime_meta
        request.payload = payload
        request.status = "pending"
        session.flush()
        _set_active_run(
            session,
            ticket=ticket,
            assignment=assignment,
            run_id=assignment.run_id or "",
            now=claim_now,
            resumed=True,
        )

        project = session.get(Project, ticket.project_id)
        message_id = _current_message_id(ticket)
        context = {
            "ticket_id": ticket.id,
            "assignment_id": assignment.id,
            "project_id": ticket.project_id,
            "project": project,
            "conversation_id": ticket.conversation_id or request.conversation_id,
            "message_id": message_id,
            "action": request.action,
            "value": request.value,
            "root": runtime_meta.get("root"),
            "run_id": assignment.run_id,
            "session_id": assignment.session_id,
        }
        persister = EventPersister(
            project_id=context["project_id"],
            conversation_id=context["conversation_id"],
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
            agent_key="nova",
            message_id=message_id,
            run_id=context.get("run_id"),
            round_index=1,
        )
        try:
            check_token_budget(
                session,
                owner_token_hash=(
                    project.owner_token_hash if project is not None else None
                ),
                project_id=ticket.project_id,
            )
        except TokenBudgetExceeded as exc:
            resume_budget_error = (exc.code, exc.message)
            session.rollback()
        else:
            resumed = resume_from_request(
                session,
                runtime,
                request_uuid,
                context["action"],
                context["value"],
                root=context["root"],
                event_callback=persister,
            )
    except RequestResolutionError as exc:
        session.rollback()
        return f"skipped:{exc.code}"
    except Exception as exc:
        session.rollback()
        logger.exception("resume_requirement failed: %s", redact_text(str(exc)))
        return "error"
    finally:
        session.close()

    if resume_budget_error is not None:
        code, message_text = resume_budget_error
        persister.ensure_terminal_events("error", detail=message_text)
        failure_result = RunResult(
            run_id=str(context.get("run_id") or ""),
            session_id=str(context.get("session_id") or ""),
            user_id=None,
            agent_key="nova",
            agent_definition_id=None,
            status="error",
            error={"code": code, "message": message_text},
        )
        return _handle_nova_outcome(
            runtime,
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
            message_id=context["message_id"],
            result=failure_result,
            call_error=None,
            persister=persister,
        )
    if resumed is None:
        return "error"
    if resumed.idempotent or (
        resumed.run_result is None and resumed.error is None
    ):
        return "idempotent"
    if resumed.error is not None or resumed.run_result is None:
        error = resumed.error or {"code": "resume_failed", "message": "恢复运行失败"}
        code, message_text = error_pair(error.get("code"), error.get("message"))
        persister.ensure_terminal_events("error", detail=message_text)
        failure_result = RunResult(
            run_id=str(context.get("run_id") or ""),
            session_id=str(context.get("session_id") or ""),
            user_id=None,
            agent_key="nova",
            agent_definition_id=None,
            status="error",
            error={"code": code, "message": message_text},
        )
        action = _handle_nova_outcome(
            runtime,
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
            message_id=context["message_id"],
            result=failure_result,
            call_error=None,
            persister=persister,
        )
        return action
    persister.persist_result_events(resumed.run_result)
    action = _handle_nova_outcome(
        runtime,
        ticket_id=context["ticket_id"],
        assignment_id=context["assignment_id"],
        message_id=context["message_id"],
        result=resumed.run_result,
        call_error=None,
        persister=persister,
    )
    if action == "completed":
        return _drain_followups_and_finalize(
            runtime,
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
        )
    return action


def retry_card_action(card_id_str: str, retry_target: str, project_id_str: str) -> str:
    """Minimal S1-04 retry: re-queue failed ticket or failed inbox event."""
    project_id = parse_uuid(project_id_str)
    if project_id is None or not retry_target:
        return "ignored"
    target = retry_target.strip()
    if target.startswith("ticket:"):
        ticket_uuid = parse_uuid(target.split(":", 1)[1])
        if ticket_uuid is None:
            return "invalid_target"
        assignment_id: uuid.UUID | None = None
        with session_scope() as session:
            probe = session.get(Ticket, ticket_uuid)
            if probe is None or probe.project_id != project_id:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_uuid)
            if ticket is None:
                return "not_found"
            if ticket.stage not in ("failed", "blocked"):
                return "idempotent"
            from app.domain.tickets import reset_ticket_for_retry

            assignment = reset_ticket_for_retry(session, ticket)
            if assignment is None:
                return "not_retryable"
            assignment_id = assignment.id
        if assignment_id is not None:
            from app.worker import tasks

            tasks.enqueue_run_ticket_attempt(
                ticket_id=str(ticket_uuid), assignment_id=str(assignment_id)
            )
        return "requeued"
    if target.startswith("inbox:"):
        event_uuid = parse_uuid(target.split(":", 1)[1])
        if event_uuid is None:
            return "invalid_target"
        with session_scope() as session:
            from app.domain.inbox import (
                conversation_for_event,
                existing_ticket_for_event,
                message_for_event,
            )
            from app.domain.models import InboxEvent
            from app.domain.serialize import ticket_summary

            event = session.get(InboxEvent, event_uuid)
            if event is None or event.project_id != project_id:
                return "not_found"
            hint_message = message_for_event(session, event)
            hint_conversation = conversation_for_event(session, event, hint_message)
            if hint_conversation is not None:
                lock_conversation(session, hint_conversation.id)
            else:
                lock_project(session, project_id)
            event = session.scalar(
                select(InboxEvent)
                .where(InboxEvent.id == event_uuid)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if event is None or event.project_id != project_id:
                return "not_found"
            if event.status != "failed":
                return "idempotent"
            ticket = existing_ticket_for_event(session, event)
            if ticket is not None:
                ticket = session.scalar(
                    select(Ticket)
                    .where(Ticket.id == ticket.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            if ticket is not None and (
                ticket.cancel_requested_at is not None
                or ticket.stage not in ("failed", "blocked")
            ):
                # A concurrent STOP/finalize owns the ticket: never revive it.
                return "cancelled"
            event.status = "received"
            event.processed_at = None
            payload = dict(event.payload) if isinstance(event.payload, dict) else {}
            payload["retry_requested"] = True
            payload.pop("error", None)
            event.payload = payload
            if ticket is not None and ticket.stage == "failed":
                now = datetime.now(UTC)
                ticket.stage = "queued"
                ticket.outcome = None
                ticket.closed_at = None
                ticket.cancel_requested_at = None
                ticket.updated_at = now
                mandate = mandate_of(ticket)
                mandate.pop("error", None)
                runtime_meta = dict(mandate.get("runtime") or {})
                runtime_meta["state"] = "queued"
                mandate["runtime"] = runtime_meta
                ticket.mandate = mandate
                message_id = mandate.get("message_id")
                parsed_message_id = parse_uuid(message_id)
                if parsed_message_id is not None:
                    message = session.scalar(
                        select(Message)
                        .where(Message.id == parsed_message_id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    if message is not None and message.status == "failed":
                        message.status = "queued"
                        message.error = None
                        message.updated_at = now
                        session.flush()
                        append_event(
                            session,
                            ticket.project_id,
                            "message.updated",
                            conversation_id=message.conversation_id,
                            ticket_id=ticket.id,
                            data={
                                "message": message_dict(session, message),
                                "summary": "消息重试排队",
                            },
                        )
                append_event(
                    session,
                    ticket.project_id,
                    "ticket.updated",
                    conversation_id=ticket.conversation_id,
                    ticket_id=ticket.id,
                    data={"ticket": ticket_summary(ticket), "summary": "工单重试排队"},
                )
                from app.domain.issues import sync_issue_status_for_ticket

                sync_issue_status_for_ticket(session, ticket)
        from app.worker import tasks

        tasks.enqueue_process_inbox(inbox_event_id=str(event_uuid))
        return "requeued"
    logger.info("retry_card_action unsupported target: %s", redact_text(target))
    return "ignored"


def cancel_ticket(ticket_id_str: str, project_id_str: str, conversation_id_str: str) -> str:
    ticket_uuid = parse_uuid(ticket_id_str)
    project_uuid = parse_uuid(project_id_str)
    conversation_uuid = parse_uuid(conversation_id_str)
    if ticket_uuid is None or project_uuid is None:
        return "invalid_id"
    refs: list[tuple[str, str | None]] = []
    changed = False
    next_event_id: uuid.UUID | None = None
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None or probe.project_id != project_uuid:
            return "not_found"
        lock_key_conversation = (
            conversation_uuid if conversation_uuid is not None else probe.conversation_id
        )
        if lock_key_conversation is not None:
            lock_conversation(session, lock_key_conversation)
        else:
            lock_project(session, project_uuid)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        effective_conversation_id = conversation_uuid or ticket.conversation_id
        summary = stop_ticket(
            session, ticket, conversation_id=effective_conversation_id
        )
        changed = summary.changed
        refs = summary.run_refs
        if changed and effective_conversation_id is not None:
            row = session.execute(
                _next_queued_event_query(project_uuid, effective_conversation_id)
            ).first()
            if row is not None:
                next_event_id = row[0]
    if changed:
        if refs:
            _signal_cancels(get_runtime(), refs)
        if next_event_id is not None:
            from app.worker import tasks

            tasks.enqueue_process_inbox(inbox_event_id=str(next_event_id))
        return "stopped"
    return "idempotent"


def _next_queued_event_query(project_id: uuid.UUID, conversation_id: uuid.UUID):
    from sqlalchemy import Text, and_, cast

    from app.domain.inbox import EXPLICIT_SOURCES, PENDING_EVENT_STATUSES
    from app.domain.models import InboxEvent

    return (
        select(InboxEvent.id)
        .join(
            Message,
            and_(
                InboxEvent.project_id == Message.project_id,
                InboxEvent.source_id == cast(Message.id, Text),
            ),
        )
        .where(
            InboxEvent.project_id == project_id,
            InboxEvent.source.in_(EXPLICIT_SOURCES),
            InboxEvent.status.in_(PENDING_EVENT_STATUSES),
            Message.project_id == project_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.status == "queued",
        )
        .order_by(Message.queue_order.asc(), Message.created_at.asc())
        .limit(1)
    )
