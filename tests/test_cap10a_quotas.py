"""CAP-10a PR1 (#191): storage/count quotas, owner isolation and lock order."""

from __future__ import annotations

import io
import os
import threading
import uuid
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from s1_02_helpers import insert_version
from sqlalchemy import select
from support import execute, query
from test_w8_manual_edit import EDITED_APP_TSX, _setup_project, valid_files

from app.core.config import reset_settings_cache
from app.main import create_app


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 80, 20)).save(buf, format="PNG")
    return buf.getvalue()


def _limits(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


def _error(resp, status: int, code: str, scope: str) -> dict:
    assert resp.status_code == status, resp.text
    error = resp.json()["error"]
    assert error["code"] == code and error["details"]["scope"] == scope
    return error


def _storage_bytes(db_url: str, pid: str) -> int:
    sql = """SELECT
      COALESCE((SELECT SUM(bytes) FROM assets WHERE project_id = %s), 0)
      + COALESCE((SELECT SUM(total_bytes) FROM artifacts WHERE project_id = %s), 0)
      + COALESCE((SELECT SUM(octet_length(f.value)) FROM versions v
          CROSS JOIN LATERAL jsonb_each_text(
            CASE WHEN jsonb_typeof(v.files) = 'object' THEN v.files ELSE '{}'::jsonb END
          ) AS f(key, value) WHERE v.project_id = %s), 0)
      + COALESCE((SELECT SUM(octet_length(log)) FROM builds WHERE project_id = %s), 0)"""
    return int(query(db_url, sql, (pid,) * 4)[0][0])


def _post_asset(client: TestClient, headers: dict, pid: str, name: str = "a.png"):
    return client.post(
        f"/api/projects/{pid}/assets",
        headers=headers,
        files={"file": (name, _png(), "image/png")},
    )


@pytest.fixture
def no_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda *_, **__: None)
    monkeypatch.setattr("app.api.versions._enqueue_manual_edit_version", lambda *_, **__: None)


@pytest.fixture
def draft_env(provider_configured: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    from test_pipeline_s1_05 import ScriptedRuntime

    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_cap10a")
        project = create_project(
            session, "owner_hash_cap10a", name="CAP-10a Nova",
            description="", priority="P1", tags=[],
        )
        session.commit()
        pid = project.id
    finally:
        session.close()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: ScriptedRuntime())
    for name in (
        "enqueue_process_inbox", "enqueue_run_ticket_attempt", "enqueue_resume_requirement",
        "enqueue_cancel_ticket", "enqueue_build_version",
    ):
        monkeypatch.setattr(tasks, name, lambda *_, **__: 1)
    return {"project_id": pid, "db_url": provider_configured}


