# ruff: noqa: RUF001
"""W2-02: AssetStore, upload processing, mock AIGC jobs and asset SSE contracts."""

from __future__ import annotations

import base64
import io
import json
import os
import uuid
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from support import execute, query

from app.domain.assets import AssetStoreError, LocalDirAssetStore, validate_upload
from app.main import create_app
from app.worker.asset_jobs import process_asset_job


def make_png(
    width: int = 64, height: int = 48, color: tuple[int, int, int] = (200, 80, 20)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg_with_exif(text: str = "secret-gps-location") -> bytes:
    img = Image.new("RGB", (48, 32), (10, 120, 220))
    exif = Image.Exif()
    exif[0x010E] = text
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def make_typed_png_file(
    name: str, mime: str = "image/png", size: int = 64
) -> tuple[str, bytes, str]:
    return (name, make_png(size, size), mime)


def setup_project(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict, dict[str, str], list[dict]]:
    enqueued: list[dict] = []
    monkeypatch.setattr(
        "app.api.assets._enqueue_asset_job",
        lambda **kwargs: enqueued.append(kwargs),
    )
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    response = client.post("/api/projects", headers=headers, json={"name": "W2-02 assets"})
    assert response.status_code == 201, response.text
    return response.json(), headers, enqueued


def upload(
    client: TestClient,
    headers: dict[str, str],
    project_id: str,
    *,
    name: str = "photo.png",
    data: bytes | None = None,
    mime: str = "image/png",
    form: dict[str, str] | None = None,
):
    payload = data if data is not None else make_png()
    body = dict(form or {})
    return client.post(
        f"/api/projects/{project_id}/assets",
        headers=headers,
        files={"file": (name, payload, mime)},
        data=body,
    )


def event_types(db_url: str, project_id: str) -> list[str]:
    rows = query(
        db_url,
        "SELECT type FROM project_events WHERE project_id = %s ORDER BY seq ASC",
        (project_id,),
    )
    return [row[0] for row in rows]


def test_local_dir_asset_store_roundtrip_and_traversal(tmp_path: Path) -> None:
    store = LocalDirAssetStore(tmp_path, max_bytes=1024)
    png = make_png(8, 8)
    record = store.put("proj-a", "asset-b", "content.png", png, "image/png")
    assert record.storage_key == "assets/proj-a/asset-b/content.png"
    assert record.sha256
    assert store.exists("proj-a", "asset-b", "content.png")
    assert store.get("proj-a", "asset-b", "content.png") == png
    assert store.read_key(record.storage_key) == png
    disk = tmp_path / "assets" / "proj-a" / "asset-b" / "content.png"
    assert disk.is_file()
    assert disk.stat().st_mode & 0o777 == 0o600
    assert store.delete_asset("proj-a", "asset-b") is True
    assert not disk.exists()

    bad_segments = [
        ("..", "asset-b", "content.png"),
        ("proj-a", "..", "content.png"),
        ("proj-a", "asset-b", "../escape.png"),
        ("proj-a", "asset-b", ".hidden.png"),
        ("proj-a", "asset-b", "a%2e%2e.png"),
        ("proj-a", "asset-b", "sub/file.png"),
        ("proj-a", "/abs", "content.png"),
    ]
    for project_id, asset_id, filename in bad_segments:
        with pytest.raises(AssetStoreError):
            store.put(project_id, asset_id, filename, png, "image/png", validate_mime=False)
    with pytest.raises(AssetStoreError):
        store.put("proj-a", "asset-b", "content.png", png, "image/svg+xml")
    with pytest.raises(AssetStoreError):
        store.put("proj-a", "asset-b", "content.png", b"x" * 1025, "image/png")

    # Symlink escape is refused at resolve time.
    outside = tmp_path / "outside"
    outside.mkdir()
    project_dir = tmp_path / "assets" / "proj-c"
    project_dir.mkdir(parents=True)
    (project_dir / "asset-d").symlink_to(outside, target_is_directory=True)
    with pytest.raises(AssetStoreError):
        store.put("proj-c", "asset-d", "content.png", png, "image/png", validate_mime=False)


def test_validate_upload_rejects_svg_html_js_and_oversize() -> None:
    png = make_png(4, 4)
    assert validate_upload(png, "image/png", max_bytes=1024) == "image/png"
    for mime, payload in (
        ("image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        ("text/html", b"<html><body>x</body></html>"),
        ("application/javascript", b"alert(1)"),
        ("text/javascript", b"alert(1)"),
        ("text/plain", b"<html><script>alert(1)</script></html>"),
        ("image/png", b"not-a-png"),
    ):
        with pytest.raises(Exception) as excinfo:
            validate_upload(payload, mime, max_bytes=1024)
        assert getattr(excinfo.value, "code", None) == "unsupported_media_type", mime
    with pytest.raises(Exception) as excinfo:
        validate_upload(png, "image/png", max_bytes=4)
    assert getattr(excinfo.value, "code", None) == "file_too_large"


def test_upload_image_processing_canvas_content_and_events(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, enqueued = setup_project(client, monkeypatch)
        pid = project["id"]
        raw_png = make_png(120, 90)
        response = upload(client, headers, pid, data=raw_png)
        assert response.status_code == 202, response.text
        body = response.json()
        asset = body["asset"]
        job_id = body["job_id"]
        assert asset["status"] == "pending"
        assert asset["kind"] == "image"
        assert asset["source"] == "upload"
        assert asset["mime"] == "image/png"
        assert asset["bytes"] == len(raw_png)
        assert asset["meta"]["place_on_canvas"] is True
        assert asset["thumbnail_url"] == f"/api/assets/{asset['id']}/thumbnail"
        assert enqueued == [{"job_id": job_id}]

        job = client.get(f"/api/asset-jobs/{job_id}", headers=headers)
        assert job.status_code == 200
        assert job.json()["type"] == "upload_process"
        assert job.json()["status"] == "queued"
        listed_jobs = client.get(
            f"/api/projects/{pid}/asset-jobs?asset_id={asset['id']}&status=queued",
            headers=headers,
        ).json()
        assert [item["id"] for item in listed_jobs["items"]] == [job_id]

        # Raw upload stays outside PostgreSQL under DATA_DIR.
        data_dir = Path(os.environ["DATA_DIR"])
        assert (data_dir / "assets" / pid / asset["id"] / "upload.png").is_file()
        assert "storage_key" not in asset

        assert process_asset_job(job_id) == "succeeded"
        assert process_asset_job(job_id) == "idempotent"
        detail = client.get(f"/api/assets/{asset['id']}", headers=headers).json()
        assert detail["status"] == "ready"
        assert detail["width"] == 120 and detail["height"] == 90
        assert detail["sha256"] == asset["sha256"]
        assert detail["latest_job_id"] == job_id
        assert detail["canvas_node_id"]
        assert (data_dir / "assets" / pid / asset["id"] / "content.png").is_file()
        assert not (data_dir / "assets" / pid / asset["id"] / "upload.png").exists()

        canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers).json()
        asset_nodes = [node for node in canvas["nodes"] if node["item_type"] == "asset"]
        assert len(asset_nodes) == 1
        assert asset_nodes[0]["ref_id"] == asset["id"]
        assert asset_nodes[0]["group_id"] is not None
        group = next(g for g in canvas["groups"] if g["id"] == asset_nodes[0]["group_id"])
        assert group["label"] == "素材"

        content = client.get(f"/api/assets/{asset['id']}/content", headers=headers)
        assert content.status_code == 200
        assert content.content == make_png(120, 90)
        assert content.headers["content-type"].startswith("image/png")
        assert content.headers["etag"] == f'"{detail["sha256"]}"'
        assert content.headers["accept-ranges"] == "bytes"
        assert "private" in content.headers["cache-control"]
        assert content.headers["x-content-type-options"] == "nosniff"

        cached = client.get(
            f"/api/assets/{asset['id']}/content",
            headers={**headers, "If-None-Match": content.headers["etag"]},
        )
        assert cached.status_code == 304
        assert cached.headers["x-content-type-options"] == "nosniff"
        partial = client.get(
            f"/api/assets/{asset['id']}/content",
            headers={**headers, "Range": "bytes=0-7"},
        )
        assert partial.status_code == 206
        assert partial.content == content.content[:8]
        assert partial.headers["content-range"] == f"bytes 0-7/{len(content.content)}"
        assert partial.headers["x-content-type-options"] == "nosniff"
        bad_range = client.get(
            f"/api/assets/{asset['id']}/content",
            headers={**headers, "Range": "bytes=999999-"},
        )
        assert bad_range.status_code == 416
        download = client.get(f"/api/assets/{asset['id']}/content?download=1", headers=headers)
        assert download.status_code == 200
        assert download.headers["content-disposition"].startswith("attachment;")
        assert download.headers["x-content-type-options"] == "nosniff"
        thumb = client.get(f"/api/assets/{asset['id']}/thumbnail", headers=headers)
        assert thumb.status_code == 200
        assert thumb.headers["content-type"] in {"image/webp", "image/jpeg"}
        assert thumb.headers["etag"]
        assert thumb.headers["x-content-type-options"] == "nosniff"
        assert len(thumb.content) > 0

        events = event_types(provider_configured, pid)
        for expected in (
            "asset.created",
            "asset_job.created",
            "asset_job.updated",
            "asset.updated",
            "canvas.updated",
        ):
            assert expected in events, (expected, events)
        rows = query(
            provider_configured,
            "SELECT type, payload FROM project_events WHERE project_id = %s "
            "AND type LIKE 'asset%%' ORDER BY seq ASC",
            (pid,),
        )
        for event_type, payload in rows:
            if event_type.startswith("asset_job."):
                assert payload["job"]["id"] == job_id
                assert {"type", "status", "attempts", "asset_id"} <= set(payload["job"])
            else:
                assert payload["asset"]["id"] == asset["id"]
        job_updated = [
            payload["job"] for event_type, payload in rows if event_type == "asset_job.updated"
        ]
        assert job_updated[-1]["status"] == "succeeded"
        assert job_updated[-1]["attempts"] == 1
        assert job_updated[-1]["finished_at"]


def test_upload_rejections_auth_and_size_limit(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        rejections = [
            (
                "x.svg",
                b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
                "image/svg+xml",
            ),
            ("x.html", b"<!doctype html><html><body>hi</body></html>", "text/html"),
            ("x.js", b"function x(){alert(1)}", "application/javascript"),
            ("note.txt", b"<html><script>alert(1)</script></html>", "text/plain"),
            ("fake.png", b"GIF89a-not-png", "image/png"),
        ]
        for name, payload, mime in rejections:
            response = upload(client, headers, pid, name=name, data=payload, mime=mime)
            assert response.status_code == 415, (name, response.text)
            assert response.json()["error"]["code"] == "unsupported_media_type"

        assert (
            query(provider_configured, "SELECT count(*) FROM assets WHERE project_id = %s", (pid,))[
                0
            ][0]
            == 0
        )

        monkeypatch.setenv("ASSET_MAX_BYTES", "100")
        big_png = make_png(48, 48)
        assert len(big_png) > 100
        too_big = upload(client, headers, pid, data=big_png)
        assert too_big.status_code == 413
        assert too_big.json()["error"]["code"] == "file_too_large"

        missing = client.post(f"/api/projects/{pid}/assets", headers=headers, data={})
        assert missing.status_code == 400
        assert missing.json()["error"]["code"] == "bad_request"

        monkeypatch.delenv("ASSET_MAX_BYTES")
        ok = upload(client, headers, pid)
        assert ok.status_code == 202
        asset_id = ok.json()["asset"]["id"]

        _, other_cookie = bootstrap_cookie(client)
        other_headers = owner_headers(other_cookie)
        for path in (
            f"/api/assets/{asset_id}",
            f"/api/assets/{asset_id}/content",
            f"/api/assets/{asset_id}/thumbnail",
            f"/api/projects/{pid}/assets",
        ):
            cross = client.get(path, headers=other_headers)
            assert cross.status_code == 404, (path, cross.text)
        foreign_upload = upload(client, other_headers, pid)
        assert foreign_upload.status_code == 404
        assert foreign_upload.json()["error"]["code"] == "project_not_found"
        foreign_job = client.get(f"/api/asset-jobs/{ok.json()['job_id']}", headers=other_headers)
        assert foreign_job.status_code == 404
        unauthenticated = client.get(f"/api/assets/{asset_id}")
        assert unauthenticated.status_code == 401


def test_upload_image_reencodes_and_strips_exif(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        jpeg = make_jpeg_with_exif("secret-gps-location")
        assert b"secret-gps-location" in jpeg
        response = upload(client, headers, pid, name="camera.jpg", data=jpeg, mime="image/jpeg")
        assert response.status_code == 202, response.text
        asset = response.json()["asset"]
        assert process_asset_job(response.json()["job_id"]) == "succeeded"
        detail = client.get(f"/api/assets/{asset['id']}", headers=headers).json()
        assert detail["status"] == "ready"
        assert detail["width"] == 48 and detail["height"] == 32
        content = client.get(f"/api/assets/{asset['id']}/content", headers=headers)
        assert content.status_code == 200
        assert b"secret-gps-location" not in content.content
        with Image.open(io.BytesIO(content.content)) as img:
            assert img.size == (48, 32)
            assert len(img.getexif()) == 0
        assert detail["sha256"] != asset["sha256"]


def test_upload_text_snapshot_limit_and_thumbnail_not_available(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        small = upload(
            client, headers, pid, name="notes.md", data=b"# Notes\nhello", mime="text/markdown"
        )
        assert small.status_code == 202, small.text
        assert small.json()["asset"]["kind"] == "text"
        assert process_asset_job(small.json()["job_id"]) == "succeeded"
        small_asset = client.get(
            f"/api/assets/{small.json()['asset']['id']}", headers=headers
        ).json()
        assert small_asset["status"] == "ready"
        assert small_asset["meta"]["text"] == "# Notes\nhello"
        assert small_asset["meta"]["has_text"] is True
        assert small_asset["thumbnail_url"] is None
        assert small_asset["kind"] == "text"
        missing_thumb = client.get(f"/api/assets/{small_asset['id']}/thumbnail", headers=headers)
        assert missing_thumb.status_code == 404
        assert missing_thumb.json()["error"]["code"] == "thumbnail_not_available"

        big_text = ("a" * 300000).encode("utf-8")
        big = upload(client, headers, pid, name="big.txt", data=big_text, mime="text/plain")
        assert big.status_code == 202
        assert process_asset_job(big.json()["job_id"]) == "succeeded"
        big_asset = client.get(f"/api/assets/{big.json()['asset']['id']}", headers=headers).json()
        assert big_asset["status"] == "ready"
        assert big_asset["meta"]["has_text"] is False
        assert "text" not in big_asset["meta"]
        assert big_asset["bytes"] == len(big_text)


def test_mock_aigc_image_and_video_success(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, enqueued = setup_project(client, monkeypatch)
        pid = project["id"]

        image_resp = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "image", "prompt": "咖啡店新品海报，陶土橙与奶油色"},
        )
        assert image_resp.status_code == 202, image_resp.text
        image_body = image_resp.json()
        image_asset = image_body["asset"]
        assert image_asset["source"] == "aigc"
        assert image_asset["kind"] == "image"
        assert image_asset["status"] == "pending"
        assert image_asset["meta"]["is_mock"] is True
        assert image_asset["meta"]["prompt"].startswith("咖啡店")
        assert image_asset["meta"]["provider"] == "mock"
        assert image_asset["meta"]["model"]
        assert enqueued[-1] == {"job_id": image_body["job_id"]}
        assert process_asset_job(image_body["job_id"]) == "succeeded"
        image_detail = client.get(f"/api/assets/{image_asset['id']}", headers=headers).json()
        assert image_detail["status"] == "ready"
        assert image_detail["meta"]["is_mock"] is True
        assert image_detail["width"] == 512 and image_detail["height"] == 384
        assert image_detail["canvas_node_id"]
        content = client.get(f"/api/assets/{image_asset['id']}/content", headers=headers)
        assert content.status_code == 200
        assert content.content.startswith(b"\x89PNG")
        thumb = client.get(f"/api/assets/{image_asset['id']}/thumbnail", headers=headers)
        assert thumb.status_code == 200

        video_resp = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={
                "kind": "video",
                "prompt": "coffee shop promo",
                "params": {"duration_ms": 4200},
                "place_on_canvas": False,
            },
        )
        assert video_resp.status_code == 202, video_resp.text
        video_asset = video_resp.json()["asset"]
        assert video_asset["kind"] == "video"
        assert process_asset_job(video_resp.json()["job_id"]) == "succeeded"
        video_detail = client.get(f"/api/assets/{video_asset['id']}", headers=headers).json()
        assert video_detail["status"] == "ready"
        assert video_detail["mime"] == "video/mp4"
        assert video_detail["duration_ms"] == 4200
        assert video_detail["canvas_node_id"] is None
        video_content = client.get(f"/api/assets/{video_asset['id']}/content", headers=headers)
        assert video_content.status_code == 200
        assert video_content.content[4:8] == b"ftyp"
        poster = client.get(f"/api/assets/{video_asset['id']}/thumbnail", headers=headers)
        assert poster.status_code == 200

        canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers).json()
        asset_nodes = [node for node in canvas["nodes"] if node["item_type"] == "asset"]
        assert [node["ref_id"] for node in asset_nodes] == [image_asset["id"]]


def test_mock_aigc_failure_retry_cancel_and_provider_errors(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _enqueued = setup_project(client, monkeypatch)
        pid = project["id"]
        response = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "image", "prompt": "fail me", "params": {"mock_fail": True}},
        )
        assert response.status_code == 202, response.text
        asset_id = response.json()["asset"]["id"]
        first_job_id = response.json()["job_id"]
        assert process_asset_job(first_job_id) == "failed"
        first_job = client.get(f"/api/asset-jobs/{first_job_id}", headers=headers).json()
        assert first_job["status"] == "failed"
        assert first_job["error"]["code"] == "mock_generation_failed"
        assert first_job["finished_at"]
        failed_asset = client.get(f"/api/assets/{asset_id}", headers=headers).json()
        assert failed_asset["status"] == "failed"
        assert failed_asset["canvas_node_id"] is None

        # Retry the asset -> new job (old job history untouched).
        retried = client.post(f"/api/assets/{asset_id}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        second_job_id = retried.json()["job_id"]
        assert second_job_id != first_job_id
        assert retried.json()["asset"]["status"] == "pending"
        old = client.get(f"/api/asset-jobs/{first_job_id}", headers=headers).json()
        assert old["status"] == "failed"
        assert (
            client.get(f"/api/asset-jobs/{second_job_id}", headers=headers).json()["status"]
            == "queued"
        )

        # Cancel active job via asset endpoint; idempotent when nothing active.
        cancelled = client.post(f"/api/assets/{asset_id}/cancel", headers=headers)
        assert cancelled.status_code == 202, cancelled.text
        assert cancelled.json()["asset"]["status"] == "failed"
        second_job = client.get(f"/api/asset-jobs/{second_job_id}", headers=headers).json()
        assert second_job["status"] == "cancelled"
        assert second_job["error"]["code"] == "cancelled"
        second_cancel = client.post(f"/api/asset-jobs/{second_job_id}/cancel", headers=headers)
        assert second_cancel.status_code == 200
        assert second_cancel.json()["status"] == "cancelled"
        no_active = client.post(f"/api/assets/{asset_id}/cancel", headers=headers)
        assert no_active.status_code == 200
        assert (
            client.post(f"/api/asset-jobs/{first_job_id}/cancel", headers=headers).status_code
            == 409
        )

        # Cancel queued job; worker then skips it as cancelled.
        retried_job = client.post(f"/api/asset-jobs/{second_job_id}/retry", headers=headers)
        assert retried_job.status_code == 202, retried_job.text
        third_job_id = retried_job.json()["job"]["id"]
        cancelled_job = client.post(f"/api/asset-jobs/{third_job_id}/cancel", headers=headers)
        assert cancelled_job.status_code == 200
        assert cancelled_job.json()["status"] == "cancelled"
        assert process_asset_job(third_job_id) == "cancelled"

        # Success path then retry is not allowed.
        ok_gen = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "image", "prompt": "ok image"},
        ).json()
        assert process_asset_job(ok_gen["job_id"]) == "succeeded"
        ready_asset_id = ok_gen["asset"]["id"]
        assert (
            client.post(f"/api/assets/{ready_asset_id}/retry", headers=headers).status_code == 409
        )
        assert (
            client.post(f"/api/asset-jobs/{ok_gen['job_id']}/retry", headers=headers).status_code
            == 409
        )
        assert (
            client.post(f"/api/asset-jobs/{ok_gen['job_id']}/cancel", headers=headers).status_code
            == 409
        )

        # Unknown / cross-owner provider_config_id -> 409 media_provider_unavailable.
        bad_provider = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={
                "kind": "image",
                "prompt": "no provider",
                "provider_config_id": str(uuid.uuid4()),
            },
        )
        assert bad_provider.status_code == 409
        assert bad_provider.json()["error"]["code"] == "media_provider_unavailable"

        # Disabling the system default media provider makes generation unavailable.
        execute(
            provider_configured,
            "UPDATE provider_configs SET enabled = false WHERE kind = 'media' AND scope = 'system'",
        )
        disabled = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "image", "prompt": "disabled"},
        )
        assert disabled.status_code == 409
        assert disabled.json()["error"]["code"] == "media_provider_unavailable"

        validation = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "audio", "prompt": "bad kind"},
        )
        assert validation.status_code == 422
        long_prompt = client.post(
            f"/api/projects/{pid}/assets/generate",
            headers=headers,
            json={"kind": "image", "prompt": "x" * 4001},
        )
        assert long_prompt.status_code == 422


