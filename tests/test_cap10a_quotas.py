"""CAP-10a PR1 (#191): storage/count quotas, owner isolation and lock order."""

from __future__ import annotations

import io
import os
import threading
import uuid
from contextlib import contextmanager, suppress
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
        from app.domain.locks import lock_project

        session = get_session_factory()()
        try:
            # Global order: project advisory lock before project row lock.
            lock_project(session, project_uuid)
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


def test_set_default_project_vs_upload_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    from test_w2_02_assets import make_png

    from app.core.db import get_session_factory
    from app.domain import assets as assets_domain
    from app.domain import quotas, workspace
    from app.domain.models import Project

    with TestClient(create_app()) as client:
        body, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        pid1 = body["default_project"]["id"]
        second = client.post("/api/projects", headers=headers, json={"name": "P2"})
        assert second.status_code == 201, second.text
        pid2 = second.json()["id"]
    owner_hash = str(
        query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (pid1,),
        )[0][0]
    )
    _limits(
        monkeypatch,
        QUOTA_OWNER_STORAGE_BYTES=10_000_000,
        QUOTA_APP_STORAGE_BYTES=10_000_000,
    )
    owner_locked, project_locked = threading.Event(), threading.Event()
    errors: list[Exception] = []
    refs: dict[str, threading.Thread | None] = {"setter": None, "uploader": None}
    real_lock_owner_quota = workspace.lock_owner_quota

    def wrapped_lock_owner_quota(session, token_hash: str):
        if threading.current_thread() is refs["setter"]:
            real_lock_owner_quota(session, token_hash)
            owner_locked.set()
            assert project_locked.wait(5)
            return
        real_lock_owner_quota(session, token_hash)

    real_lock_project_quota = quotas.lock_project_quota

    def wrapped_lock_project_quota(session, project_id):
        real_lock_project_quota(session, project_id)
        if threading.current_thread() is refs["uploader"]:
            project_locked.set()

    def setter() -> None:
        session = get_session_factory()()
        try:
            workspace.set_default_project(
                session, owner_hash, session.get(Project, uuid.UUID(pid2))
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def uploader() -> None:
        session = get_session_factory()()
        try:
            assets_domain.create_uploaded_asset(
                session,
                session.get(Project, uuid.UUID(pid1)),
                filename="race.png",
                mime="image/png",
                data=make_png(16, 16),
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    monkeypatch.setattr(workspace, "lock_owner_quota", wrapped_lock_owner_quota)
    monkeypatch.setattr(quotas, "lock_project_quota", wrapped_lock_project_quota)
    setter_thread = threading.Thread(target=setter)
    uploader_thread = threading.Thread(target=uploader)
    refs["setter"], refs["uploader"] = setter_thread, uploader_thread
    setter_thread.start()
    assert owner_locked.wait(5)
    uploader_thread.start()
    uploader_thread.join(15)
    setter_thread.join(15)
    assert not uploader_thread.is_alive() and not setter_thread.is_alive()
    assert errors == []
    assert query(
        provider_configured,
        "SELECT count(*) FROM assets WHERE project_id = %s",
        (pid1,),
    )[0][0] == 1
    assert query(
        provider_configured,
        "SELECT is_default FROM projects WHERE id = %s",
        (pid2,),
    )[0][0] is True


def test_asset_worker_completion_vs_cancel_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.orm import Session
    from test_w2_02_assets import make_png, setup_project, upload

    from app.core.db import get_session_factory
    from app.domain import assets as assets_domain
    from app.domain.models import AssetJob, Project
    from app.worker import asset_jobs

    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        response = upload(client, headers, pid, data=make_png(32, 32))
        assert response.status_code == 202, response.text
        payload = response.json()
        job_id, asset_id = payload["job_id"], payload["asset"]["id"]

    phase3_ready, start_phase3 = threading.Event(), threading.Event()
    cancel_locked, release_cancel = threading.Event(), threading.Event()
    worker_project_ready = threading.Event()
    errors: list[Exception] = []
    results: list[str] = []
    refs: dict[str, threading.Thread | None] = {"worker": None, "cancel": None}
    state = {"calls": 0}
    real_scope = asset_jobs.session_scope

    @contextmanager
    def gated_scope():
        if threading.current_thread() is refs["worker"]:
            state["calls"] += 1
            if state["calls"] == 2:
                phase3_ready.set()
                assert start_phase3.wait(5)
        with real_scope() as session:
            yield session

    real_emit_job = assets_domain.emit_job_updated

    def wrapped_emit_job(session, job):
        if threading.current_thread() is refs["cancel"]:
            cancel_locked.set()
            assert release_cancel.wait(5)
        return real_emit_job(session, job)

    real_scalar = Session.scalar

    def wrapped_scalar(self, statement, *args, **kwargs):
        result = real_scalar(self, statement, *args, **kwargs)
        if (
            threading.current_thread() is refs["worker"]
            and phase3_ready.is_set()
            and isinstance(result, Project)
        ):
            worker_project_ready.set()
        return result

    def worker() -> None:
        try:
            results.append(asset_jobs.process_asset_job(job_id))
        except Exception as exc:  # pragma: no cover - deadlock failure path
            errors.append(exc)

    def cancel() -> None:
        session = get_session_factory()()
        try:
            job = session.get(AssetJob, uuid.UUID(job_id))
            assets_domain.cancel_job(session, job)
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    monkeypatch.setattr(asset_jobs, "session_scope", gated_scope)
    monkeypatch.setattr(assets_domain, "emit_job_updated", wrapped_emit_job)
    monkeypatch.setattr(Session, "scalar", wrapped_scalar)
    worker_thread = threading.Thread(target=worker)
    cancel_thread = threading.Thread(target=cancel)
    refs["worker"], refs["cancel"] = worker_thread, cancel_thread
    worker_thread.start()
    assert phase3_ready.wait(10)
    cancel_thread.start()
    assert cancel_locked.wait(5)
    start_phase3.set()
    assert worker_project_ready.wait(5)
    release_cancel.set()
    worker_thread.join(15)
    cancel_thread.join(15)
    assert not worker_thread.is_alive() and not cancel_thread.is_alive()
    assert errors == []
    assert results == ["cancelled"]
    assert query(
        provider_configured,
        "SELECT status FROM asset_jobs WHERE id = %s",
        (job_id,),
    )[0][0] == "cancelled"
    assert query(
        provider_configured,
        "SELECT status FROM assets WHERE id = %s",
        (asset_id,),
    )[0][0] == "failed"


def test_manual_edit_vs_manual_finalize_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    from sqlalchemy.orm import Session

    from app.core.db import get_session_factory
    from app.domain import versions as versions_domain
    from app.domain.models import Conversation, Project, Version

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        pid = setup["project_id"]
        source_id = setup["source_id"]
        conversation_id = setup["conversation_id"]
    execute(
        provider_configured,
        "UPDATE versions SET status = 'draft', verified_at = NULL, branch = 'main' "
        "WHERE id = %s",
        (source_id,),
    )
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = NULL WHERE id = %s",
        (pid,),
    )
    execute(
        provider_configured,
        "UPDATE conversations SET current_version_id = NULL, current_branch = 'main' "
        "WHERE id = %s",
        (conversation_id,),
    )

    version_locked, release_finalize = threading.Event(), threading.Event()
    manual_project_row_locked = threading.Event()
    errors: list[Exception] = []
    finalized: list[str] = []
    edited: list[uuid.UUID] = []
    refs: dict[str, threading.Thread | None] = {"finalize": None, "manual": None}
    real_emit_version = versions_domain.emit_version_updated

    def wrapped_emit_version(session, version, **kwargs):
        if threading.current_thread() is refs["finalize"]:
            version_locked.set()
            assert release_finalize.wait(5)
        return real_emit_version(session, version, **kwargs)

    real_execute = Session.execute

    def wrapped_execute(self, statement, *args, **kwargs):
        result = real_execute(self, statement, *args, **kwargs)
        if (
            threading.current_thread() is refs["manual"]
            and not manual_project_row_locked.is_set()
        ):
            text = str(statement).lower()
            if "from projects" in text and "for update" in text:
                manual_project_row_locked.set()
        return result

    def finalize_thread() -> None:
        session = get_session_factory()()
        try:
            action = versions_domain.finalize_manual_edit_verified_in_session(
                session,
                version=session.get(Version, uuid.UUID(source_id)),
                project=session.get(Project, uuid.UUID(pid)),
                conversation=session.get(Conversation, uuid.UUID(conversation_id)),
                assessment={"verdict": "pass", "eval_score": "1/1", "eval_detail": {}},
            )
            session.commit()
            finalized.append(action)
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def manual_thread() -> None:
        session = get_session_factory()()
        try:
            created = versions_domain.create_manual_edit_version(
                session,
                project=session.get(Project, uuid.UUID(pid)),
                source_version=session.get(Version, uuid.UUID(source_id)),
                path="src/App.tsx",
                content=EDITED_APP_TSX,
            )
            session.commit()
            edited.append(created.id)
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    monkeypatch.setattr(versions_domain, "emit_version_updated", wrapped_emit_version)
    monkeypatch.setattr(Session, "execute", wrapped_execute)
    finalize_worker = threading.Thread(target=finalize_thread)
    manual_worker = threading.Thread(target=manual_thread)
    refs["finalize"], refs["manual"] = finalize_worker, manual_worker
    finalize_worker.start()
    assert version_locked.wait(5)
    manual_worker.start()
    # Old head: manual edit locks the project row, then waits the source version
    # row held by finalize. New head: manual edit blocks on the project advisory
    # lock held by finalize (no projects FOR UPDATE query fires).
    manual_project_row_locked.wait(0.5)
    release_finalize.set()
    manual_worker.join(15)
    finalize_worker.join(15)
    assert not manual_worker.is_alive() and not finalize_worker.is_alive()
    assert errors == []
    assert finalized == ["verified"]
    assert len(edited) == 1
    assert query(
        provider_configured,
        "SELECT status FROM versions WHERE id = %s",
        (source_id,),
    )[0][0] == "verified"
    assert query(
        provider_configured,
        "SELECT count(*) FROM versions WHERE project_id = %s",
        (pid,),
    )[0][0] == 2


def test_zero_storage_quota_serializes_asset_count(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_w2_02_assets import make_png

    from app.core.db import get_session_factory
    from app.core.errors import AppError
    from app.domain import assets as assets_domain
    from app.domain.models import Project

    with TestClient(create_app()) as client:
        body, _ = bootstrap_cookie(client)
        pid = body["default_project"]["id"]
    _limits(
        monkeypatch,
        QUOTA_OWNER_STORAGE_BYTES=0,
        QUOTA_APP_STORAGE_BYTES=0,
        QUOTA_MAX_ASSETS_PER_PROJECT=1,
    )
    real_ensure = assets_domain.ensure_asset_quota
    barrier = threading.Barrier(2, timeout=0.4)
    successes: list[uuid.UUID] = []
    errors: list[AppError] = []

    def wrapped_ensure(session, project) -> None:
        real_ensure(session, project)
        with suppress(threading.BrokenBarrierError):
            barrier.wait()

    def create_asset(index: int) -> None:
        session = get_session_factory()()
        try:
            asset, _job = assets_domain.create_uploaded_asset(
                session,
                session.get(Project, uuid.UUID(pid)),
                filename=f"zero-{index}.png",
                mime="image/png",
                data=make_png(8, 8),
            )
            session.commit()
            successes.append(asset.id)
        except AppError as exc:
            session.rollback()
            errors.append(exc)
        except Exception as exc:  # pragma: no cover - unexpected failure path
            session.rollback()
            raise AssertionError(str(exc)) from exc
        finally:
            session.close()

    monkeypatch.setattr(assets_domain, "ensure_asset_quota", wrapped_ensure)
    threads = [threading.Thread(target=create_asset, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert all(not thread.is_alive() for thread in threads)
    assert len(successes) == 1
    assert [error.code for error in errors] == ["count_quota_exceeded"]
    assert errors[0].status_code == 429
    assert query(
        provider_configured,
        "SELECT count(*) FROM assets WHERE project_id = %s",
        (pid,),
    )[0][0] == 1


@pytest.mark.parametrize("fail_build", [False, True], ids=["verified", "failed"])
def test_evaluate_manual_edit_vs_auto_name_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, fail_build: bool
) -> None:
    from sqlalchemy.orm import Session
    from test_pipeline_s1_05 import (
        ScriptedRuntime,
        ScriptedSandbox,
        failed_build_outcome,
    )
    from test_w5_auto_naming import NamingFakeRuntime

    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain import versions as versions_domain
    from app.domain.models import Project, Version
    from app.worker import naming as naming_module
    from app.worker import sandbox as sandbox_module
    from app.worker.version_pipeline import evaluate_manual_edit_version

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        pid, cid, source_id = (
            setup["project_id"],
            setup["conversation_id"],
            setup["source_id"],
        )
    session = get_session_factory()()
    try:
        project = session.get(Project, uuid.UUID(pid))
        source = session.get(Version, uuid.UUID(source_id))
        edited = versions_domain.create_manual_edit_version(
            session,
            project=project,
            source_version=source,
            path="src/App.tsx",
            content=EDITED_APP_TSX,
        )
        session.commit()
        edit_id = str(edited.id)
    finally:
        session.close()

    runtime = ScriptedRuntime()
    sandbox = ScriptedSandbox()
    if fail_build:
        sandbox.script = [failed_build_outcome()]
    naming_runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(sandbox_module, "get_sandbox_client", lambda: sandbox)
    monkeypatch.setattr(naming_module, "get_runtime", lambda: naming_runtime)

    evaluate_holding_conversation = threading.Event()
    naming_attempting_conversation = threading.Event()
    naming_result: list[str] = []
    evaluate_result: list[dict[str, object]] = []
    errors: list[Exception] = []
    refs: dict[str, threading.Thread | None] = {"naming": None, "eval": None}

    real_scalar = Session.scalar

    def wrapped_scalar(self, statement, *args, **kwargs):
        text = str(statement).lower()
        if (
            threading.current_thread() is refs["naming"]
            and "from conversations" in text
            and "for update" in text
        ):
            # Signal right before the query that may block on the conversation
            # row held by evaluate's finalize transaction.
            naming_attempting_conversation.set()
        return real_scalar(self, statement, *args, **kwargs)

    real_emit = versions_domain.emit_version_updated

    def wrapped_emit(session, version, **kwargs):
        if (
            threading.current_thread() is refs["eval"]
            and getattr(version, "status", None) in ("verified", "failed")
        ):
            evaluate_holding_conversation.set()
            # Old head: naming starts after evaluate holds the conversation row,
            # locks the project row and blocks on the conversation row; then
            # evaluate's event/project-row write deadlocks. New head: naming is
            # blocked on the conversation advisory lock so this times out and
            # evaluate commits first.
            naming_attempting_conversation.wait(1.0)
        return real_emit(session, version, **kwargs)

    def naming_worker() -> None:
        try:
            naming_result.append(naming_module.auto_name_project(pid, cid))
        except Exception as exc:  # pragma: no cover - deadlock failure path
            errors.append(exc)

    def evaluate_worker() -> None:
        try:
            evaluate_result.append(evaluate_manual_edit_version(edit_id))
        except Exception as exc:  # pragma: no cover - deadlock failure path
            errors.append(exc)

    monkeypatch.setattr(Session, "scalar", wrapped_scalar)
    monkeypatch.setattr(versions_domain, "emit_version_updated", wrapped_emit)
    naming_thread = threading.Thread(target=naming_worker)
    evaluate_thread = threading.Thread(target=evaluate_worker)
    refs["naming"], refs["eval"] = naming_thread, evaluate_thread
    evaluate_thread.start()
    assert evaluate_holding_conversation.wait(10)
    naming_thread.start()
    naming_thread.join(20)
    evaluate_thread.join(20)
    assert not naming_thread.is_alive() and not evaluate_thread.is_alive()
    assert errors == []
    assert naming_result == ["renamed"]
    expected = "failed" if fail_build else "verified"
    assert len(evaluate_result) == 1
    assert evaluate_result[0]["status"] == expected
    assert query(
        provider_configured,
        "SELECT status FROM versions WHERE id = %s",
        (edit_id,),
    )[0][0] == expected


def test_set_default_publish_restore_three_way_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    from s1_02_helpers import insert_version
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.core.db import get_session_factory
    from app.domain import publishing as publishing_domain
    from app.domain import quotas, workspace
    from app.domain import versions as versions_domain
    from app.domain.models import Conversation, Project, Version

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        headers = setup["headers"]
        p1 = setup["project_id"]
        conversation_id = setup["conversation_id"]
        source_id = setup["source_id"]
        p3_response = client.post(
            "/api/projects", headers=headers, json={"name": "三路并发 P3"}
        )
        assert p3_response.status_code == 201, p3_response.text
        p3 = p3_response.json()["id"]
    owner_hash = str(
        query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (p1,),
        )[0][0]
    )
    execute(
        provider_configured,
        "UPDATE projects SET is_default = (id = %s) WHERE owner_token_hash = %s",
        (p1, owner_hash),
    )
    v3 = insert_version(provider_configured, p3, number=1, status="verified")
    execute(
        provider_configured,
        "UPDATE versions SET pages = '[{\"path\": \"/\"}]'::jsonb WHERE id = %s",
        (v3,),
    )

    restore_owner_ready = threading.Event()
    restore_go = threading.Event()
    publish_waiting_owner = threading.Event()
    setdefault_old_locked = threading.Event()
    setdefault_flushing = threading.Event()
    errors: list[Exception] = []
    completed: dict[str, object] = {}
    refs: dict[str, threading.Thread | None] = {
        "restore": None,
        "publish": None,
        "setdefault": None,
    }
    state = {"old_locked": False, "flushing": False}

    real_check_storage = versions_domain.check_storage_quota

    def wrapped_check_storage(session, **kwargs):
        real_check_storage(session, **kwargs)
        if threading.current_thread() is refs["restore"]:
            restore_owner_ready.set()
            restore_go.wait(10)
            return
        return None

    real_quota_lock_owner = quotas.lock_owner_quota

    def wrapped_quota_lock_owner(session, owner_token_hash):
        if threading.current_thread() is refs["publish"]:
            publish_waiting_owner.set()
        real_quota_lock_owner(session, owner_token_hash)

    real_execute = Session.execute

    def wrapped_execute(self, statement, *args, **kwargs):
        result = real_execute(self, statement, *args, **kwargs)
        if threading.current_thread() is refs["setdefault"] and not state["old_locked"]:
            text = str(statement).lower()
            if "update projects" in text and "is_default" in text:
                state["old_locked"] = True
                setdefault_old_locked.set()
        return result

    real_flush = Session.flush

    def wrapped_flush(self, *args, **kwargs):
        if (
            threading.current_thread() is refs["setdefault"]
            and state["old_locked"]
            and not state["flushing"]
        ):
            state["flushing"] = True
            setdefault_flushing.set()
        return real_flush(self, *args, **kwargs)

    def restore_worker() -> None:
        session = get_session_factory()()
        try:
            project = session.get(Project, uuid.UUID(p1))
            version = session.get(Version, uuid.UUID(source_id))
            conversation = session.get(Conversation, uuid.UUID(conversation_id))
            restored = versions_domain.restore_version(
                session,
                project=project,
                version=version,
                conversation=conversation,
            )
            session.commit()
            completed["restore"] = str(restored.id)
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def publish_worker() -> None:
        session = get_session_factory()()
        try:
            project = session.get(Project, uuid.UUID(p3))
            completed["publish"] = publishing_domain.publish_project(
                session,
                project,
                version_id=None,
                entry_route=None,
                slug=None,
                settings=get_settings(),
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def setdefault_worker() -> None:
        session = get_session_factory()()
        try:
            project = session.get(Project, uuid.UUID(p3))
            workspace.set_default_project(session, owner_hash, project)
            session.commit()
            completed["setdefault"] = str(project.id)
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    monkeypatch.setattr(versions_domain, "check_storage_quota", wrapped_check_storage)
    monkeypatch.setattr(quotas, "lock_owner_quota", wrapped_quota_lock_owner)
    monkeypatch.setattr(
        publishing_domain,
        "lock_owner_quota",
        wrapped_quota_lock_owner,
        raising=False,
    )
    monkeypatch.setattr(Session, "execute", wrapped_execute)
    monkeypatch.setattr(Session, "flush", wrapped_flush)

    restore_thread = threading.Thread(target=restore_worker)
    publish_thread = threading.Thread(target=publish_worker)
    setdefault_thread = threading.Thread(target=setdefault_worker)
    refs["restore"], refs["publish"], refs["setdefault"] = (
        restore_thread,
        publish_thread,
        setdefault_thread,
    )
    try:
        restore_thread.start()
        assert restore_owner_ready.wait(5)
        publish_thread.start()
        # Old head: publish holds P3 row then waits owner advisory. New head:
        # publish waits owner advisory before taking any projects row lock.
        assert publish_waiting_owner.wait(5)
        setdefault_thread.start()
        # Old head: setdefault locks P1 row then waits P3 row (publish). New
        # head: setdefault waits owner advisory before touching project rows.
        setdefault_old_locked.wait(0.8)
        if setdefault_old_locked.is_set():
            setdefault_flushing.wait(0.8)
        restore_go.set()
        restore_thread.join(20)
        publish_thread.join(20)
        setdefault_thread.join(20)
    finally:
        restore_go.set()
        for thread in (restore_thread, publish_thread, setdefault_thread):
            if thread.is_alive():
                thread.join(5)
    assert not any(
        thread.is_alive()
        for thread in (restore_thread, publish_thread, setdefault_thread)
    )
    assert errors == []
    assert set(completed) == {"restore", "publish", "setdefault"}
    assert query(
        provider_configured,
        "SELECT count(*) FROM versions WHERE project_id = %s",
        (p1,),
    )[0][0] == 2
    assert query(
        provider_configured,
        "SELECT id::text FROM projects WHERE id = %s AND is_default",
        (p3,),
    )[0][0] == p3
    assert query(
        provider_configured,
        "SELECT published_version_id::text FROM projects WHERE id = %s",
        (p3,),
    )[0][0] == v3


@pytest.mark.parametrize("action", ["restore", "manual_edit"])
@pytest.mark.parametrize("target", ["set_default", "create_project"])
def test_idempotent_version_write_vs_owner_write_no_deadlock(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
    no_enqueue: None,
    action: str,
    target: str,
) -> None:
    """New Idempotency-Key inserts after owner advisory; target must not lock owners row first."""
    import time

    from app.api import versions as versions_api
    from app.api.schemas import EditVersionFileRequest, RestoreVersionRequest
    from app.core.db import get_session_factory
    from app.domain import workspace
    from app.domain.models import Project

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        pid = setup["project_id"]
        cid = setup["conversation_id"]
        source_id = setup["source_id"]
    owner_hash = str(
        query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (pid,),
        )[0][0]
    )
    monkeypatch.setattr(versions_api, "_enqueue_manual_edit_version", lambda *_, **__: None)

    holding_owner_advisory = threading.Event()
    target_started = threading.Event()
    errors: list[Exception] = []
    completed: dict[str, object] = {}
    real_save = versions_api.save_idempotent_response

    def wrapped_save(session, idempotency, **kwargs):
        # Restore/manual-edit now hold project -> owner advisory in this
        # transaction. Start the competing owner write while paused here; the
        # target reaches its blocking point before the idempotency FK insert.
        holding_owner_advisory.set()
        assert target_started.wait(10)
        time.sleep(0.5)
        return real_save(session, idempotency, **kwargs)

    monkeypatch.setattr(versions_api, "save_idempotent_response", wrapped_save)

    def action_worker() -> None:
        session = get_session_factory()()
        try:
            key = f"idem-{action}-{target}-{uuid.uuid4().hex}"
            if action == "restore":
                completed[action] = versions_api.restore_version_endpoint(
                    pid,
                    source_id,
                    RestoreVersionRequest(conversation_id=cid),
                    owner_token_hash=owner_hash,
                    session=session,
                    idempotency_key=key,
                )
            else:
                completed[action] = versions_api.put_version_file(
                    source_id,
                    "src/App.tsx",
                    EditVersionFileRequest(content=EDITED_APP_TSX),
                    owner_token_hash=owner_hash,
                    session=session,
                    idempotency_key=key,
                )
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def target_worker() -> None:
        session = get_session_factory()()
        try:
            target_started.set()
            if target == "set_default":
                project = session.get(Project, uuid.UUID(pid))
                workspace.set_default_project(session, owner_hash, project)
            else:
                workspace.create_project(
                    session,
                    owner_hash,
                    name=f"并发新项目-{uuid.uuid4().hex[:6]}",
                    description="",
                    priority="P1",
                    tags=[],
                )
            session.commit()
            completed[target] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    action_thread = threading.Thread(target=action_worker)
    target_thread = threading.Thread(target=target_worker)
    try:
        action_thread.start()
        assert holding_owner_advisory.wait(15)
        target_thread.start()
        action_thread.join(25)
        target_thread.join(25)
    finally:
        for thread in (action_thread, target_thread):
            if thread.is_alive():
                thread.join(5)
    assert not action_thread.is_alive() and not target_thread.is_alive()
    assert errors == []
    assert {action, target} <= set(completed)
    assert query(
        provider_configured,
        "SELECT count(*) FROM versions WHERE project_id = %s",
        (pid,),
    )[0][0] == 2
    assert query(
        provider_configured,
        "SELECT count(*) FROM idempotency_keys WHERE owner_token_hash = %s",
        (owner_hash,),
    )[0][0] == 1
    if target == "set_default":
        assert query(
            provider_configured,
            "SELECT id::text FROM projects WHERE id = %s AND is_default",
            (pid,),
        )[0][0] == pid


def test_followup_drain_vs_publish_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    """Follow-up drain must take project/owner advisory before project_events FK write."""
    import time

    from app.core.config import get_settings
    from app.core.db import get_session_factory
    from app.core.errors import AppError
    from app.domain import publishing as publishing_domain
    from app.domain.models import Assignment, Message, Project, Ticket
    from app.worker import attempt

    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        pid = setup["project_id"]
        cid = setup["conversation_id"]
        source_id = setup["source_id"]
    execute(
        provider_configured,
        "UPDATE projects SET published_version_id = NULL, slug = NULL WHERE id = %s",
        (pid,),
    )
    session = get_session_factory()()
    try:
        follow_message = Message(
            id=uuid.uuid4(),
            project_id=uuid.UUID(pid),
            conversation_id=uuid.UUID(cid),
            role="user",
            status="queued",
            queue_order=1,
            content="补充一个页脚",
        )
        ticket = Ticket(
            id=uuid.uuid4(),
            project_id=uuid.UUID(pid),
            source_type="chat",
            conversation_id=uuid.UUID(cid),
            title="追问并发 ticket",
            stage="working",
            mandate={
                "goal": "做一个页面",
                "message_id": str(follow_message.id),
                "runtime": {"session_id": "sess_followup"},
                "follow_ups": [
                    {
                        "message_id": str(follow_message.id),
                        "queue_order": 1,
                        "status": "queued",
                        "content": "补充一个页脚",
                        "created_at": "2027-01-01T00:00:00+00:00",
                    }
                ],
            },
        )
        session.add_all([follow_message, ticket])
        session.flush()
        assignment = Assignment(
            id=uuid.uuid4(),
            project_id=uuid.UUID(pid),
            ticket_id=ticket.id,
            worker="nova",
            status="running",
            attempt=1,
            run_id="run_followup_race",
            session_id="sess_followup",
        )
        session.add(assignment)
        session.commit()
        ticket_uuid = ticket.id
        assignment_uuid = assignment.id
    finally:
        session.close()

    followup_at_draft = threading.Event()
    release_followup = threading.Event()
    publish_started = threading.Event()
    errors: list[Exception] = []
    completed: dict[str, object] = {}
    real_ensure_draft = attempt.ensure_draft_version

    def wrapped_ensure_draft(session, **kwargs):
        followup_at_draft.set()
        assert release_followup.wait(10)
        # On the fixed head this runs after publish released the advisories;
        # abort right after the real draft creation so no runtime is needed.
        real_ensure_draft(session, **kwargs)
        raise AppError("test_stop", "stop after draft", status_code=409)

    monkeypatch.setattr(attempt, "ensure_draft_version", wrapped_ensure_draft)

    def followup_worker() -> None:
        try:
            completed["followup"] = attempt._drain_followups_and_finalize(
                None, ticket_id=ticket_uuid, assignment_id=assignment_uuid
            )
        except Exception as exc:  # pragma: no cover - deadlock failure path
            errors.append(exc)

    def publish_worker() -> None:
        session = get_session_factory()()
        try:
            publish_started.set()
            project = session.get(Project, uuid.UUID(pid))
            completed["publish"] = publishing_domain.publish_project(
                session,
                project,
                version_id=source_id,
                entry_route="/",
                slug=None,
                settings=get_settings(),
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    followup_thread = threading.Thread(target=followup_worker)
    publish_thread = threading.Thread(target=publish_worker)
    try:
        followup_thread.start()
        assert followup_at_draft.wait(15)
        publish_thread.start()
        assert publish_started.wait(10)
        # Old head: follow-up already inserted project_events (FK KEY SHARE on
        # projects) and paused before ensure_draft_version; publish acquires
        # project advisory and blocks on projects FOR UPDATE. New head:
        # follow-up holds project + owner advisory, publish blocks on the
        # advisory before touching any row.
        time.sleep(0.5)
        release_followup.set()
        followup_thread.join(25)
        publish_thread.join(25)
    finally:
        release_followup.set()
        for thread in (followup_thread, publish_thread):
            if thread.is_alive():
                thread.join(5)
    assert not followup_thread.is_alive() and not publish_thread.is_alive()
    assert errors == []
    assert completed.get("followup") == "failed"
    assert "publish" in completed
    assert query(
        provider_configured,
        "SELECT published_version_id::text FROM projects WHERE id = %s",
        (pid,),
    )[0][0] == source_id
