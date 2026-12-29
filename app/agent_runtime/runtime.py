"""AgentRuntime facade: start_run / continue_run / cancel.

All Agno execution is contained here. The facade:
- resolves the project ``AgentDefinition`` and builds (or reuses) an Agno Agent,
- materializes bound skills into a per-run temp dir and always cleans up,
- binds file tools to an isolated draft root (``root`` or DATA_DIR/drafts/<id>),
- maps RunEvents to domain events (callback) and records tool_calls/llm_calls,
- turns Agno pauses into structured requirements (caller maps to requests/cards),
- strictly validates ``output_schema`` results (no silent degradation),
- redacts secrets from error text and never logs API keys.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agent_runtime.errors import (
    MCPConfigurationError,
    RuntimeExecutionError,
    StructuredOutputError,
)
from app.agent_runtime.event_helpers import failure_events
from app.agent_runtime.events import (
    DomainEvent,
    RunEventMapper,
    event_type_of,
    summarize_requirements,
)
from app.agent_runtime.factory import (
    ALLOWED_RUNTIME_TOOLS,
    AgentFactory,
    BuiltAgent,
    definition_field,
)
from app.agent_runtime.materialize import cleanup_skills, materialize_skills
from app.agent_runtime.mcp import (
    close_connectors,
    make_audit_hook,
    mcp_ownership_index,
    open_connectors,
)
from app.agent_runtime.milo_tools import MILO_READ_TOOLS, MILO_WRITE_TOOLS
from app.agent_runtime.models import (
    ResolvedProvider,
    classify_exception,
    scrub_secrets,
    suppress_agno_logs,
)
from app.agent_runtime.prompts import parse_structured_output
from app.agent_runtime.recording import (
    DbLlmCallRecorder,
    DbToolCallRecorder,
    ToolCallRecord,
    build_llm_call_payload,
    summarize_payload,
)
from app.agent_runtime.skills import load_agent_skill_snapshots
from app.agent_runtime.tools import (
    FILE_TOOL_NAMES,
    FileToolbox,
    ToolContext,
    reset_active_toolbox,
    set_active_toolbox,
)
from app.agent_runtime.types import RequirementInfo, RunResult

logger = logging.getLogger("super_atoms.agent_runtime")

_FILE_FUNCTION_NAMES = frozenset(FILE_TOOL_NAMES) | frozenset({"use_asset"})
_PLACEHOLDER_MAP = {
    "build_inspect": "build.inspect",
    "eval_judge": "eval.judge",
    "research_search": "research.search",
}


@dataclass
class _ActiveRunContext:
    tool_context: ToolContext
    toolbox: FileToolbox
    tool_recorder: Any
    mcp_names: set[str] = field(default_factory=set)


_ACTIVE_RUN: ContextVar[_ActiveRunContext | None] = ContextVar(
    "super_atoms_active_run_context", default=None
)


@dataclass
class _PreparedRun:
    definition: Any
    agent_definition_id: str
    agent_key: str | None
    owner_token_hash: str | None
    project_id: str | None
    built: BuiltAgent
    skills_root: Path | None
    draft_root: Path
    toolbox: FileToolbox
    sessions_cleanup: list[Callable[[], None]] = field(default_factory=list)
    approved_writes: set[str] = field(default_factory=set)
    connectors_closed: bool = False


def _maybe_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _is_uuid_text(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class AgentRuntime:
    """Stable runtime facade consumed by worker pipelines (S1-04/S1-05)."""

    def __init__(
        self,
        *,
        session_factory: Any | None = None,
        settings: Any | None = None,
        agno_db: Any | None = None,
        agent_factory: AgentFactory | None = None,
        tool_recorder: Any | None = None,
        llm_recorder: Any | None = None,
        event_callback: Callable[[DomainEvent], Any] | None = None,
        data_dir: str | Path | None = None,
        model_builder: Callable[[ResolvedProvider], Any] | None = None,
        extra_tools: Mapping[str, Any] | None = None,
        mcp_factory: Callable[..., Any] | None = None,
    ) -> None:
        from app.core.config import get_settings
        from app.core.db import get_session_factory

        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_session_factory(self.settings)
        self.agno_db = agno_db
        self.agent_factory = agent_factory or AgentFactory(
            agno_db=agno_db,
            model_builder=model_builder,
            extra_tools=extra_tools,
            mcp_factory=mcp_factory,
        )
        self.tool_recorder = tool_recorder or DbToolCallRecorder(self.session_factory)
        self.llm_recorder = llm_recorder or DbLlmCallRecorder(self.session_factory)
        self.event_callback = event_callback
        self.data_dir = Path(data_dir or self.settings.data_dir)
        self._cancel_requested: set[str] = set()
        self._cancel_lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Public facade
    # ------------------------------------------------------------------ #
    def start_run(
        self,
        agent_ref: Any,
        input: Any,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        user_id: str | None = None,
        project_id: Any | None = None,
        ticket_id: Any | None = None,
        assignment_id: Any | None = None,
        root: str | Path | None = None,
        version_id: Any | None = None,
        output_schema: Any | None = None,
        use_json_mode: bool | None = None,
        tool_choice: str | None = None,
        event_callback: Callable[[DomainEvent], Any] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RunResult:
        run_id = str(run_id or uuid.uuid4())
        session_id = str(session_id or f"sess_{uuid.uuid4().hex[:16]}")
        callback = event_callback or self.event_callback
        draft_root = (
            Path(root)
            if root is not None
            else self.data_dir
            / "drafts"
            / (str(version_id) if version_id is not None else run_id)
        )
        prepared = self._prepare(
            agent_ref,
            run_id=run_id,
            user_id=user_id,
            project_id=project_id,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            root=draft_root,
            version_id=version_id,
            output_schema=output_schema,
            use_json_mode=use_json_mode,
            tool_choice=tool_choice,
            allow_cache=True,
        )
        try:
            if prepared.built.constructed_mcp:
                return asyncio.run(
                    self._aexecute(
                        prepared,
                        run_id=run_id,
                        session_id=session_id,
                        user_id=user_id or prepared.owner_token_hash or "anonymous",
                        input=input,
                        requirements=None,
                        callback=callback,
                        output_schema=output_schema,
                        cancel_check=cancel_check,
                    )
                )
            return self._execute(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id or prepared.owner_token_hash or "anonymous",
                input=input,
                requirements=None,
                callback=callback,
                output_schema=output_schema,
                cancel_check=cancel_check,
            )
        finally:
            self._cleanup(prepared)

    def continue_run(
        self,
        agent_ref: Any,
        *,
        run_id: str,
        session_id: str,
        requirements: Sequence[Any],
        user_id: str | None = None,
        project_id: Any | None = None,
        ticket_id: Any | None = None,
        assignment_id: Any | None = None,
        root: str | Path | None = None,
        version_id: Any | None = None,
        output_schema: Any | None = None,
        use_json_mode: bool | None = None,
        event_callback: Callable[[DomainEvent], Any] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RunResult:
        callback = event_callback or self.event_callback
        draft_root = (
            Path(root)
            if root is not None
            else self.data_dir
            / "drafts"
            / (str(version_id) if version_id is not None else run_id)
        )
        prepared = self._prepare(
            agent_ref,
            run_id=run_id,
            user_id=user_id,
            project_id=project_id,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            root=draft_root,
            version_id=version_id,
            output_schema=output_schema,
            use_json_mode=use_json_mode,
            tool_choice=None,
            allow_cache=True,
        )
        try:
            effective_user = user_id or prepared.owner_token_hash or "anonymous"
            loaded = self._get_run_output(
                prepared.built.agent, run_id=run_id, session_id=session_id, user_id=effective_user
            )
            if loaded is None:
                raise RuntimeExecutionError(
                    "run_not_found",
                    f"Agno run {run_id} was not found for this session/user.",
                    run_id=run_id,
                )
            resolved_requirements = self._resolve_requirements(loaded, requirements)
            self._apply_resume_decisions(prepared, resolved_requirements)
            if prepared.built.constructed_mcp:
                return asyncio.run(
                    self._aexecute(
                        prepared,
                        run_id=run_id,
                        session_id=session_id,
                        user_id=effective_user,
                        input=None,
                        requirements=resolved_requirements,
                        callback=callback,
                        output_schema=output_schema,
                        cancel_check=cancel_check,
                        continue_required=True,
                    )
                )
            return self._execute(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=effective_user,
                input=None,
                requirements=resolved_requirements,
                callback=callback,
                output_schema=output_schema,
                cancel_check=cancel_check,
                continue_required=True,
            )
        finally:
            self._cleanup(prepared)

    def cancel(self, run_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        """Request cooperative cancellation of a run (idempotent)."""
        with self._cancel_lock:
            self._cancel_requested.add(str(run_id))
        agno_cancelled = False
        try:
            from agno.agent import Agent

            agno_cancelled = bool(Agent.cancel_run(str(run_id)))
        except Exception:
            agno_cancelled = False
        return {
            "run_id": str(run_id),
            "session_id": session_id,
            "status": "cancellation_requested",
            "cancelled": True,
            "agno_cancel_signalled": agno_cancelled,
        }

    def request_cancel(self, run_id: str) -> None:
        self.cancel(run_id)

    def is_cancel_requested(self, run_id: str) -> bool:
        with self._cancel_lock:
            return str(run_id) in self._cancel_requested

    def clear_cancel(self, run_id: str) -> None:
        with self._cancel_lock:
            self._cancel_requested.discard(str(run_id))

    def clear_cache(self) -> None:
        self.agent_factory.clear_cache()

    def invalidate_agent(self, agent_definition_id: Any) -> int:
        return self.agent_factory.invalidate_agent(agent_definition_id)

    # ------------------------------------------------------------------ #
    # Preparation
    # ------------------------------------------------------------------ #
    def _resolve_definition(
        self, session: Session, agent_ref: Any
    ) -> tuple[Any, str | None, str | None]:
        from app.domain.models import AgentDefinition, Project

        owner_token_hash: str | None = None
        project_id: str | None = None
        if isinstance(agent_ref, AgentDefinition):
            definition: Any = agent_ref
        elif isinstance(agent_ref, (str, uuid.UUID)):
            row = session.get(AgentDefinition, _maybe_uuid(agent_ref))
            if row is None:
                raise RuntimeExecutionError(
                    "agent_not_found", "Agent definition was not found.", agent_id=str(agent_ref)
                )
            definition = row
        elif isinstance(agent_ref, Mapping):
            if agent_ref.get("id") and (
                agent_ref.get("instructions") is not None
                or agent_ref.get("key") is not None
            ):
                definition = dict(agent_ref)
            else:
                project_id = (
                    str(agent_ref.get("project_id")) if agent_ref.get("project_id") else None
                )
                key = agent_ref.get("key")
                agent_id = agent_ref.get("agent_definition_id") or agent_ref.get("id")
                if project_id and key:
                    from sqlalchemy import select

                    row = session.scalar(
                        select(AgentDefinition).where(
                            AgentDefinition.project_id == _maybe_uuid(project_id),
                            AgentDefinition.key == key,
                            AgentDefinition.is_template.is_(False),
                        )
                    )
                elif agent_id:
                    row = session.get(AgentDefinition, _maybe_uuid(agent_id))
                else:
                    row = None
                if row is None:
                    raise RuntimeExecutionError(
                        "agent_not_found", "Agent definition was not found."
                    )
                definition = row
        else:
            raise RuntimeExecutionError("invalid_agent_reference", "Unsupported agent reference.")

        if not isinstance(definition, Mapping):
            owner_token_hash = getattr(definition, "owner_token_hash", None)
            if getattr(definition, "project_id", None):
                project_id = str(definition.project_id)
            if owner_token_hash is None and project_id:
                project = session.get(Project, _maybe_uuid(project_id))
                if project is not None:
                    owner_token_hash = project.owner_token_hash
        else:
            owner_token_hash = definition.get("owner_token_hash")
            if definition.get("project_id"):
                project_id = str(definition.get("project_id"))
            if owner_token_hash is None and project_id:
                project = session.get(Project, _maybe_uuid(project_id))
                if project is not None:
                    owner_token_hash = project.owner_token_hash
        return definition, owner_token_hash, project_id

    def _prepare(
        self,
        agent_ref: Any,
        *,
        run_id: str,
        user_id: str | None,
        project_id: Any | None,
        ticket_id: Any | None,
        assignment_id: Any | None,
        root: Path,
        version_id: Any | None = None,
        output_schema: Any | None,
        use_json_mode: bool | None,
        tool_choice: str | None,
        allow_cache: bool,
    ) -> _PreparedRun:
        session = self.session_factory()
        skills_root: Path | None = None
        try:
            definition, owner_token_hash, project_id_resolved = self._resolve_definition(
                session, agent_ref
            )
            if project_id is not None:
                project_id_resolved = str(project_id)
            agent_definition_id = str(definition_field(definition, "id", ""))
            agent_key = definition_field(definition, "key", None)
            agent_key = str(agent_key) if agent_key is not None else None
            snapshots, skills_hash = load_agent_skill_snapshots(
                session,
                agent_definition_id=definition_field(definition, "id"),
                owner_token_hash=owner_token_hash,
            )
            if snapshots:
                skills_root = materialize_skills(snapshots)

            tool_ctx = ToolContext(
                run_id=run_id,
                project_id=project_id_resolved,
                ticket_id=str(ticket_id) if ticket_id is not None else None,
                assignment_id=str(assignment_id) if assignment_id is not None else None,
                agent_definition_id=agent_definition_id or None,
                agent_key=agent_key,
                version_id=str(version_id) if version_id is not None else None,
            )
            toolbox = FileToolbox(root=root, context=tool_ctx, tool_recorder=self.tool_recorder)
            built = self.agent_factory.build(
                definition,
                session=session,
                owner_token_hash=owner_token_hash,
                project_id=project_id_resolved,
                output_schema=output_schema,
                use_json_mode=use_json_mode,
                tool_choice=tool_choice,
                skills_root=skills_root,
                skills_hash=skills_hash,
                tool_hooks=[self._base_tool_hook] if allow_cache else [],
                cache=allow_cache,
            )
            approved_writes: set[str] = set()
            if built.constructed_mcp:
                hook = make_audit_hook(
                    self.tool_recorder,
                    built.constructed_mcp,
                    context=tool_ctx,
                    approved_writes=approved_writes,
                )
                built.agent.tool_hooks = [hook, self._base_tool_hook]
            return _PreparedRun(
                definition=definition,
                agent_definition_id=agent_definition_id,
                agent_key=agent_key,
                owner_token_hash=owner_token_hash,
                project_id=project_id_resolved,
                built=built,
                skills_root=skills_root,
                draft_root=toolbox.root,
                toolbox=toolbox,
                approved_writes=approved_writes,
            )
        except Exception:
            cleanup_skills(skills_root)
            raise
        finally:
            session.close()

    def _cleanup(self, prepared: _PreparedRun) -> None:
        cleanup_skills(prepared.skills_root)
        if prepared.built.constructed_mcp and not prepared.connectors_closed:
            self._close_mcp(prepared.built.constructed_mcp)
            prepared.connectors_closed = True

    # ------------------------------------------------------------------ #
    # Connector grant decisions + audit
    # ------------------------------------------------------------------ #
    def _record_mcp_decision(
        self,
        prepared: _PreparedRun,
        *,
        run_id: str,
        tool_name: str,
        entry: tuple[Any, Any] | None,
        decision: str,
        ok: bool,
        approved_by: str | None,
        arguments_summary: str | None = None,
        error_summary: str | None = None,
        result_summary: str | None = None,
    ) -> None:
        ctx = prepared.toolbox.context
        record = ToolCallRecord(
            run_id=run_id,
            agent_definition_id=prepared.agent_definition_id or None,
            project_id=ctx.project_id,
            ticket_id=ctx.ticket_id,
            assignment_id=ctx.assignment_id,
            connector_account_id=entry[0].connector_account_id if entry else None,
            toolkit=entry[0].toolkit if entry else None,
            tool_name=tool_name,
            tool_kind=entry[1].kind if entry else None,
            mock=bool(entry[0].is_mock) if entry else False,
            arguments_summary=arguments_summary,
            result_summary=result_summary,
            decision=decision,
            approved_by=approved_by,
            ok=ok,
            error_summary=error_summary,
        )
        self.tool_recorder.record(record)

    def _record_paused_approvals(
        self, prepared: _PreparedRun, run_id: str, requirements: Sequence[Any]
    ) -> None:
        if not prepared.built.constructed_mcp:
            return
        ownership = mcp_ownership_index(prepared.built.constructed_mcp)
        for req in requirements:
            if isinstance(req, Mapping):
                info = RequirementInfo.from_dict(req)
            elif isinstance(req, RequirementInfo):
                info = req
            else:
                info = RequirementInfo.from_dict(
                    summarize_requirements([req])[0]
                ) if summarize_requirements([req]) else None
            if info is None or info.kind != "approval":
                continue
            if not info.tool_name or info.tool_name not in ownership:
                continue
            self._record_mcp_decision(
                prepared,
                run_id=run_id,
                tool_name=info.tool_name,
                entry=ownership[info.tool_name],
                decision="approval",
                ok=False,
                approved_by=None,
                arguments_summary=summarize_payload(info.tool_args),
                error_summary="approval_required",
            )

    def _apply_resume_decisions(
        self, prepared: _PreparedRun, resolved_requirements: Sequence[Any]
    ) -> None:
        if not prepared.built.constructed_mcp:
            return
        ownership = mcp_ownership_index(prepared.built.constructed_mcp)
        for req in resolved_requirements:
            tool_execution = getattr(req, "tool_execution", None)
            tool_name = getattr(tool_execution, "tool_name", None)
            if not tool_name or tool_name not in ownership:
                continue
            confirmed = getattr(req, "confirmation", None)
            tool_args = getattr(tool_execution, "tool_args", None) or {}
            if confirmed is True:
                prepared.approved_writes.add(tool_name)
            elif confirmed is False:
                self._record_mcp_decision(
                    prepared,
                    run_id=str(prepared.toolbox.context.run_id),
                    tool_name=tool_name,
                    entry=ownership[tool_name],
                    decision="deny",
                    ok=False,
                    approved_by="owner",
                    arguments_summary=summarize_payload(tool_args),
                    error_summary="rejected_by_owner",
                )

    # ------------------------------------------------------------------ #
    # Tool hook (non-file tools) + execution contexts
    # ------------------------------------------------------------------ #
    @staticmethod
    def _structured_tool_error(result: Any) -> Any:
        """Detect a JSON ``{ok:false}`` tool result for accurate audit rows."""
        import json

        if not isinstance(result, str):
            return None
        text = result.strip()
        if not text.startswith("{"):
            return None
        try:
            parsed = json.loads(text)
        except ValueError:
            return None
        if isinstance(parsed, dict) and parsed.get("ok") is False:
            return parsed.get("error") or parsed
        return None

    def _base_tool_hook(
        self,
        function_name: str,
        arguments: dict[str, Any],
        function_call: Callable[..., Any],
        run_context: Any = None,
    ) -> Any:
        # Agno skips async hooks for sync tool entrypoints, so this must stay sync.
        active = _ACTIVE_RUN.get()
        if (
            active is None
            or function_name in _FILE_FUNCTION_NAMES
            or function_name in active.mcp_names
        ):
            return function_call(**arguments)
        canonical = _PLACEHOLDER_MAP.get(function_name, function_name)
        run_id = getattr(run_context, "run_id", None) or active.tool_context.run_id
        base = ToolCallRecord(
            run_id=run_id,
            agent_definition_id=active.tool_context.agent_definition_id,
            tool_name=canonical,
            project_id=active.tool_context.project_id,
            ticket_id=active.tool_context.ticket_id,
            assignment_id=active.tool_context.assignment_id,
            tool_kind=(
                "write"
                if canonical in {"file.write", "file.delete"} or canonical in MILO_WRITE_TOOLS
                else ("read" if canonical in MILO_READ_TOOLS else None)
            ),
            arguments_summary=summarize_payload(arguments),
        )
        try:
            result = function_call(**arguments)
        except Exception as exc:
            base.ok = False
            base.decision = "allow"
            base.error_summary = summarize_payload(str(exc))
            active.tool_recorder.record(base)
            raise
        tool_error = self._structured_tool_error(result)
        base.ok = tool_error is None
        base.decision = "allow"
        base.result_summary = summarize_payload(result)
        if tool_error is not None:
            base.error_summary = summarize_payload(tool_error)
        active.tool_recorder.record(base)
        return result

    def _close_mcp(self, constructed: Iterable[Any]) -> None:
        with contextlib.suppress(Exception):
            asyncio.run(close_connectors(list(constructed)))

    @contextmanager
    def _run_scope(self, prepared: _PreparedRun, *, callback: Callable[[DomainEvent], Any] | None):
        active = _ActiveRunContext(
            tool_context=prepared.toolbox.context,
            toolbox=prepared.toolbox,
            tool_recorder=self.tool_recorder,
            mcp_names={
                name
                for item in prepared.built.constructed_mcp
                for name in item.ownership
            },
        )
        run_token = _ACTIVE_RUN.set(active)
        tool_token = set_active_toolbox(prepared.toolbox)
        try:
            yield active
        finally:
            reset_active_toolbox(tool_token)
            _ACTIVE_RUN.reset(run_token)

    # ------------------------------------------------------------------ #
    # Execution loop
    # ------------------------------------------------------------------ #
    def _execute(
        self,
        prepared: _PreparedRun,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        input: Any,
        requirements: Sequence[Any] | None,
        callback: Callable[[DomainEvent], Any] | None,
        output_schema: Any | None,
        cancel_check: Callable[[], bool] | None,
        continue_required: bool = False,
    ) -> RunResult:
        from agno.run.agent import RunOutput

        agent = prepared.built.agent
        resolved = prepared.built.resolved
        mapper = RunEventMapper(
            run_id=run_id,
            session_id=session_id,
            agent_key=prepared.agent_key or "",
            ticket_id=str(prepared.toolbox.context.ticket_id)
            if prepared.toolbox.context.ticket_id
            else None,
            assignment_id=str(prepared.toolbox.context.assignment_id)
            if prepared.toolbox.context.assignment_id
            else None,
            redactor=lambda text: self._redact(text, resolved),
        )
        domain_events: list[DomainEvent] = []
        raw_events: list[Any] = []
        final: Any = None
        cancelled = False
        execution_error: Exception | None = None
        last_error_text: str | None = None
        model_request_started: dict[str, float] = {}
        import time as _time

        def emit(event: DomainEvent) -> None:
            domain_events.append(event)
            if callback is not None:
                result = callback(event)
                if inspect.isawaitable(result):
                    try:
                        asyncio.run(result)
                    except RuntimeError:
                        result.close()

        def cancelled_now() -> bool:
            if self.is_cancel_requested(run_id):
                return True
            if cancel_check is not None:
                try:
                    return bool(cancel_check())
                except Exception:
                    return False
            return False

        with suppress_agno_logs(), self._run_scope(prepared, callback=callback):
            try:
                if continue_required:
                    source = agent.continue_run(
                        run_id=run_id,
                        session_id=session_id,
                        user_id=user_id,
                        requirements=list(requirements or []),
                        stream=True,
                        stream_events=True,
                        yield_run_output=True,
                    )
                else:
                    source = agent.run(
                        input,
                        session_id=session_id,
                        user_id=user_id,
                        run_id=run_id,
                        stream=True,
                        stream_events=True,
                        yield_run_output=True,
                    )
                iterator = [source] if isinstance(source, RunOutput) else source
                for item in iterator:
                    if isinstance(item, RunOutput):
                        final = item
                        continue
                    if cancelled_now():
                        cancelled = True
                        self._signal_agno_cancel(run_id)
                        break
                    raw_events.append(item)
                    etype = event_type_of(item)
                    if etype in {"RunError", "RunErrorEvent"}:
                        last_error_text = str(
                            getattr(item, "content", None) or getattr(item, "error", None) or ""
                        )
                    if etype == "ModelRequestStarted":
                        model_key = str(getattr(item, "model", "") or "default")
                        model_request_started[model_key] = _time.perf_counter()
                    for mapped in mapper.map(item):
                        emit(mapped)
                if cancelled and final is None:
                    # Loop left early; keep the partial outcome as cancelled.
                    pass
            except Exception as exc:
                execution_error = exc

        if cancelled:
            for event in failure_events(
                mapper,
                title="运行已取消",
                detail="cancelled",
                status="cancelled",
            ):
                emit(event)
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="cancelled",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": "run_cancelled", "message": "Run was cancelled."},
                usage={},
                raw_status="cancelled",
                final=None,
            )

        if execution_error is not None:
            code, message = classify_exception(execution_error)
            safe_message = self._redact(message, resolved)
            for event in failure_events(
                mapper, title="运行失败", detail=safe_message, status="error"
            ):
                emit(event)
            self._record_llm_calls(
                resolved,
                run_id=run_id,
                prepared=prepared,
                raw_events=raw_events,
                final=None,
                model_request_started=model_request_started,
                error=safe_message,
            )
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="error",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": code or "run_failed", "message": safe_message},
                usage={},
                raw_status="error",
                final=None,
            )

        if final is None:
            if last_error_text:
                code = self._classify_error_text(last_error_text)
                message = self._redact(last_error_text, resolved)
            else:
                code = "run_finished_without_output"
                message = "Run finished without a RunOutput."
            if not domain_events or domain_events[-1].type != "run.step":
                for event in failure_events(
                    mapper, title="运行失败", detail=message, status="error"
                ):
                    emit(event)
            self._record_llm_calls(
                resolved,
                run_id=run_id,
                prepared=prepared,
                raw_events=raw_events,
                final=None,
                model_request_started=model_request_started,
                error=message,
            )
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="error",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": code, "message": message},
                usage={},
                raw_status="error",
                final=None,
            )

        raw_status = self._status_value(final)
        usage = self._usage(final)
        requirements_out: list[RequirementInfo] = []
        structured = None
        content: Any = None
        error: dict[str, Any] | None = None

        if raw_status == "paused":
            raw_reqs = list(
                getattr(final, "active_requirements", None)
                or getattr(final, "requirements", None)
                or []
            )
            for summary in summarize_requirements(raw_reqs):
                requirements_out.append(RequirementInfo.from_dict(summary))
            self._record_paused_approvals(prepared, run_id, requirements_out)
        elif raw_status == "completed":
            if output_schema is not None:
                try:
                    structured = parse_structured_output(final, output_schema)
                    content = None
                except StructuredOutputError as exc:
                    error = exc.to_dict()
                    raw_status = "error"
                    # Keep the raw payload so callers can recover valid JSON the
                    # schema validator rejected (W4-FIX D1 judge fallback).
                    raw_content = getattr(final, "content", None)
                    content = (
                        raw_content.model_dump()
                        if hasattr(raw_content, "model_dump")
                        else raw_content
                    )
            else:
                raw_content = getattr(final, "content", None)
                if hasattr(raw_content, "model_dump"):
                    content = raw_content.model_dump()
                else:
                    content = raw_content
        elif raw_status in {"error", "cancelled"}:
            raw_content = getattr(final, "content", None)
            safe_message = self._redact(
                str(raw_content) if raw_content else "Provider run failed.", resolved
            )
            code = "run_cancelled" if raw_status == "cancelled" else "run_error"
            error = {"code": code, "message": safe_message}
            content = None
        else:
            content = getattr(final, "content", None)

        self._record_llm_calls(
            resolved,
            run_id=run_id,
            prepared=prepared,
            raw_events=raw_events,
            final=final,
            model_request_started=model_request_started,
            error=error.get("message") if error else None,
        )
        return self._result(
            prepared,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            status=raw_status,
            content=content,
            structured_output=structured,
            requirements=requirements_out,
            events=domain_events,
            error=error,
            usage=usage,
            raw_status=raw_status,
            final=final,
        )

    async def _aexecute(
        self,
        prepared: _PreparedRun,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        input: Any,
        requirements: Sequence[Any] | None,
        callback: Callable[[DomainEvent], Any] | None,
        output_schema: Any | None,
        cancel_check: Callable[[], bool] | None,
        continue_required: bool = False,
    ) -> RunResult:
        from agno.run.agent import RunOutput

        agent = prepared.built.agent
        resolved = prepared.built.resolved
        mapper = RunEventMapper(
            run_id=run_id,
            session_id=session_id,
            agent_key=prepared.agent_key or "",
            ticket_id=str(prepared.toolbox.context.ticket_id)
            if prepared.toolbox.context.ticket_id
            else None,
            assignment_id=str(prepared.toolbox.context.assignment_id)
            if prepared.toolbox.context.assignment_id
            else None,
            redactor=lambda text: self._redact(text, resolved),
        )
        domain_events: list[DomainEvent] = []
        raw_events: list[Any] = []
        final: Any = None
        cancelled = False
        execution_error: Exception | None = None
        last_error_text: str | None = None
        model_request_started: dict[str, float] = {}
        import time as _time

        async def emit(event: DomainEvent) -> None:
            domain_events.append(event)
            if callback is not None:
                result = callback(event)
                if inspect.isawaitable(result):
                    await result

        def cancelled_now() -> bool:
            if self.is_cancel_requested(run_id):
                return True
            if cancel_check is not None:
                try:
                    return bool(cancel_check())
                except Exception:
                    return False
            return False

        with suppress_agno_logs(), self._run_scope(prepared, callback=callback):
            try:
                async with open_connectors(prepared.built.constructed_mcp):
                    if continue_required:
                        source = agent.acontinue_run(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user_id,
                            requirements=list(requirements or []),
                            stream=True,
                            stream_events=True,
                            yield_run_output=True,
                        )
                    else:
                        source = agent.arun(
                            input,
                            session_id=session_id,
                            user_id=user_id,
                            run_id=run_id,
                            stream=True,
                            stream_events=True,
                            yield_run_output=True,
                        )
                    if inspect.isawaitable(source):
                        source = await source
                    if isinstance(source, RunOutput):

                        async def _single_output(item: Any = source):
                            yield item

                        aiterator: Any = _single_output()
                    else:
                        aiterator = source
                    async for item in aiterator:
                        if isinstance(item, RunOutput):
                            final = item
                            continue
                        if cancelled_now():
                            cancelled = True
                            self._signal_agno_cancel(run_id)
                            break
                        raw_events.append(item)
                        etype = event_type_of(item)
                        if etype in {"RunError", "RunErrorEvent"}:
                            last_error_text = str(
                                getattr(item, "content", None)
                                or getattr(item, "error", None)
                                or ""
                            )
                        if etype == "ModelRequestStarted":
                            model_key = str(getattr(item, "model", "") or "default")
                            model_request_started[model_key] = _time.perf_counter()
                        for mapped in mapper.map(item):
                            await emit(mapped)
            except Exception as exc:
                execution_error = exc
            finally:
                prepared.connectors_closed = True

        if cancelled:
            for event in failure_events(
                mapper,
                title="运行已取消",
                detail="cancelled",
                status="cancelled",
            ):
                await emit(event)
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="cancelled",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": "run_cancelled", "message": "Run was cancelled."},
                usage={},
                raw_status="cancelled",
                final=None,
            )

        if execution_error is not None:
            if isinstance(execution_error, MCPConfigurationError):
                code, message = execution_error.code, execution_error.message
            else:
                code, message = classify_exception(execution_error)
            safe_message = self._redact(message, resolved)
            for event in failure_events(
                mapper, title="运行失败", detail=safe_message, status="error"
            ):
                await emit(event)
            self._record_llm_calls(
                resolved,
                run_id=run_id,
                prepared=prepared,
                raw_events=raw_events,
                final=None,
                model_request_started=model_request_started,
                error=safe_message,
            )
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="error",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": code or "run_failed", "message": safe_message},
                usage={},
                raw_status="error",
                final=None,
            )

        if final is None:
            if last_error_text:
                code = self._classify_error_text(last_error_text)
                message = self._redact(last_error_text, resolved)
            else:
                code = "run_finished_without_output"
                message = "Run finished without a RunOutput."
            if not domain_events or domain_events[-1].type != "run.step":
                for event in failure_events(
                    mapper, title="运行失败", detail=message, status="error"
                ):
                    await emit(event)
            self._record_llm_calls(
                resolved,
                run_id=run_id,
                prepared=prepared,
                raw_events=raw_events,
                final=None,
                model_request_started=model_request_started,
                error=message,
            )
            return self._result(
                prepared,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                status="error",
                content=None,
                structured_output=None,
                requirements=[],
                events=domain_events,
                error={"code": code, "message": message},
                usage={},
                raw_status="error",
                final=None,
            )

        raw_status = self._status_value(final)
        usage = self._usage(final)
        requirements_out: list[RequirementInfo] = []
        structured = None
        content: Any = None
        error: dict[str, Any] | None = None

        if raw_status == "paused":
            raw_reqs = list(
                getattr(final, "active_requirements", None)
                or getattr(final, "requirements", None)
                or []
            )
            for summary in summarize_requirements(raw_reqs):
                requirements_out.append(RequirementInfo.from_dict(summary))
            self._record_paused_approvals(prepared, run_id, requirements_out)
        elif raw_status == "completed":
            if output_schema is not None:
                try:
                    structured = parse_structured_output(final, output_schema)
                    content = None
                except StructuredOutputError as exc:
                    error = exc.to_dict()
                    raw_status = "error"
                    # Keep the raw payload so callers can recover valid JSON the
                    # schema validator rejected (W4-FIX D1 judge fallback).
                    raw_content = getattr(final, "content", None)
                    content = (
                        raw_content.model_dump()
                        if hasattr(raw_content, "model_dump")
                        else raw_content
                    )
            else:
                raw_content = getattr(final, "content", None)
                if hasattr(raw_content, "model_dump"):
                    content = raw_content.model_dump()
                else:
                    content = raw_content
        elif raw_status in {"error", "cancelled"}:
            raw_content = getattr(final, "content", None)
            safe_message = self._redact(
                str(raw_content) if raw_content else "Provider run failed.", resolved
            )
            code = "run_cancelled" if raw_status == "cancelled" else "run_error"
            error = {"code": code, "message": safe_message}
            content = None
        else:
            content = getattr(final, "content", None)

        self._record_llm_calls(
            resolved,
            run_id=run_id,
            prepared=prepared,
            raw_events=raw_events,
            final=final,
            model_request_started=model_request_started,
            error=error.get("message") if error else None,
        )
        return self._result(
            prepared,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            status=raw_status,
            content=content,
            structured_output=structured,
            requirements=requirements_out,
            events=domain_events,
            error=error,
            usage=usage,
            raw_status=raw_status,
            final=final,
        )

    def _result(
        self,
        prepared: _PreparedRun,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        status: str,
        content: Any,
        structured_output: Any,
        requirements: list[RequirementInfo],
        events: list[DomainEvent],
        error: dict[str, Any] | None,
        usage: dict[str, Any],
        raw_status: str | None,
        final: Any,
    ) -> RunResult:
        resolved = prepared.built.resolved
        return RunResult(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            agent_key=prepared.agent_key,
            agent_definition_id=prepared.agent_definition_id or None,
            status=status,
            content=content,
            structured_output=structured_output,
            requirements=requirements,
            events=events,
            error=error,
            usage=usage,
            cache_hit=prepared.built.cache_hit,
            raw_status=raw_status,
            model={
                "provider_id": resolved.provider_id,
                "adapter": resolved.adapter,
                "model": resolved.model,
                "source": resolved.source,
            },
            root=str(prepared.draft_root),
            raw_run_output=final,
        )

    # ------------------------------------------------------------------ #
    # Helpers: status / usage / requirements / LLM records
    # ------------------------------------------------------------------ #
    @staticmethod
    def _status_value(final: Any) -> str:
        status = getattr(final, "status", None)
        value = getattr(status, "value", status)
        return str(value).lower() if value is not None else "error"

    @staticmethod
    def _usage(final: Any) -> dict[str, Any]:
        metrics = getattr(final, "metrics", None)
        if metrics is None:
            return {}
        if hasattr(metrics, "model_dump"):
            raw = metrics.model_dump()
        elif isinstance(metrics, dict):
            raw = metrics
        else:
            raw = {}
        tokens_in = raw.get("input_tokens") or raw.get("prompt_tokens") or 0
        tokens_out = raw.get("output_tokens") or raw.get("completion_tokens") or 0
        total = raw.get("total_tokens") or (tokens_in + tokens_out)
        usage: dict[str, Any] = {
            "tokens_in": int(tokens_in or 0),
            "tokens_out": int(tokens_out or 0),
            "total_tokens": int(total or 0),
        }
        for key in ("duration", "time", "time_to_first_token"):
            if raw.get(key) is not None:
                usage[key] = raw[key]
        return usage

    @staticmethod
    def _get_run_output(agent: Any, *, run_id: str, session_id: str, user_id: str) -> Any:
        getter = getattr(agent, "get_run_output", None)
        if getter is None:
            raise RuntimeExecutionError("agno_api_missing", "Agent.get_run_output is unavailable.")
        return getter(run_id=run_id, session_id=session_id, user_id=user_id)

    @staticmethod
    def _resolve_requirements(loaded: Any, specs: Sequence[Any]) -> list[Any]:
        raw_reqs = list(getattr(loaded, "requirements", None) or [])
        by_id = {str(getattr(req, "id", "")): req for req in raw_reqs}
        resolved: list[Any] = []
        for spec in specs:
            if isinstance(spec, str):
                req = by_id.get(spec)
                if req is None:
                    raise RuntimeExecutionError(
                        "requirement_not_found",
                        f"Requirement {spec} is not active on this run.",
                    )
                resolved.append(req)
                continue
            if not isinstance(spec, Mapping):
                # Already an Agno RunRequirement (T0-01 compatible signature).
                resolved.append(spec)
                continue
            rid = str(spec.get("requirement_id") or spec.get("id") or "")
            req = by_id.get(rid)
            if req is None:
                raise RuntimeExecutionError(
                    "requirement_not_found",
                    f"Requirement {rid or '<missing>'} is not active on this run.",
                )
            if getattr(req, "is_resolved", lambda: False)():
                raise RuntimeExecutionError(
                    "requirement_already_resolved",
                    f"Requirement {rid} was already resolved.",
                )
            action = str(spec.get("action") or "").lower()
            value = spec.get("value")
            note = spec.get("note")
            if note is None and isinstance(value, str):
                note = value
            if action in {"approve", "approval", "confirm"}:
                req.confirm()
                if note is not None:
                    req.confirmation_note = note
            elif action in {"deny", "reject"}:
                req.reject(note)
            elif action in {"answer", "input", "user_input"}:
                AgentRuntime._apply_user_input(req, value)
            elif action == "external_result":
                if not getattr(req, "needs_external_execution", False):
                    raise RuntimeExecutionError(
                        "invalid_requirement_action",
                        "Requirement does not need an external execution result.",
                    )
                req.set_external_execution_result(str(value))
            else:
                raise RuntimeExecutionError(
                    "invalid_requirement_action",
                    f"Unsupported requirement action: {action!r}",
                )
            resolved.append(req)
        return resolved

    @staticmethod
    def _apply_user_input(req: Any, value: Any) -> None:
        needs_input = bool(getattr(req, "needs_user_input", False))
        needs_feedback = bool(getattr(req, "needs_user_feedback", False))
        if needs_feedback and not needs_input:
            selections = value if isinstance(value, Mapping) else {}
            req.provide_user_feedback(dict(selections))
            return
        if not needs_input:
            raise RuntimeExecutionError(
                "invalid_requirement_action",
                "Requirement does not need user input.",
            )
        schema = list(getattr(req, "user_input_schema", None) or [])
        if isinstance(value, Mapping):
            values = dict(value)
        elif len(schema) == 1:
            values = {getattr(schema[0], "name", "answer"): value}
        else:
            raise RuntimeExecutionError(
                "invalid_requirement_action",
                "User input must be an object keyed by question name.",
            )
        req.provide_user_input(values)

    @staticmethod
    def _classify_error_text(text: str) -> str:
        lowered = text.lower()
        if any(
            token in lowered
            for token in (
                "401",
                "invalid api key",
                "unauthorized",
                "authentication",
                "permission denied",
            )
        ):
            return "provider_auth_failed"
        if "timeout" in lowered or "timed out" in lowered:
            return "provider_timeout"
        if any(token in lowered for token in ("connection", "connect", "api key", "provider")):
            return "provider_connection_failed"
        return "run_error"

    @staticmethod
    def _signal_agno_cancel(run_id: str) -> None:
        try:
            from agno.agent import Agent

            Agent.cancel_run(run_id)
        except Exception:
            pass

    def _record_llm_calls(
        self,
        resolved: ResolvedProvider,
        *,
        run_id: str,
        prepared: _PreparedRun,
        raw_events: Sequence[Any],
        final: Any,
        model_request_started: Mapping[str, float],
        error: str | None,
    ) -> None:
        import time as _time

        recorded = 0
        for event in raw_events:
            if event_type_of(event) != "ModelRequestCompleted":
                continue
            model_name = str(getattr(event, "model", None) or resolved.model)
            tokens_in = int(getattr(event, "input_tokens", 0) or 0)
            tokens_out = int(getattr(event, "output_tokens", 0) or 0)
            started = model_request_started.get(model_name) or model_request_started.get("default")
            latency_ms = (
                int((_time.perf_counter() - started) * 1000) if started is not None else None
            )
            payload = build_llm_call_payload(
                resolved,
                run_id=run_id,
                project_id=prepared.project_id,
                ticket_id=prepared.toolbox.context.ticket_id,
                assignment_id=prepared.toolbox.context.assignment_id,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
                ok=error is None,
                error=error,
            )
            payload["model"] = model_name
            self.llm_recorder.record(payload)
            recorded += 1
        if recorded == 0 and final is not None:
            usage = self._usage(final)
            payload = build_llm_call_payload(
                resolved,
                run_id=run_id,
                project_id=prepared.project_id,
                ticket_id=prepared.toolbox.context.ticket_id,
                assignment_id=prepared.toolbox.context.assignment_id,
                tokens_in=int(usage.get("tokens_in") or 0),
                tokens_out=int(usage.get("tokens_out") or 0),
                latency_ms=None,
                ok=error is None,
                error=error,
            )
            self.llm_recorder.record(payload)

    @staticmethod
    def _redact(text: str, resolved: ResolvedProvider | None) -> str:
        from app.agent_runtime.models import resolve_secret

        secrets: list[str] = []
        if resolved is not None:
            with contextlib.suppress(Exception):
                secrets.append(
                    resolve_secret(
                        resolved.api_key_ref,
                        scope=str(getattr(resolved.provider, "scope", "system") or "system"),
                    )
                )
        return scrub_secrets(str(text), secrets)


def _placeholder_unused() -> Any:  # pragma: no cover - keeps imports explicit for linters
    return ALLOWED_RUNTIME_TOOLS