def test_count_and_storage_quotas_isolate_owners(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    with TestClient(create_app()) as client:
        _, ca = bootstrap_cookie(client)
        ha = owner_headers(ca)
        _, cb = bootstrap_cookie(client)
        hb = owner_headers(cb)

        _limits(monkeypatch, QUOTA_MAX_PROJECTS_PER_OWNER=2)
        pid_a = client.post("/api/projects", headers=ha, json={"name": "A1"}).json()["id"]
        error = _error(
            client.post("/api/projects", headers=ha, json={"name": "A2"}),
            429, "count_quota_exceeded", "projects",
        )
        assert error["details"]["limit"] == 2 and error["details"]["used"] == 2
        assert "QUOTA_MAX_PROJECTS_PER_OWNER" in error["message"]
        assert "删除" not in error["message"]
        pid_b = client.post("/api/projects", headers=hb, json={"name": "B1"}).json()["id"]

        _limits(monkeypatch, QUOTA_MAX_PROJECTS_PER_OWNER=0, QUOTA_MAX_ASSETS_PER_PROJECT=1)
        assert _post_asset(client, ha, pid_a).status_code == 202
        error = _error(
            _post_asset(client, ha, pid_a, "b.png"), 429, "count_quota_exceeded", "assets"
        )
        assert error["details"]["limit"] == 1
        assert "QUOTA_MAX_ASSETS_PER_PROJECT" in error["message"]
        assert _post_asset(client, hb, pid_b, "b.png").status_code == 202

        used_a = int(query(
            provider_configured,
            "SELECT COALESCE(SUM(a.bytes), 0) FROM assets a JOIN projects p "
            "ON p.id = a.project_id WHERE p.owner_token_hash = "
            "(SELECT owner_token_hash FROM projects WHERE id = %s)",
            (pid_a,),
        )[0][0])
        assert used_a == len(_png())
        _limits(monkeypatch, QUOTA_MAX_ASSETS_PER_PROJECT=0, QUOTA_OWNER_STORAGE_BYTES=used_a)
        error = _error(
            _post_asset(client, ha, pid_a, "c.png"), 413, "storage_quota_exceeded", "owner"
        )
        assert error["details"]["limit_bytes"] == used_a == error["details"]["used_bytes"]
        assert "归档" not in error["message"]
        assert "QUOTA_OWNER_STORAGE_BYTES" in error["details"]["retry_hint"]

        body_c, cookie_c = bootstrap_cookie(client)
        fresh = body_c["default_project"]["id"]
        assert _post_asset(client, owner_headers(cookie_c), fresh, "c.png").status_code == 202
        _limits(
            monkeypatch, QUOTA_OWNER_STORAGE_BYTES=0, QUOTA_MAX_ASSETS_PER_PROJECT=0,
            QUOTA_APP_STORAGE_BYTES=used_a,
        )
        error = _error(
            _post_asset(client, ha, pid_a, "d.png"), 413, "storage_quota_exceeded", "app"
        )
        assert error["details"]["limit_bytes"] == used_a
        assert "归档" not in error["details"]["retry_hint"]
        assert "QUOTA_APP_STORAGE_BYTES" in error["details"]["retry_hint"]


def test_version_and_published_app_count_quotas(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        headers, pid1, source_id = setup["headers"], setup["project_id"], setup["source_id"]
        edit_url = f"/api/versions/{source_id}/files/src/App.tsx"
        _limits(monkeypatch, QUOTA_MAX_VERSIONS_PER_PROJECT=1)
        error = _error(
            client.put(edit_url, headers=headers, json={"content": EDITED_APP_TSX}),
            429, "count_quota_exceeded", "versions",
        )
        assert error["details"]["limit"] == 1
        assert "QUOTA_MAX_VERSIONS_PER_PROJECT" in error["message"]
        assert "基于现有版本" not in error["message"]

        _limits(monkeypatch, QUOTA_MAX_VERSIONS_PER_PROJECT=0)
        allowed = client.put(edit_url, headers=headers, json={"content": EDITED_APP_TSX})
        assert allowed.status_code == 201, allowed.text

        _limits(monkeypatch, QUOTA_MAX_PUBLISHED_APPS_PER_OWNER=1)
        pid2 = client.post("/api/projects", headers=headers, json={"name": "第二应用"}).json()["id"]
        v2 = insert_version(provider_configured, pid2, number=1, status="verified")
        execute(
            provider_configured,
            "UPDATE versions SET pages = '[{\"path\": \"/\"}]'::jsonb WHERE id = %s",
            (v2,),
        )
        publish_url = f"/api/projects/{pid2}/publish"
        error = _error(
            client.post(publish_url, headers=headers, json={"version_id": v2}),
            429, "count_quota_exceeded", "apps",
        )
        assert error["details"]["limit"] == 1
        execute(
            provider_configured,
            "UPDATE projects SET published_version_id = NULL WHERE id = %s",
            (pid1,),
        )
        assert client.post(publish_url, headers=headers, json={"version_id": v2}).status_code == 200


def test_manual_edit_and_restore_charge_full_copied_bytes(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        headers, pid, source_id = setup["headers"], setup["project_id"], setup["source_id"]
        used = _storage_bytes(provider_configured, pid)
        copied = valid_files()
        copied["src/App.tsx"] = EDITED_APP_TSX
        edit_bytes = sum(len(v.encode("utf-8")) for v in copied.values())
        edit_url = f"/api/versions/{source_id}/files/src/App.tsx"
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=used + edit_bytes - 1)
        error = _error(
            client.put(edit_url, headers=headers, json={"content": EDITED_APP_TSX}),
            413, "storage_quota_exceeded", "app",
        )
        assert error["details"]["phase"] == "version_manual_edit"
        assert error["details"]["requested_bytes"] == edit_bytes
        assert "归档" not in error["message"]
        assert query(
            provider_configured, "SELECT count(*) FROM versions WHERE project_id = %s", (pid,)
        )[0][0] == 1
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=used + edit_bytes)
        allowed = client.put(edit_url, headers=headers, json={"content": EDITED_APP_TSX})
        assert allowed.status_code == 201, allowed.text
        assert _storage_bytes(provider_configured, pid) == used + edit_bytes

        source_bytes = sum(len(v.encode("utf-8")) for v in valid_files().values())
        artifact_bytes = int(query(
            provider_configured,
            "SELECT total_bytes FROM artifacts WHERE version_id = %s", (source_id,),
        )[0][0])
        restore_bytes = source_bytes + artifact_bytes
        current = _storage_bytes(provider_configured, pid)
        restore_url = f"/api/projects/{pid}/versions/{source_id}/restore"
        body = {"conversation_id": setup["conversation_id"]}
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=current + restore_bytes - 1)
        error = _error(
            client.post(restore_url, headers=headers, json=body),
            413, "storage_quota_exceeded", "app",
        )
        assert error["details"]["phase"] == "version_restore"
        assert error["details"]["requested_bytes"] == restore_bytes
        assert query(
            provider_configured, "SELECT count(*) FROM versions WHERE project_id = %s", (pid,)
        )[0][0] == 2
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=current + restore_bytes)
        restored = client.post(restore_url, headers=headers, json=body)
        assert restored.status_code == 201, restored.text
        assert _storage_bytes(provider_configured, pid) == current + restore_bytes


