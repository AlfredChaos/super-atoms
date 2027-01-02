# ruff: noqa: RUF001 - Chinese test fixtures keep their native punctuation.
"""Offline integration tests for S1-05 Nova → sandbox → Pip → Version pipeline."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.agent_runtime.prompts import MiloDecision, PipCheck, PipVerdict
from app.agent_runtime.starter import starter_files
from app.agent_runtime.types import RequirementInfo, RunResult
from app.worker.sandbox import SandboxOutcome


# --------------------------------------------------------------------------- #
# Fake runtime / sandbox doubles
# --------------------------------------------------------------------------- #
def _default_pip_verdict() -> PipVerdict:
    return PipVerdict(
        verdict="pass",
        checks=[
            PipCheck(item="功能完整", result="pass", evidence="页面包含核心功能"),
            PipCheck(item="界面可用", result="pass", evidence="console/page 错误为 0"),
            PipCheck(item="持久化", result="pass", evidence="使用 window.atomsdb 读写"),
        ],
        evidence=["verify clean", "hard rules passed"],
    )


def _uncertain_pip_verdict() -> PipVerdict:
    return PipVerdict(
        verdict="uncertain",
        checks=[
            PipCheck(item="功能完整", result="pass", evidence="页面包含核心功能"),
            PipCheck(
                item="移动端布局",
                result="uncertain",
                evidence="未验证 390px 视口下的布局",
            ),
            PipCheck(item="持久化", result="pass", evidence="使用 window.atomsdb 读写"),
        ],
        evidence=["无法确认移动端适配"],
    )


def write_valid_app(root: str | None, *, marker: str = "v1") -> None:
    if not root:
        return
    base = Path(root)
    (base / "src" / "components").mkdir(parents=True, exist_ok=True)
    (base / "src" / "App.tsx").write_text(
        "import { useEffect, useState } from 'react'\n"
        "import TodoItem from './components/TodoItem.tsx'\n"
        "// marker: " + marker + "\n"
        "export default function App() {\n"
        "  const [items, setItems] = useState<string[]>([])\n"
        "  useEffect(() => {\n"
        "    window.atomsdb.list('todo:').then((rows) => setItems(rows.map((r) => r.key)))\n"
        "  }, [])\n"
        "  async function add() {\n"
        "    await window.atomsdb.set('todo:1', { text: '买咖啡豆' })\n"
        "    setItems((cur) => [...cur, 'todo:1'])\n"
        "  }\n"
        "  return (\n"
        "    <main>\n"
        "      <h1>待办清单</h1>\n"
        "      <button onClick={add}>添加</button>\n"
        "      <ul>{items.map((i) => <TodoItem key={i} id={i} />)}</ul>\n"
        "    </main>\n"
        "  )\n"
        "}\n",
        encoding="utf-8",
    )
    (base / "src" / "components" / "TodoItem.tsx").write_text(
        "export default function TodoItem({ id }: { id: string }) {\n  return <li>{id}</li>\n}\n",
        encoding="utf-8",
    )
    # index.html from the starter already includes <script src="/sdk.js">.
    index_path = base / "index.html"
    if index_path.exists():
        html = index_path.read_text(encoding="utf-8")
    else:
        html = (
            '<!doctype html><html><head><title>App</title></head>'
            '<body><div id="root"></div></body></html>'
        )
    if '<script src="/sdk.js"></script>' not in html:
        html = html.replace("</body>", '<script src="/sdk.js"></script>\n</body>')
    if "<title>待办清单</title>" not in html:
        html = html.replace("<title>Super Atoms App</title>", "<title>待办清单</title>")
    index_path.write_text(html, encoding="utf-8")


def write_invalid_app(root: str | None, *, marker: str = "bad") -> None:
    """Static HTML without /sdk.js and without any real atomsdb call."""
    if not root:
        return
    base = Path(root)
    (base / "src").mkdir(parents=True, exist_ok=True)
    (base / "index.html").write_text(
        "<!doctype html><html><head><title>Bad</title></head>"
        '<body><div id="root">static</div></body></html>',
        encoding="utf-8",
    )
    (base / "src" / "App.tsx").write_text(
        "// window.atomsdb.set('fake')\n"
        "const text = \"window.atomsdb.get('x')\"\n"
        "export default function App() { return <main>{text}</main> }\n",
        encoding="utf-8",
    )


def write_app_without_atomsdb(root: str | None) -> None:
    """Keeps /sdk.js but has no real atomsdb call (hard rule must fail)."""
    write_valid_app(root)
    base = Path(root)
    (base / "src" / "App.tsx").write_text(
        "export default function App() {\n"
        "  return <main><h1>待办清单</h1><p>仅静态展示</p></main>\n"
        "}\n",
        encoding="utf-8",
    )
    (base / "src" / "components" / "TodoItem.tsx").unlink()
    (base / "index.html").write_text(
        (base / "index.html")
        .read_text(encoding="utf-8")
        .replace("</body>", '<script src="/sdk.js"></script>\n</body>'),
        encoding="utf-8",
    )


class ScriptedRuntime:
    def __init__(self) -> None:
        self.milo_calls: list[dict[str, Any]] = []
        self.milo_chat_calls: list[dict[str, Any]] = []
        self.nova_calls: list[dict[str, Any]] = []
        self.pip_calls: list[dict[str, Any]] = []
        self.continue_calls: list[dict[str, Any]] = []
        self.cancel_calls: list[dict[str, Any]] = []
        self.milo_decision: Any = MiloDecision(
            outcome="accept", reason="owner request", confidence=0.95
        )
        self.nova_script: list[Any] = []
        self.pip_script: list[Any] = []
        self.continue_script: list[Any] = []
        self.nova_writer: Any = write_valid_app

    def _result(
        self,
        agent_key: str,
        kwargs: dict[str, Any],
        *,
        status: str = "completed",
        content: Any = None,
        structured_output: Any = None,
        requirements: list[RequirementInfo] | None = None,
        error: dict[str, Any] | None = None,
    ) -> RunResult:
        total = len(self.nova_calls) + len(self.pip_calls) + len(self.continue_calls)
        run_id = f"{agent_key}_run_{total}_{uuid.uuid4().hex[:6]}"
        return RunResult(
            run_id=run_id,
            session_id=kwargs.get("session_id") or f"{agent_key}_sess",
            user_id=kwargs.get("user_id"),
            agent_key=agent_key,
            agent_definition_id=None,
            status=status,
            content=content,
            structured_output=structured_output,
            requirements=list(requirements or []),
            error=error,
            model={"adapter": "deepseek", "model": "deepseek-chat", "source": "system"},
            root=kwargs.get("root") or f"/tmp/fake/{run_id}",
        )

    def _consume_script(
        self, script: list[Any], kwargs: dict[str, Any], agent_key: str
    ) -> Any | None:
        if not script:
            return None
        spec = script.pop(0)
        if isinstance(spec, Exception):
            raise spec
        if isinstance(spec, RunResult):
            return spec
        if isinstance(spec, dict):
            status = str(spec.get("status") or "completed")
            writer = spec.get("writer", self.nova_writer if agent_key == "nova" else None)
            if writer is not None and status == "completed":
                writer(kwargs.get("root"))
            return self._result(
                agent_key,
                kwargs,
                status=status,
                content=spec.get("content"),
                structured_output=spec.get("structured_output"),
                requirements=spec.get("requirements"),
                error=spec.get("error"),
            )
        if isinstance(spec, PipVerdict):
            return self._result(agent_key, kwargs, structured_output=spec)
        if isinstance(spec, str):
            return self._result(agent_key, kwargs, content=spec)
        return spec

    def start_run(self, agent_ref: Any, input: Any, **kwargs: Any) -> RunResult:
        key = agent_ref.get("key") if isinstance(agent_ref, dict) else str(agent_ref)
        if key == "milo":
            if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
                self.milo_calls.append(
                    {"agent_ref": agent_ref, "prompt": input, **kwargs}
                )
                return self._result("milo", kwargs, structured_output=self.milo_decision)
            from app.domain.inbox import DEFAULT_ACCEPT_REPLY, DEFAULT_SMALL_TALK_REPLY

            self.milo_chat_calls.append(
                {"agent_ref": agent_ref, "prompt": input, **kwargs}
            )
            decision = self.milo_decision
            reply = getattr(decision, "reply", None)
            content = reply if isinstance(reply, str) and reply.strip() else None
            if content is None:
                content = (
                    DEFAULT_ACCEPT_REPLY
                    if getattr(decision, "outcome", None) in ("accept", "would_accept")
                    else DEFAULT_SMALL_TALK_REPLY
                )
            return self._result("milo", kwargs, content=content)
        if key == "nova":
            self.nova_calls.append({"agent_ref": agent_ref, "prompt": input, **kwargs})
            scripted = self._consume_script(self.nova_script, kwargs, "nova")
            if scripted is not None:
                return scripted
            self.nova_writer(kwargs.get("root"))
            return self._result("nova", kwargs, content="页面已完成")
        if key == "pip":
            self.pip_calls.append({"agent_ref": agent_ref, "prompt": input, **kwargs})
            scripted = self._consume_script(self.pip_script, kwargs, "pip")
            if scripted is not None:
                return scripted
            return self._result("pip", kwargs, structured_output=_default_pip_verdict())
        raise AssertionError(f"unexpected agent_ref {agent_ref!r}")

    def continue_run(self, agent_ref: Any, **kwargs: Any) -> RunResult:
        self.continue_calls.append({"agent_ref": agent_ref, **kwargs})
        scripted = self._consume_script(self.continue_script, kwargs, "nova")
        if scripted is not None:
            return scripted
        self.nova_writer(kwargs.get("root"))
        return self._result("nova", kwargs, content="恢复后完成")

    def cancel(self, run_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        self.cancel_calls.append({"run_id": run_id, "session_id": session_id})
        return {"run_id": run_id, "cancelled": True}


def _dist_files(payload: dict[str, Any], *, title: str = "待办清单") -> list[dict[str, str]]:
    files = payload.get("files") or {}
    index_html = str(files.get("index.html") or "<!doctype html><div id='root'></div>")
    return [
        {"path": "index.html", "encoding": "utf8", "content": index_html},
        {"path": "assets/app.js", "encoding": "utf8", "content": "console.log('ok')"},
        {
            "path": "assets/hero.png",
            "encoding": "base64",
            "content": base64.b64encode(b"PNGDATA").decode(),
        },
    ]


def _dist_bytes(files: list[dict[str, str]]) -> int:
    total = 0
    for item in files:
        if item["encoding"] == "utf8":
            total += len(item["content"].encode("utf-8"))
        else:
            total += len(base64.b64decode(item["content"]))
    return total


def passed_outcome(
    payload: dict[str, Any],
    *,
    title: str = "待办清单",
    verify_overrides: dict[str, Any] | None = None,
) -> SandboxOutcome:
    files = _dist_files(payload, title=title)
    verify: dict[str, Any] = {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": title, "text_excerpt": f"{title} 待办 添加"},
    }
    if verify_overrides:
        verify.update(verify_overrides)
    return SandboxOutcome(
        status="passed",
        build_status="passed",
        duration_ms=25,
        log="vite build ok",
        dist={"files": files, "file_count": len(files), "total_bytes": _dist_bytes(files)},
        verify=verify,
    )


def failed_build_outcome(code: str = "build_failed", message: str = "tsc failed") -> SandboxOutcome:
    return SandboxOutcome(
        status="failed",
        build_status="failed",
        error={"code": code, "message": message},
        build_error={"code": code, "message": message},
        duration_ms=30,
        log="error TS2304: Cannot find name",
    )


def verify_failed_outcome(
    payload: dict[str, Any], *, text: str = "Uncaught boom"
) -> SandboxOutcome:
    base = passed_outcome(payload)
    verify = dict(base.verify or {})
    verify["console_errors"] = [{"type": "error", "text": text, "location": "assets/app.js:1"}]
    return SandboxOutcome(
        status="failed",
        build_status="passed",
        error={"code": "verify_failed", "message": "页面验证发现硬错误"},
        duration_ms=25,
        log="vite build ok",
        dist=base.dist,
        verify=verify,
    )


_PWA_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _pwa_verify(
    *,
    ok: bool = True,
    errors: list[str] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "ok": ok,
        "secure_context": ok,
        "manifest_linked": ok,
        "manifest_ok": ok,
        "icons_ok": ok,
        "service_worker_registered": ok,
        "offline_shell_ok": ok,
        "errors": list(errors or []),
    }
    report.update(overrides)
    return {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "PWA 待办", "text_excerpt": "PWA 待办 离线应用壳"},
        "pwa": report,
    }


def _pwa_dist(payload: dict[str, Any]) -> dict[str, Any]:
    from app.agent_runtime.starter import starter_files

    source = starter_files("l2-pwa")
    source.update(
        {
            str(key): str(value)
            for key, value in (payload.get("files") or {}).items()
            if isinstance(value, str)
        }
    )
    dist_files: list[dict[str, str]] = [
        {"path": path, "encoding": "utf8", "content": source.get(path, "")}
        for path in ("index.html", "styles.css", "app.js", "manifest.webmanifest", "sw.js")
    ]
    from app.domain.profile import get_profile

    for icon in get_profile("l2-pwa")["pwa"]["icons"]:
        dist_files.append(
            {"path": icon["src"], "encoding": "base64", "content": _PWA_TINY_PNG_B64}
        )
    return {
        "files": dist_files,
        "file_count": len(dist_files),
        "total_bytes": _dist_bytes(dist_files),
    }


def pwa_passed_outcome(payload: dict[str, Any]) -> SandboxOutcome:
    return SandboxOutcome(
        status="passed",
        build_status="passed",
        duration_ms=12,
        log="static build ok",
        dist=_pwa_dist(payload),
        verify=_pwa_verify(),
    )


def pwa_verify_failed_outcome(payload: dict[str, Any]) -> SandboxOutcome:
    errors = [
        "service worker not registered/active: service worker not ready",
        "offline shell is empty after reload",
    ]
    return SandboxOutcome(
        status="failed",
        build_status="passed",
        error={
            "code": "verify_failed",
            "message": "页面验证失败：PWA 检查未通过：" + "；".join(errors) + "。修复后重试。",
        },
        duration_ms=12,
        log="static build ok",
        dist=_pwa_dist(payload),
        verify=_pwa_verify(
            ok=False,
            errors=errors,
            secure_context=True,
            manifest_linked=True,
            manifest_ok=True,
            icons_ok=True,
            service_worker_registered=False,
            offline_shell_ok=False,
        ),
    )


class ScriptedSandbox:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.script: list[Any] = []
        self.default: Any = passed_outcome

    def build_and_verify(self, payload: dict[str, Any]) -> SandboxOutcome:
        self.requests.append(payload)
        spec = self.script.pop(0) if self.script else self.default
        if callable(spec):
            return spec(payload)
        return spec

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------- #
# Fixtures / DB helpers
# --------------------------------------------------------------------------- #
@pytest.fixture
def env(migrated_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path):
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import sandbox as sandbox_module
    from app.worker import tasks

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_s1_05")
        project = create_project(
            session,
            "owner_hash_s1_05",
            name="S1-05 Test",
            description="",
            priority="P1",
            tags=[],
        )
        session.commit()
        project_id = project.id
    finally:
        session.close()

    runtime = ScriptedRuntime()
    sandbox = ScriptedSandbox()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(sandbox_module, "get_sandbox_client", lambda: sandbox)

    queued: list[tuple[str, dict[str, Any]]] = []

    def _record(name: str):
        def _fn(**kwargs: Any) -> int:
            queued.append((name, kwargs))
            return len(queued)

        return _fn

    monkeypatch.setattr(tasks, "enqueue_process_inbox", _record("process_inbox"))
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", _record("run_ticket_attempt"))
    monkeypatch.setattr(tasks, "enqueue_resume_requirement", _record("resume_requirement"))
    monkeypatch.setattr(tasks, "enqueue_cancel_ticket", _record("cancel_ticket"))
    monkeypatch.setattr(tasks, "enqueue_build_version", _record("build_version"))
    return {
        "project_id": project_id,
        "owner_hash": "owner_hash_s1_05",
        "runtime": runtime,
        "sandbox": sandbox,
        "queued": queued,
        "tmp_path": tmp_path,
    }


def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        conn = session.connection()
        result = conn.exec_driver_sql(sql, params) if params else conn.exec_driver_sql(sql)
        return [tuple(row) for row in result.all()]
    finally:
        session.close()


def _scalar(sql: str, params: tuple[Any, ...] = ()) -> Any:
    rows = _rows(sql, params)
    return rows[0][0] if rows else None


def _execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        conn = session.connection()
        if params:
            conn.exec_driver_sql(sql, params)
        else:
            conn.exec_driver_sql(sql)
        session.commit()
    finally:
        session.close()


def _events(project_id: uuid.UUID) -> list[tuple[str, dict[str, Any], str | None]]:
    rows = _rows(
        "SELECT type, payload, ticket_id::text FROM project_events "
        "WHERE project_id = %s ORDER BY seq ASC",
        (project_id,),
    )
    return [(str(t), dict(p or {}), tid) for t, p, tid in rows]


def _create_conversation(project_id: uuid.UUID) -> uuid.UUID:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project

    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        conversation = create_conversation(session, project, title="主聊天")
        session.commit()
        return conversation.id
    finally:
        session.close()


def _send_message(
    project_id: uuid.UUID, conversation_id: uuid.UUID, content: str
) -> tuple[str, str]:
    from app.core.db import get_session_factory
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation

    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conversation_id)
        outcome = enqueue_message(
            session,
            conversation,
            content_raw=content,
            attachment_ids=[],
            source="chat",
            response_builder=lambda _message, payload: payload,
        )
        session.commit()
        assert outcome.inbox_event_id is not None
        return outcome.inbox_event_id, str(outcome.message.id)
    finally:
        session.close()


def _out(value: Any) -> str:
    text = str(value)
    parts = text.split(":", 2)
    return parts[2] if len(parts) == 3 else text


def _start_ticket(env: dict[str, Any], text: str) -> dict[str, Any]:
    from app.worker import tasks

    project_id = env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, text)
    out = tasks.process_inbox(None, event_id)
    assert _out(out) == "processed:accept"
    ticket_id = _scalar(
        "SELECT id::text FROM tickets WHERE project_id = %s ORDER BY created_at DESC LIMIT 1",
        (project_id,),
    )
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s ORDER BY attempt DESC LIMIT 1",
        (ticket_id,),
    )
    return {
        "project_id": project_id,
        "conversation_id": conversation_id,
        "event_id": event_id,
        "message_id": message_id,
        "ticket_id": ticket_id,
        "assignment_id": assignment_id,
    }


def _latest_version(project_id: uuid.UUID) -> dict[str, Any]:
    rows = _rows(
        "SELECT id::text, number, status, branch, parent_version_id::text, source_type, "
        "source_id, ticket_id::text, conversation_id::text, summary, files, entry_file, "
        "pages, eval_score, eval_detail, preview_slug, verified_at "
        "FROM versions WHERE project_id = %s ORDER BY number DESC LIMIT 1",
        (project_id,),
    )
    assert rows
    row = rows[0]
    return {
        "id": row[0],
        "number": row[1],
        "status": row[2],
        "branch": row[3],
        "parent_version_id": row[4],
        "source_type": row[5],
        "source_id": row[6],
        "ticket_id": row[7],
        "conversation_id": row[8],
        "summary": row[9],
        "files": row[10] or {},
        "entry_file": row[11],
        "pages": row[12] or [],
        "eval_score": row[13],
        "eval_detail": row[14] or {},
        "preview_slug": row[15],
        "verified_at": row[16],
    }


# --------------------------------------------------------------------------- #
# 1. Happy path
# --------------------------------------------------------------------------- #
def test_happy_path_verified_version_build_artifact_cards_events_pointers(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    ids = _start_ticket(env, "做一个待办清单网页，数据刷新后还在")
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"

    version = _latest_version(project_id)
    assert version["number"] == 1
    assert version["status"] == "verified"
    assert version["branch"] == "main"
    assert version["parent_version_id"] is None
    assert version["source_type"] == "chat"
    assert version["source_id"] == ids["message_id"]
    assert version["ticket_id"] == ids["ticket_id"]
    assert version["conversation_id"] == str(ids["conversation_id"])
    assert version["entry_file"] == "index.html"
    assert version["verified_at"] is not None
    assert set(version["files"]) >= {
        "package.json",
        "index.html",
        "src/main.tsx",
        "src/App.tsx",
        "src/components/TodoItem.tsx",
    }
    assert '<script src="/sdk.js"></script>' in version["files"]["index.html"]
    assert "window.atomsdb.set" in version["files"]["src/App.tsx"]
    assert version["pages"][0]["path"] == "/"
    assert version["pages"][0]["title"] == "待办清单"

    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["hard_checks"]["console_errors"] == 0
    assert detail["hard_checks"]["page_errors"] == 0
    assert detail["hard_checks"]["failed_requests"] == 0
    assert detail["hard_checks"]["atomsdb_ok"] is True
    assert detail["hard_checks"]["manifest_ok"] is True
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["verdict"] == "pass"
    assert len(detail["judge"]["checks"]) == 3
    assert all(item["evidence"] for item in detail["checks"])
    total = len(detail["checks"])
    assert total == 9  # 6 hard checks + 3 judge checks
    passed = sum(1 for item in detail["checks"] if item["result"] == "pass")
    assert version["eval_score"] == f"{passed}/{total}"
    assert passed == total
    assert detail["limitations"]

    builds = _rows(
        "SELECT id::text, status, duration_ms, error, log, finished_at "
        "FROM builds WHERE project_id = %s",
        (project_id,),
    )
    assert len(builds) == 1
    build_id, build_status, duration_ms, error, log, finished_at = builds[0]
    assert build_status == "passed"
    assert duration_ms == 25
    assert error is None
    assert "vite build ok" in log
    assert finished_at is not None

    artifacts = _rows(
        "SELECT id::text, version_id::text, files, file_count, total_bytes "
        "FROM artifacts WHERE project_id = %s",
        (project_id,),
    )
    assert len(artifacts) == 1
    _, artifact_version_id, artifact_files, file_count, total_bytes = artifacts[0]
    assert artifact_version_id == version["id"]
    assert file_count == 3
    expected_files = _dist_files(env["sandbox"].requests[0])
    assert artifact_files == expected_files
    assert total_bytes == _dist_bytes(expected_files)
    by_path = {item["path"]: item for item in artifact_files}
    assert base64.b64decode(by_path["assets/hero.png"]["content"]) == b"PNGDATA"
    assert by_path["assets/app.js"]["encoding"] == "utf8"

    cards = _rows(
        "SELECT kind, state, payload, conversation_id::text, ticket_id::text "
        "FROM cards WHERE ticket_id = %s ORDER BY created_at ASC",
        (ids["ticket_id"],),
    )
    kinds = [row[0] for row in cards]
    assert kinds == ["decision", "eval_report", "preview"]
    eval_card = next(row for row in cards if row[0] == "eval_report")
    assert eval_card[1] == "completed"
    assert eval_card[3] == str(ids["conversation_id"])
    assert eval_card[4] == ids["ticket_id"]
    eval_payload = eval_card[2]
    assert eval_payload["version_id"] == version["id"]
    assert eval_payload["verdict"] == "pass"
    assert len(eval_payload["checks"]) == 9
    assert eval_payload["hard_checks"]["build_passed"] is True
    assert eval_payload["evidence"]
    preview_card = next(row for row in cards if row[0] == "preview")
    preview_payload = preview_card[2]
    assert preview_payload["version_id"] == version["id"]
    assert preview_payload["preview_url"] is None
    assert preview_payload["eval_score"] == version["eval_score"]
    assert preview_payload["summary"]

    # Pointers: verified version becomes conversation current + project head; published untouched.
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        == version["id"]
    )
    assert (
        _scalar(
            "SELECT current_branch FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        == "main"
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,))
        == version["id"]
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        is None
    )

    # Ticket/assignment/message terminal states.
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "delivered")
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],)) == "done"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "completed"
    from app.domain.inbox import DEFAULT_ACCEPT_REPLY

    bot_rows = _rows(
        "SELECT content, agent_key, reply_to_message_id::text, role, status "
        "FROM messages WHERE conversation_id = %s AND role = 'bot' "
        "ORDER BY created_at, agent_key",
        (ids["conversation_id"],),
    )
    assert bot_rows == [
        (DEFAULT_ACCEPT_REPLY, "milo", ids["message_id"], "bot", "completed"),
        ("V1 已完成并通过自检，可以预览或发布。", "nova", ids["message_id"], "bot", "completed"),
    ]

    events = _events(project_id)
    types = [event[0] for event in events]
    for expected in (
        "version.created",
        "version.updated",
        "build.updated",
        "run.step",
        "bot.status",
        "card.created",
        "message.created",
        "message.updated",
        "ticket.created",
        "ticket.updated",
        "assignment.created",
        "assignment.updated",
        "conversation.updated",
        "project.updated",
    ):
        assert expected in types, (expected, types)

    version_created = [payload for typ, payload, _ in events if typ == "version.created"]
    assert len(version_created) == 1
    assert version_created[0]["version"]["id"] == version["id"]
    assert version_created[0]["version"]["number"] == 1
    assert version_created[0]["version"]["status"] == "draft"
    version_updated = [
        payload["version"]["status"] for typ, payload, _ in events if typ == "version.updated"
    ]
    assert "draft" in version_updated and "verified" in version_updated
    build_statuses = [payload["status"] for typ, payload, _ in events if typ == "build.updated"]
    assert build_statuses == ["pending", "running", "passed"]
    assert all(
        payload["version_id"] == version["id"] and payload["build_id"] == build_id
        for typ, payload, _ in events
        if typ == "build.updated"
    )
    pip_steps = [
        payload
        for typ, payload, _ in events
        if typ == "run.step" and payload.get("agent_key") == "pip"
    ]
    assert any("构建" in payload.get("title", "") for payload in pip_steps)
    assert any("硬规则" in payload.get("title", "") for payload in pip_steps)
    assert any("清单" in payload.get("title", "") for payload in pip_steps)
    assert all(payload.get("version_id") == version["id"] for payload in pip_steps)
    pip_statuses = [
        payload.get("status")
        for typ, payload, _ in events
        if typ == "bot.status" and payload.get("agent_key") == "pip"
    ]
    assert "working" in pip_statuses and "done" in pip_statuses
    card_kinds = [payload["card"]["kind"] for typ, payload, _ in events if typ == "card.created"]
    assert "eval_report" in card_kinds and "preview" in card_kinds


# --------------------------------------------------------------------------- #
# 2. Repair loop success
# --------------------------------------------------------------------------- #
def test_repair_round_fixes_same_version_with_feedback(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]
    runtime.nova_writer = write_valid_app
    runtime.nova_script = [
        {"writer": lambda root: write_valid_app(root, marker="first"), "content": "第一次尝试"},
        {"writer": lambda root: write_valid_app(root, marker="fixed"), "content": "修复完成"},
    ]
    sandbox.script = [failed_build_outcome(), lambda payload: passed_outcome(payload)]
    ids = _start_ticket(env, "做一个待办清单网页")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"

    assert len(runtime.nova_calls) == 2
    assert len(sandbox.requests) == 2  # structured failure is not auto-retried
    repair_prompt = runtime.nova_calls[1]["prompt"]
    assert "build_failed" in repair_prompt
    assert "Previous attempt failed verification" in repair_prompt
    assert "待办清单网页" in repair_prompt

    version = _latest_version(project_id)
    assert version["number"] == 1
    assert version["status"] == "verified"
    assert "fixed" in version["files"]["src/App.tsx"]
    assert _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == 1
    builds = _rows(
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s ORDER BY created_at ASC",
        (version["id"],),
    )
    assert builds == [("failed", "build_failed"), ("passed", None)]
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version["id"],)) == 1
    pipeline = _scalar("SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],))
    assert pipeline["repair_round"] == 1
    assert pipeline["phase"] == "verified"
    assert len(runtime.pip_calls) == 2
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "delivered")
    ]


def test_repair_round_fixes_dependency_whitelist_hard_failure(env) -> None:
    import json

    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]

    def _write_evil_dep(root: str | None) -> None:
        write_valid_app(root)
        assert root is not None
        pkg_path = Path(root) / "package.json"
        manifest = json.loads(pkg_path.read_text(encoding="utf-8"))
        manifest["dependencies"]["evil-pkg"] = "^1.0.0"
        pkg_path.write_text(json.dumps(manifest), encoding="utf-8")

    def _write_clean(root: str | None) -> None:
        write_valid_app(root, marker="clean")
        assert root is not None
        (Path(root) / "package.json").write_text(starter_files()["package.json"], encoding="utf-8")

    runtime.nova_script = [
        {"writer": _write_evil_dep},
        {"writer": _write_clean},
    ]
    ids = _start_ticket(env, "做一个待办清单网页")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"
    assert len(runtime.nova_calls) == 2
    repair_prompt = runtime.nova_calls[1]["prompt"]
    assert "evil-pkg" in repair_prompt
    assert "白名单" in repair_prompt

    version = _latest_version(project_id)
    assert version["number"] == 1
    assert version["status"] == "verified"
    assert "evil-pkg" not in version["files"]["package.json"]
    assert "clean" in version["files"]["src/App.tsx"]
    assert len(runtime.pip_calls) == 2
    pipeline = _scalar("SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],))
    assert pipeline["repair_round"] == 1
    assert _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == 1
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version["id"],)) == 1


# --------------------------------------------------------------------------- #
# 3. Repair exhausted
# --------------------------------------------------------------------------- #
def test_repair_exhausted_fails_version_and_side_effects_are_idempotent(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]
    sandbox.default = lambda payload: verify_failed_outcome(payload)
    ids = _start_ticket(env, "做一个会失败的页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"

    assert len(runtime.nova_calls) == 3  # initial + 2 repair rounds
    assert len(runtime.pip_calls) == 3
    assert len(sandbox.requests) == 3
    version = _latest_version(project_id)
    assert version["status"] == "failed"
    assert version["verified_at"] is None
    assert version["eval_detail"]["verdict"] == "fail"
    assert version["eval_detail"]["hard_checks"]["console_errors"] == 1
    assert version["eval_detail"]["hard_checks"]["page_ok"] is False
    assert version["eval_detail"]["hard_checks"]["build_passed"] is False
    assert version["eval_detail"]["judge"]["verdict"] == "pass"
    assert version["eval_score"] == "7/9"

    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        is None
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) is None
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        is None
    )

    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("failed", "failed")
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],)) == "failed"
    )
    message_row = _rows(
        "SELECT status, error->>'code' FROM messages WHERE id = %s", (ids["message_id"],)
    )
    assert message_row == [("failed", "verify_failed")]

    cards = _rows(
        "SELECT kind, state, payload FROM cards WHERE ticket_id = %s ORDER BY created_at ASC",
        (ids["ticket_id"],),
    )
    kinds = [row[0] for row in cards]
    assert kinds.count("eval_report") == 1
    assert kinds.count("system_problem") == 1
    assert "preview" not in kinds
    eval_card = next(row for row in cards if row[0] == "eval_report")
    assert eval_card[2]["verdict"] == "fail"
    assert eval_card[2]["version_id"] == version["id"]
    problem_card = next(row for row in cards if row[0] == "system_problem")
    problem_payload = problem_card[2]
    assert problem_payload["retryable"] is True
    assert problem_payload["retry_target"] == f"ticket:{ids['ticket_id']}"
    assert problem_payload["title"]
    assert problem_payload["detail"]
    assert problem_card[1] == "pending"

    events = _events(project_id)
    assert any(
        typ == "version.updated" and payload["version"]["status"] == "failed"
        for typ, payload, _ in events
    )
    builds = _rows(
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s ORDER BY created_at ASC",
        (version["id"],),
    )
    assert builds == [("failed", "verify_failed")] * 3
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version["id"],)) == 1

    # Duplicate delivery / retry is idempotent: no new rows/cards/events.
    before = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,)),
        len(runtime.nova_calls),
    )
    out_again = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out_again) == "failed"
    after = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,)),
        len(runtime.nova_calls),
    )
    assert after == before


# --------------------------------------------------------------------------- #
# 4. Hard rules vs LLM judge
# --------------------------------------------------------------------------- #
def test_hard_rule_failure_is_not_overturned_by_llm_pass(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.nova_writer = write_invalid_app
    ids = _start_ticket(env, "做一个静态假页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"
    assert len(runtime.pip_calls) == 3  # judge still called, always overridden
    assert len(runtime.nova_calls) == 3
    version = _latest_version(project_id)
    assert version["status"] == "failed"
    detail = version["eval_detail"]
    assert detail["verdict"] == "fail"
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["verdict"] == "pass"
    assert detail["hard_checks"]["sdk_script_ok"] is False
    assert detail["hard_checks"]["atomsdb_ok"] is False
    assert detail["hard_checks"]["all_passed"] is False
    assert any(
        item["item"].startswith("atomsdb") and item["result"] == "fail" for item in detail["checks"]
    )
    assert any(item["item"] == "持久化" and item["result"] == "pass" for item in detail["checks"])
    eval_card = _rows(
        "SELECT payload FROM cards WHERE ticket_id = %s AND kind = 'eval_report'",
        (ids["ticket_id"],),
    )
    assert len(eval_card) == 1
    assert eval_card[0][0]["verdict"] == "fail"
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) is None
    )


def test_hard_rules_pass_but_judge_uncertain_keeps_evidence_and_never_verifies(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.pip_script = [_uncertain_pip_verdict() for _ in range(3)]
    ids = _start_ticket(env, "做一个移动端也需要好看的页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"
    assert len(runtime.pip_calls) == 3
    version = _latest_version(project_id)
    assert version["status"] == "failed"
    detail = version["eval_detail"]
    assert detail["verdict"] == "uncertain"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["judge"]["verdict"] == "uncertain"
    uncertain_checks = [item for item in detail["judge"]["checks"] if item["result"] == "uncertain"]
    assert uncertain_checks == [
        {
            "item": "移动端布局",
            "result": "uncertain",
            "evidence": "未验证 390px 视口下的布局",
        }
    ]
    assert "无法确认移动端适配" in detail["judge"]["evidence"]
    card = _rows(
        "SELECT payload FROM cards WHERE ticket_id = %s AND kind = 'eval_report'",
        (ids["ticket_id"],),
    )
    assert card[0][0]["verdict"] == "uncertain"
    assert any(item["result"] == "uncertain" for item in card[0][0]["checks"])
    assert _rows("SELECT error->>'code' FROM messages WHERE id = %s", (ids["message_id"],)) == [
        ("eval_uncertain",)
    ]
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        is None
    )


@pytest.mark.parametrize(
    "pip_spec",
    [
        {
            "structured_output": {
                "verdict": "pass",
                "checks": [
                    {"item": "只有两条", "result": "pass", "evidence": "e1"},
                    {"item": "不合法", "result": "pass", "evidence": "e2"},
                ],
            }
        },
        {"content": "this is not valid json"},
        {
            "structured_output": {
                "verdict": "pass",
                "checks": [
                    {"item": "缺证据一", "result": "pass", "evidence": ""},
                    {"item": "b", "result": "pass", "evidence": "e2"},
                    {"item": "c", "result": "pass", "evidence": "e3"},
                ],
            }
        },
        "not-json-at-all",
    ],
)
def test_persistent_invalid_judge_degrades_to_verified_pass(env, pip_spec) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    invalid = dict(pip_spec) if isinstance(pip_spec, dict) else pip_spec
    runtime.pip_script = [dict(invalid) if isinstance(invalid, dict) else invalid for _ in range(3)]
    ids = _start_ticket(env, "做一个页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"
    assert len(runtime.pip_calls) == 3  # bounded: 3 total attempts, no repair rounds entered
    assert "Format rules" in runtime.pip_calls[0]["prompt"]
    assert "Retry attempt 2" in runtime.pip_calls[1]["prompt"]
    assert "Retry attempt 3" in runtime.pip_calls[2]["prompt"]

    version = _latest_version(project_id)
    assert version["status"] == "verified"
    assert version["verified_at"] is not None
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["judge"]["status"] == "degraded"
    assert detail["judge"]["verdict"] == "uncertain"
    assert detail["judge"]["checks"] == []
    assert detail["judge"]["attempts"] == 3
    assert detail["judge"]["error"]["code"] == "pip_judge_invalid"
    assert len(detail["checks"]) == 6
    assert all(item["result"] == "pass" for item in detail["checks"])
    assert version["eval_score"] == "6/6"
    assert any("Pip LLM 清单判断不可用" in item for item in detail["limitations"])
    assert all("judge" not in item["item"] for item in detail["checks"])

    cards = _rows(
        "SELECT kind, payload FROM cards WHERE ticket_id = %s ORDER BY kind",
        (ids["ticket_id"],),
    )
    eval_cards = [payload for kind, payload in cards if kind == "eval_report"]
    assert len(eval_cards) == 1
    assert eval_cards[0]["verdict"] == "pass"
    assert eval_cards[0]["eval_score"] == "6/6"
    assert all("judge" not in item["item"] for item in eval_cards[0]["checks"])
    assert len([kind for kind, _payload in cards if kind == "preview"]) == 1
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "delivered")
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],))
        == "done"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "completed"

    judge_events = [
        payload
        for typ, payload, _ticket in _events(project_id)
        if typ == "run.step"
        and payload.get("agent_key") == "pip"
        and str(payload.get("title", "")).startswith("Pip 清单判断")
    ]
    assert [event["status"] for event in judge_events] == ["working", "done"]
    assert judge_events[0]["step_index"] == judge_events[1]["step_index"]
    assert judge_events[0]["run_id"] == judge_events[1]["run_id"]
    assert judge_events[0]["round_index"] == 0


def test_invalid_judge_output_retries_then_recovers(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.pip_script = [
        {
            "structured_output": {
                "verdict": "pass",
                "checks": [],
            }
        },
        _default_pip_verdict(),
    ]
    ids = _start_ticket(env, "做一个页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"
    assert len(runtime.pip_calls) == 2
    assert "Retry attempt 2" in runtime.pip_calls[1]["prompt"]
    version = _latest_version(project_id)
    assert version["status"] == "verified"
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["attempts"] == 2
    assert len(detail["judge"]["checks"]) == 3
    assert version["eval_score"] == "9/9"
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind = 'eval_report'",
            (ids["ticket_id"],),
        )
        == 1
    )
    judge_events = [
        payload
        for typ, payload, _ticket in _events(project_id)
        if typ == "run.step"
        and payload.get("agent_key") == "pip"
        and str(payload.get("title", "")).startswith("Pip 清单判断")
    ]
    assert [event["status"] for event in judge_events] == ["working", "done"]
    assert judge_events[0]["step_index"] == judge_events[1]["step_index"]


@pytest.mark.parametrize(
    "first_failure",
    [
        {"status": "error", "error": {"code": "structured_output_invalid", "message": "bad"}},
        RuntimeError("provider timeout"),
    ],
)
def test_error_judge_status_or_exception_is_retried(env, first_failure) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.pip_script = [first_failure, _default_pip_verdict()]
    ids = _start_ticket(env, "做一个页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"
    assert len(runtime.pip_calls) == 2
    assert "Retry attempt 2" in runtime.pip_calls[1]["prompt"]
    version = _latest_version(project_id)
    assert version["status"] == "verified"
    detail = version["eval_detail"]
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["attempts"] == 2


def test_error_judge_status_recovers_valid_json_from_content(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    verdict = _default_pip_verdict()
    runtime.pip_script = [
        {
            "status": "error",
            "content": verdict.model_dump_json(),
            "error": {"code": "structured_output_invalid", "message": "stale"},
        }
    ]
    ids = _start_ticket(env, "做一个页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"
    assert len(runtime.pip_calls) == 1
    version = _latest_version(project_id)
    assert version["status"] == "verified"
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["attempts"] == 1
    assert len(detail["judge"]["checks"]) == 3


def test_persistent_invalid_judge_with_hard_failure_stays_failed(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.nova_writer = write_invalid_app
    runtime.pip_script = [
        {"structured_output": {"verdict": "pass", "checks": []}} for _ in range(9)
    ]
    ids = _start_ticket(env, "做一个静态假页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"
    assert len(runtime.pip_calls) == 9  # 3 repair rounds x 3 bounded judge attempts
    version = _latest_version(project_id)
    assert version["status"] == "failed"
    detail = version["eval_detail"]
    assert detail["verdict"] == "fail"
    assert detail["hard_checks"]["all_passed"] is False
    assert detail["judge"]["status"] == "degraded"
    assert detail["judge"]["verdict"] == "uncertain"
    assert detail["judge"]["checks"] == []
    assert detail["judge"]["attempts"] == 3
    assert version["eval_score"] != "6/6"
    assert all("judge" not in item["item"] for item in detail["checks"])
    assert any("Pip LLM 清单判断不可用" in item for item in detail["limitations"])
    eval_card = _rows(
        "SELECT payload FROM cards WHERE ticket_id = %s AND kind = 'eval_report'",
        (ids["ticket_id"],),
    )
    assert len(eval_card) == 1
    assert eval_card[0][0]["verdict"] == "fail"
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("failed", "failed")
    ]
    judge_events = [
        payload
        for typ, payload, _ticket in _events(project_id)
        if typ == "run.step"
        and payload.get("agent_key") == "pip"
        and payload.get("title") == "Pip 清单判断（第 1 轮）"
    ]
    assert [event["status"] for event in judge_events] == ["working", "failed"]
    assert judge_events[0]["step_index"] == judge_events[1]["step_index"]


def test_event_persister_allocates_unique_step_indices_and_reuses_updates(env) -> None:
    from app.agent_runtime.events import DomainEvent
    from app.worker.common import EventPersister

    project_id = env["project_id"]
    conversation_id = _create_conversation(project_id)
    persister = EventPersister(
        project_id=project_id,
        conversation_id=conversation_id,
        ticket_id=uuid.uuid4(),
        assignment_id=uuid.uuid4(),
        agent_key="pip",
        run_id="eval_run_1",
        round_index=1,
    )
    build_index = persister.emit_step(title="构建版本（第 2 轮）", status="working")
    persister.emit_step(title="构建版本（第 2 轮）", status="done", step_index=build_index)
    persister(
        DomainEvent(
            type="run.step",
            data={"step_index": 1, "title": "调用工具 file_write", "status": "working"},
            run_id="eval_run_1",
        )
    )
    persister(
        DomainEvent(
            type="run.step",
            data={"step_index": 1, "title": "完成工具 file_write", "status": "done"},
            run_id="eval_run_1",
        )
    )
    judge_index = persister.emit_step(title="Pip 清单判断（第 2 轮）", status="working")
    persister.emit_step(title="Pip 清单判断（第 2 轮）", status="failed", step_index=judge_index)

    steps = [
        payload
        for typ, payload, _ticket in _events(project_id)
        if typ == "run.step" and payload.get("agent_key") == "pip"
    ]
    assert [step["status"] for step in steps] == [
        "working",
        "done",
        "working",
        "done",
        "working",
        "failed",
    ]
    assert steps[0]["step_index"] == steps[1]["step_index"] == 1
    assert steps[2]["step_index"] == steps[3]["step_index"] == 2
    assert steps[4]["step_index"] == steps[5]["step_index"] == 3
    assert all(step["run_id"] == "eval_run_1" for step in steps)
    assert all(step["round_index"] == 1 for step in steps)


# --------------------------------------------------------------------------- #
# 5. HITL pause/resume + STOP
# --------------------------------------------------------------------------- #
def _pause_spec(intro: str = "需要确认") -> dict[str, Any]:
    return {
        "status": "paused",
        "content": None,
        "requirements": [
            RequirementInfo(
                requirement_id="req-approval-1",
                kind="approval",
                pause_type="confirmation",
                tool_name="file_write",
                tool_args={"path": "src/App.tsx"},
                needs_confirmation=True,
            )
        ],
    }


def test_hitl_pause_resume_same_version_and_duplicate_resume(env) -> None:
    from app.core.db import get_session_factory
    from app.domain.requests import respond_to_request
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.nova_script = [_pause_spec()]
    ids = _start_ticket(env, "先确认再生成页面")

    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "paused"

    version = _latest_version(project_id)
    assert version["status"] == "draft"
    assert version["verified_at"] is None
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("awaiting_answer", None)
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],))
        == "running"
    )
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "processing"
    )
    requests = _rows(
        "SELECT id::text, kind, status, card_id::text FROM requests WHERE ticket_id = %s",
        (ids["ticket_id"],),
    )
    assert len(requests) == 1 and requests[0][1:3] == ("approval", "pending")
    request_id, _kind, _status, card_id = requests[0]
    assert _scalar("SELECT state FROM cards WHERE id = %s", (card_id,)) == "pending"
    pipeline = _scalar("SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],))
    assert pipeline["version_id"] == version["id"]
    assert pipeline["root"]
    assert pipeline["phase"] == "paused"
    assert pipeline["repair_round"] == 0
    types = [typ for typ, _, _ in _events(project_id)]
    assert "request.created" in types and "card.created" in types
    assert any(
        payload.get("status") == "waiting"
        for typ, payload, _ in _events(project_id)
        if typ == "bot.status"
    )
    assert env["sandbox"].requests == []
    assert _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)) == 0

    session = get_session_factory()()
    try:
        respond_to_request(session, uuid.UUID(request_id), action="approve", value="好的")
        session.commit()
    finally:
        session.close()

    out2 = tasks.resume_requirement(None, request_id)
    assert _out(out2) == "completed"
    assert len(runtime.continue_calls) == 1
    # Same version reused (no new version created) and now verified.
    assert _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == 1
    version = _latest_version(project_id)
    assert version["id"] == pipeline["version_id"]
    assert version["status"] == "verified"
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "delivered")
    ]
    assert _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "completed"
    assert _scalar("SELECT status FROM requests WHERE id = %s", (request_id,)) == "answered"
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        == version["id"]
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,))
        == version["id"]
    )

    before = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,)),
        len(runtime.continue_calls),
    )
    assert _out(tasks.resume_requirement(None, request_id)) == "idempotent"
    after = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,)),
        len(runtime.continue_calls),
    )
    assert after == before


def test_hitl_pause_then_stop_keeps_draft_and_pointers(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    runtime.nova_script = [_pause_spec()]
    ids = _start_ticket(env, "暂停后停止")
    assert _out(tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])) == "paused"

    out = tasks.cancel_ticket(None, ids["ticket_id"], str(project_id), str(ids["conversation_id"]))
    assert _out(out) == "stopped"
    version = _latest_version(project_id)
    assert version["status"] == "draft"
    assert version["verified_at"] is None
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "stopped")
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],))
        == "cancelled"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "cancelled"
    assert (
        _scalar(
            "SELECT count(*) FROM requests WHERE ticket_id = %s AND status = 'cancelled'",
            (ids["ticket_id"],),
        )
        == 1
    )
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE ticket_id = %s AND state = 'cancelled'",
            (ids["ticket_id"],),
        )
        == 1
    )
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        is None
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) is None
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        is None
    )
    assert env["sandbox"].requests == []

    before_events = len(_events(project_id))
    before_cards = _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,))
    out_again = tasks.cancel_ticket(
        None, ids["ticket_id"], str(project_id), str(ids["conversation_id"])
    )
    assert _out(out_again) == "idempotent"
    assert len(_events(project_id)) == before_events
    assert (
        _scalar("SELECT count(*) FROM cards WHERE project_id = %s", (project_id,)) == before_cards
    )


# --------------------------------------------------------------------------- #
# 6. STOP during pipeline
# --------------------------------------------------------------------------- #
def test_stop_during_build_keeps_draft_and_never_verifies(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]
    ids = _start_ticket(env, "构建中停止")

    def _cancel_then_pass(payload: dict[str, Any]) -> SandboxOutcome:
        cancel_out = tasks.cancel_ticket(
            None, ids["ticket_id"], str(project_id), str(ids["conversation_id"])
        )
        assert _out(cancel_out) == "stopped"
        return passed_outcome(payload)

    sandbox.script = [_cancel_then_pass]
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "stopped"
    assert len(runtime.pip_calls) == 0
    version = _latest_version(project_id)
    assert version["status"] == "draft"
    assert version["verified_at"] is None
    assert _rows("SELECT stage, outcome FROM tickets WHERE id = %s", (ids["ticket_id"],)) == [
        ("done", "stopped")
    ]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (ids["assignment_id"],))
        == "cancelled"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (ids["message_id"],)) == "cancelled"
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind IN ('eval_report','preview')",
            (ids["ticket_id"],),
        )
        == 0
    )
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        is None
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) is None
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        is None
    )

    before_events = len(_events(project_id))
    assert (
        _out(
            tasks.cancel_ticket(
                None, ids["ticket_id"], str(project_id), str(ids["conversation_id"])
            )
        )
        == "idempotent"
    )
    assert len(_events(project_id)) == before_events


# --------------------------------------------------------------------------- #
# 7. Version numbering / parent / branch / published preservation / idempotency
# --------------------------------------------------------------------------- #
def test_version_numbering_parent_branch_and_published_preserved(env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Conversation, Project, Version
    from app.worker import tasks

    project_id = env["project_id"]
    conversation_id = _create_conversation(project_id)
    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conversation_id)
        project = session.get(Project, project_id)
        v1 = Version(
            project_id=project_id,
            number=1,
            status="verified",
            branch="main",
            source_type="chat",
            source_id="seed",
            ticket_id=None,
            conversation_id=conversation_id,
            summary="初始版本",
            files=starter_files(),
            entry_file="index.html",
            pages=[{"path": "/", "title": "初始"}],
            eval_score="9/9",
            eval_detail={"verdict": "pass"},
            verified_at=datetime.now(UTC),
        )
        session.add(v1)
        session.flush()
        project.head_version_id = v1.id
        project.published_version_id = v1.id
        conversation.current_version_id = v1.id
        conversation.current_branch = "feat/todo"
        session.commit()
        v1_id = str(v1.id)
    finally:
        session.close()

    event1, message1 = _send_message(project_id, conversation_id, "做第一版待办")
    assert _out(tasks.process_inbox(None, event1)) == "processed:accept"
    ticket1 = _scalar(
        "SELECT id::text FROM tickets WHERE project_id = %s ORDER BY created_at DESC LIMIT 1",
        (project_id,),
    )
    assignment1 = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s ORDER BY attempt DESC LIMIT 1",
        (ticket1,),
    )
    assert _out(tasks.run_ticket_attempt(None, ticket1, assignment1)) == "completed"

    version2 = _latest_version(project_id)
    assert version2["number"] == 2
    assert version2["parent_version_id"] == v1_id
    assert version2["branch"] == "feat/todo"
    assert version2["status"] == "verified"
    assert version2["source_id"] == message1
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (conversation_id,),
        )
        == version2["id"]
    )
    assert (
        _scalar("SELECT current_branch FROM conversations WHERE id = %s", (conversation_id,))
        == "feat/todo"
    )
    # Non-default branch does not move project head; published never changes.
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) == v1_id
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        == v1_id
    )

    # Switch back to default branch and iterate again: V3 parent=V2, head=V3, published stays V1.
    _execute("UPDATE conversations SET current_branch = 'main' WHERE id = %s", (conversation_id,))
    event2, message2 = _send_message(project_id, conversation_id, "再加一个页脚")
    assert _out(tasks.process_inbox(None, event2)) == "processed:accept"
    ticket2 = _scalar(
        "SELECT id::text FROM tickets WHERE project_id = %s ORDER BY created_at DESC LIMIT 1",
        (project_id,),
    )
    assert ticket2 != ticket1
    assignment2 = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s ORDER BY attempt DESC LIMIT 1",
        (ticket2,),
    )
    assert _out(tasks.run_ticket_attempt(None, ticket2, assignment2)) == "completed"

    version3 = _latest_version(project_id)
    assert version3["number"] == 3
    assert version3["parent_version_id"] == version2["id"]
    assert version3["branch"] == "main"
    assert version3["status"] == "verified"
    assert version3["source_id"] == message2
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,))
        == version3["id"]
    )
    assert (
        _scalar("SELECT published_version_id::text FROM projects WHERE id = %s", (project_id,))
        == v1_id
    )
    assert _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)) == 3

    before = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
    )
    assert _out(tasks.run_ticket_attempt(None, ticket2, assignment2)) == "delivered"
    after = (
        len(_events(project_id)),
        _scalar("SELECT count(*) FROM versions WHERE project_id = %s", (project_id,)),
        _scalar("SELECT count(*) FROM builds WHERE project_id = %s", (project_id,)),
    )
    assert after == before


# --------------------------------------------------------------------------- #
# 8. build_version direct: idempotency + error persistence + dist limits
# --------------------------------------------------------------------------- #
def _seed_draft_version(env: dict[str, Any]) -> str:
    from app.core.db import get_session_factory
    from app.domain.models import Version

    project_id = env["project_id"]
    files = starter_files()
    session = get_session_factory()()
    try:
        max_number = _scalar(
            "SELECT COALESCE(MAX(number), 0) FROM versions WHERE project_id = %s",
            (project_id,),
        )
        version = Version(
            project_id=project_id,
            number=int(max_number) + 1,
            status="draft",
            branch="main",
            source_type="chat",
            summary="draft",
            files=files,
            entry_file="index.html",
            pages=[{"path": "/"}],
        )
        session.add(version)
        session.commit()
        return str(version.id)
    finally:
        session.close()


def test_build_version_idempotent_by_build_id_and_artifact_upsert(env) -> None:
    from app.worker import version_pipeline as vp

    project_id = env["project_id"]
    sandbox: ScriptedSandbox = env["sandbox"]
    version_id = _seed_draft_version(env)
    build_id = str(uuid.uuid4())

    first = vp.build_version(version_id=version_id, build_id=build_id, client=sandbox)
    assert first.status == "passed" and first.build_status == "passed"
    assert first.verify and first.verify["dom"]["title"] == "待办清单"
    assert first.artifact and first.artifact["file_count"] == 3
    assert len(sandbox.requests) == 1

    builds = _rows("SELECT id::text, status FROM builds WHERE version_id = %s", (version_id,))
    assert builds == [(build_id, "passed")]
    artifacts = _rows(
        "SELECT id::text, files, file_count, total_bytes FROM artifacts WHERE version_id = %s",
        (version_id,),
    )
    assert len(artifacts) == 1
    artifact_id, artifact_files, file_count, total_bytes = artifacts[0]
    expected = _dist_files(sandbox.requests[0])
    assert artifact_files == expected
    assert file_count == 3
    assert total_bytes == _dist_bytes(expected)

    # Same build_id -> idempotent, no new HTTP call / Build / Artifact / events.
    events_before = _rows(
        "SELECT count(*) FROM project_events WHERE project_id = %s AND type = 'build.updated'",
        (project_id,),
    )[0][0]
    second = vp.build_version(version_id=version_id, build_id=build_id, client=sandbox)
    assert second.reused is True
    assert second.status == "passed"
    assert second.build_id == build_id
    assert second.verify and second.verify["dom"]["title"] == "待办清单"
    assert len(sandbox.requests) == 1
    assert _scalar("SELECT count(*) FROM builds WHERE version_id = %s", (version_id,)) == 1
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 1
    assert (
        _scalar(
            "SELECT count(*) FROM project_events WHERE project_id = %s AND type = 'build.updated'",
            (project_id,),
        )
        == events_before
    )

    # Repeated call without build_id and with no file changes is also idempotent.
    third = vp.build_version(version_id=version_id, client=sandbox)
    assert third.reused is True
    assert third.status == "passed"
    assert third.build_id == build_id
    assert len(sandbox.requests) == 1
    assert _scalar("SELECT count(*) FROM builds WHERE version_id = %s", (version_id,)) == 1
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 1

    # After files change (repair round), a new Build is created but Artifact is upserted.
    _execute(
        "UPDATE versions SET updated_at = now() + interval '1 second' WHERE id = %s",
        (version_id,),
    )
    fourth = vp.build_version(version_id=version_id, client=sandbox)
    assert fourth.status == "passed"
    assert len(sandbox.requests) == 2
    assert _scalar("SELECT count(*) FROM builds WHERE version_id = %s", (version_id,)) == 2
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 1
    assert (
        _scalar("SELECT id::text FROM artifacts WHERE version_id = %s", (version_id,))
        == artifact_id
    )

    # Verified version + no changes -> reuse existing passed build/artifact.
    _execute("UPDATE versions SET status = 'verified' WHERE id = %s", (version_id,))
    fifth = vp.build_version(version_id=version_id, client=sandbox)
    assert fifth.reused is True
    assert fifth.status == "passed"
    assert fifth.build_id == fourth.build_id
    assert len(sandbox.requests) == 2
    assert _scalar("SELECT count(*) FROM builds WHERE version_id = %s", (version_id,)) == 2


def test_build_version_error_persistence_redaction_and_dist_limits(env) -> None:
    from app.worker import version_pipeline as vp

    project_id = env["project_id"]
    version_id = _seed_draft_version(env)

    class _Client:
        def __init__(self, outcome: SandboxOutcome) -> None:
            self.outcome = outcome

        def build_and_verify(self, payload: dict[str, Any]) -> SandboxOutcome:
            return self.outcome

        def close(self) -> None:
            pass

    # Structured build failure persisted with redacted error/log and no artifact.
    failed = vp.build_version(
        version_id=version_id,
        build_id=str(uuid.uuid4()),
        client=_Client(
            SandboxOutcome(
                status="failed",
                build_status="failed",
                error={"code": "build_failed", "message": "token sk-secret-123456 leaked"},
                duration_ms=40,
                log="error with Bearer abc.def",
            )
        ),
    )
    assert failed.status == "failed" and failed.build_status == "failed"
    assert failed.error["code"] == "build_failed"
    row = _rows(
        "SELECT status, error->>'message', log FROM builds WHERE id = %s", (failed.build_id,)
    )[0]
    assert row[0] == "failed"
    assert "sk-secret" not in row[1] and "[redacted]" in row[1]
    assert "abc.def" not in row[2] and "[redacted]" in row[2]
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 0

    # verify_failed: Build row failed + artifact saved, error recorded, verify retained.
    payload_files = starter_files()
    verified_outcome = verify_failed_outcome({"files": payload_files})
    verify_failed = vp.build_version(
        version_id=version_id,
        build_id=str(uuid.uuid4()),
        client=_Client(verified_outcome),
    )
    assert verify_failed.status == "failed"
    assert verify_failed.build_status == "failed"
    assert verify_failed.error["code"] == "verify_failed"
    row = _rows(
        "SELECT status, error->>'code' FROM builds WHERE id = %s", (verify_failed.build_id,)
    )[0]
    assert row == ("failed", "verify_failed")
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 1
    detail = _scalar("SELECT eval_detail FROM versions WHERE id = %s", (version_id,))
    assert detail["_verify"]["console_errors"][0]["text"] == "Uncaught boom"
    assert detail["_build_id"] == verify_failed.build_id

    # Oversized dist from an injected client is rejected at persistence time.
    oversized_files = [
        {"path": "index.html", "encoding": "utf8", "content": "x" * (10 * 1024 * 1024 + 1)}
    ]
    oversized = vp.build_version(
        version_id=version_id,
        build_id=str(uuid.uuid4()),
        client=_Client(
            SandboxOutcome(
                status="passed",
                build_status="passed",
                dist={"files": oversized_files, "file_count": 1, "total_bytes": 1},
                verify=verify_failed_outcome({"files": payload_files}).verify,
            )
        ),
    )
    assert oversized.status == "failed"
    assert oversized.error["code"] == "limits_exceeded"
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 0
    assert _rows("SELECT status, error->>'code' FROM builds WHERE id = %s", (oversized.build_id,))[
        0
    ] == ("failed", "limits_exceeded")

    # Unsafe dist path rejected.
    bad_path = vp.build_version(
        version_id=version_id,
        build_id=str(uuid.uuid4()),
        client=_Client(
            SandboxOutcome(
                status="passed",
                build_status="passed",
                dist={
                    "files": [
                        {"path": "index.html", "encoding": "utf8", "content": "<html>"},
                        {"path": "../evil.js", "encoding": "utf8", "content": "x"},
                    ],
                    "file_count": 2,
                    "total_bytes": 10,
                },
            )
        ),
    )
    assert bad_path.status == "failed"
    assert bad_path.error["code"] == "path_invalid"
    assert _scalar("SELECT count(*) FROM artifacts WHERE version_id = %s", (version_id,)) == 0

    # Build event stream for this version includes pending/running/failed transitions.
    statuses = [
        payload["status"] for typ, payload, _ in _events(project_id) if typ == "build.updated"
    ]
    assert statuses[0] == "pending" and statuses[1] == "running"
    assert "failed" in statuses and statuses[-1] == "failed"
    assert "passed" not in statuses


def test_build_version_task_entry_registered(env) -> None:
    from app.worker import tasks

    assert "build_version" in tasks.app.tasks
    assert callable(tasks.enqueue_build_version)


def test_l0_static_todo_uses_l0_starter_and_profile_end_to_end(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]

    def _write_l0_todo(root: str | None) -> None:
        if not root:
            return
        base = Path(root)
        (base / "index.html").write_text(
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>待办清单</title><link rel="stylesheet" href="./styles.css"></head>'
            '<body><main><h1>待办清单</h1><p>localStorage 保存</p>'
            '<form id="todo-form"><input id="todo-input">'
            '<button type="submit">添加</button></form>'
            '<ul id="todo-list"></ul></main>'
            '<script type="module" src="./app.js"></script></body></html>',
            encoding="utf-8",
        )
        (base / "styles.css").write_text("body { font-family: sans-serif; }\n", encoding="utf-8")
        (base / "app.js").write_text(
            "const KEY = 'todos'\n"
            "const items = JSON.parse(localStorage.getItem(KEY) || '[]')\n"
            "localStorage.setItem(KEY, JSON.stringify(items))\n",
            encoding="utf-8",
        )
        for leftover in ("package.json", "vite.config.ts", "tsconfig.json", "src/App.tsx"):
            path = base / leftover
            if path.exists():
                path.unlink()

    runtime.nova_writer = _write_l0_todo
    ids = _start_ticket(env, "用纯 HTML/CSS/JS 做一个待办清单")
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"

    prompt = runtime.nova_calls[0]["prompt"]
    assert "L0 纯静态档位规则" in prompt
    assert "styles.css" in prompt and "app.js" in prompt
    assert len(sandbox.requests) == 1
    payload = sandbox.requests[0]
    assert payload["profile_id"] == "l0-static"
    assert "package.json" not in payload["files"]
    assert set(payload["files"]) == {"index.html", "styles.css", "app.js"}

    version = _latest_version(project_id)
    assert version["status"] == "verified"
    assert "package.json" not in version["files"]
    assert version["entry_file"] == "index.html"
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["hard_checks"]["manifest_ok"] is True
    assert len(runtime.pip_calls) == 1
    assert "l0-static" in runtime.pip_calls[0]["prompt"]
    assert any(
        check["item"].startswith("static：") for check in detail["checks"]
    )


def test_pwa_offline_verify_failure_enters_repair_before_verified(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]
    runtime.nova_writer = lambda root: None
    sandbox.script = [pwa_verify_failed_outcome, pwa_passed_outcome]

    ids = _start_ticket(env, "做一个可以安装到主屏的 PWA 应用")
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "completed"

    assert len(runtime.nova_calls) == 2
    assert len(sandbox.requests) == 2
    assert len(runtime.pip_calls) == 2
    first_payload = sandbox.requests[0]
    assert first_payload["profile_id"] == "l2-pwa"
    assert "manifest.webmanifest" in first_payload["files"]
    assert "sw.js" in first_payload["files"]
    repair_prompt = runtime.nova_calls[1]["prompt"]
    assert "PWA 检查未通过" in repair_prompt
    assert "service worker" in repair_prompt or "offline shell" in repair_prompt

    version = _latest_version(project_id)
    assert version["status"] == "verified"
    assert version["verified_at"] is not None
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["hard_checks"]["verify_pwa_ok"] is True
    assert detail["hard_checks"]["pwa_ok"] is True
    first_pip_prompt = runtime.pip_calls[0]["prompt"]
    assert "PWA" in first_pip_prompt and "l2-pwa" in first_pip_prompt

    builds = _rows(
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s ORDER BY created_at ASC",
        (version["id"],),
    )
    assert builds == [("failed", "verify_failed"), ("passed", None)]
    pipeline = _scalar("SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],))
    assert pipeline["repair_round"] == 1
    assert pipeline["phase"] == "verified"


def test_pwa_offline_verify_failure_exhausts_repairs_without_verified(env) -> None:
    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]
    runtime.nova_writer = lambda root: None
    sandbox.default = pwa_verify_failed_outcome

    ids = _start_ticket(env, "做一个可以安装到主屏的 PWA 应用")
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"

    assert len(runtime.nova_calls) == 3
    assert len(sandbox.requests) == 3
    assert len(runtime.pip_calls) == 3
    assert all(payload["profile_id"] == "l2-pwa" for payload in sandbox.requests)

    version = _latest_version(project_id)
    assert version["status"] == "failed"
    assert version["verified_at"] is None
    detail = version["eval_detail"]
    assert detail["verdict"] == "fail"
    assert detail["hard_checks"]["build_passed"] is False
    assert detail["hard_checks"]["verify_pwa_ok"] is False
    assert detail["hard_checks"]["pwa_ok"] is False
    assert detail["judge"]["verdict"] == "pass"
    failed_evidence = " ".join(
        str(item.get("evidence")) for item in detail["checks"] if item["result"] == "fail"
    )
    assert "service worker" in failed_evidence or "offline shell" in failed_evidence
    pipeline = _scalar("SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],))
    assert pipeline["verify"]["pwa"]["ok"] is False
    assert pipeline["verify"]["pwa"]["service_worker_registered"] is False
    builds = _rows(
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s ORDER BY created_at ASC",
        (version["id"],),
    )
    assert builds == [("failed", "verify_failed")] * 3
    assert (
        _scalar(
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (ids["conversation_id"],),
        )
        is None
    )
    assert (
        _scalar("SELECT head_version_id::text FROM projects WHERE id = %s", (project_id,)) is None
    )
    message_row = _rows(
        "SELECT status, error->>'code' FROM messages WHERE id = %s",
        (ids["message_id"],),
    )
    assert message_row == [("failed", "verify_failed")]


def test_l0_nova_writes_package_json_stays_l0_and_fails_chinese(env) -> None:
    """Nova writes package.json/.tsx into an L0 draft → stays l0-static, Chinese failure."""
    import json

    from app.worker import tasks

    project_id = env["project_id"]
    runtime: ScriptedRuntime = env["runtime"]
    sandbox: ScriptedSandbox = env["sandbox"]

    def _write_l0_with_package_json(root: str | None) -> None:
        if not root:
            return
        base = Path(root)
        (base / "index.html").write_text(
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>待办清单</title><link rel="stylesheet" href="./styles.css"></head>'
            '<body><main><h1>待办清单</h1><p>localStorage 保存</p></main>'
            '<script src="./app.js"></script></body></html>',
            encoding="utf-8",
        )
        (base / "styles.css").write_text("body { font-family: sans-serif; }\n", encoding="utf-8")
        (base / "app.js").write_text("console.log('todo')\n", encoding="utf-8")
        # Nova violates the L0 contract: npm manifest + TSX source.
        (base / "package.json").write_text(
            json.dumps({"name": "todo", "scripts": {"build": "npm run build"}}),
            encoding="utf-8",
        )
        (base / "src").mkdir(exist_ok=True)
        (base / "src" / "App.tsx").write_text(
            "export default function App() { return <main>待办</main> }\n",
            encoding="utf-8",
        )

    runtime.nova_writer = _write_l0_with_package_json

    # Emulate the real L0 server: static profile + package.json/TSX → 422 rejection
    # before any build runs, so no npm/vite ever executes.
    def _l0_server(payload: dict[str, Any]) -> SandboxOutcome:
        files = payload.get("files") or {}
        if payload.get("profile_id") == "l0-static" and (
            "package.json" in files
            or any(path.endswith((".ts", ".tsx", ".jsx")) for path in files)
        ):
            return SandboxOutcome(
                status="failed",
                build_status="failed",
                error={
                    "code": "dependency_not_allowed",
                    "message": (
                        "L0 纯静态档位不支持 package.json 或 npm 依赖；请删除 package.json，"
                        "仅保留 index.html、CSS/JS 与静态资源。"
                    ),
                },
                log=None,
            )
        return passed_outcome(payload)

    sandbox.default = _l0_server
    ids = _start_ticket(env, "用纯 HTML/CSS/JS 做一个待办清单")
    out = tasks.run_ticket_attempt(None, ids["ticket_id"], ids["assignment_id"])
    assert _out(out) == "failed"

    # Every build request stays l0-static even though Nova wrote package.json/.tsx.
    assert len(sandbox.requests) == 3  # initial + 2 repair rounds
    assert all(payload["profile_id"] == "l0-static" for payload in sandbox.requests)
    assert all("package.json" in payload["files"] for payload in sandbox.requests)

    version = _latest_version(project_id)
    assert version["status"] == "failed"
    detail = version["eval_detail"]
    assert detail["hard_checks"]["manifest_ok"] is False
    failed_evidence = " ".join(
        str(item.get("evidence")) for item in detail["checks"] if item["result"] == "fail"
    )
    assert "L0 纯静态档位不支持 package.json" in failed_evidence
    assert ".tsx" in failed_evidence

    # No npm/vite in any build log (rejected pre-build, log is None).
    builds = _rows(
        "SELECT status, error->>'code', log FROM builds WHERE version_id = %s "
        "ORDER BY created_at ASC",
        (version["id"],),
    )
    assert len(builds) == 3
    for status, code, log in builds:
        assert status == "failed"
        assert code == "dependency_not_allowed"
        assert log is None

    # Profile persisted on the pipeline and carried through repair/judge prompts.
    pipeline = _scalar(
        "SELECT mandate->'pipeline' FROM tickets WHERE id = %s", (ids["ticket_id"],)
    )
    assert pipeline["profile_id"] == "l0-static"
    assert len(runtime.pip_calls) == 3
    assert all("l0-static" in call["prompt"] for call in runtime.pip_calls)
    assert "L0 纯静态档位规则" in runtime.nova_calls[1]["prompt"]

    # Chinese failure surfaces on the message and the system_problem card.
    message_row = _rows(
        "SELECT error->>'code', error->>'message' FROM messages WHERE id = %s",
        (ids["message_id"],),
    )
    assert message_row[0][0] == "dependency_not_allowed"
    assert "L0 纯静态档位不支持 package.json" in message_row[0][1]
