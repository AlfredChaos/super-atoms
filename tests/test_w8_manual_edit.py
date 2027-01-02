# ruff: noqa: RUF001
"""W8 manual-edit file API + worker build/verify pipeline tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation
from support import execute, query
from test_pipeline_s1_05 import (
    ScriptedRuntime,
    ScriptedSandbox,
    failed_build_outcome,
    passed_outcome,
    verify_failed_outcome,
)

from app.agent_runtime.prompts import PipCheck, PipVerdict
from app.agent_runtime.starter import starter_files
from app.main import create_app

VALID_APP_TSX = """import { useEffect, useState } from 'react'

export default function App() {
  const [items, setItems] = useState<string[]>([])
  useEffect(() => {
    window.atomsdb.list('todo:').then((rows) => setItems(rows.map((r) => r.key)))
  }, [])
  async function add() {
    await window.atomsdb.set('todo:1', { text: '买咖啡豆' })
    setItems((cur) => [...cur, 'todo:1'])
  }
  return (
    <main>
      <h1>待办清单</h1>
      <button onClick={add}>添加</button>
      <ul>{items.map((id) => <li key={id}>{id}</li>)}</ul>
    </main>
  )
}
"""

EDITED_APP_TSX = VALID_APP_TSX + "\n// edited by manual edit\n"


def valid_files() -> dict[str, str]:
    files = starter_files()
    files["src/App.tsx"] = VALID_APP_TSX
    return files


def _insert_source_version(
    db_url: str,
    project_id: str,
    conversation_id: str | None,
    *,
    number: int = 1,
    status: str = "verified",
    branch: str = "main",
    files: dict[str, str] | None = None,
    summary: str = "初始版本",
) -> str:
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, source_type, "
        "conversation_id, summary, files, entry_file, pages, verified_at, created_at, "
        "updated_at) VALUES (%s, %s, %s, %s, 'chat', %s, %s, %s::jsonb, 'index.html', "
        "'[{\"path\": \"/\"}]'::jsonb, CASE WHEN %s = 'verified' THEN now() ELSE NULL END, "
        "now(), now()) RETURNING id::text",
        (
            project_id,
            number,
            status,
            branch,
            conversation_id,
            summary,
            json.dumps(files if files is not None else valid_files()),
            status,
        ),
    )[0][0]


def _setup_project(client: TestClient, db_url: str) -> dict[str, str]:
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    project = client.post("/api/projects", headers=headers, json={"name": "W8 编辑项目"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    conversation = create_conversation(client, headers, project_id, title="主聊天")
    conversation_id = conversation["id"]
    source_id = _insert_source_version(
        db_url, project_id, conversation_id, branch="feat/edit"
    )
    execute(
        db_url,
        "UPDATE projects SET head_version_id = %s, published_version_id = %s WHERE id = %s",
        (source_id, source_id, project_id),
    )
    execute(
        db_url,
        "UPDATE conversations SET current_version_id = %s, current_branch = 'feat/edit' "
        "WHERE id = %s",
        (source_id, conversation_id),
    )
    execute(
        db_url,
        "INSERT INTO artifacts(project_id, version_id, files, total_bytes, file_count) "
        "VALUES (%s, %s, '[{\"path\": \"index.html\", \"encoding\": \"utf8\", "
        "\"content\": \"old\"}]'::jsonb, 3, 1)",
        (project_id, source_id),
    )
    return {
        "project_id": project_id,
        "conversation_id": conversation_id,
        "source_id": source_id,
        "headers": headers,
    }


@pytest.fixture
def manual_edit_api(provider_configured: str, monkeypatch: pytest.MonkeyPatch):
    from app.worker import tasks

    queued: list[str] = []

    def _fake_enqueue(version_id: str, **kwargs: Any) -> int:
        queued.append(version_id)
        return len(queued)

    monkeypatch.setattr(tasks, "enqueue_build_version", _fake_enqueue)
    return {"db_url": provider_configured, "queued": queued}


def _single(db_url: str, sql: str, params: tuple[Any, ...]) -> Any:
    rows = query(db_url, sql, params)
    return rows[0][0] if rows else None


# --------------------------------------------------------------------------- #
# API layer
# --------------------------------------------------------------------------- #
def test_manual_edit_api_creates_new_version(manual_edit_api) -> None:
    db_url = manual_edit_api["db_url"]
    with TestClient(create_app()) as client:
        setup = _setup_project(client, db_url)
        headers = setup["headers"]
        source_id = setup["source_id"]
        put = client.put(
            f"/api/versions/{source_id}/files/src/App.tsx",
            headers=headers,
            json={"content": EDITED_APP_TSX},
        )
        assert put.status_code == 201, put.text
        body = put.json()
        version = body["version"]
        assert body["build"] is None
        new_id = version["id"]
        assert new_id != source_id
        assert version["number"] == 2
        assert version["status"] == "draft"
        assert version["branch"] == "feat/edit"
        assert version["parent_version_id"] == source_id
        assert version["source_type"] == "manual_edit"
        assert version["source_id"] is None
        assert version["ticket_id"] is None
        assert version["conversation_id"] == setup["conversation_id"]
        assert version["summary"] == "手动编辑：src/App.tsx"
        assert version["verified_at"] is None
        assert version["preview_slug"] is None
        assert manual_edit_api["queued"] == [new_id]

        edited_file = client.get(
            f"/api/versions/{new_id}/files/src/App.tsx", headers=headers
        )
        assert edited_file.status_code == 200, edited_file.text
        assert edited_file.json()["content"] == EDITED_APP_TSX
        source_file = client.get(
            f"/api/versions/{source_id}/files/src/App.tsx", headers=headers
        )
        assert source_file.json()["content"] == VALID_APP_TSX
        new_files = client.get(f"/api/versions/{new_id}/files", headers=headers).json()
        source_files = client.get(
            f"/api/versions/{source_id}/files", headers=headers
        ).json()
        assert new_files["file_count"] == source_files["file_count"]
        assert new_files["items"][0]["path"] == "index.html"

        diff = client.get(f"/api/versions/{new_id}/diff", headers=headers)
        assert diff.status_code == 200, diff.text
        assert [item["path"] for item in diff.json()["files"]] == ["src/App.tsx"]
        assert diff.json()["files"][0]["status"] == "modified"

        listed = client.get(
            f"/api/projects/{setup['project_id']}/versions", headers=headers
        )
        assert listed.status_code == 200, listed.text
        assert [item["id"] for item in listed.json()["items"]] == [new_id, source_id]
        overview = client.get(
            f"/api/projects/{setup['project_id']}/overview", headers=headers
        )
        assert overview.status_code == 200, overview.text
        node_ids = [node["id"] for node in overview.json()["version_tree"]["nodes"]]
        assert new_id in node_ids
        assert overview.json()["head_version"]["id"] == source_id
        assert overview.json()["published"]["version_id"] == source_id

        # No artifacts copied; published pointer untouched.
        assert (
            _single(
                db_url,
                "SELECT count(*) FROM artifacts WHERE version_id = %s",
                (new_id,),
            )
            == 0
        )
        assert (
            _single(
                db_url,
                "SELECT count(*) FROM artifacts WHERE version_id = %s",
                (source_id,),
            )
            == 1
        )
        assert (
            _single(
                db_url,
                "SELECT published_version_id::text FROM projects WHERE id = %s",
                (setup["project_id"],),
            )
            == source_id
        )
        assert (
            _single(
                db_url,
                "SELECT head_version_id::text FROM projects WHERE id = %s",
                (setup["project_id"],),
            )
            == source_id
        )
        created_events = query(
            db_url,
            "SELECT payload->'version'->>'id', payload->'version'->>'status', "
            "payload->'version'->>'source_type', payload->'version'->>'parent_version_id' "
            "FROM project_events WHERE project_id = %s AND type = 'version.created'",
            (setup["project_id"],),
        )
        assert created_events == [(new_id, "draft", "manual_edit", source_id)]


def test_manual_edit_api_validation_errors_and_isolation(manual_edit_api) -> None:
    db_url = manual_edit_api["db_url"]
    with TestClient(create_app()) as client:
        setup = _setup_project(client, db_url)
        headers = setup["headers"]
        source_id = setup["source_id"]
        base = f"/api/versions/{source_id}/files"

        with TestClient(create_app()) as other:
            _, other_cookie = bootstrap_cookie(other)
            cross = other.put(
                f"{base}/src/App.tsx",
                headers=owner_headers(other_cookie),
                json={"content": "x"},
            )
            assert cross.status_code == 404
            assert cross.json()["error"]["code"] == "version_not_found"

        malformed = client.put(
            "/api/versions/not-a-uuid/files/src/App.tsx",
            headers=headers,
            json={"content": "x"},
        )
        assert malformed.status_code == 404
        assert malformed.json()["error"]["code"] == "version_not_found"

        missing = client.put(
            f"{base}/src/Nope.tsx", headers=headers, json={"content": "x"}
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "file_not_found"

        unsafe = client.put(
            f"{base}/a%5Cb", headers=headers, json={"content": "x"}
        )
        assert unsafe.status_code == 422, unsafe.text
        assert unsafe.json()["error"]["code"] == "invalid_file_path"

        for payload in ({}, {"content": 123}, {"content": None}, {"content": ["x"]}):
            bad = client.put(f"{base}/src/App.tsx", headers=headers, json=payload)
            assert bad.status_code == 422, (payload, bad.text)
            assert bad.json()["error"]["code"] == "invalid_file_content"
        nul = client.put(
            f"{base}/src/App.tsx",
            headers=headers,
            json={"content": "a\u0000b"},
        )
        assert nul.status_code == 422
        assert nul.json()["error"]["code"] == "invalid_file_content"

        too_big = client.put(
            f"{base}/src/App.tsx",
            headers=headers,
            json={"content": "x" * (256 * 1024 + 1)},
        )
        assert too_big.status_code == 413
        assert too_big.json()["error"]["code"] == "file_too_large"

        bad_key = client.put(
            f"{base}/src/App.tsx",
            headers={**headers, "Idempotency-Key": "k" * 129},
            json={"content": "x"},
        )
        assert bad_key.status_code == 422
        assert bad_key.json()["error"]["code"] == "validation_error"

        # No draft escaped from any rejected request.
        assert manual_edit_api["queued"] == []
        assert (
            _single(
                db_url,
                "SELECT count(*) FROM versions WHERE project_id = %s",
                (setup["project_id"],),
            )
            == 1
        )

        # Exact 256KB upper bound is accepted.
        exact = client.put(
            f"{base}/src/App.tsx",
            headers=headers,
            json={"content": "x" * (256 * 1024)},
        )
        assert exact.status_code == 201, exact.text
        assert len(manual_edit_api["queued"]) == 1


def test_manual_edit_api_building_and_edit_in_progress(manual_edit_api) -> None:
    db_url = manual_edit_api["db_url"]
    with TestClient(create_app()) as client:
        setup = _setup_project(client, db_url)
        headers = setup["headers"]
        source_id = setup["source_id"]
        base = f"/api/versions/{source_id}/files"
        execute(
            db_url,
            "INSERT INTO builds(project_id, version_id, status, created_at) "
            "VALUES (%s, %s, 'pending', now())",
            (setup["project_id"], source_id),
        )
        building = client.put(
            f"{base}/src/App.tsx", headers=headers, json={"content": EDITED_APP_TSX}
        )
        assert building.status_code == 409, building.text
        assert building.json()["error"]["code"] == "version_building"
        execute(
            db_url,
            "UPDATE builds SET status = 'failed', finished_at = now() "
            "WHERE version_id = %s",
            (source_id,),
        )

        first = client.put(
            f"{base}/src/App.tsx", headers=headers, json={"content": EDITED_APP_TSX}
        )
        assert first.status_code == 201, first.text
        new_id = first.json()["version"]["id"]
        second = client.put(
            f"{base}/index.html",
            headers=headers,
            json={"content": "<!doctype html><div id='root'></div>"},
        )
        assert second.status_code == 409, second.text
        assert second.json()["error"]["code"] == "edit_in_progress"
        assert second.json()["error"]["details"]["version_id"] == new_id
        assert manual_edit_api["queued"] == [new_id]


def test_manual_edit_api_idempotency_replays_same_version(manual_edit_api) -> None:
    db_url = manual_edit_api["db_url"]
    with TestClient(create_app()) as client:
        setup = _setup_project(client, db_url)
        headers = {**setup["headers"], "Idempotency-Key": "save-1"}
        url = f"/api/versions/{setup['source_id']}/files/src/App.tsx"
        first = client.put(url, headers=headers, json={"content": EDITED_APP_TSX})
        assert first.status_code == 201, first.text
        new_id = first.json()["version"]["id"]
        replay = client.put(url, headers=headers, json={"content": EDITED_APP_TSX})
        assert replay.status_code == 201, replay.text
        assert replay.json()["version"]["id"] == new_id
        conflict = client.put(
            url, headers=headers, json={"content": EDITED_APP_TSX + "\n// changed\n"}
        )
        assert conflict.status_code == 409, conflict.text
        assert conflict.json()["error"]["code"] == "idempotency_key_conflict"
        assert (
            _single(
                db_url,
                "SELECT count(*) FROM versions WHERE project_id = %s",
                (setup["project_id"],),
            )
            == 2
        )
        assert manual_edit_api["queued"] == [new_id]

        other_key = client.put(
            url,
            headers={**setup["headers"], "Idempotency-Key": "save-2"},
            json={"content": EDITED_APP_TSX},
        )
        assert other_key.status_code == 409
        assert other_key.json()["error"]["code"] == "edit_in_progress"


# --------------------------------------------------------------------------- #
# Worker pipeline
# --------------------------------------------------------------------------- #
def _insert_artifact(db_url: str, project_id: str, version_id: str) -> None:
    execute(
        db_url,
        "INSERT INTO artifacts(project_id, version_id, files, total_bytes, file_count) "
        "VALUES (%s, %s, '[{\"path\": \"index.html\", \"encoding\": \"utf8\", "
        "\"content\": \"source-dist\"}]'::jsonb, 12, 1)",
        (project_id, version_id),
    )


@pytest.fixture
def pipeline_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation as create_conversation_row
    from app.domain.models import Version
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import sandbox as sandbox_module

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_w8")
        project = create_project(
            session,
            "owner_hash_w8",
            name="W8 Pipeline",
            description="",
            priority="P1",
            tags=[],
        )
        conversation = create_conversation_row(session, project, title="主聊天")
        now = datetime.now(UTC)
        source = Version(
            project_id=project.id,
            number=1,
            status="verified",
            branch="main",
            source_type="chat",
            source_id="seed",
            ticket_id=None,
            conversation_id=conversation.id,
            summary="初始版本",
            files=valid_files(),
            entry_file="index.html",
            pages=[{"path": "/", "title": "待办清单"}],
            eval_score="9/9",
            eval_detail={"verdict": "pass"},
            verified_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(source)
        session.flush()
        project.head_version_id = source.id
        project.published_version_id = source.id
        conversation.current_version_id = source.id
        conversation.current_branch = "main"
        session.commit()
        project_id = str(project.id)
        conversation_id = str(conversation.id)
        source_id = str(source.id)
    finally:
        session.close()
    _insert_artifact(migrated_db, project_id, source_id)

    runtime = ScriptedRuntime()
    sandbox = ScriptedSandbox()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(sandbox_module, "get_sandbox_client", lambda: sandbox)
    return {
        "db_url": migrated_db,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "source_id": source_id,
        "runtime": runtime,
        "sandbox": sandbox,
    }


def _create_edit_version(
    project_id: str, source_id: str, path: str, content: str
) -> str:
    from app.core.db import get_session_factory
    from app.domain.models import Project, Version
    from app.domain.versions import create_manual_edit_version

    session = get_session_factory()()
    try:
        project = session.get(Project, uuid.UUID(project_id))
        source = session.get(Version, uuid.UUID(source_id))
        edited = create_manual_edit_version(
            session,
            project=project,
            source_version=source,
            path=path,
            content=content,
        )
        session.commit()
        return str(edited.id)
    finally:
        session.close()


def _create_edit(pipeline_env: dict[str, Any], content: str = EDITED_APP_TSX) -> str:
    return _create_edit_version(
        pipeline_env["project_id"],
        pipeline_env["source_id"],
        "src/App.tsx",
        content,
    )


def _version_row(db_url: str, version_id: str) -> dict[str, Any]:
    rows = query(
        db_url,
        "SELECT id::text, number, status, branch, parent_version_id::text, source_type, "
        "conversation_id::text, summary, files, eval_score, eval_detail, verified_at "
        "FROM versions WHERE id = %s",
        (version_id,),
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
        "conversation_id": row[6],
        "summary": row[7],
        "files": row[8] or {},
        "eval_score": row[9],
        "eval_detail": row[10] or {},
        "verified_at": row[11],
    }


def _event_rows(db_url: str, project_id: str) -> list[tuple[str, dict[str, Any]]]:
    rows = query(
        db_url,
        "SELECT type, payload FROM project_events WHERE project_id = %s ORDER BY seq",
        (project_id,),
    )
    return [(row[0], row[1] or {}) for row in rows]


def _pointer_state(pipeline_env: dict[str, Any]) -> tuple[Any, Any]:
    db_url = pipeline_env["db_url"]
    return (
        query(
            db_url,
            "SELECT current_version_id::text, current_branch FROM conversations WHERE id = %s",
            (pipeline_env["conversation_id"],),
        )[0],
        query(
            db_url,
            "SELECT head_version_id::text, published_version_id::text FROM projects WHERE id = %s",
            (pipeline_env["project_id"],),
        )[0],
    )


def test_manual_edit_pipeline_verified_updates_version_and_pointers(
    pipeline_env, caplog: pytest.LogCaptureFixture
) -> None:
    from app.worker import tasks

    new_id = _create_edit(pipeline_env)
    with caplog.at_level("INFO", logger="super_atoms.worker.tasks"):
        out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:verified"
    edit_log = next(
        record
        for record in caplog.records
        if getattr(record, "action", None) == "build_version_completed"
        and getattr(record, "mode", None) == "manual_edit"
        and getattr(record, "version_id", None) == new_id
    )
    assert edit_log.duration_ms == 25
    assert edit_log.error_code is None

    version = _version_row(pipeline_env["db_url"], new_id)
    assert version["status"] == "verified"
    assert version["number"] == 2
    assert version["parent_version_id"] == pipeline_env["source_id"]
    assert version["source_type"] == "manual_edit"
    assert version["summary"] == "手动编辑：src/App.tsx"
    assert version["verified_at"] is not None
    assert "edited by manual edit" in version["files"]["src/App.tsx"]
    detail = version["eval_detail"]
    assert detail["verdict"] == "pass"
    assert detail["hard_checks"]["all_passed"] is True
    assert detail["judge"]["status"] == "ok"

    source = _version_row(pipeline_env["db_url"], pipeline_env["source_id"])
    assert source["status"] == "verified"
    assert "edited by manual edit" not in source["files"]["src/App.tsx"]

    sandbox_requests = pipeline_env["sandbox"].requests
    assert len(sandbox_requests) == 1
    assert "edited by manual edit" in sandbox_requests[0]["files"]["src/App.tsx"]
    assert len(pipeline_env["runtime"].pip_calls) == 1

    builds = query(
        pipeline_env["db_url"],
        "SELECT status, error FROM builds WHERE version_id = %s ORDER BY created_at",
        (new_id,),
    )
    assert builds == [("passed", None)]
    artifacts = query(
        pipeline_env["db_url"],
        "SELECT files FROM artifacts WHERE version_id = %s",
        (new_id,),
    )
    assert len(artifacts) == 1
    source_artifacts = query(
        pipeline_env["db_url"],
        "SELECT files FROM artifacts WHERE version_id = %s",
        (pipeline_env["source_id"],),
    )
    assert source_artifacts[0][0][0]["content"] == "source-dist"

    conversation, project = _pointer_state(pipeline_env)
    assert conversation == (new_id, "main")
    assert project == (new_id, pipeline_env["source_id"])
    assert (
        _single(
            pipeline_env["db_url"],
            "SELECT count(*) FROM tickets WHERE project_id = %s",
            (pipeline_env["project_id"],),
        )
        == 0
    )

    events = _event_rows(pipeline_env["db_url"], pipeline_env["project_id"])
    types = [event_type for event_type, _ in events]
    assert "version.created" in types
    assert "version.updated" in types
    assert "build.updated" in types
    created = [payload for typ, payload in events if typ == "version.created"]
    assert created[0]["version"]["id"] == new_id
    assert created[0]["version"]["source_type"] == "manual_edit"
    assert created[0]["version"]["parent_version_id"] == pipeline_env["source_id"]
    statuses = [
        payload["version"]["status"]
        for typ, payload in events
        if typ == "version.updated" and payload["version"]["id"] == new_id
    ]
    assert "draft" in statuses and "verified" in statuses
    build_statuses = [payload["status"] for typ, payload in events if typ == "build.updated"]
    assert build_statuses == ["pending", "running", "passed"]


def test_manual_edit_pipeline_build_failure_marks_failed_without_pointer_change(
    pipeline_env,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.worker import tasks

    pipeline_env["sandbox"].script = [failed_build_outcome()]
    new_id = _create_edit(pipeline_env)
    with caplog.at_level("INFO", logger="super_atoms.worker.tasks"):
        out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:failed"
    edit_log = next(
        record
        for record in caplog.records
        if getattr(record, "action", None) == "build_version_completed"
        and getattr(record, "mode", None) == "manual_edit"
        and getattr(record, "version_id", None) == new_id
    )
    assert edit_log.duration_ms == 30
    assert edit_log.error_code == "build_failed"

    version = _version_row(pipeline_env["db_url"], new_id)
    assert version["status"] == "failed"
    assert version["verified_at"] is None
    assert version["eval_detail"]["verdict"] == "fail"
    assert version["eval_detail"]["error"]["code"] == "build_failed"
    assert len(pipeline_env["runtime"].pip_calls) == 1

    builds = query(
        pipeline_env["db_url"],
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s",
        (new_id,),
    )
    assert builds == [("failed", "build_failed")]
    assert (
        query(
            pipeline_env["db_url"],
            "SELECT count(*) FROM artifacts WHERE version_id = %s",
            (new_id,),
        )[0][0]
        == 0
    )

    conversation, project = _pointer_state(pipeline_env)
    assert conversation == (pipeline_env["source_id"], "main")
    assert project == (pipeline_env["source_id"], pipeline_env["source_id"])

    events = _event_rows(pipeline_env["db_url"], pipeline_env["project_id"])
    statuses = [
        payload["version"]["status"]
        for typ, payload in events
        if typ == "version.updated" and payload["version"]["id"] == new_id
    ]
    assert "draft" in statuses and "failed" in statuses


def test_manual_edit_pipeline_verify_failed_never_verified(pipeline_env) -> None:
    from app.worker import tasks

    pipeline_env["sandbox"].default = verify_failed_outcome
    new_id = _create_edit(pipeline_env)
    out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:failed"

    version = _version_row(pipeline_env["db_url"], new_id)
    assert version["status"] == "failed"
    assert version["verified_at"] is None
    detail = version["eval_detail"]
    assert detail["verdict"] == "fail"
    assert detail["judge"]["verdict"] == "pass"
    assert detail["hard_checks"]["build_passed"] is False
    assert detail["hard_checks"]["page_ok"] is False
    assert detail["hard_checks"]["all_passed"] is False
    assert detail["error"]["code"] == "verify_failed"

    builds = query(
        pipeline_env["db_url"],
        "SELECT status, error->>'code' FROM builds WHERE version_id = %s",
        (new_id,),
    )
    assert builds == [("failed", "verify_failed")]
    conversation, project = _pointer_state(pipeline_env)
    assert conversation == (pipeline_env["source_id"], "main")
    assert project == (pipeline_env["source_id"], pipeline_env["source_id"])


def test_manual_edit_pipeline_judge_failure_marks_failed(
    pipeline_env, caplog: pytest.LogCaptureFixture
) -> None:
    from app.worker import tasks

    pipeline_env["runtime"].pip_script = [
        PipVerdict(
            verdict="fail",
            checks=[
                PipCheck(item="功能完整", result="pass", evidence="核心功能存在"),
                PipCheck(item="界面可用", result="fail", evidence="按钮无响应"),
                PipCheck(item="持久化", result="pass", evidence="使用 atomsdb"),
            ],
            evidence=["manual edit judge failure"],
        )
    ]
    new_id = _create_edit(pipeline_env)
    with caplog.at_level("INFO", logger="super_atoms.worker.tasks"):
        out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:failed"
    edit_log = next(
        record
        for record in caplog.records
        if getattr(record, "action", None) == "build_version_completed"
        and getattr(record, "mode", None) == "manual_edit"
        and getattr(record, "version_id", None) == new_id
    )
    assert edit_log.duration_ms == 25
    assert edit_log.error_code == "eval_failed"

    version = _version_row(pipeline_env["db_url"], new_id)
    assert version["status"] == "failed"
    assert version["eval_detail"]["verdict"] == "fail"
    assert version["eval_detail"]["hard_checks"]["all_passed"] is True
    assert version["eval_detail"]["error"]["code"] == "eval_failed"
    assert version["eval_detail"]["judge"]["verdict"] == "fail"

    builds = query(
        pipeline_env["db_url"],
        "SELECT status FROM builds WHERE version_id = %s",
        (new_id,),
    )
    assert builds == [("passed",)]
    conversation, project = _pointer_state(pipeline_env)
    assert conversation == (pipeline_env["source_id"], "main")
    assert project == (pipeline_env["source_id"], pipeline_env["source_id"])


def _failed_l0_files() -> dict[str, str]:
    """L0 starter plus the npm manifest / TSX source Nova wrote into the failed draft."""
    files = starter_files("l0-static")
    files["package.json"] = json.dumps(
        {"name": "todo", "scripts": {"build": "npm run build"}}, ensure_ascii=False
    )
    files["src/App.tsx"] = "export default function App() { return <main>待办</main> }\n"
    return files


def _static_only_files() -> dict[str, str]:
    return dict(starter_files("l0-static"))


def _l0_static_rejection(payload: dict[str, Any]) -> Any:
    """Emulate the real L0 sandbox: reject package.json/TSX before any build runs."""
    from app.worker.sandbox import SandboxOutcome

    files = payload.get("files") or {}
    if payload.get("profile_id") == "l0-static" and (
        "package.json" in files
        or any(str(path).endswith((".ts", ".tsx", ".jsx")) for path in files)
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


@pytest.fixture
def failed_parent_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch):
    """Projects whose head version is unverified, optionally owned by a ticket."""
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation as create_conversation_row
    from app.domain.models import Ticket, Version
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import sandbox as sandbox_module

    runtime = ScriptedRuntime()
    sandbox = ScriptedSandbox()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(sandbox_module, "get_sandbox_client", lambda: sandbox)

    def _make_source(
        *,
        pipeline_profile_id: str | None,
        files: dict[str, str],
        status: str = "failed",
    ) -> dict[str, str]:
        session = get_session_factory()()
        try:
            ensure_owner(session, "owner_hash_w8_failed")
            project = create_project(
                session,
                "owner_hash_w8_failed",
                name=f"W8 failed parent {uuid.uuid4().hex[:6]}",
                description="",
                priority="P1",
                tags=[],
            )
            conversation = create_conversation_row(session, project, title="主聊天")
            ticket_id = None
            if pipeline_profile_id is not None:
                ticket = Ticket(
                    project_id=project.id,
                    source_type="chat",
                    conversation_id=conversation.id,
                    title="纯静态待办",
                    mandate={"pipeline": {"profile_id": pipeline_profile_id}},
                    stage="failed",
                    outcome="failed",
                )
                session.add(ticket)
                session.flush()
                ticket_id = ticket.id
            now = datetime.now(UTC)
            source = Version(
                project_id=project.id,
                number=1,
                status=status,
                branch="main",
                source_type="chat",
                source_id="seed",
                ticket_id=ticket_id,
                conversation_id=conversation.id,
                summary="未验证的草稿",
                files=files,
                entry_file="index.html",
                pages=[{"path": "/"}],
                created_at=now,
                updated_at=now,
            )
            session.add(source)
            session.flush()
            project.head_version_id = source.id
            conversation.current_version_id = source.id
            conversation.current_branch = "main"
            session.commit()
            return {
                "project_id": str(project.id),
                "conversation_id": str(conversation.id),
                "source_id": str(source.id),
            }
        finally:
            session.close()

    return {
        "db_url": migrated_db,
        "runtime": runtime,
        "sandbox": sandbox,
        "make_source": _make_source,
    }


def _profile_for_version_tree(version_id: str) -> str:
    from app.core.db import get_session_factory
    from app.domain.models import Version
    from app.worker.version_pipeline import profile_id_for_version_tree

    session = get_session_factory()()
    try:
        version = session.get(Version, uuid.UUID(version_id))
        return profile_id_for_version_tree(session, version)
    finally:
        session.close()


def test_manual_edit_of_failed_l0_parent_stays_l0_and_rejects_chinese(
    failed_parent_env,
) -> None:
    """A failed L0 draft full of package.json/.tsx must not drag a manual edit to L1."""
    from app.worker import tasks

    source = failed_parent_env["make_source"](
        pipeline_profile_id="l0-static", files=_failed_l0_files()
    )
    assert _profile_for_version_tree(source["source_id"]) == "l0-static"

    failed_parent_env["sandbox"].default = _l0_static_rejection
    new_id = _create_edit_version(
        source["project_id"], source["source_id"], "src/App.tsx", EDITED_APP_TSX
    )
    out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:failed"

    requests = failed_parent_env["sandbox"].requests
    assert len(requests) == 1
    assert requests[0]["profile_id"] == "l0-static"
    assert "package.json" in requests[0]["files"]

    version = _version_row(failed_parent_env["db_url"], new_id)
    assert version["status"] == "failed"
    detail = version["eval_detail"]
    assert detail["hard_checks"]["manifest_ok"] is False
    failed_evidence = " ".join(
        str(item.get("evidence")) for item in detail["checks"] if item["result"] == "fail"
    )
    assert "L0 纯静态档位不支持 package.json" in failed_evidence
    assert ".tsx" in failed_evidence

    builds = query(
        failed_parent_env["db_url"],
        "SELECT status, error->>'code', log FROM builds WHERE version_id = %s",
        (new_id,),
    )
    assert builds == [("failed", "dependency_not_allowed", None)]


def test_manual_edit_of_failed_l1_parent_is_not_downgraded_to_l0(
    failed_parent_env,
) -> None:
    """A failed L1 draft holding only static files keeps L1; nothing sniffs it to L0."""
    from app.worker import tasks

    source = failed_parent_env["make_source"](
        pipeline_profile_id="l1-react-vite-ts", files=_static_only_files()
    )
    assert _profile_for_version_tree(source["source_id"]) == "l1-react-vite-ts"

    new_id = _create_edit_version(
        source["project_id"],
        source["source_id"],
        "index.html",
        "<!doctype html><html><body>手动编辑</body></html>",
    )
    tasks.build_version(None, new_id)

    requests = failed_parent_env["sandbox"].requests
    assert len(requests) == 1
    assert requests[0]["profile_id"] == "l1-react-vite-ts"


def test_profile_id_for_version_tree_ignores_stray_manifest_or_sw_on_l0_l1(
    failed_parent_env,
) -> None:
    from app.agent_runtime.starter import starter_files as make_starter

    l0_files = {
        **make_starter("l0-static"),
        "manifest.webmanifest": "{}",
        "sw.js": "// noop\n",
    }
    l0_source = failed_parent_env["make_source"](
        pipeline_profile_id=None, files=l0_files, status="verified"
    )
    assert _profile_for_version_tree(l0_source["source_id"]) == "l0-static"

    l1_files = {
        **valid_files(),
        "public/sw.js": "self.addEventListener('fetch', () => {})",
        "public/manifest.webmanifest": "{}",
    }
    l1_source = failed_parent_env["make_source"](
        pipeline_profile_id=None, files=l1_files, status="verified"
    )
    assert _profile_for_version_tree(l1_source["source_id"]) == "l1-react-vite-ts"

    pwa_source = failed_parent_env["make_source"](
        pipeline_profile_id=None, files=make_starter("l2-pwa"), status="verified"
    )
    assert _profile_for_version_tree(pwa_source["source_id"]) == "l2-pwa"


def test_unverified_parent_without_ticket_keeps_l1_default(failed_parent_env) -> None:
    """No ticket in the chain and no verified node: unverified files are never sniffed."""
    failed_source = failed_parent_env["make_source"](
        pipeline_profile_id=None, files=_static_only_files()
    )
    assert _profile_for_version_tree(failed_source["source_id"]) == "l1-react-vite-ts"

    verified_source = failed_parent_env["make_source"](
        pipeline_profile_id=None, files=_static_only_files(), status="verified"
    )
    assert _profile_for_version_tree(verified_source["source_id"]) == "l0-static"


def test_manual_edit_pipeline_hard_rule_failure_overrides_judge_pass(
    pipeline_env,
) -> None:
    from app.worker import tasks

    broken_app = (
        "export default function App() { return <main><h1>静态页面</h1></main> }\n"
    )
    new_id = _create_edit(pipeline_env, content=broken_app)
    out = tasks.build_version(None, new_id)
    assert out == f"build_version:{new_id}:manual_edit:failed"

    version = _version_row(pipeline_env["db_url"], new_id)
    assert version["status"] == "failed"
    assert version["eval_detail"]["verdict"] == "fail"
    assert version["eval_detail"]["hard_checks"]["all_passed"] is False
    assert version["eval_detail"]["error"]["code"] == "hard_rule_failed"
    conversation, project = _pointer_state(pipeline_env)
    assert conversation == (pipeline_env["source_id"], "main")
    assert project == (pipeline_env["source_id"], pipeline_env["source_id"])
