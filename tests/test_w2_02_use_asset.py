"""W2-02: Nova use_asset baking, version_assets pinning and publish independence."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from s1_06_helpers import APP_DOMAIN
from support import execute, query

from app.agent_runtime.recording import MemoryToolCallRecorder
from app.agent_runtime.tools import FileToolbox, ToolContext
from app.main import create_app
from app.worker import version_pipeline
from app.worker.asset_jobs import process_asset_job
from app.worker.sandbox import SandboxOutcome


def make_png(width: int = 40, height: int = 30, color=(12, 90, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def setup_project(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict, dict[str, str]]:
    monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda **kwargs: None)
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    response = client.post("/api/projects", headers=headers, json={"name": "W2-02 use_asset"})
    assert response.status_code == 201, response.text
    return response.json(), headers


def upload_and_process(client: TestClient, headers: dict[str, str], pid: str, data: bytes) -> dict:
    response = client.post(
        f"/api/projects/{pid}/assets",
        headers=headers,
        files={"file": ("hero.png", data, "image/png")},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    assert process_asset_job(job_id) == "succeeded"
    return client.get(f"/api/assets/{response.json()['asset']['id']}", headers=headers).json()


def insert_draft_version(db_url: str, project_id: str, number: int = 1) -> str:
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, summary, files, pages, "
        "entry_file) VALUES (%s, %s, 'draft', 'main', 'draft', %s::jsonb, "
        "'[{\"path\":\"/\"}]'::jsonb, 'index.html') RETURNING id::text",
        (project_id, number, json.dumps({"index.html": "<html></html>"})),
    )[0][0]


class FakeSandbox:
    def __init__(self) -> None:
        self.payloads: list[dict] = []

    def build_and_verify(self, payload: dict) -> SandboxOutcome:
        self.payloads.append(payload)
        files: list[dict] = [
            {
                "path": "index.html",
                "encoding": "utf8",
                "content": "<!doctype html><html><body><img src='/assets/hero.png'></body></html>",
            }
        ]
        total = len(files[0]["content"].encode("utf-8"))
        for asset in payload.get("assets", []):
            dist_path = asset["path"].removeprefix("public/")
            raw = base64.b64decode(asset["content_base64"])
            files.append(
                {
                    "path": dist_path,
                    "encoding": "base64",
                    "content": asset["content_base64"],
                }
            )
            total += len(raw)
        return SandboxOutcome(
            status="passed",
            build_status="passed",
            dist={"files": files, "file_count": len(files), "total_bytes": total},
            verify={
                "console_errors": [],
                "page_errors": [],
                "failed_requests": [],
                "dom": {"title": "App", "text_excerpt": "App"},
            },
            duration_ms=12,
            log="built",
        )


def test_use_asset_pins_version_asset_and_audits(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with TestClient(create_app()) as client:
        project, headers = setup_project(client, monkeypatch)
        pid = project["id"]
        raw_png = make_png(40, 30)
        asset = upload_and_process(client, headers, pid, raw_png)
        version_id = insert_draft_version(provider_configured, pid)
        recorder = MemoryToolCallRecorder()
        box = FileToolbox(
            root=tmp_path / "draft",
            context=ToolContext(
                run_id="run-1",
                project_id=pid,
                version_id=version_id,
                ticket_id=None,
                agent_definition_id=str(project["id"]),
            ),
            tool_recorder=recorder,
        )
        ok = box.use_asset(asset["id"], "public/assets/hero.png")
        assert ok["ok"] is True, ok
        assert ok["path"] == "public/assets/hero.png"
        assert ok["sha256"] == asset["sha256"]
        assert ok["bytes"] == len(raw_png)
        rows = query(
            provider_configured,
            "SELECT path, sha256, version_id::text, asset_id::text FROM version_assets",
        )
        assert rows == [("public/assets/hero.png", asset["sha256"], version_id, asset["id"])]
        records = recorder.for_run("run-1")
        assert [record.tool_name for record in records] == ["asset.use"]
        assert records[0].tool_kind == "write"
        assert records[0].ok is True
        detail = client.get(f"/api/assets/{asset['id']}", headers=headers).json()
        assert detail["referenced_by_versions"] == [
            {
                "id": version_id,
                "number": 1,
                "path": "public/assets/hero.png",
                "sha256": asset["sha256"],
            }
        ]

        # Validations return structured tool errors (not exceptions).
        bad_path = box.use_asset(asset["id"], "src/hero.png")
        assert bad_path["ok"] is False and bad_path["error"]["code"] == "path_invalid"
        traversal = box.use_asset(asset["id"], "public/assets/../escape.png")
        assert traversal["ok"] is False and traversal["error"]["code"] == "path_invalid"
        wrong_ext = box.use_asset(asset["id"], "public/assets/hero.jpg")
        assert wrong_ext["ok"] is False and wrong_ext["error"]["code"] == "path_invalid"
        fake_asset = box.use_asset(str(__import__("uuid").uuid4()), "public/assets/hero.png")
        assert fake_asset["ok"] is False and fake_asset["error"]["code"] == "asset_not_found"
        no_version = FileToolbox(
            root=tmp_path / "draft2",
            context=ToolContext(run_id="run-2", project_id=pid),
        )
        missing_ctx = no_version.use_asset(asset["id"], "public/assets/hero.png")
        assert missing_ctx["ok"] is False
        assert missing_ctx["error"]["code"] == "asset_context_unavailable"


def test_use_asset_bakes_dist_survives_node_delete_and_archive(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with TestClient(create_app()) as client:
        project, headers = setup_project(client, monkeypatch)
        pid = project["id"]
        raw_png = make_png(40, 30)
        asset = upload_and_process(client, headers, pid, raw_png)
        version_id = insert_draft_version(provider_configured, pid)
        box = FileToolbox(
            root=tmp_path / "draft",
            context=ToolContext(run_id="run-build", project_id=pid, version_id=version_id),
        )
        assert box.use_asset(asset["id"], "public/assets/hero.png")["ok"] is True

        sandbox = FakeSandbox()
        outcome = version_pipeline.build_version(version_id=version_id, client=sandbox)
        assert outcome.status == "passed", outcome.error
        assert len(sandbox.payloads) == 1
        sent_assets = sandbox.payloads[0]["assets"]
        assert [item["path"] for item in sent_assets] == ["public/assets/hero.png"]
        assert sent_assets[0]["mime"] == "image/png"
        assert base64.b64decode(sent_assets[0]["content_base64"]) == raw_png
        artifact_rows = query(
            provider_configured,
            "SELECT files FROM artifacts WHERE version_id = %s",
            (version_id,),
        )
        assert artifact_rows
        artifact_files = {item["path"]: item for item in artifact_rows[0][0]}
        assert artifact_files["assets/hero.png"]["encoding"] == "base64"
        assert base64.b64decode(artifact_files["assets/hero.png"]["content"]) == raw_png

        execute(
            provider_configured,
            "UPDATE versions SET status = 'verified', verified_at = now() WHERE id = %s",
            (version_id,),
        )
        published = client.post(
            f"/api/projects/{pid}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "w2-02-app", "entry_route": "/"},
        )
        assert published.status_code == 200, published.text
        host = {"Host": f"w2-02-app.{APP_DOMAIN}"}
        served = client.get("/assets/hero.png", headers=host)
        assert served.status_code == 200, served.text
        assert served.content == raw_png

        # Delete the canvas node: asset and published version remain intact.
        canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers).json()
        rev = canvas["revision"]
        node = next(
            n for n in canvas["nodes"] if n["item_type"] == "asset" and n["ref_id"] == asset["id"]
        )
        deleted_node = client.delete(
            f"/api/projects/{pid}/canvas/nodes/{node['id']}?base_revision={rev}",
            headers=headers,
        )
        assert deleted_node.status_code == 200, deleted_node.text
        still = client.get(f"/api/assets/{asset['id']}", headers=headers).json()
        assert still["status"] == "ready"
        assert still["canvas_node_id"] is None
        assert client.get("/assets/hero.png", headers=host).content == raw_png
        assert client.get(f"/api/assets/{asset['id']}/content", headers=headers).content == raw_png

        # Referenced asset cannot be physically deleted: archive only, content stays readable.
        archived = client.delete(f"/api/assets/{asset['id']}", headers=headers)
        assert archived.status_code == 200, archived.text
        assert archived.json() == {"id": asset["id"], "status": "archived"}
        archived_asset = client.get(f"/api/assets/{asset['id']}", headers=headers).json()
        assert archived_asset["status"] == "archived"
        assert archived_asset["archived_at"]
        assert archived_asset["referenced_by_versions"][0]["id"] == version_id
        assert (
            query(provider_configured, "SELECT count(*) FROM assets WHERE id = %s", (asset["id"],))[
                0
            ][0]
            == 1
        )
        default_list = client.get(f"/api/projects/{pid}/assets", headers=headers).json()
        assert asset["id"] not in [item["id"] for item in default_list["items"]]
        archived_list = client.get(
            f"/api/projects/{pid}/assets?include_archived=true", headers=headers
        ).json()
        assert asset["id"] in [item["id"] for item in archived_list["items"]]
        assert client.get(f"/api/assets/{asset['id']}/content", headers=headers).content == raw_png
        assert (
            client.get(f"/api/assets/{asset['id']}/thumbnail", headers=headers).status_code == 200
        )
        assert client.get("/assets/hero.png", headers=host).content == raw_png
        assert query(provider_configured, "SELECT count(*) FROM version_assets")[0][0] == 1


def test_unreferenced_asset_delete_removes_files_row_and_canvas_node(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers = setup_project(client, monkeypatch)
        pid = project["id"]
        asset = upload_and_process(client, headers, pid, make_png(20, 20))
        data_dir = Path(__import__("os").environ["DATA_DIR"])
        asset_dir = data_dir / "assets" / pid / asset["id"]
        assert asset_dir.is_dir()
        canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers).json()
        assert any(
            node["item_type"] == "asset" and node["ref_id"] == asset["id"]
            for node in canvas["nodes"]
        )
        deleted = client.delete(f"/api/assets/{asset['id']}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json() == {"id": asset["id"], "status": "deleted"}
        assert not asset_dir.exists()
        assert client.get(f"/api/assets/{asset['id']}", headers=headers).status_code == 404
        assert client.get(f"/api/assets/{asset['id']}/content", headers=headers).status_code == 404
        assert (
            query(provider_configured, "SELECT count(*) FROM assets WHERE id = %s", (asset["id"],))[
                0
            ][0]
            == 0
        )
        after_canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers).json()
        assert not any(
            node["item_type"] == "asset" and node["ref_id"] == asset["id"]
            for node in after_canvas["nodes"]
        )
        assert after_canvas["revision"] > canvas["revision"]
        assert client.delete(f"/api/assets/{asset['id']}", headers=headers).status_code == 404