def test_nova_draft_baseline_full_bytes_storage_quota(
    draft_env: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_pipeline_s1_05 import _start_ticket
    from test_w8_manual_edit import _insert_source_version

    from app.core.db import get_session_factory
    from app.core.errors import AppError
    from app.domain.locks import lock_conversation
    from app.domain.models import Conversation, Message, Project, Ticket
    from app.worker.version_pipeline import ensure_draft_version

    ids = _start_ticket(draft_env, "做一个待办清单网页")
    db_url, pid = str(draft_env["db_url"]), str(draft_env["project_id"])
    files = valid_files()
    files["src/big.ts"] = "x" * 8000
    parent_id = _insert_source_version(db_url, pid, ids["conversation_id"], files=files)
    execute(db_url, "UPDATE projects SET head_version_id = %s WHERE id = %s", (parent_id, pid))
    execute(
        db_url,
        "UPDATE conversations SET current_version_id = %s, current_branch = 'main' WHERE id = %s",
        (parent_id, ids["conversation_id"]),
    )
    used = _storage_bytes(db_url, pid)
    baseline_bytes = sum(len(value.encode("utf-8")) for value in files.values())
    parsed = {k: uuid.UUID(str(ids[k])) for k in ("conversation_id", "ticket_id", "message_id")}

    def _ensure() -> AppError | None:
        session = get_session_factory()()
        try:
            conversation = session.get(Conversation, parsed["conversation_id"])
            lock_conversation(session, conversation.id)
            ensure_draft_version(
                session,
                ticket=session.get(Ticket, parsed["ticket_id"]),
                project=session.get(Project, uuid.UUID(pid)),
                conversation=conversation,
                message=session.get(Message, parsed["message_id"]),
            )
            session.commit()
            return None
        except AppError as exc:
            session.rollback()
            return exc
        finally:
            session.close()

    _limits(
        monkeypatch, QUOTA_OWNER_STORAGE_BYTES=0,
        QUOTA_APP_STORAGE_BYTES=used + baseline_bytes - 1,
    )
    error = _ensure()
    assert error is not None and error.code == "storage_quota_exceeded"
    assert error.status_code == 413
    assert error.details["scope"] == "app" and error.details["phase"] == "version_draft"
    assert error.details["requested_bytes"] == baseline_bytes
    assert query(db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (pid,))[0][0] == 1
    _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=used + baseline_bytes)
    assert _ensure() is None
    assert query(db_url, "SELECT count(*) FROM versions WHERE project_id = %s", (pid,))[0][0] == 2
    assert _storage_bytes(db_url, pid) == used + baseline_bytes