def test_asset_list_filters_pagination_and_binary_not_in_postgres(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        ids = []
        for index in range(3):
            resp = upload(client, headers, pid, name=f"p{index}.png", data=make_png(16 + index, 16))
            assert resp.status_code == 202
            assert process_asset_job(resp.json()["job_id"]) == "succeeded"
            ids.append(resp.json()["asset"]["id"])
        page_one = client.get(f"/api/projects/{pid}/assets?limit=2", headers=headers).json()
        assert [item["id"] for item in page_one["items"]] == [ids[2], ids[1]]
        assert page_one["next_cursor"]
        page_two = client.get(
            f"/api/projects/{pid}/assets?limit=2&cursor={page_one['next_cursor']}",
            headers=headers,
        ).json()
        assert [item["id"] for item in page_two["items"]] == [ids[0]]
        assert page_two["next_cursor"] is None
        assert (
            client.get(f"/api/projects/{pid}/assets?kind=bogus", headers=headers).status_code == 422
        )

        # Image bytes/base64 never stored in assets rows; no binary/bytea columns.
        raw = make_png(31, 29)
        resp = upload(client, headers, pid, data=raw)
        assert process_asset_job(resp.json()["job_id"]) == "succeeded"
        first_asset_id = resp.json()["asset"]["id"]
        row = query(
            provider_configured,
            "SELECT row_to_json(a)::text FROM assets a WHERE id = %s",
            (first_asset_id,),
        )[0][0]
        assert base64.b64encode(raw).decode()[:32] not in row
        assert raw[:40].hex() not in row.lower()
        bytea_cols = query(
            provider_configured,
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'assets' AND data_type = 'bytea'",
        )[0][0]
        assert bytea_cols == 0
        meta = json.loads(
            query(
                provider_configured,
                "SELECT meta::text FROM assets WHERE id = %s",
                (first_asset_id,),
            )[0][0]
        )
        assert "content" not in meta
        assert "storage_key" not in meta


def test_upload_media_whitelist_video_audio_and_unsupported(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = setup_project(client, monkeypatch)
        pid = project["id"]
        mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"mock-video" * 8
        video = upload(client, headers, pid, name="clip.mp4", data=mp4, mime="video/mp4")
        assert video.status_code == 202, video.text
        assert video.json()["asset"]["kind"] == "video"
        assert process_asset_job(video.json()["job_id"]) == "succeeded"
        video_detail = client.get(
            f"/api/assets/{video.json()['asset']['id']}", headers=headers
        ).json()
        assert video_detail["status"] == "ready"
        assert video_detail["mime"] == "video/mp4"
        assert video_detail["thumbnail_url"] == f"/api/assets/{video_detail['id']}/thumbnail"
        missing_poster = client.get(f"/api/assets/{video_detail['id']}/thumbnail", headers=headers)
        assert missing_poster.status_code == 404
        assert missing_poster.json()["error"]["code"] == "thumbnail_not_available"
        content = client.get(f"/api/assets/{video_detail['id']}/content", headers=headers)
        assert content.status_code == 200
        assert content.content == mp4
        assert content.headers["content-type"].startswith("video/mp4")

        wav = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + b"\x00" * 16
        audio = upload(client, headers, pid, name="sound.wav", data=wav, mime="audio/wav")
        assert audio.status_code == 202, audio.text
        assert audio.json()["asset"]["kind"] == "audio"
        assert process_asset_job(audio.json()["job_id"]) == "succeeded"
        audio_detail = client.get(
            f"/api/assets/{audio.json()['asset']['id']}", headers=headers
        ).json()
        assert audio_detail["status"] == "ready"
        assert audio_detail["thumbnail_url"] is None

        mp3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 16
        audio_mp3 = upload(client, headers, pid, name="sound.mp3", data=mp3, mime="audio/mpeg")
        assert audio_mp3.status_code == 202
        assert process_asset_job(audio_mp3.json()["job_id"]) == "succeeded"

        pdf = upload(client, headers, pid, name="doc.pdf", data=b"%PDF-1.4", mime="application/pdf")
        assert pdf.status_code == 415
        assert pdf.json()["error"]["code"] == "unsupported_media_type"
