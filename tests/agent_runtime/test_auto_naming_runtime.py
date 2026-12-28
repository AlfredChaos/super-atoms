# ruff: noqa: RUF001 - Chinese fixtures keep their native punctuation.
"""Offline end-to-end check: auto-naming through the real runtime + system provider.

Uses the loopback MockLLMServer from runtime_support; no network calls.
"""

from __future__ import annotations

import json
import logging

import pytest

from app.agent_runtime import dispatch
from app.agent_runtime.prompts import ProjectNaming

OWNER_HASH = "owner_hash_test"
USER_REQUEST = "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单"


def _make_naming_target() -> tuple[str, str]:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Message
    from app.domain.templates import DEFAULT_PROJECT_NAME
    from app.domain.workspace import create_project, ensure_owner

    session = get_session_factory()()
    try:
        ensure_owner(session, OWNER_HASH)
        project = create_project(
            session,
            OWNER_HASH,
            name=DEFAULT_PROJECT_NAME,
            description="",
            priority="P1",
            tags=[],
        )
        session.flush()
        conversation = create_conversation(session, project, title=None)
        session.add(
            Message(
                project_id=project.id,
                conversation_id=conversation.id,
                role="user",
                status="completed",
                queue_order=1,
                content=USER_REQUEST,
            )
        )
        session.commit()
        return str(project.id), str(conversation.id)
    finally:
        session.close()


def _read_names(project_id: str, conversation_id: str) -> tuple[str, str, str]:
    from app.core.db import get_session_factory
    from app.domain.models import Conversation, Project

    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        conversation = session.get(Conversation, conversation_id)
        assert project is not None and conversation is not None
        return project.name, project.description, conversation.title
    finally:
        session.close()


def test_auto_name_uses_system_provider_via_runtime(
    runtime_env, db_url: str
) -> None:
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_naming_target()
    runtime_env.state.reply_text = json.dumps(
        {
            "project_name": "山野咖啡官网",
            "project_summary": "山野咖啡品牌官网，含菜单和到店预约表单。",
            "conversation_title": "山野咖啡官网",
        },
        ensure_ascii=False,
    )
    dispatch.reset_default_runtime()
    try:
        outcome = auto_name_project(project_id, conversation_id)
    finally:
        dispatch.reset_default_runtime()
    assert outcome == "renamed"
    assert len(runtime_env.state.requests) == 1
    assert runtime_env.state.requests[0]["model"] == "mock-model"
    assert _read_names(project_id, conversation_id) == (
        "山野咖啡官网",
        "山野咖啡品牌官网，含菜单和到店预约表单。",
        "山野咖啡官网",
    )


def test_auto_name_after_milo_decision_run_does_not_reuse_milo_schema(
    runtime_env, db_url: str
) -> None:
    """Regression: a cached Milo agent built for MiloDecision must not serve naming."""
    from app.agent_runtime import dispatch
    from app.agent_runtime.prompts import MiloDecision
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_naming_target()
    runtime_env.state.reply_text = json.dumps(
        {
            "outcome": "accept",
            "reason": "clear feature request",
            "matched_rule": None,
            "confidence": 0.9,
            "needs_approval": False,
        }
    )
    dispatch.reset_default_runtime()
    try:
        runtime = dispatch.get_default_runtime()
        decision = runtime.start_run(
            {"project_id": project_id, "key": "milo"},
            "build a todo app",
            output_schema=MiloDecision,
            use_json_mode=True,
        )
        assert decision.status == "completed"
        assert isinstance(decision.structured_output, MiloDecision)

        runtime_env.state.reply_text = json.dumps(
            {
                "project_name": "山野咖啡官网",
                "project_summary": "山野咖啡品牌官网，含菜单和到店预约表单。",
                "conversation_title": "山野咖啡官网",
            },
            ensure_ascii=False,
        )
        outcome = auto_name_project(project_id, conversation_id)
    finally:
        dispatch.reset_default_runtime()
    assert outcome == "renamed"
    assert _read_names(project_id, conversation_id) == (
        "山野咖啡官网",
        "山野咖啡品牌官网，含菜单和到店预约表单。",
        "山野咖啡官网",
    )


def test_auto_name_invalid_llm_json_keeps_placeholders(
    runtime_env,
    db_url: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_naming_target()
    runtime_env.state.reply_text = "this is not json"
    dispatch.reset_default_runtime()
    try:
        with caplog.at_level(logging.WARNING, logger="super_atoms.worker.naming"):
            outcome = auto_name_project(project_id, conversation_id)
    finally:
        dispatch.reset_default_runtime()
    assert outcome == "failed"
    assert len(runtime_env.state.requests) == 1
    assert _read_names(project_id, conversation_id) == ("未命名项目", "", "新会话")
    assert any(
        record.name == "super_atoms.worker.naming" and record.levelno == logging.WARNING
        for record in caplog.records
    )
    # Schema registration smoke check (imported here to keep top-level light).
    from app.agent_runtime import prompts

    assert prompts._SCHEMAS["ProjectNaming"] is ProjectNaming
