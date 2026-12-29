"""W6-4 Milo tool and skill extension tests.

Covers read-only (A) and low-risk write (B) tools, owner/project isolation,
validation failures, capability-boundary regression and built-in skills.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from app.agent_runtime.milo_tools import (
    MILO_READ_TOOLS,
    MILO_TOOL_NAMES,
    MILO_WRITE_TOOLS,
    MiloToolContext,
    make_milo_tools,
    reset_milo_context,
    set_milo_context,
)

SENSITIVE_KEY_PARTS = (
    "secret",
    "token",
    "password",
    "api_key",
    "apikey",
    "authorization",
    "mcp_url",
    "credential",
)


@contextmanager
def _milo_ctx(
    owner: str, project_id: Any, conversation_id: Any = None
) -> Iterator[None]:
    token = set_milo_context(
        MiloToolContext(
            owner_token_hash=owner,
            project_id=str(project_id) if project_id else None,
            conversation_id=str(conversation_id) if conversation_id else None,
        )
    )
    try:
        yield
    finally:
        reset_milo_context(token)


def _collect_keys(value: Any, keys: set[str] | None = None) -> set[str]:
    found = keys if keys is not None else set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key).lower())
            _collect_keys(item, found)
    elif isinstance(value, list):
        for item in value:
            _collect_keys(item, found)
    return found


def _assert_no_sensitive_keys(value: Any) -> None:
    for key in _collect_keys(value):
        assert not any(part in key for part in SENSITIVE_KEY_PARTS), key


@pytest.fixture
def milo_env(migrated_db: str) -> dict[str, Any]:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.issues import add_dependency
    from app.domain.issues import create_issue as domain_create_issue
    from app.domain.models import (
        Assignment,
        ConnectorAccount,
        ProjectEvent,
        Ticket,
        Version,
    )
    from app.domain.schedules import create_schedule as domain_create_schedule
    from app.domain.skills import install_builtin_skills
    from app.domain.workspace import create_project, ensure_owner

    owner_a = "owner_hash_w6_a"
    owner_b = "owner_hash_w6_b"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_a)
        ensure_owner(session, owner_b)
        project_a = create_project(
            session,
            owner_a,
            name="A 项目",
            description="A 项目背景",
            priority="P1",
            tags=["alpha"],
        )
        project_a2 = create_project(
            session,
            owner_a,
            name="A 项目二",
            description="第二个项目",
            priority="P3",
            tags=[],
        )
        project_b = create_project(
            session,
            owner_b,
            name="B 项目",
            description="B 项目背景",
            priority="P2",
            tags=["beta"],
        )
        install_builtin_skills(session, owner_a)
        conversation_a = create_conversation(session, project_a, title="A 会话")
        conversation_b = create_conversation(session, project_b, title="B 会话")
        issue_a1, _ = domain_create_issue(
            session,
            project_a,
            title="任务一",
            description="描述一",
            priority="high",
            labels=["core"],
            acceptance_checklist=[{"text": "验收一"}],
            auto_dispatch=False,
        )
        issue_a2, _ = domain_create_issue(
            session,
            project_a,
            title="任务二",
            description="描述二",
            priority="low",
            auto_dispatch=False,
        )
        issue_a3, _ = domain_create_issue(
            session,
            project_a,
            title="任务三",
            description="描述三",
            auto_dispatch=False,
        )
        issue_b, _ = domain_create_issue(
            session, project_b, title="B 任务", auto_dispatch=False
        )
        add_dependency(session, issue_a2, str(issue_a1.id))

        version_a = Version(
            project_id=project_a.id,
            number=1,
            status="verified",
            branch="main",
            summary="首个版本",
            files={
                "index.html": "<h1>hi</h1>",
                "src/App.tsx": "export default 1",
            },
            entry_file="index.html",
            eval_score="2/3",
            eval_detail={
                "checks": [
                    {"item": "a", "result": "pass", "evidence": "ok"},
                    {"item": "b", "result": "pass", "evidence": "ok"},
                    {"item": "c", "result": "fail", "evidence": "no"},
                ]
            },
            verified_at=datetime.now(UTC),
        )
        session.add(version_a)
        session.flush()
        project_a.head_version_id = version_a.id
        project_a.published_version_id = version_a.id
        conversation_a.current_version_id = version_a.id
        session.flush()

        ticket = Ticket(
            project_id=project_a.id,
            source_type="chat",
            stage="working",
            title="构建页面",
            conversation_id=conversation_a.id,
        )
        session.add(ticket)
        session.flush()
        assignment = Assignment(
            project_id=project_a.id,
            ticket_id=ticket.id,
            worker="nova",
            status="running",
            attempt=1,
        )
        session.add(assignment)
        session.flush()
        session.add(
            ProjectEvent(
                project_id=project_a.id,
                type="run.step",
                conversation_id=conversation_a.id,
                payload={
                    "ticket_id": str(ticket.id),
                    "assignment_id": str(assignment.id),
                    "agent_key": "nova",
                    "step_index": 1,
                    "title": "读取项目",
                    "status": "done",
                },
            )
        )
        session.add(
            ProjectEvent(
                project_id=project_a.id,
                type="run.step",
                conversation_id=conversation_a.id,
                payload={
                    "ticket_id": str(ticket.id),
                    "assignment_id": str(assignment.id),
                    "agent_key": "pip",
                    "step_index": 2,
                    "title": "验收",
                    "status": "working",
                },
            )
        )
        schedule_a = domain_create_schedule(
            session,
            project_a,
            name="每日巡检",
            cron="0 9 * * *",
            timezone="Asia/Shanghai",
            instruction="检查站点",
        )
        domain_create_schedule(
            session,
            project_b,
            name="B 巡检",
            cron="0 10 * * *",
            timezone="UTC",
            instruction="检查 B",
        )
        connector_ok = ConnectorAccount(
            owner_token_hash=owner_a,
            toolkit="gmail",
            external_account_id="ext-a",
            display_name="Gmail A",
            status="connected",
            scopes=["mail"],
            metadata_json={
                "session_token": "super-secret-token-value",
                "access_token": "access-token-value",
                "mcp_url": "http://secret.internal",
                "safe": "visible",
            },
            is_mock=False,
        )
        connector_error = ConnectorAccount(
            owner_token_hash=owner_a,
            toolkit="slack",
            external_account_id="ext-slack",
            display_name="Slack A",
            status="error",
            scopes=[],
            metadata_json={},
            is_mock=False,
        )
        connector_b = ConnectorAccount(
            owner_token_hash=owner_b,
            toolkit="gmail",
            external_account_id="ext-b",
            display_name="Gmail B",
            status="connected",
            scopes=[],
            metadata_json={},
            is_mock=False,
        )
        session.add_all([connector_ok, connector_error, connector_b])
        session.commit()
        env = {
            "owner_a": owner_a,
            "owner_b": owner_b,
            "project_a": project_a.id,
            "project_a2": project_a2.id,
            "project_b": project_b.id,
            "conversation_a": conversation_a.id,
            "conversation_b": conversation_b.id,
            "issue_a1": issue_a1.id,
            "issue_a2": issue_a2.id,
            "issue_a3": issue_a3.id,
            "issue_b": issue_b.id,
            "version_a": version_a.id,
            "schedule_a": schedule_a.id,
            "ticket_a": ticket.id,
            "connector_ok": connector_ok.id,
        }
        return env
    finally:
        session.close()


def test_milo_tool_whitelist_excludes_high_risk_and_destructive_capabilities() -> None:
    assert len(MILO_TOOL_NAMES) == len(set(MILO_TOOL_NAMES))
    assert MILO_READ_TOOLS.isdisjoint(MILO_WRITE_TOOLS)
    assert set(MILO_TOOL_NAMES) == MILO_READ_TOOLS | MILO_WRITE_TOOLS

    forbidden = (
        "publish",
        "unpublish",
        "oauth",
        "provider",
        "rotate",
        "eval",
        "delete",
        "exec",
        "shell",
        "file",
        "webhook",
        "secret",
        "credential",
    )
    for name in MILO_TOOL_NAMES:
        lowered = name.lower()
        assert not any(token in lowered for token in forbidden), name
        if lowered.startswith("remove_"):
            assert name == "remove_issue_dependency", name

    tools = make_milo_tools()
    names = {
        str(getattr(item, "name", None) or getattr(item, "__name__", ""))
        for item in tools
    }
    assert names == set(MILO_TOOL_NAMES)
    assert len(tools) == len(MILO_TOOL_NAMES)
    assert "publish" not in names and "delete_project" not in names


def test_readonly_tools_success_and_cross_owner_isolation(milo_env: dict[str, Any]) -> None:
    from app.agent_runtime.milo_tools import (
        get_issue,
        get_issue_dag,
        get_project,
        get_project_overview,
        get_version,
        list_agents,
        list_connectors,
        list_conversations,
        list_issues,
        list_schedules,
        list_skills,
        list_versions,
    )

    env = milo_env
    with _milo_ctx(env["owner_a"], env["project_a"], env["conversation_a"]):
        project = get_project(str(env["project_a"]))
        assert project["ok"] is True
        assert project["project"]["name"] == "A 项目"
        assert project["project"]["description"] == "A 项目背景"
        assert project["project"]["tags"] == ["alpha"]
        assert project["project"]["priority"] == "P1"
        assert project["project"]["version_count"] == 1
        assert project["project"]["current_branch"] == "main"
        assert project["project"]["issue_progress"] == {
            "done": 0,
            "total": 3,
            "todo": 3,
            "in_progress": 0,
            "in_review": 0,
        }
        _assert_no_sensitive_keys(project)

        cross = get_project(str(env["project_b"]))
        assert cross["ok"] is False
        assert cross["error"]["code"] == "project_not_found"
        unknown = get_project("00000000-0000-0000-0000-000000000000")
        assert unknown["error"]["code"] == "project_not_found"

        issue = get_issue(str(env["issue_a1"]))
        assert issue["ok"] is True
        detail = issue["issue"]
        assert detail["title"] == "任务一"
        assert detail["description"] == "描述一"
        assert detail["priority"] == "high"
        assert detail["labels"] == ["core"]
        assert detail["status"] == "todo"
        assert detail["acceptance_checklist"] == [
            {"id": "c1", "text": "验收一", "done": False}
        ]
        assert detail["acceptance"] == detail["acceptance_checklist"]
        assert detail["dependencies"] == []
        assert detail["assignee_type"] == "none"

        issue2 = get_issue(str(env["issue_a2"]))
        assert issue2["ok"] is True
        assert [item["key"] for item in issue2["issue"]["dependencies"]] == [
            issue2["issue"]["dependencies"][0]["key"]
        ]
        assert issue2["issue"]["dependencies"][0]["id"] == str(env["issue_a1"])

        cross_issue = get_issue(str(env["issue_b"]))
        assert cross_issue["ok"] is False
        assert cross_issue["error"]["code"] == "issue_not_found"
        assert get_issue("not-a-uuid")["error"]["code"] == "issue_not_found"

        todos = list_issues(str(env["project_a"]), status="todo")
        assert todos["ok"] is True and todos["count"] == 3
        done = list_issues(str(env["project_a"]), status="done")
        assert done["ok"] is True and done["count"] == 0
        bad_status = list_issues(str(env["project_a"]), status="blocked")
        assert bad_status["ok"] is False
        assert bad_status["error"]["code"] == "validation_error"
        assert list_issues(str(env["project_b"]))["error"]["code"] == "project_not_found"

        dag = get_issue_dag(str(env["project_a"]))
        assert dag["ok"] is True
        assert dag["count"] == 3
        keys_by_id = {node["id"]: node["key"] for node in dag["nodes"]}
        assert dag["edges"] == [
            {
                "from": str(env["issue_a1"]),
                "to": str(env["issue_a2"]),
                "from_key": keys_by_id[str(env["issue_a1"])],
                "to_key": keys_by_id[str(env["issue_a2"])],
            }
        ]
        assert dag["layers"] == [
            [keys_by_id[str(env["issue_a1"])], keys_by_id[str(env["issue_a3"])]],
            [keys_by_id[str(env["issue_a2"])]],
        ]
        assert get_issue_dag(str(env["project_b"]))["error"]["code"] == "project_not_found"

        versions = list_versions(str(env["project_a"]))
        assert versions["ok"] is True and versions["count"] == 1
        version_item = versions["versions"][0]
        assert version_item["number"] == 1
        assert version_item["status"] == "verified"
        assert version_item["checks"] == {"pass": 2, "total": 3}
        assert version_item["is_published"] is True
        assert version_item["is_head"] is True
        assert version_item["created_at"]
        assert list_versions(str(env["project_b"]))["error"]["code"] == (
            "project_not_found"
        )

        version = get_version(str(env["version_a"]))
        assert version["ok"] is True
        payload = version["version"]
        assert payload["file_count"] == 2
        assert payload["total_bytes"] > 0
        assert {entry["path"] for entry in payload["files"]} == {
            "index.html",
            "src/App.tsx",
        }
        assert all("content" not in entry for entry in payload["files"])
        assert payload["checks"] == {"pass": 2, "total": 3}
        assert get_version("bad-id")["error"]["code"] == "version_not_found"
        assert get_version(str(env["version_a"]))["ok"] is True

        overview = get_project_overview(str(env["project_a"]))
        assert overview["ok"] is True
        view = overview["overview"]
        assert 2 <= len(view["project"]["key"]) <= 4
        assert view["current"]["branch"] == "main"
        assert view["current"]["version_id"] == str(env["version_a"])
        assert view["head_version"]["id"] == str(env["version_a"])
        assert view["published"]["version_id"] == str(env["version_a"])
        assert view["run_steps"]["total"] == 2
        assert view["run_steps"]["completed"] == 1
        assert view["run_steps"]["in_progress"] == 1
        assert view["active_work"]["tickets"]["active_count"] == 1
        assert view["active_work"]["tickets"]["by_stage"]["working"] == 1
        assert view["active_work"]["assignments"]["running"] == 1
        assert view["active_work"]["assignments"]["items"][0]["run_id"] is None
        assert view["issue_progress"]["total"] == 3
        assert get_project_overview(str(env["project_b"]))["error"]["code"] == (
            "project_not_found"
        )

        schedules = list_schedules(str(env["project_a"]))
        assert schedules["ok"] is True
        assert [item["id"] for item in schedules["schedules"]] == [
            str(env["schedule_a"])
        ]
        assert schedules["schedules"][0]["cron"] == "0 9 * * *"
        assert list_schedules(str(env["project_b"]))["error"]["code"] == (
            "project_not_found"
        )

        conversations = list_conversations(str(env["project_a"]))
        assert conversations["ok"] is True
        assert [item["id"] for item in conversations["conversations"]] == [
            str(env["conversation_a"])
        ]
        assert list_conversations(str(env["project_b"]))["error"]["code"] == (
            "project_not_found"
        )

        agents = list_agents()
        assert agents["ok"] is True
        agent_keys = {item["key"] for item in agents["agents"]}
        assert {"milo", "nova", "pip", "scout"} <= agent_keys
        assert all(
            item["project_id"] == str(env["project_a"]) for item in agents["agents"]
        )
        assert all("model_config" not in item for item in agents["agents"])
        _assert_no_sensitive_keys(agents)

        skills = list_skills()
        assert skills["ok"] is True
        skill_slugs = {item["slug"] for item in skills["skills"]}
        assert {"atomsdb-client", "project-kickoff", "project-brief", "weekly-status"} <= (
            skill_slugs
        )
        assert all("files" not in item for item in skills["skills"])
        _assert_no_sensitive_keys(skills)

        connectors = list_connectors()
        assert connectors["ok"] is True
        assert [item["id"] for item in connectors["connectors"]] == [
            str(env["connector_ok"])
        ]
        assert connectors["connectors"][0]["toolkit"] == "gmail"
        assert connectors["connectors"][0]["status"] == "connected"
        dumped = json.dumps(connectors)
        assert "super-secret-token-value" not in dumped
        assert "access-token-value" not in dumped
        assert "http://secret.internal" not in dumped
        assert "session_token" not in dumped
        _assert_no_sensitive_keys(connectors)

    # Cross-owner context cannot see A's version.
    with _milo_ctx(
        env["owner_b"], env["project_b"], env["conversation_b"]
    ):
        assert get_version(str(env["version_a"]))["error"]["code"] == (
            "version_not_found"
        )
        assert get_project(str(env["project_a"]))["error"]["code"] == (
            "project_not_found"
        )
        b_connectors = list_connectors()
        assert b_connectors["ok"] is True
        assert all(item["display_name"] == "Gmail B" for item in b_connectors["connectors"])


def test_update_project_and_issue_validation(milo_env: dict[str, Any]) -> None:
    from app.agent_runtime.milo_tools import update_issue, update_project

    env = milo_env
    with _milo_ctx(env["owner_a"], env["project_a"], env["conversation_a"]):
        updated = update_project(str(env["project_a"]), name="改名项目")
        assert updated["ok"] is True
        assert updated["project"]["name"] == "改名项目"
        assert updated["project"]["description"] == "A 项目背景"
        assert updated["project"]["tags"] == ["alpha"]
        assert updated["project"]["priority"] == "P1"

        updated2 = update_project(
            str(env["project_a"]),
            description="新的长背景",
            tags=["alpha", "beta", "alpha"],
            priority="P0",
            status="completed",
        )
        assert updated2["ok"] is True
        assert updated2["project"]["description"] == "新的长背景"
        assert updated2["project"]["tags"] == ["alpha", "beta"]
        assert updated2["project"]["priority"] == "P0"
        assert updated2["project"]["status"] == "completed"

        from sqlalchemy import select

        from app.core.db import get_session_factory
        from app.domain.models import ProjectEvent

        session = get_session_factory()()
        try:
            events = list(
                session.scalars(
                    select(ProjectEvent)
                    .where(
                        ProjectEvent.project_id == env["project_a"],
                        ProjectEvent.type == "project.updated",
                    )
                    .order_by(ProjectEvent.seq.asc())
                ).all()
            )
            changed_payloads = [
                (event.payload or {}).get("changed_fields") for event in events
            ]
            assert ["name"] in changed_payloads
            assert ["description", "tags", "priority", "status"] in changed_payloads
        finally:
            session.close()

        assert update_project(str(env["project_a"]), description="x" * 4001)[
            "error"
        ]["code"] == "validation_error"
        assert update_project(str(env["project_a"]), name="  ")[
            "error"
        ]["code"] == "validation_error"
        assert update_project(str(env["project_a"]), priority="PX")[
            "error"
        ]["code"] == "validation_error"
        assert update_project(str(env["project_a"]), status="archived")[
            "error"
        ]["code"] == "validation_error"
        assert update_project(str(env["project_a"]))["error"]["code"] == (
            "validation_error"
        )
        assert update_project(str(env["project_b"]), name="越权")["error"]["code"] == (
            "project_not_found"
        )

        issue = update_issue(
            str(env["issue_a2"]),
            title="新任务二",
            description="新描述",
            acceptance="可演示",
            priority="medium",
            labels=["ui", "ui"],
            status="in_progress",
            assignee="nova",
        )
        assert issue["ok"] is True
        detail = issue["issue"]
        assert detail["title"] == "新任务二"
        assert detail["description"] == "新描述"
        assert detail["priority"] == "medium"
        assert detail["labels"] == ["ui"]
        assert detail["status"] == "in_progress"
        assert detail["assignee_type"] == "agent"
        assert detail["assignee_agent_key"] == "nova"

        from app.agent_runtime.milo_tools import get_issue

        fetched = get_issue(str(env["issue_a2"]))
        assert fetched["issue"]["acceptance_checklist"] == [
            {"id": "c1", "text": "可演示", "done": False}
        ]

        checklist = update_issue(
            str(env["issue_a2"]),
            acceptance=[{"item": "打开页面"}, "提交表单"],
            assignee="owner",
        )
        assert checklist["ok"] is True
        assert (
            checklist["issue"]["assignee_type"] == "owner"
        )
        fetched = get_issue(str(env["issue_a2"]))
        assert [item["text"] for item in fetched["issue"]["acceptance_checklist"]] == [
            "打开页面",
            "提交表单",
        ]

        cleared = update_issue(str(env["issue_a2"]), assignee="none")
        assert cleared["ok"] is True
        assert cleared["issue"]["assignee_type"] == "none"

        bad_status = update_issue(str(env["issue_a2"]), status="blocked")
        assert bad_status["ok"] is False
        assert bad_status["error"]["code"] == "validation_error"
        done_guard = update_issue(str(env["issue_a2"]), status="done")
        assert done_guard["ok"] is False
        assert done_guard["error"]["code"] == "validation_error"
        from app.agent_runtime.milo_tools import get_issue

        still_in_progress = get_issue(str(env["issue_a2"]))
        assert still_in_progress["issue"]["status"] == "in_progress"
        bad_assignee = update_issue(str(env["issue_a2"]), assignee="ghost")
        assert bad_assignee["ok"] is False
        assert bad_assignee["error"]["code"] == "invalid_assignee"
        assert update_issue(str(env["issue_a2"]))["error"]["code"] == (
            "validation_error"
        )
        assert update_issue(str(env["issue_b"]), title="越权")["error"]["code"] == (
            "issue_not_found"
        )
        assert update_issue(str(env["issue_a2"]), acceptance={"bad": 1})[
            "error"
        ]["code"] == "validation_error"


def test_remove_issue_dependency_is_symmetric_and_scoped(
    milo_env: dict[str, Any],
) -> None:
    from app.agent_runtime.milo_tools import (
        add_issue_dependency,
        remove_issue_dependency,
    )

    env = milo_env
    with _milo_ctx(env["owner_a"], env["project_a"], env["conversation_a"]):
        added = add_issue_dependency(str(env["issue_a3"]), str(env["issue_a1"]))
        assert added["ok"] is True
        assert str(env["issue_a1"]) in added["depends_on"]

        removed = remove_issue_dependency(
            str(env["issue_a3"]), str(env["issue_a1"])
        )
        assert removed["ok"] is True
        assert removed["removed"] is True
        assert removed["depends_on"] == []

        missing = remove_issue_dependency(
            str(env["issue_a3"]), str(env["issue_a1"])
        )
        assert missing["ok"] is False
        assert missing["error"]["code"] == "dependency_not_found"

        cross = remove_issue_dependency(
            str(env["issue_a3"]), str(env["issue_b"])
        )
        assert cross["ok"] is False
        assert cross["error"]["code"] in {"issue_not_in_project", "issue_not_found"}

        unknown = remove_issue_dependency("not-a-uuid", str(env["issue_a1"]))
        assert unknown["error"]["code"] == "issue_not_found"


def test_schedule_tools_validation_and_lifecycle(milo_env: dict[str, Any]) -> None:
    from app.agent_runtime.milo_tools import (
        create_schedule,
        toggle_schedule,
        update_schedule,
    )

    env = milo_env
    with _milo_ctx(env["owner_a"], env["project_a"], env["conversation_a"]):
        created = create_schedule(
            str(env["project_a"]),
            "周报提醒",
            "30 8 * * 1",
            "Asia/Shanghai",
            prompt="汇总本周进度",
        )
        assert created["ok"] is True
        schedule = created["schedule"]
        schedule_id = schedule["id"]
        assert schedule["cron"] == "30 8 * * 1"
        assert schedule["timezone"] == "Asia/Shanghai"
        assert schedule["instruction"] == "汇总本周进度"
        assert schedule["enabled"] is True
        assert schedule["next_run_at"] is not None

        bad_cron = create_schedule(
            str(env["project_a"]), "坏任务", "every day", "UTC", instruction="x"
        )
        assert bad_cron["ok"] is False
        assert bad_cron["error"]["code"] == "invalid_schedule"
        bad_tz = create_schedule(
            str(env["project_a"]),
            "坏时区",
            "0 9 * * *",
            "Mars/Olympus",
            instruction="x",
        )
        assert bad_tz["ok"] is False
        assert bad_tz["error"]["code"] == "invalid_schedule"
        empty_instruction = create_schedule(
            str(env["project_a"]), "空指令", "0 9 * * *", "UTC"
        )
        assert empty_instruction["ok"] is False
        assert empty_instruction["error"]["code"] == "validation_error"
        cross = create_schedule(
            str(env["project_b"]), "越权", "0 9 * * *", "UTC", instruction="x"
        )
        assert cross["ok"] is False
        assert cross["error"]["code"] == "project_not_found"

        updated = update_schedule(
            schedule_id,
            name="新周报提醒",
            cron="0 9 * * *",
            timezone="UTC",
            instruction="新的汇总指令",
        )
        assert updated["ok"] is True
        assert updated["schedule"]["name"] == "新周报提醒"
        assert updated["schedule"]["cron"] == "0 9 * * *"
        assert updated["schedule"]["timezone"] == "UTC"
        assert updated["schedule"]["instruction"] == "新的汇总指令"

        bad_update = update_schedule(schedule_id, cron="not cron")
        assert bad_update["ok"] is False
        assert bad_update["error"]["code"] == "invalid_schedule"
        assert update_schedule(schedule_id)["error"]["code"] == "validation_error"
        assert update_schedule("00000000-0000-0000-0000-000000000000", name="x")[
            "error"
        ]["code"] == "schedule_not_found"

        disabled = toggle_schedule(schedule_id, False)
        assert disabled["ok"] is True
        assert disabled["schedule"]["enabled"] is False
        assert disabled["schedule"]["next_run_at"] is None
        enabled = toggle_schedule(schedule_id, True)
        assert enabled["ok"] is True
        assert enabled["schedule"]["enabled"] is True
        assert enabled["schedule"]["next_run_at"] is not None
        assert toggle_schedule(schedule_id, "yes")["error"]["code"] == (
            "validation_error"
        )

    # Cross-owner context cannot update A's schedule.
    with _milo_ctx(env["owner_b"], env["project_b"], env["conversation_b"]):
        cross_update = update_schedule(str(env["schedule_a"]), name="越权")
        assert cross_update["ok"] is False
        assert cross_update["error"]["code"] == "schedule_not_found"


def test_set_default_project_and_remember_memory(milo_env: dict[str, Any]) -> None:
    from app.agent_runtime.milo_tools import remember, set_default_project
    from app.core.db import get_session_factory
    from app.domain.memory import MAX_MEMORY_BYTES, get_memory_file, put_memory_file
    from app.domain.models import Project

    env = milo_env
    session = get_session_factory()()
    try:
        project_a2 = session.get(Project, env["project_a2"])
        assert project_a2 is not None
        project_a2.is_default = True
        session.commit()
    finally:
        session.close()

    with _milo_ctx(env["owner_a"], env["project_a"], env["conversation_a"]):
        changed = set_default_project(str(env["project_a"]))
        assert changed["ok"] is True
        assert changed["project"]["id"] == str(env["project_a"])
        assert changed["project"]["is_default"] is True

        session = get_session_factory()()
        try:
            assert session.get(Project, env["project_a"]).is_default is True
            assert session.get(Project, env["project_a2"]).is_default is False
        finally:
            session.close()

        assert set_default_project(str(env["project_b"]))["error"]["code"] == (
            "project_not_found"
        )
        assert set_default_project("00000000-0000-0000-0000-000000000000")[
            "error"
        ]["code"] == "project_not_found"

        saved = remember("用户偏好深色主题")
        assert saved["ok"] is True
        assert saved["remembered"] is True
        assert saved["file"] == "notes"
        saved2 = remember("首页优先移动端")
        assert saved2["ok"] is True

        session = get_session_factory()()
        try:
            notes = get_memory_file(session, env["project_a"], "notes")["content"]
            assert "- 用户偏好深色主题" in notes
            assert "- 首页优先移动端" in notes
            assert notes.count("\n") == 1
        finally:
            session.close()

        assert remember(" ")["error"]["code"] == "validation_error"
        assert remember("x" * 2001)["error"]["code"] == "validation_error"

        # Pre-fill notes close to the 64 KB cap to exercise the single-file limit.
        session = get_session_factory()()
        try:
            project_a = session.get(Project, env["project_a"])
            assert project_a is not None
            put_memory_file(
                session,
                project_a,
                "notes",
                content="x" * (MAX_MEMORY_BYTES - 8),
            )
            session.commit()
        finally:
            session.close()
        full = remember("这条会超出单文件上限")
        assert full["ok"] is False
        assert full["error"]["code"] == "memory_full"


def test_builtin_milo_skills_are_discovered_installed_and_have_frontmatter(
    migrated_db: str,
) -> None:
    from sqlalchemy import select

    from app.core.db import get_session_factory
    from app.domain.models import OwnerSkill, SkillCatalog, SkillFile
    from app.domain.skills import (
        discover_builtin_skills,
        install_builtin_skills,
        seed_skill_catalog,
    )
    from app.domain.workspace import ensure_owner

    new_slugs = {"project-kickoff", "project-brief", "weekly-status"}
    discovered = {skill.slug: skill for skill in discover_builtin_skills()}
    assert new_slugs <= set(discovered)
    for slug in new_slugs:
        skill = discovered[slug]
        assert skill.name == slug
        assert skill.description
        assert skill.category == "project"
        assert skill.license == "MIT"
        paths = {path for path, _content, _sha, _size in skill.files}
        assert "SKILL.md" in paths
        assert any(path.startswith("references/") for path in paths)

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_skill")
        seed_skill_catalog(session)
        installed = install_builtin_skills(session, "owner_hash_skill")
        assert installed >= len(new_slugs)
        session.commit()
        rows = list(
            session.scalars(
                select(OwnerSkill).where(
                    OwnerSkill.owner_token_hash == "owner_hash_skill"
                )
            ).all()
        )
        by_slug = {row.slug: row for row in rows}
        assert new_slugs <= set(by_slug)
        for slug in new_slugs:
            row = by_slug[slug]
            assert row.source_type == "builtin"
            assert row.catalog_id == f"sk_builtin_{slug.replace('-', '_')}"
            catalog = session.get(SkillCatalog, row.catalog_id)
            assert catalog is not None
            files = list(
                session.scalars(
                    select(SkillFile).where(SkillFile.owner_skill_id == row.id)
                ).all()
            )
            paths = {item.path for item in files}
            assert "SKILL.md" in paths
            assert any(path.startswith("references/") for path in paths)
            skill_md = next(item.content for item in files if item.path == "SKILL.md")
            assert skill_md.startswith("---\n")
            assert f"name: {slug}" in skill_md
    finally:
        session.close()
