from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from agno.tools import tool
from runtime_support import agent_by_key

from app.agent_runtime.errors import RequestResolutionError
from app.agent_runtime.hitl import (
    claim_answered_request,
    create_requests_from_requirements,
    resume_from_request,
)
from app.agent_runtime.recording import read_records_from_session
from app.agent_runtime.runtime import AgentRuntime
from app.domain.serialize import public_request_payload


def _make_deploy_tool(calls: list[tuple[str, str]]):
    @tool(requires_confirmation=True)
    def deploy_release(env: str, note: str = "") -> str:
        """Deploy a release. Requires explicit human approval.

        Args:
            env: target environment
            note: release note
        """
        calls.append((env, note))
        return f"deployed {env} with note {note!r}"

    return deploy_release


def _configure_milo_for_tool(project_id: Any, tools_whitelist: list[str]) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo = agent_by_key(session, project_id, "milo")
        milo.tools_whitelist = tools_whitelist
        session.commit()
    finally:
        session.close()


@pytest.fixture
def deploy_calls() -> list[tuple[str, str]]:
    return []


def _pause_run(workspace_env, mock_llm, tmp_path: Path, calls: list[tuple[str, str]]):
    _configure_milo_for_tool(workspace_env["project_id"], ["deploy_release"])
    mock_llm.state.tool_calls = [
        {"name": "deploy_release", "arguments": {"env": "staging", "note": "hello"}}
    ]
    mock_llm.state.reply_text = "Deployed successfully."
    runtime = AgentRuntime(
        data_dir=tmp_path / "data", extra_tools={"deploy_release": _make_deploy_tool(calls)}
    )
    return runtime, runtime.start_run(
        workspace_env["agents"]["milo"],
        "Deploy staging now.",
        root=tmp_path / "draft",
    )


def test_hitl_pause_create_request_card_restart_resume_and_idempotency(
    workspace_env, mock_llm, tmp_path: Path, deploy_calls
) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Card, Request

    _runtime, paused = _pause_run(workspace_env, mock_llm, tmp_path, deploy_calls)
    assert paused.status == "paused"
    assert paused.raw_status == "paused"
    assert len(paused.requirements) == 1
    requirement = paused.requirements[0]
    assert requirement.kind == "approval"
    assert requirement.tool_name == "deploy_release"
    assert requirement.tool_args == {"env": "staging", "note": "hello"}
    assert deploy_calls == []

    events_before = [event for event in paused.events if event.type == "run.step"]
    assert any("requirements" in event.data for event in events_before)
    assert any(
        event.type == "bot.status" and event.data["status"] == "waiting"
        for event in paused.events
    )

    session = get_session_factory()()
    created = create_requests_from_requirements(
        session,
        project_id=workspace_env["project_id"],
        requirements=paused.requirements,
        run_id=paused.run_id,
        session_id=paused.session_id,
        agent_key=paused.agent_key,
        agent_definition_id=paused.agent_definition_id,
        user_id=paused.user_id,
        root=paused.root,
    )
    session.commit()
    assert len(created) == 1
    request_id = created[0].request_id
    card_id = created[0].card_id
    request = session.get(Request, uuid.UUID(request_id))
    card = session.get(Card, uuid.UUID(card_id))
    assert request is not None and card is not None
    assert request.kind == "approval" and request.status == "pending"
    assert request.requirement_id == requirement.requirement_id
    assert request.run_id == paused.run_id
    assert card.kind == "approval" and card.state == "pending"
    assert card.request_id == request.id and request.card_id == card.id
    assert card.payload["title"]
    assert card.payload["blast_radius"]
    assert {action["id"] for action in card.payload["actions"]} >= {"approve", "deny"}
    assert card.payload["evidence"]
    # internal requirement mapping is not public
    assert "requirement_id" not in public_request_payload(request.payload)
    assert "_runtime" not in public_request_payload(request.payload)
    session.close()

    # Simulate process restart: new runtime instance, empty cache, new Agno DB handle
    from app.agent_runtime.agno_db import reset_agno_db

    reset_agno_db()
    restarted = AgentRuntime(
        data_dir=tmp_path / "data",
        extra_tools={"deploy_release": _make_deploy_tool(deploy_calls)},
    )
    events_after: list[Any] = []
    session = get_session_factory()()
    try:
        resumed = resume_from_request(
            session,
            restarted,
            request_id,
            "approve",
            "approved by owner",
            event_callback=events_after.append,
        )
        assert resumed.accepted is True
        assert resumed.idempotent is False
        assert resumed.status == "completed"
        assert resumed.run_result is not None
        assert resumed.run_result.status == "completed"
        assert resumed.run_result.content == "Deployed successfully."
        assert deploy_calls == [("staging", "hello")]
        assert any(event.type == "run.step" for event in events_after)
        session.expire_all()
        request = session.get(Request, uuid.UUID(request_id))
        card = session.get(Card, uuid.UUID(card_id))
        assert request.status == "answered" and request.action == "approve"
        assert card.state == "answered"
        tools, llms = read_records_from_session(session, paused.run_id)
        deploy_rows = [row for row in tools if row.tool_name == "deploy_release"]
        assert len(deploy_rows) == 1
        assert deploy_rows[0].ok is True
        assert paused.run_id in {row.run_id for row in tools}
        assert all(row.run_id == paused.run_id for row in llms)
    finally:
        session.close()

    # Duplicate same-answer resume is idempotent and never calls continue_run again
    requests_before = len(mock_llm.state.requests)
    session = get_session_factory()()
    try:
        duplicate = resume_from_request(
            session, restarted, request_id, "approve", "approved by owner"
        )
        assert duplicate.accepted is True
        assert duplicate.idempotent is True
        assert duplicate.run_result is None
        assert deploy_calls == [("staging", "hello")]
        assert len(mock_llm.state.requests) == requests_before

        with pytest.raises(RequestResolutionError) as exc:
            resume_from_request(session, restarted, request_id, "deny", "no")
        assert exc.value.code == "request_already_answered"
        session.rollback()
    finally:
        session.close()