def test_asset_completion_checks_delta_storage_quota(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_w2_02_assets import setup_project

    from app.domain.assets import ProcessedAsset
    from app.worker.asset_jobs import process_asset_job

    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=100)
        generated = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers, json={"kind": "image", "prompt": "quota"},
        )
        assert generated.status_code == 202, generated.text
        gen = generated.json()
        assert process_asset_job(gen["job_id"]) == "failed"
        detail = client.get(f"/api/assets/{gen['asset']['id']}", headers=headers).json()
        assert detail["status"] == "failed" and detail["bytes"] == 0
        job = client.get(f"/api/asset-jobs/{gen['job_id']}", headers=headers).json()
        assert job["error"]["code"] == "storage_quota_exceeded"
        assert job["error"]["details"]["scope"] == "app"
        assert job["error"]["details"]["phase"] == "asset_job_complete"

        monkeypatch.setattr(
            "app.worker.asset_jobs.process_asset_bytes",
            lambda *_: ProcessedAsset(content=b"y" * 500, mime="text/plain", ext="txt"),
        )
        uploaded = client.post(
            f"/api/projects/{pid}/assets", headers=headers,
            files={"file": ("note.txt", b"0123456789", "text/plain")},
        )
        assert uploaded.status_code == 202, uploaded.text
        up = uploaded.json()
        assert process_asset_job(up["job_id"]) == "failed"
        detail = client.get(f"/api/assets/{up['asset']['id']}", headers=headers).json()
        assert detail["status"] == "failed" and detail["bytes"] == 10
        job = client.get(f"/api/asset-jobs/{up['job_id']}", headers=headers).json()
        assert job["error"]["code"] == "storage_quota_exceeded"
        assert job["error"]["details"]["phase"] == "asset_job_complete"
        content = Path(os.environ["DATA_DIR"]) / "assets" / pid / up["asset"]["id"] / "content.txt"
        assert not content.exists()


@pytest.mark.parametrize("kind", ["publish", "restore"])
def test_concurrent_upload_and_project_locked_write_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None, kind: str
) -> None:
    from test_w2_02_assets import make_png

    from app.core.config import get_settings
    from app.core.db import get_session_factory
    from app.domain import assets as assets_domain
    from app.domain.models import Conversation, Project, Version
    from app.domain.publishing import publish_project
    from app.domain.quotas import check_storage_quota as real_check
    from app.domain.versions import restore_version

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        pid, source_id = setup["project_id"], setup["source_id"]
        if kind == "publish":
            execute(
                provider_configured,
                "UPDATE projects SET published_version_id = NULL WHERE id = %s",
                (pid,),
            )
        _limits(monkeypatch, QUOTA_MAX_PUBLISHED_APPS_PER_OWNER=1)

    project_uuid = uuid.UUID(pid)
    checked, project_locked = threading.Event(), threading.Event()
    uploader_ref: dict[str, threading.Thread | None] = {"thread": None}
    errors: list[Exception] = []
    png = make_png(16, 16)

    def _upload() -> None:
        session = get_session_factory()()
        try:
            assets_domain.create_uploaded_asset(
                session, session.get(Project, project_uuid),
                filename="race.png", mime="image/png", data=png,
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def _locked_write() -> None:
        session = get_session_factory()()
        try:
            project = session.scalar(
                select(Project).where(Project.id == project_uuid).with_for_update()
            )
            project_locked.set()
            checked.wait(0.5)
            if kind == "publish":
                publish_project(
                    session, project, version_id=source_id, entry_route="/", slug=None,
                    settings=get_settings(),
                )
            else:
                restore_version(
                    session, project=project, version=session.get(Version, uuid.UUID(source_id)),
                    conversation=session.get(Conversation, uuid.UUID(setup["conversation_id"])),
                )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def _wrapped_check(*args: object, **kwargs: object) -> None:
        real_check(*args, **kwargs)
        if threading.current_thread() is uploader_ref["thread"]:
            checked.set()

    monkeypatch.setattr(assets_domain, "check_storage_quota", _wrapped_check)
    writer = threading.Thread(target=_locked_write)
    uploader = threading.Thread(target=_upload)
    uploader_ref["thread"] = uploader
    writer.start()
    assert project_locked.wait(2)
    uploader.start()
    uploader.join(15)
    writer.join(15)
    assert not uploader.is_alive() and not writer.is_alive()
    assert errors == []
    assert query(
        provider_configured, "SELECT count(*) FROM assets WHERE project_id = %s", (pid,)
    )[0][0] == 1
