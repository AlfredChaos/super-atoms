# ruff: noqa: RUF001 - Chinese test fixtures keep their native punctuation.
"""CAP-2 (#160) entry capability routing tests (chat/home, project conversation)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from support import execute, query

from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.types import RunResult
from app.domain.capability import (
    COPY_BACKEND_PLANNED,
    COPY_NATIVE_APP,
    COPY_OTHER_FRAMEWORK,
    COPY_PWA_FRAMEWORK_PLANNED,
    COPY_VAGUE_REQUEST,
    failure_is_retryable,
    route_request_capability,
)


def _starter_hard_rules(files: dict[str, str], profile_id: str) -> dict[str, Any]:
    """Run Pip hard rules over a profile starter (+ minimal atomsdb call for L1)."""
    from app.domain.pip import run_hard_rules
    from app.domain.profile import get_profile

    check_files = dict(files)
    if get_profile(profile_id)["build"]["kind"] != "static":
        check_files["src/atomsdb-probe.ts"] = (
            "export async function probe() {\n"
            "  await window.atomsdb.set('probe', { ok: true })\n"
            "}\n"
        )
    artifact_files = [
        {
            "path": "index.html",
            "encoding": "utf8",
            "content": check_files["index.html"],
        }
    ]
    artifact = {
        "files": artifact_files,
        "file_count": 1,
        "total_bytes": len(check_files["index.html"].encode("utf-8")),
    }
    return run_hard_rules(
        files=check_files,
        build={"status": "passed", "error": None, "duration_ms": 1},
        artifact=artifact,
        verify={
            "console_errors": [],
            "page_errors": [],
            "failed_requests": [],
            "dom": {"title": "Super Atoms App", "text_excerpt": "Super Atoms App"},
        },
        profile_id=profile_id,
    )


def _verify_parent_version(
    cap2_env,
    *,
    conversation_id: str,
    message_id: str,
    ticket_id: str,
    profile: str,
) -> tuple[uuid.UUID, dict[str, str]]:
    from app.core.db import get_session_factory
    from app.domain.locks import lock_conversation
    from app.domain.models import Conversation, Message, Project, Ticket
    from app.worker.version_pipeline import ensure_draft_version

    session = get_session_factory()()
    try:
        project = session.get(Project, uuid.UUID(cap2_env["project_id"]))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        lock_conversation(session, conversation.id)
        draft = ensure_draft_version(
            session,
            ticket=session.get(Ticket, uuid.UUID(ticket_id)),
            project=project,
            conversation=conversation,
            message=session.get(Message, uuid.UUID(message_id)),
        )
        assert draft.pipeline["profile_id"] == profile
        version_id = draft.version.id
        files = dict(draft.version.files)
        draft.version.status = "verified"
        conversation.current_version_id = version_id
        project.head_version_id = version_id
        session.commit()
        return version_id, files
    finally:
        session.close()


def _ensure_draft_snapshot(
    cap2_env,
    *,
    ticket_id: str,
    conversation_id: str,
    message_id: str,
) -> dict[str, Any]:
    from app.core.db import get_session_factory
    from app.domain.locks import lock_conversation
    from app.domain.models import Conversation, Message, Project, Ticket
    from app.worker.version_pipeline import ensure_draft_version

    session = get_session_factory()()
    try:
        ticket = session.get(Ticket, uuid.UUID(ticket_id))
        project = session.get(Project, uuid.UUID(cap2_env["project_id"]))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        lock_conversation(session, conversation.id)
        draft = ensure_draft_version(
            session,
            ticket=ticket,
            project=project,
            conversation=conversation,
            message=session.get(Message, uuid.UUID(message_id)),
        )
        snapshot = {
            "parent_id": draft.version.parent_version_id,
            "entry_file": draft.version.entry_file,
            "files": dict(draft.version.files),
            "pipeline_profile": draft.pipeline["profile_id"],
            "root": draft.root,
            "ticket_pipeline_profile": (ticket.mandate.get("pipeline") or {}).get(
                "profile_id"
            ),
        }
        session.commit()
        return snapshot
    finally:
        session.close()


@pytest.mark.parametrize(
    ("text", "action", "category", "profile_id", "reason_code"),
    [
        (
            "用 Vue 3 做一个可交互的任务清单",
            "route",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "用纯 HTML/CSS/JS 做一个计数器",
            "route",
            "static_html",
            "l0-static",
            "route_static_html",
        ),
        (
            "用 Python 和 FastAPI 做一个记账服务",
            "reject",
            "backend",
            None,
            "reject_backend_planned",
        ),
        ("帮我做一个手机 App", "reject", "native_app", None, "reject_native_app"),
        ("用 React Native 做 App", "reject", "native_app", None, "reject_native_app"),
        ("做一个 Android 应用", "reject", "native_app", None, "reject_native_app"),
        ("做一个能上架的应用", "reject", "native_app", None, "reject_native_app"),
        ("做一个 iOS 版本的 App", "reject", "native_app", None, "reject_native_app"),
        (
            "做一个 iOS 风格的天气页面",
            "route",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
        (
            "适配 iOS 和安卓手机的响应式页面",
            "route",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
        (
            "让页面在安卓手机上正常显示",
            "route",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
        (
            "帮我做个 App",
            "route",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
        (
            "用 React + Vite 做一个任务清单应用",
            "route",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        ("帮我做个东西", "clarify", "unknown", None, "clarify_vague_request"),
        ("帮我随便做一个", "clarify", "unknown", None, "clarify_vague_request"),
        ("做一个页面", "route", "unknown", "l1-react-vite-ts", "route_unknown_default"),
        (
            "做一个客户预约表单，保存到 atomsdb",
            "route",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
        (
            "不需要后端，用 React 做一个纯前端页面",
            "route",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        (
            "做一个可以安装到主屏的 PWA 应用",
            "route",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "用纯静态 HTML/CSS/JS 做一个可安装到主屏、支持离线的 PWA",
            "route",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "用 React 做一个可安装到主屏的 PWA 应用",
            "reject",
            "pwa",
            None,
            "reject_pwa_framework_planned",
        ),
        (
            "用 Vue 3 做一个 PWA",
            "reject",
            "pwa",
            None,
            "reject_pwa_framework_planned",
        ),
        (
            "用 Svelte 做一个 PWA",
            "reject",
            "other_framework",
            None,
            "reject_other_framework",
        ),
        ("用 Svelte 做一个页面", "reject", "other_framework", None, "reject_other_framework"),
        ("用 Nuxt 3 做一个官网", "reject", "backend", None, "reject_backend_planned"),
        ("用 Vue 3 做 SSR 网站", "reject", "backend", None, "reject_backend_planned"),
        ("用 Vue 3 做 Vue SSR 应用", "reject", "backend", None, "reject_backend_planned"),
        ("用 Vue 3 做 VueSSR 应用", "reject", "backend", None, "reject_backend_planned"),
        ("用 Vue 3 做服务端渲染网站", "reject", "backend", None, "reject_backend_planned"),
    ],
)
def test_router_classifies_acceptance_samples(
    text: str,
    action: str,
    category: str,
    profile_id: str | None,
    reason_code: str,
) -> None:
    route = route_request_capability(text)
    assert route.action == action
    assert route.category == category
    assert route.profile_id == profile_id
    assert route.reason_code == reason_code
    assert route.reason.strip()
    if action != "route":
        assert route.reply


@pytest.mark.parametrize(
    ("text", "category", "profile_id", "reason_code"),
    [
        (
            "纯 HTML 计数器，不想要后端",
            "static_html",
            "l0-static",
            "route_static_html",
        ),
        (
            "React 页面，不想做后端",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        (
            "用 React 做一个页面，禁止使用后端",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        (
            "用纯 HTML/CSS/JS 做一个计数器，不能使用后端",
            "static_html",
            "l0-static",
            "route_static_html",
        ),
    ],
)
def test_negated_backend_mentions_do_not_reject(
    text: str,
    category: str,
    profile_id: str,
    reason_code: str,
) -> None:
    route = route_request_capability(text)
    assert route.action == "route"
    assert route.category == category
    assert route.profile_id == profile_id
    assert route.reason_code == reason_code


@pytest.mark.parametrize(
    ("text", "category", "profile_id", "reason_code"),
    [
        (
            "用 Vue 3 做一个看板，不要用 Angular",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "用 Vue 3 做一个页面，不要用 Svelte",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "用 Vue 3 做一个页面，不用 Svelte 和 Angular",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "用 Vue 3 做一个页面，do not use React or Svelte",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "不用 React，Vue 3 就行",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "不要用 React，Vue 3 做一个页面",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "no React, Vue is fine",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "做一个 PWA，不要用 React",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "做一个 PWA，不用 React",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "做一个 PWA，不要用 React、Vue",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "做一个 PWA，不用 Svelte 和 Angular",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "做一个 PWA，do not use React and Vue",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "用纯静态 HTML/CSS/JS 做一个 PWA，不要用 React 和 Vue",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "用纯静态 HTML/CSS/JS 做一个 PWA，不用 Svelte、Angular",
            "pwa",
            "l2-pwa",
            "route_pwa",
        ),
        (
            "用 React 做一个页面，不要用 Vue",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        (
            "用 React 做一个页面，不要用 Svelte 和 Angular",
            "react",
            "l1-react-vite-ts",
            "route_react",
        ),
        (
            "做一个项目管理看板，不要用 Vue 和 Angular",
            "unknown",
            "l1-react-vite-ts",
            "route_unknown_default",
        ),
    ],
)
def test_negated_framework_mentions_keep_supported_route(
    text: str,
    category: str,
    profile_id: str,
    reason_code: str,
) -> None:
    from app.domain.profile import profile_for_request_text

    route = route_request_capability(text)
    assert route.action == "route", text
    assert route.category == category, text
    assert route.profile_id == profile_id, text
    assert route.reason_code == reason_code, text
    assert profile_for_request_text(text)["id"] == profile_id, text


@pytest.mark.parametrize(
    "text",
    [
        "不要用 Vue，Svelte 就行",
        "不要用 React，Svelte 做一个页面",
        "do not use React, Svelte works",
    ],
)
def test_comma_after_negation_does_not_swallow_following_framework(text: str) -> None:
    route = route_request_capability(text)
    assert route.action == "reject", text
    assert route.category == "other_framework", text
    assert route.profile_id is None, text
    assert route.reason_code == "reject_other_framework", text
    assert route.reply == COPY_OTHER_FRAMEWORK, text


@pytest.mark.parametrize(
    "text",
    [
        "用 Vue 3 做一个任务清单，不要 SSR",
        "用 Vue 3 做一个任务清单，无需 SSR",
        "用 Vue 3 做一个任务清单，不要服务端渲染",
        "用 Vue 3 做任务清单，do not use SSR",
        "用 Vue 3 做任务清单，don't use SSR",
        "用 Vue 3 做任务清单，never use SSR",
        "用 Vue 3 做任务清单，avoid SSR",
        "用 Vue 3 做任务清单，not using SSR",
    ],
)
def test_negated_ssr_mentions_do_not_reject_vue(text: str) -> None:
    route = route_request_capability(text)
    assert route.action == "route"
    assert route.category == "vue"
    assert route.profile_id == "l1-vue-vite-ts"
    assert route.reason_code == "route_vue"


@pytest.mark.parametrize(
    "text",
    [
        "用 React 做一个 classroom 管理页面",
        "用 React 做一个 pass rate 统计页面",
        "用 React 做一个 class roster 页面",
        "用 React 做一个 crossroad 导航页面",
    ],
)
def test_ssr_inside_ordinary_words_does_not_reject_as_backend(text: str) -> None:
    route = route_request_capability(text)
    assert route.action == "route"
    assert route.category == "react"
    assert route.profile_id == "l1-react-vite-ts"
    assert route.reason_code == "route_react"


def test_vue_request_routes_without_rejection_copy() -> None:
    route = route_request_capability("用 Vue 3 做一个可交互的任务清单")
    assert route.action == "route"
    assert route.category == "vue"
    assert route.profile_id == "l1-vue-vite-ts"
    assert route.reason_code == "route_vue"
    assert "Vue" in route.reason
    assert route.reply is None


def test_user_copy_is_chinese_without_raw_codes_or_english_stack() -> None:
    samples = [
        "用 Python FastAPI 做一个记账服务",
        "帮我做一个手机 App",
        "用 Svelte 做一个页面",
        "帮我做个东西",
    ]
    routes = [route_request_capability(text) for text in samples]
    assert {route.reason_code for route in routes} == {
        "reject_backend_planned",
        "reject_native_app",
        "reject_other_framework",
        "clarify_vague_request",
    }
    forbidden = (
        "dependency_not_allowed",
        "build_failed",
        "verify_failed",
        "hard_rule_failed",
        "Traceback",
        "npm install",
    )
    for route in routes:
        reply = route.reply or ""
        assert any("\u4e00" <= char <= "\u9fff" for char in reply)
        assert "_" not in reply, reply
        assert route.reason_code not in reply
        for token in forbidden:
            assert token not in reply, (token, reply)


def test_router_never_accepts_a_planned_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domain.profile import PROFILES

    monkeypatch.setitem(PROFILES["l1-vue-vite-ts"], "status", "planned")
    route = route_request_capability("用 Vue 3 做一个任务清单")
    assert route.action == "reject"
    assert route.reason_code == "reject_profile_planned"
    assert route.profile_id is None
    assert route.reply
    assert "Vue" not in route.reply
    assert "React" in route.reply and "纯静态" in route.reply

    monkeypatch.setitem(PROFILES["l1-vue-vite-ts"], "status", "implemented")
    monkeypatch.setitem(PROFILES["l1-react-vite-ts"], "status", "planned")
    route = route_request_capability("用 React 做一个任务清单")
    assert route.action == "reject"
    assert route.reason_code == "reject_profile_planned"
    assert route.profile_id is None
    assert route.reply
    assert "React" not in route.reply
    assert "Vue 3" in route.reply and "纯静态" in route.reply


def test_failure_retryability_distinguishes_non_recoverable_codes() -> None:
    assert failure_is_retryable("verify_failed") is True
    assert failure_is_retryable("build_failed") is True
    assert failure_is_retryable("run_failed") is True
    assert failure_is_retryable("dependency_not_allowed") is False
    assert failure_is_retryable("source_limits_exceeded") is False


class _RoutingRuntime:
    """Deterministic Milo double: structured triage + empty streaming chat reply."""

    def __init__(self) -> None:
        self.decision = MiloDecision(outcome="accept", reason="owner request", confidence=0.95)
        self.milo_calls: list[dict[str, Any]] = []
        self.chat_calls: list[dict[str, Any]] = []

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
            self.milo_calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
            return RunResult(
                run_id=run_id,
                session_id="milo_sess",
                user_id=None,
                agent_key="milo",
                agent_definition_id=None,
                status="completed",
                structured_output=self.decision,
                usage={"tokens_in": 5, "tokens_out": 3},
                model={"model": "fake-milo"},
            )
        self.chat_calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
        return RunResult(
            run_id=run_id,
            session_id="milo_chat_sess",
            user_id=None,
            agent_key="milo",
            agent_definition_id=None,
            status="completed",
            content="收到，我开始安排处理。",
            structured_output=None,
            usage={"tokens_in": 5, "tokens_out": 3},
            model={"model": "fake-milo"},
        )


@pytest.fixture
def cap2_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch):
    from app.core.db import get_session_factory
    from app.domain.conversations import ensure_main_conversation
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    owner_hash = "owner_hash_cap2"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = create_project(
            session,
            owner_hash,
            name="CAP-2 项目",
            description="",
            priority="P1",
            tags=[],
        )
        conversation, _ = ensure_main_conversation(session, project)
        session.commit()
        project_id = str(project.id)
        conversation_id = str(conversation.id)
    finally:
        session.close()

    attempts: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tasks,
        "enqueue_run_ticket_attempt",
        lambda **kwargs: attempts.append(kwargs) or 1,
    )
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **kwargs: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **kwargs: 1)
    runtime = _RoutingRuntime()
    monkeypatch.setattr("app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime)

    def new_conversation() -> str:
        from app.domain.conversations import create_conversation
        from app.domain.models import Project

        conv_session = get_session_factory()()
        try:
            project_row = conv_session.get(Project, uuid.UUID(project_id))
            created = create_conversation(conv_session, project_row, title="主聊天")
            conv_session.commit()
            return str(created.id)
        finally:
            conv_session.close()

    def send(
        content: str,
        *,
        source: str = "chat",
        conversation: str | None = None,
    ) -> tuple[str, str]:
        msg_session = get_session_factory()()
        try:
            conv = msg_session.get(Conversation, uuid.UUID(conversation or conversation_id))
            outcome = enqueue_message(
                msg_session,
                conv,
                content_raw=content,
                attachment_ids=[],
                source=source,
                response_builder=lambda _message, payload: payload,
            )
            msg_session.commit()
            assert outcome.inbox_event_id is not None
            return outcome.inbox_event_id, str(outcome.message.id)
        finally:
            msg_session.close()

    return {
        "db_url": migrated_db,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "runtime": runtime,
        "attempts": attempts,
        "new_conversation": new_conversation,
        "send": send,
    }


def test_unsupported_requests_are_rejected_before_ticket_or_version(cap2_env) -> None:
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    samples = [
        (
            "用 Python FastAPI 做一个记账服务",
            "backend",
            "reject_backend_planned",
            COPY_BACKEND_PLANNED,
            "home",
        ),
        ("帮我做一个手机 App", "native_app", "reject_native_app", COPY_NATIVE_APP, "home"),
        (
            "用 Svelte 做一个页面",
            "other_framework",
            "reject_other_framework",
            COPY_OTHER_FRAMEWORK,
            "chat",
        ),
        (
            "用 React 做一个可安装到主屏的 PWA 应用",
            "pwa",
            "reject_pwa_framework_planned",
            COPY_PWA_FRAMEWORK_PLANNED,
            "chat",
        ),
        (
            "用 Vue 3 做一个 PWA",
            "pwa",
            "reject_pwa_framework_planned",
            COPY_PWA_FRAMEWORK_PLANNED,
            "chat",
        ),
        (
            "用 Svelte 做一个 PWA",
            "other_framework",
            "reject_other_framework",
            COPY_OTHER_FRAMEWORK,
            "chat",
        ),
    ]
    for content, category, reason_code, copy, source in samples:
        event_id, message_id = cap2_env["send"](content, source=source)
        out = tasks.process_inbox(None, event_id)
        assert str(out).endswith("processed:ignore")

        decision_rows = query(
            db_url,
            "SELECT outcome, matched_rule, capability_route FROM decisions WHERE event_id = %s",
            (event_id,),
        )
        assert len(decision_rows) == 1
        outcome, matched_rule, route = decision_rows[0]
        assert outcome == "ignore"
        assert matched_rule == reason_code
        assert route["action"] == "reject"
        assert route["category"] == category
        assert route["profile_id"] is None
        assert route["reason_code"] == reason_code
        assert route["reason"]

        # Observable on the decision API serializer and decision.created event.
        assert query(
            db_url,
            "SELECT jsonb_typeof(payload->'decision'->'capability_route') "
            "FROM project_events WHERE type = 'decision.created' "
            "AND payload->'decision'->>'event_id' = %s",
            (event_id,),
        ) == [("object",)]

        assert query(
            db_url, "SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)
        ) == [(0,)]
        assert query(
            db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)
        ) == [(0,)]
        assert query(
            db_url, "SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,)
        ) == [(0,)]
        assert query(
            db_url, "SELECT count(*) FROM issues WHERE project_id = %s", (project_id,)
        ) == [(0,)]
        assert query(
            db_url,
            "SELECT count(*) FROM cards WHERE project_id = %s AND kind = 'system_problem'",
            (project_id,),
        ) == [(0,)]

        # Capability rejection is a normal Milo answer: completed message, no error
        # (so ChatPane shows no failure bar / 重试 button).
        assert query(db_url, "SELECT status, error FROM messages WHERE id = %s", (message_id,)) == [
            ("completed", None)
        ]
        assert cap2_env["runtime"].chat_calls == []
        bots = query(
            db_url,
            "SELECT content, status FROM messages WHERE conversation_id = %s "
            "AND role = 'bot' AND agent_key = 'milo' AND reply_to_message_id = %s",
            (cap2_env["conversation_id"], message_id),
        )
        assert bots == [(copy, "completed")]

    assert cap2_env["attempts"] == []

    # #154: resending the same unsupported request must stay a rejection, never
    # create a version/ticket or enter the 2-round repair loop.
    retry_event, _ = cap2_env["send"]("用 Svelte 做一个页面", source="chat")
    assert str(tasks.process_inbox(None, retry_event)).endswith("processed:ignore")
    assert query(db_url, "SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == [
        (0,)
    ]
    assert query(db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == [
        (0,)
    ]
    assert cap2_env["attempts"] == []


@pytest.mark.parametrize(
    ("content", "profile_id", "category", "reason_code", "expect_package_json"),
    [
        (
            "用 React + Vite 做一个任务清单应用",
            "l1-react-vite-ts",
            "react",
            "route_react",
            True,
        ),
        (
            "用 Vue 3 做一个可交互的任务清单",
            "l1-vue-vite-ts",
            "vue",
            "route_vue",
            True,
        ),
        (
            "用纯 HTML/CSS/JS 做一个计数器",
            "l0-static",
            "static_html",
            "route_static_html",
            False,
        ),
        (
            "做一个可以安装到主屏的 PWA 应用",
            "l2-pwa",
            "pwa",
            "route_pwa",
            False,
        ),
    ],
)
def test_supported_requests_route_to_implemented_profile(
    cap2_env,
    content: str,
    profile_id: str,
    category: str,
    reason_code: str,
    expect_package_json: bool,
) -> None:
    from sqlalchemy import select

    from app.core.db import get_session_factory
    from app.domain.console import decision_dict
    from app.domain.locks import lock_conversation
    from app.domain.models import (
        Conversation,
        Decision,
        Message,
        Project,
        Ticket,
    )
    from app.worker import tasks
    from app.worker.version_pipeline import ensure_draft_version

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conversation_id = cap2_env["new_conversation"]()
    event_id, message_id = cap2_env["send"](content, conversation=conversation_id)
    out = tasks.process_inbox(None, event_id)
    assert str(out).endswith("processed:accept")

    ticket_rows = query(
        db_url,
        "SELECT id::text, mandate FROM tickets WHERE project_id = %s",
        (project_id,),
    )
    assert len(ticket_rows) == 1
    ticket_id, mandate = ticket_rows[0]
    assert mandate["profile_id"] == profile_id
    assert mandate["capability_route"]["action"] == "route"
    assert mandate["capability_route"]["category"] == category
    assert mandate["capability_route"]["profile_id"] == profile_id
    assert mandate["capability_route"]["reason_code"] == reason_code
    assert cap2_env["attempts"], "accepted request must still enqueue the Nova attempt"

    session = get_session_factory()()
    try:
        decision = session.scalar(select(Decision).where(Decision.event_id == uuid.UUID(event_id)))
        assert decision is not None
        api_decision = decision_dict(decision)
        assert api_decision["capability_route"]["reason_code"] == reason_code

        lock_conversation(session, uuid.UUID(conversation_id))
        ticket = session.get(Ticket, uuid.UUID(ticket_id))
        project = session.get(Project, uuid.UUID(project_id))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        message = session.get(Message, uuid.UUID(message_id))
        draft = ensure_draft_version(
            session,
            ticket=ticket,
            project=project,
            conversation=conversation,
            message=message,
        )
        assert draft.pipeline["profile_id"] == profile_id
        assert draft.version.entry_file == "index.html"
        assert ("package.json" in draft.version.files) is expect_package_json
        assert "index.html" in draft.version.files
        if profile_id == "l2-pwa":
            assert "manifest.webmanifest" in draft.version.files
            assert "sw.js" in draft.version.files
        if profile_id == "l1-vue-vite-ts":
            assert "src/App.vue" in draft.version.files
            assert "src/App.tsx" not in draft.version.files
            assert "@vitejs/plugin-vue" in draft.version.files["package.json"]
            assert "vue-tsc -b && vite build" in draft.version.files["package.json"]
        session.commit()
    finally:
        session.close()


@pytest.mark.parametrize(
    "content",
    [
        "做一个项目管理看板，不要用 Vue",
        "做一个项目管理看板，别用 vue",
        "做一个项目管理看板，无需 Vue",
        "build a dashboard, do not use Vue",
        "build a dashboard, don't use Vue",
        "build a dashboard, never use Vue",
        "build a dashboard, avoid Vue",
        "build a dashboard, not using Vue",
        "build a dashboard, cannot use Vue",
        "build a dashboard, can't use Vue",
        "build a dashboard, won't use Vue",
    ],
)
def test_negated_vue_request_keeps_react_starter(cap2_env, content: str) -> None:
    from app.core.db import get_session_factory
    from app.domain.locks import lock_conversation
    from app.domain.models import Conversation, Message, Project, Ticket
    from app.worker import tasks
    from app.worker.version_pipeline import ensure_draft_version

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conversation_id = cap2_env["new_conversation"]()
    event_id, message_id = cap2_env["send"](content, conversation=conversation_id)
    assert str(tasks.process_inbox(None, event_id)).endswith("processed:accept")

    ticket_rows = query(
        db_url,
        "SELECT id::text, mandate FROM tickets WHERE project_id = %s",
        (project_id,),
    )
    assert len(ticket_rows) == 1
    ticket_id, mandate = ticket_rows[0]
    assert "profile_id" not in mandate
    route = mandate["capability_route"]
    assert route["action"] == "route"
    assert route["category"] == "unknown"
    assert route["profile_id"] == "l1-react-vite-ts"
    assert route["reason_code"] == "route_unknown_default"

    session = get_session_factory()()
    try:
        ticket = session.get(Ticket, uuid.UUID(ticket_id))
        project = session.get(Project, uuid.UUID(project_id))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        lock_conversation(session, conversation.id)
        draft = ensure_draft_version(
            session,
            ticket=ticket,
            project=project,
            conversation=conversation,
            message=session.get(Message, uuid.UUID(message_id)),
        )
        assert draft.pipeline["profile_id"] == "l1-react-vite-ts"
        assert "src/App.tsx" in draft.version.files
        assert "src/App.vue" not in draft.version.files
        assert "react" in draft.version.files["package.json"]
        assert "vue" not in draft.version.files["package.json"].lower()
        session.commit()
    finally:
        session.close()


def test_vague_request_clarifies_even_when_milo_accepts(cap2_env) -> None:
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    event_id, message_id = cap2_env["send"]("帮我做个东西")
    out = tasks.process_inbox(None, event_id)
    assert str(out).endswith("processed:clarify")

    decision_rows = query(
        db_url,
        "SELECT outcome, matched_rule, capability_route FROM decisions WHERE event_id = %s",
        (event_id,),
    )
    assert len(decision_rows) == 1
    outcome, matched_rule, route = decision_rows[0]
    assert outcome == "clarify"
    assert matched_rule == "clarify_vague_request"
    assert route["action"] == "clarify"
    assert route["category"] == "unknown"
    assert route["profile_id"] is None
    assert route["reason_code"] == "clarify_vague_request"

    assert query(db_url, "SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == [
        (0,)
    ]
    assert query(db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == [
        (0,)
    ]
    assert cap2_env["runtime"].chat_calls == []
    assert query(db_url, "SELECT status, error FROM messages WHERE id = %s", (message_id,)) == [
        ("completed", None)
    ]
    bots = query(
        db_url,
        "SELECT content, status FROM messages WHERE conversation_id = %s "
        "AND role = 'bot' AND agent_key = 'milo' AND reply_to_message_id = %s",
        (cap2_env["conversation_id"], message_id),
    )
    assert bots == [(COPY_VAGUE_REQUEST, "completed")]
    assert query(
        db_url,
        "SELECT count(*) FROM cards WHERE project_id = %s AND kind = 'system_problem'",
        (project_id,),
    ) == [(0,)]
    assert cap2_env["attempts"] == []


def test_active_ticket_followup_rejects_unsupported_stack(cap2_env) -> None:
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conversation_id = cap2_env["conversation_id"]
    first_event, _ = cap2_env["send"]("用 React 做一个任务清单应用", conversation=conversation_id)
    assert str(tasks.process_inbox(None, first_event)).endswith("processed:accept")
    ticket_id = query(db_url, "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))[
        0
    ][0]
    execute(
        db_url,
        "UPDATE tickets SET stage = 'working' WHERE id = %s",
        (ticket_id,),
    )
    execute(
        db_url,
        "UPDATE assignments SET status = 'running', started_at = now() WHERE ticket_id = %s",
        (ticket_id,),
    )
    before_bot_count = query(
        db_url,
        "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
        (conversation_id,),
    )[0][0]
    before = query(
        db_url, "SELECT mandate, stage FROM tickets WHERE id = %s", (ticket_id,)
    )[0]

    follow_event, follow_message = cap2_env["send"](
        "改用 Svelte 重做这个页面", conversation=conversation_id
    )
    out = tasks.process_inbox(None, follow_event)
    assert str(out).endswith("processed:ignore")

    mandate, stage = query(
        db_url, "SELECT mandate, stage FROM tickets WHERE id = %s", (ticket_id,)
    )[0]
    assert (mandate, stage) == before
    assert mandate["profile_id"] == "l1-react-vite-ts"
    assert mandate["capability_route"]["profile_id"] == "l1-react-vite-ts"
    assert mandate.get("follow_ups") == []
    assert query(db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == [
        (0,)
    ]
    decision_rows = query(
        db_url,
        "SELECT outcome, capability_route FROM decisions WHERE event_id = %s",
        (follow_event,),
    )
    assert decision_rows[0][0] == "ignore"
    assert decision_rows[0][1]["reason_code"] == "reject_other_framework"
    assert query(db_url, "SELECT status, error FROM messages WHERE id = %s", (follow_message,)) == [
        ("completed", None)
    ]
    bots = query(
        db_url,
        "SELECT content, status FROM messages WHERE conversation_id = %s "
        "AND role = 'bot' AND reply_to_message_id = %s",
        (conversation_id, follow_message),
    )
    assert bots == [(COPY_OTHER_FRAMEWORK, "completed")]
    assert (
        query(
            db_url,
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )[0][0]
        == before_bot_count + 1
    )


# Follow-ups on an active ticket are accepted as :follow_up; unknown-stack
# follow-ups keep the existing profile (explicit stack switches are covered
# by test_active_ticket_followup_switches_profile_and_draft below).
@pytest.mark.parametrize(
    "follow_up_text",
    [
        "做一个 iOS 风格的天气页面",
        "适配 iOS 和安卓手机的响应式页面",
        "让页面在安卓手机上正常显示",
        "改用 Vue 3 重做这个页面",
    ],
)
def test_active_ticket_followup_accepts_supported_requests(
    cap2_env, follow_up_text: str
) -> None:
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conversation_id = cap2_env["conversation_id"]
    first_event, _ = cap2_env["send"]("用 React 做一个任务清单应用", conversation=conversation_id)
    assert str(tasks.process_inbox(None, first_event)).endswith("processed:accept")
    ticket_id = query(db_url, "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))[
        0
    ][0]
    execute(db_url, "UPDATE tickets SET stage = 'working' WHERE id = %s", (ticket_id,))
    execute(
        db_url,
        "UPDATE assignments SET status = 'running', started_at = now() WHERE ticket_id = %s",
        (ticket_id,),
    )
    before_bot_count = query(
        db_url,
        "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
        (conversation_id,),
    )[0][0]

    follow_event, follow_message = cap2_env["send"](follow_up_text, conversation=conversation_id)
    out = tasks.process_inbox(None, follow_event)
    assert str(out).endswith(":follow_up")
    mandate = query(db_url, "SELECT mandate FROM tickets WHERE id = %s", (ticket_id,))[0][0]
    follow_ups = mandate.get("follow_ups") or []
    assert [entry["message_id"] for entry in follow_ups] == [follow_message]
    assert follow_ups[0]["content"] == follow_up_text
    assert (
        query(
            db_url,
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )[0][0]
        == before_bot_count
    )
    assert query(db_url, "SELECT status FROM messages WHERE id = %s", (follow_message,)) == [
        ("queued",)
    ]
    assert query(
        db_url,
        "SELECT count(*) FROM decisions WHERE event_id = %s",
        (follow_event,),
    ) == [(0,)]


@pytest.mark.parametrize(
    (
        "initial_text",
        "initial_mandate_profile",
        "initial_pipeline_profile",
        "follow_up_text",
        "expected_profile",
        "category",
        "reason_code",
    ),
    [
        (
            "用纯 HTML/CSS/JS 做一个计数器",
            "l0-static",
            "l0-static",
            "改用 React 重做这个页面",
            "l1-react-vite-ts",
            "react",
            "route_react",
        ),
        (
            "用 React 做一个任务清单应用",
            "l1-react-vite-ts",
            "l1-react-vite-ts",
            "改用 Vue 3 重做这个页面",
            "l1-vue-vite-ts",
            "vue",
            "route_vue",
        ),
        (
            "用 React 做一个任务清单应用",
            "l1-react-vite-ts",
            "l1-react-vite-ts",
            "改用纯静态 HTML/CSS/JS 重做",
            "l0-static",
            "static_html",
            "route_static_html",
        ),
        (
            "做一个任务清单应用",
            None,
            "l1-react-vite-ts",
            "改用 Vue 3 重做这个页面",
            "l1-vue-vite-ts",
            "vue",
            "route_vue",
        ),
    ],
)
def test_active_ticket_followup_switches_profile_and_draft(
    cap2_env,
    initial_text: str,
    initial_mandate_profile: str | None,
    initial_pipeline_profile: str,
    follow_up_text: str,
    expected_profile: str,
    category: str,
    reason_code: str,
) -> None:
    from app.agent_runtime.starter import starter_files
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conversation_id = cap2_env["conversation_id"]
    first_event, first_message = cap2_env["send"](initial_text, conversation=conversation_id)
    assert str(tasks.process_inbox(None, first_event)).endswith("processed:accept")
    ticket_id = query(
        db_url, "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,)
    )[0][0]
    mandate = query(db_url, "SELECT mandate FROM tickets WHERE id = %s", (ticket_id,))[0][0]
    assert mandate.get("profile_id") == initial_mandate_profile

    parent_id, _ = _verify_parent_version(
        cap2_env,
        conversation_id=conversation_id,
        message_id=first_message,
        ticket_id=ticket_id,
        profile=initial_pipeline_profile,
    )

    execute(db_url, "UPDATE tickets SET stage = 'working' WHERE id = %s", (ticket_id,))
    execute(
        db_url,
        "UPDATE assignments SET status = 'running', started_at = now() WHERE ticket_id = %s",
        (ticket_id,),
    )
    follow_event, follow_message = cap2_env["send"](
        follow_up_text, conversation=conversation_id
    )
    assert str(tasks.process_inbox(None, follow_event)).endswith(":follow_up")

    mandate = query(db_url, "SELECT mandate FROM tickets WHERE id = %s", (ticket_id,))[0][0]
    assert mandate["profile_id"] == expected_profile
    route = mandate["capability_route"]
    assert route["action"] == "route"
    assert route["category"] == category
    assert route["profile_id"] == expected_profile
    assert route["reason_code"] == reason_code
    assert [entry["message_id"] for entry in mandate["follow_ups"]] == [follow_message]
    assert query(
        db_url, "SELECT count(*) FROM assignments WHERE ticket_id = %s", (ticket_id,)
    ) == [(1,)]
    assert query(
        db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)
    ) == [(1,)]

    draft = _ensure_draft_snapshot(
        cap2_env,
        ticket_id=ticket_id,
        conversation_id=conversation_id,
        message_id=follow_message,
    )
    assert draft["parent_id"] == parent_id
    assert draft["pipeline_profile"] == expected_profile
    assert draft["entry_file"] == "index.html"
    files = draft["files"]
    assert set(files) == set(starter_files(expected_profile))
    if expected_profile == "l0-static":
        assert "package.json" not in files
        assert not any(path.startswith("src/") for path in files)
    assert draft["ticket_pipeline_profile"] == expected_profile

    hard = _starter_hard_rules(files, expected_profile)
    assert hard["passed"] is True, hard["failures"]


@pytest.mark.parametrize(
    ("parent_text", "parent_profile", "child_text", "child_profile", "category", "reason_code"),
    [
        (
            "用 React + Vite 做一个任务清单应用",
            "l1-react-vite-ts",
            "用纯 HTML/CSS/JS 做一个计数器",
            "l0-static",
            "static_html",
            "route_static_html",
        ),
        (
            "用纯 HTML/CSS/JS 做一个计数器",
            "l0-static",
            "用 React + Vite 做一个任务清单应用",
            "l1-react-vite-ts",
            "react",
            "route_react",
        ),
    ],
)
def test_new_ticket_explicit_profile_switch_replaces_parent_baseline(
    cap2_env,
    parent_text: str,
    parent_profile: str,
    child_text: str,
    child_profile: str,
    category: str,
    reason_code: str,
) -> None:
    from pathlib import Path

    from app.agent_runtime.starter import starter_files
    from app.domain.profile import profile_for_files
    from app.worker import tasks

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conv1 = cap2_env["new_conversation"]()
    event1, message1 = cap2_env["send"](parent_text, conversation=conv1)
    assert str(tasks.process_inbox(None, event1)).endswith("processed:accept")
    ticket1_id = query(
        db_url, "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,)
    )[0][0]

    parent_id, parent_files = _verify_parent_version(
        cap2_env,
        conversation_id=conv1,
        message_id=message1,
        ticket_id=ticket1_id,
        profile=parent_profile,
    )
    assert set(parent_files) == set(starter_files(parent_profile))

    conv2 = cap2_env["new_conversation"]()
    event2, message2 = cap2_env["send"](child_text, conversation=conv2)
    assert str(tasks.process_inbox(None, event2)).endswith("processed:accept")
    child_ticket_id = query(
        db_url,
        "SELECT id::text FROM tickets WHERE project_id = %s AND id <> %s",
        (project_id, ticket1_id),
    )[0][0]
    mandate = query(
        db_url, "SELECT mandate FROM tickets WHERE id = %s", (child_ticket_id,)
    )[0][0]
    assert mandate["profile_id"] == child_profile
    assert mandate["capability_route"]["category"] == category
    assert mandate["capability_route"]["profile_id"] == child_profile
    assert mandate["capability_route"]["reason_code"] == reason_code

    draft = _ensure_draft_snapshot(
        cap2_env,
        ticket_id=child_ticket_id,
        conversation_id=conv2,
        message_id=message2,
    )
    assert draft["parent_id"] == parent_id
    assert draft["pipeline_profile"] == child_profile
    files = draft["files"]
    assert set(files) == set(starter_files(child_profile))
    assert profile_for_files(files)["id"] == child_profile
    written = {
        path.relative_to(draft["root"]).as_posix()
        for path in Path(draft["root"]).rglob("*")
        if path.is_file()
    }
    assert written == set(starter_files(child_profile))
    if child_profile == "l0-static":
        assert "package.json" not in files
        assert "src/App.tsx" not in files
    else:
        assert "package.json" in files
        assert "src/App.tsx" in files
        assert "app.js" not in files

    hard = _starter_hard_rules(files, child_profile)
    assert hard["passed"] is True, hard["failures"]


def test_unknown_route_inherits_existing_l0_profile_and_syncs_ticket_route(cap2_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.locks import lock_conversation
    from app.domain.models import Conversation, Message, Project, Ticket
    from app.worker import tasks
    from app.worker.version_pipeline import ensure_draft_version

    db_url = cap2_env["db_url"]
    project_id = cap2_env["project_id"]
    conv1 = cap2_env["new_conversation"]()
    event1, message1 = cap2_env["send"]("用纯 HTML/CSS/JS 做一个计数器", conversation=conv1)
    assert str(tasks.process_inbox(None, event1)).endswith("processed:accept")
    ticket1_id = query(db_url, "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))[
        0
    ][0]

    session = get_session_factory()()
    try:
        ticket1 = session.get(Ticket, uuid.UUID(ticket1_id))
        project = session.get(Project, uuid.UUID(project_id))
        conv1_row = session.get(Conversation, uuid.UUID(conv1))
        lock_conversation(session, conv1_row.id)
        draft1 = ensure_draft_version(
            session,
            ticket=ticket1,
            project=project,
            conversation=conv1_row,
            message=session.get(Message, uuid.UUID(message1)),
        )
        assert draft1.pipeline["profile_id"] == "l0-static"
        conv1_row.current_version_id = draft1.version.id
        project.head_version_id = draft1.version.id
        session.commit()
        version1_id = draft1.version.id
    finally:
        session.close()

    conv2 = cap2_env["new_conversation"]()
    event2, message2 = cap2_env["send"]("做一个客户预约表单", conversation=conv2)
    assert str(tasks.process_inbox(None, event2)).endswith("processed:accept")
    ticket2_id = query(
        db_url,
        "SELECT id::text FROM tickets WHERE project_id = %s AND id <> %s",
        (project_id, ticket1_id),
    )[0][0]
    mandate_before = query(db_url, "SELECT mandate FROM tickets WHERE id = %s", (ticket2_id,))[0][0]
    assert mandate_before["capability_route"]["action"] == "route"
    assert mandate_before["capability_route"]["category"] == "unknown"
    assert mandate_before["capability_route"]["profile_id"] == "l1-react-vite-ts"
    assert "profile_id" not in mandate_before

    sync_session = get_session_factory()()
    try:
        ticket2 = sync_session.get(Ticket, uuid.UUID(ticket2_id))
        project = sync_session.get(Project, uuid.UUID(project_id))
        conv2_row = sync_session.get(Conversation, uuid.UUID(conv2))
        lock_conversation(sync_session, conv2_row.id)
        draft2 = ensure_draft_version(
            sync_session,
            ticket=ticket2,
            project=project,
            conversation=conv2_row,
            message=sync_session.get(Message, uuid.UUID(message2)),
        )
        assert draft2.version.parent_version_id == version1_id
        assert draft2.pipeline["profile_id"] == "l0-static"
        assert "package.json" not in draft2.version.files
        synced = ticket2.mandate["capability_route"]
        assert synced["action"] == "route"
        assert synced["category"] == "unknown"
        assert synced["profile_id"] == "l0-static"
        assert "profile_id" not in ticket2.mandate
        sync_session.commit()
    finally:
        sync_session.close()
    assert query(
        db_url,
        "SELECT mandate->'capability_route'->>'profile_id' FROM tickets WHERE id = %s",
        (ticket2_id,),
    ) == [("l0-static",)]


def test_ticket_retry_api_rejects_non_retryable_failure(provider_configured: str) -> None:
    import json

    from fastapi.testclient import TestClient
    from s1_02_helpers import bootstrap_owner, create_project, insert_ticket

    from app.main import create_app

    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, db_url, name="CAP-2 重试 API 测试")
        ticket_id = insert_ticket(db_url, project["id"], stage="failed")
        execute(
            db_url,
            "UPDATE tickets SET outcome = 'failed', mandate = %s::jsonb WHERE id = %s",
            (
                json.dumps(
                    {
                        "error": {
                            "code": "dependency_not_allowed",
                            "message": "依赖不在白名单内",
                            "retryable": False,
                        }
                    },
                    ensure_ascii=False,
                ),
                ticket_id,
            ),
        )
        response = client.post(f"/api/tickets/{ticket_id}/retry", headers=headers)
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["code"] == "ticket_not_retryable"
        assert error["details"]["reason"] == "error_not_retryable"
        assert query(db_url, "SELECT stage, outcome FROM tickets WHERE id = %s", (ticket_id,)) == [
            ("failed", "failed")
        ]
        assert query(
            db_url,
            "SELECT count(*) FROM assignments WHERE ticket_id = %s",
            (ticket_id,),
        ) == [(0,)]


def test_fail_attempt_marks_capability_mismatch_not_retryable(cap2_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Assignment, Message, Ticket
    from app.domain.tickets import fail_attempt, reset_ticket_for_retry

    db_url = cap2_env["db_url"]
    project_id = uuid.UUID(cap2_env["project_id"])
    conversation_id = uuid.UUID(cap2_env["conversation_id"])
    session = get_session_factory()()
    try:
        created = []
        for index, error_code in enumerate(("dependency_not_allowed", "verify_failed"), start=1):
            message = Message(
                project_id=project_id,
                conversation_id=conversation_id,
                role="user",
                status="processing",
                queue_order=index,
                content=f"failure {error_code}",
            )
            session.add(message)
            session.flush()
            ticket = Ticket(
                project_id=project_id,
                source_type="chat",
                source_id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                title="t",
                mandate={"message_id": str(message.id)},
                stage="working",
            )
            session.add(ticket)
            session.flush()
            assignment = Assignment(
                project_id=project_id,
                ticket_id=ticket.id,
                worker="nova",
                status="running",
                attempt=1,
            )
            session.add(assignment)
            session.flush()
            fail_attempt(
                session,
                ticket=ticket,
                assignment=assignment,
                message=message,
                error_code=error_code,
                error_message=f"failed: {error_code}",
            )
            created.append((str(message.id), str(ticket.id)))
        session.commit()
    finally:
        session.close()

    for (message_id, ticket_id), expected in zip(created, ("false", "true"), strict=True):
        assert query(
            db_url,
            "SELECT error->>'retryable' FROM messages WHERE id = %s",
            (message_id,),
        ) == [(expected,)]
        assert query(
            db_url,
            "SELECT mandate->'error'->>'retryable' FROM tickets WHERE id = %s",
            (ticket_id,),
        ) == [(expected,)]
        assert query(
            db_url,
            "SELECT payload->>'retryable' FROM cards "
            "WHERE ticket_id = %s AND kind = 'system_problem'",
            (ticket_id,),
        ) == [(expected,)]

    retry_session = get_session_factory()()
    try:
        resets = [
            reset_ticket_for_retry(retry_session, retry_session.get(Ticket, uuid.UUID(ticket_id)))
            for _message_id, ticket_id in created
        ]
    finally:
        retry_session.close()
    assert resets[0] is None
    assert resets[1] is not None

    from app.worker import tasks

    project_id_str = str(project_id)
    before_attempts = len(cap2_env["attempts"])
    blocked = tasks.retry_card_action(
        None,
        str(uuid.uuid4()),
        f"ticket:{created[0][1]}",
        project_id_str,
    )
    assert str(blocked).endswith(":not_retryable")
    assert len(cap2_env["attempts"]) == before_attempts
    assert query(db_url, "SELECT stage FROM tickets WHERE id = %s", (created[0][1],)) == [
        ("failed",)
    ]
    retried = tasks.retry_card_action(
        None,
        str(uuid.uuid4()),
        f"ticket:{created[1][1]}",
        project_id_str,
    )
    assert str(retried).endswith(":requeued")
    assert len(cap2_env["attempts"]) == before_attempts + 1
    assert query(db_url, "SELECT stage FROM tickets WHERE id = %s", (created[1][1],)) == [
        ("queued",)
    ]