def test_claim_expiry_cancel_and_validation(
    workspace_env, mock_llm, tmp_path: Path, deploy_calls
) -> None:
    from app.agent_runtime.types import RequirementInfo
    from app.core.db import get_session_factory
    from app.domain.models import Request

    requirement = RequirementInfo(
        requirement_id=str(uuid.uuid4()),
        kind="approval",
        pause_type="confirmation",
        tool_name="deploy_release",
    )
    session = get_session_factory()()
    try:
        created = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=[requirement],
            run_id=str(uuid.uuid4()),
            session_id="sess_x",
            agent_key="milo",
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        session.commit()
        with pytest.raises(RequestResolutionError) as exc:
            claim_answered_request(session, created[0].request_id, "approve")
        assert exc.value.code == "request_expired"
        session.commit()
        assert session.get(Request, uuid.UUID(created[0].request_id)).status == "expired"

        # cancelled and invalid-action paths
        created2 = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=[requirement],
            run_id=str(uuid.uuid4()),
            session_id="sess_y",
            agent_key="milo",
        )
        session.commit()
        req2 = session.get(Request, uuid.UUID(created2[0].request_id))
        req2.status = "cancelled"
        session.commit()
        with pytest.raises(RequestResolutionError) as exc:
            claim_answered_request(session, created2[0].request_id, "approve")
        assert exc.value.code == "request_cancelled"

        created3 = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=[requirement],
            run_id=str(uuid.uuid4()),
            session_id="sess_z",
            agent_key="milo",
        )
        session.commit()
        with pytest.raises(RequestResolutionError) as exc:
            claim_answered_request(session, created3[0].request_id, "answer", {"x": 1})
        assert exc.value.code == "invalid_action"
    finally:
        session.close()


def test_concurrent_resume_claims_exactly_once(
    workspace_env, mock_llm, tmp_path: Path, deploy_calls
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.agent_runtime.types import RequirementInfo, RunResult
    from app.core.db import get_session_factory

    _runtime, paused = _pause_run(workspace_env, mock_llm, tmp_path, deploy_calls)
    assert paused.status == "paused"
    session = get_session_factory()()
    try:
        created = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=[
                RequirementInfo(
                    requirement_id=paused.requirements[0].requirement_id,
                    kind="approval",
                    pause_type="confirmation",
                    tool_name="deploy_release",
                )
            ],
            run_id=paused.run_id,
            session_id=paused.session_id,
            agent_key="milo",
            agent_definition_id=paused.agent_definition_id,
            user_id=paused.user_id,
            root=paused.root,
        )
        session.commit()
    finally:
        session.close()
    request_id = created[0].request_id

    class StubRuntime:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def continue_run(self, agent_ref: Any, **kwargs: Any) -> RunResult:
            self.calls.append(kwargs["run_id"])
            return RunResult(
                run_id=kwargs["run_id"],
                session_id=kwargs["session_id"],
                user_id="owner_hash_test",
                agent_key="milo",
                agent_definition_id=str(agent_ref),
                status="completed",
                content="ok",
            )

    stub = StubRuntime()
    barrier = Barrier(2)

    def worker() -> Any:
        worker_session = get_session_factory()()
        try:
            barrier.wait(timeout=5)
            return resume_from_request(worker_session, stub, request_id, "approve", "yes")
        finally:
            worker_session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        results = [future.result(timeout=20) for future in futures]
    assert sorted(result.idempotent for result in results) == [False, True]
    assert len(stub.calls) == 1
    assert stub.calls == [paused.run_id]


def test_question_tool_pauses_and_resumes_with_user_input(
    workspace_env, mock_llm, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    answers: list[str] = []

    @tool(requires_user_input=True, user_input_fields=["color"])
    def ask_owner(color: str = "") -> str:
        """Ask the owner which color to use.

        Args:
            color: preferred color
        """
        answers.append(color)
        return f"color={color}"

    _configure_milo_for_tool(workspace_env["project_id"], ["ask_owner"])
    mock_llm.state.tool_calls = [{"name": "ask_owner", "arguments": {}}]
    mock_llm.state.reply_text = "Got the color."
    runtime = AgentRuntime(
        data_dir=tmp_path / "data", extra_tools={"ask_owner": ask_owner}
    )
    paused = runtime.start_run(
        workspace_env["agents"]["milo"], "ask the owner", root=tmp_path / "draft"
    )
    assert paused.status == "paused", paused.to_dict()
    assert len(paused.requirements) == 1
    req = paused.requirements[0]
    assert req.kind == "question"
    assert req.needs_user_input is True
    assert [q["name"] for q in req.questions] == ["color"]
    assert answers == []

    session = get_session_factory()()
    try:
        created = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=paused.requirements,
            run_id=paused.run_id,
            session_id=paused.session_id,
            agent_key=paused.agent_key,
            agent_definition_id=paused.agent_definition_id,
            user_id=paused.user_id,
            root=paused.root,
        )
        session.commit()
        resumed = resume_from_request(
            session, runtime, created[0].request_id, "answer", {"color": "orange"}
        )
        assert resumed.accepted is True
        assert resumed.status == "completed", resumed.to_dict()
        assert resumed.run_result is not None
        assert resumed.run_result.content == "Got the color."
        assert answers == ["orange"]
    finally:
        session.close()


def test_question_requirement_mapping_and_resume_flow(
    workspace_env, mock_llm, tmp_path: Path
) -> None:
    from app.agent_runtime.types import RequirementInfo
    from app.core.db import get_session_factory
    from app.domain.models import Card, Request

    # mapping shape (question card payload)
    session = get_session_factory()()
    try:
        question = RequirementInfo(
            requirement_id=str(uuid.uuid4()),
            kind="question",
            pause_type="user_input",
            tool_name="ask_owner",
            needs_user_input=True,
            questions=[
                {"name": "color", "type": "string", "description": "主色", "required": True}
            ],
        )
        created = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=[question],
            run_id=str(uuid.uuid4()),
            session_id="sess_q",
            agent_key="milo",
        )
        session.commit()
        request = session.get(Request, uuid.UUID(created[0].request_id))
        card = session.get(Card, uuid.UUID(created[0].card_id))
        assert request.kind == "question"
        assert card.kind == "question"
        assert card.payload["title"]
        assert card.payload["questions"] == [
            {"id": "color", "label": "主色", "type": "string", "required": True}
        ]
        # answering requires a value
        claim = claim_answered_request(session, created[0].request_id, "answer", {"color": "橙"})
        assert claim.claimed is True
        session.commit()
        again = claim_answered_request(session, created[0].request_id, "answer", {"color": "橙"})
        assert again.idempotent is True and again.claimed is False
        with pytest.raises(RequestResolutionError) as exc:
            claim_answered_request(session, created[0].request_id, "answer", {"color": "蓝"})
        assert exc.value.code == "request_already_answered"
        session.rollback()
    finally:
        session.close()
