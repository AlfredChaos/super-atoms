"""W3-01 security acceptance: sandbox boundary and asset upload defenses.

Sandbox proof is static/config-level (no live cluster in unit tests): manifests
must not mount DB/secrets, NetworkPolicy must deny all egress and allow only
worker -> sandbox:8080, the runtime image is non-root/offline, and sandbox code
reads only non-secret env vars. Upload proof exercises the real HTTP API:
MIME whitelist, SVG/HTML/JS rejection, 26MB > 25MB rejection, path traversal,
image re-encode + EXIF stripping, and X-Content-Type-Options: nosniff.
"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from support import query

from app.domain.assets import (
    DEFAULT_MAX_BYTES,
    AssetStoreError,
    LocalDirAssetStore,
    max_asset_bytes,
)
from app.main import create_app
from app.worker.asset_jobs import process_asset_job
from app.worker.sandbox import build_payload

ROOT = Path(__file__).resolve().parents[1]
SANDBOX_DIR = ROOT / "builder_sandbox"
DEPLOY_DIR = ROOT / "deploy" / "k8s"


def _make_png(width: int = 8, height: int = 8) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (200, 80, 20)).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif(secret: str = "w3-secret-gps-location") -> bytes:
    img = Image.new("RGB", (48, 32), (10, 120, 220))
    exif = Image.Exif()
    exif[0x010E] = secret
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def _setup_project(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict, dict[str, str]]:
    monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda **kwargs: None)
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    response = client.post("/api/projects", headers=headers, json={"name": "W3 上传安全"})
    assert response.status_code == 201, response.text
    return response.json(), headers


def _upload(
    client: TestClient,
    headers: dict[str, str],
    project_id: str,
    *,
    name: str = "photo.png",
    data: bytes | None = None,
    mime: str = "image/png",
):
    payload = data if data is not None else _make_png()
    return client.post(
        f"/api/projects/{project_id}/assets",
        headers=headers,
        files={"file": (name, payload, mime)},
    )


def test_sandbox_has_no_db_secrets_or_egress_in_manifests() -> None:
    sandbox_docs = [
        doc for doc in yaml.safe_load_all((DEPLOY_DIR / "sandbox.yaml").read_text())
        if doc
    ]
    deployment = next(doc for doc in sandbox_docs if doc["kind"] == "Deployment")
    service = next(doc for doc in sandbox_docs if doc["kind"] == "Service")
    pod_spec = deployment["spec"]["template"]["spec"]
    container = pod_spec["containers"][0]

    # Only ephemeral emptyDir volumes (tmp + npm cache) may reach the sandbox;
    # no Secret/ConfigMap/hostPath/PVC mounts and no business env vars.
    assert "envFrom" not in container
    volumes = pod_spec.get("volumes", [])
    assert {volume["name"] for volume in volumes} <= {"tmp", "npm-cache"}
    for volume in volumes:
        assert set(volume) <= {"name", "emptyDir"}, volume
        assert isinstance(volume["emptyDir"], dict)
    assert {mount["name"] for mount in container.get("volumeMounts", [])} <= {
        "tmp",
        "npm-cache",
    }
    for init in pod_spec.get("initContainers", []):
        assert "envFrom" not in init
        assert init.get("env", []) == []
        assert {mount["name"] for mount in init.get("volumeMounts", [])} <= {
            "npm-cache"
        }
        assert init["securityContext"]["allowPrivilegeEscalation"] is False
    env_items = container.get("env", [])
    assert {item["name"] for item in env_items} <= {
        "PORT",
        "NODE_ENV",
        "SANDBOX_NPM_CACHE",
        "SANDBOX_TMP_ROOT",
        "SANDBOX_MAX_CONCURRENCY",
    }
    for item in env_items:
        assert "value" in item
        assert "valueFrom" not in item
        assert "secretKeyRef" not in item
        assert "configMapKeyRef" not in item
    raw_sandbox_text = (DEPLOY_DIR / "sandbox.yaml").read_text()
    for forbidden in (
        "DATABASE_URL",
        "secretRef",
        "secretKeyRef",
        "configMapRef",
        "SA_OWNER",
        "SYSTEM_LLM",
        "COMPOSIO",
        "WEBHOOK_SECRET",
        "API_KEY",
    ):
        assert forbidden not in raw_sandbox_text, forbidden

    security = container["securityContext"]
    assert security["runAsNonRoot"] is True
    assert security["allowPrivilegeEscalation"] is False
    assert security["capabilities"]["drop"] == ["ALL"]
    assert service["spec"]["type"] == "ClusterIP"

    # NetworkPolicy: default-deny ingress+egress; only worker -> 8080 ingress.
    policies = [
        doc for doc in yaml.safe_load_all(
            (DEPLOY_DIR / "networkpolicy.yaml").read_text()
        )
        if doc
    ]
    deny_all = next(
        doc for doc in policies if doc["metadata"]["name"] == "builder-sandbox-deny-all"
    )
    assert set(deny_all["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert deny_all["spec"]["ingress"] == []
    assert deny_all["spec"]["egress"] == []

    allow_worker = next(
        doc for doc in policies if doc["metadata"]["name"] == "builder-sandbox-allow-worker"
    )
    assert allow_worker["spec"]["policyTypes"] == ["Ingress"]
    assert "egress" not in allow_worker["spec"]
    rule = allow_worker["spec"]["ingress"][0]
    peer = rule["from"][0]["podSelector"]["matchLabels"]
    assert peer["app.kubernetes.io/part-of"] == "super-atoms"
    assert peer["app.kubernetes.io/component"] == "worker"
    assert rule["ports"] == [{"protocol": "TCP", "port": 8080}]

    # Ingress exposes only the dashboard + single-level wildcard app domains.
    ingress = yaml.safe_load((DEPLOY_DIR / "ingress.yaml").read_text())
    hosts = [rule["host"] for rule in ingress["spec"]["rules"]]
    assert hosts == ["super-atoms.alfred-develop.online", "*.alfred-develop.online"]
    assert not any("sandbox" in host for host in hosts)


def test_sandbox_runtime_image_and_source_have_no_secret_env() -> None:
    dockerfile = (SANDBOX_DIR / "Dockerfile").read_text()
    assert "USER 10001:10001" in dockerfile
    runtime_part = dockerfile.split("AS runtime", 1)[1]
    env_names = set()
    for line in runtime_part.splitlines():
        if line.startswith("ENV "):
            for token in line[4:].split():
                if "=" in token:
                    env_names.add(token.split("=", 1)[0])
    assert env_names <= {
        "PLAYWRIGHT_BROWSERS_PATH",
        "NODE_ENV",
        "PORT",
        "SANDBOX_HOST",
        "SANDBOX_NPM_CACHE",
        "SANDBOX_TMP_ROOT",
        "TMPDIR",
        "LANG",
    }
    for forbidden in (
        "DATABASE_URL",
        "SYSTEM_LLM",
        "COMPOSIO",
        "SA_OWNER",
        "SECRET",
        "API_KEY",
    ):
        assert forbidden not in runtime_part, forbidden

    # All env vars read by runtime JS are allow-listed non-secret sandbox knobs.
    env_reads: set[str] = set()
    forbidden_source_tokens = (
        "DATABASE_URL",
        "SA_OWNER",
        "SYSTEM_LLM",
        "COMPOSIO",
        "WEBHOOK_SECRET",
        "OWNER_TOKEN",
    )
    for path in sorted((SANDBOX_DIR / "lib").glob("*.js")):
        source = path.read_text()
        env_reads.update(re.findall(r"process\.env\.([A-Z0-9_]+)", source))
        for token in forbidden_source_tokens:
            assert token not in source, (path.name, token)
    assert env_reads <= {
        "CHROMIUM_EXECUTABLE_PATH",
        "PATH",
        "PLAYWRIGHT_BROWSERS_PATH",
        "PORT",
        "SANDBOX_CHROMIUM_PATH",
        "SANDBOX_HOST",
        "SANDBOX_MAX_BODY_BYTES",
        "SANDBOX_MAX_CONCURRENCY",
        "SANDBOX_NPM_BIN",
        "SANDBOX_NPM_CACHE",
        "SANDBOX_TMP_ROOT",
    }

    # Worker -> sandbox request payload contains only version files/assets/limits/profile,
    # never environment secrets or DB credentials.
    version = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        files={"src/App.tsx": "export default function App() { return null }\n"},
        entry_file="index.html",
    )
    payload = build_payload(
        version=version,
        build_id="00000000-0000-0000-0000-000000000002",
        request_id="bvr_w3",
        assets=[],
    )
    assert set(payload) == {
        "request_id",
        "version_id",
        "build_id",
        "profile_id",
        "entry_file",
        "files",
        "assets",
        "limits",
        "options",
    }
    assert payload["profile_id"] == "l1-react-vite-ts"
    rendered = repr(payload)
    for forbidden in ("DATABASE_URL", "API_KEY", "SECRET", "SA_OWNER", "sk-"):
        assert forbidden not in rendered


def test_upload_rejects_svg_html_js_and_26mb_payload(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ASSET_MAX_BYTES", raising=False)
    assert DEFAULT_MAX_BYTES == 25 * 1024 * 1024
    assert max_asset_bytes() == DEFAULT_MAX_BYTES
    with TestClient(create_app()) as client:
        project, headers = _setup_project(client, monkeypatch)
        pid = project["id"]

        rejections = [
            (
                "evil.svg",
                b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
                "image/svg+xml",
            ),
            (
                "evil.html",
                b"<!doctype html><html><body><script>alert(1)</script></body></html>",
                "text/html",
            ),
            (
                "evil.xhtml",
                b"<html><script>alert(1)</script></html>",
                "application/xhtml+xml",
            ),
            ("evil.js", b"function x(){alert(1)}", "application/javascript"),
            ("evil2.js", b"alert(1)", "text/javascript"),
            ("svg-as-png.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/png"),
            ("html-as-txt.txt", b"<html><script>alert(1)</script></html>", "text/plain"),
            ("script-as-txt.txt", b"<script>alert(1)</script>", "text/plain"),
            ("php.php", b"<?php echo 1; ?>", "application/x-httpd-php"),
            ("fake.png", b"GIF89a-not-a-png", "image/png"),
        ]
        for name, payload, mime in rejections:
            response = _upload(
                client, headers, pid, name=name, data=payload, mime=mime
            )
            assert response.status_code == 415, (name, response.text)
            assert response.json()["error"]["code"] == "unsupported_media_type"

        # 26MB exceeds the default 25MB cap and is rejected with 413.
        oversized = b"x" * (26 * 1024 * 1024)
        too_big = _upload(
            client, headers, pid, name="huge.txt", data=oversized, mime="text/plain"
        )
        assert too_big.status_code == 413, too_big.text
        assert too_big.json()["error"]["code"] == "file_too_large"
        assert (
            query(
                provider_configured,
                "SELECT count(*) FROM assets WHERE project_id = %s",
                (pid,),
            )[0][0]
            == 0
        )


def test_upload_path_traversal_is_sanitized_and_confined(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers = _setup_project(client, monkeypatch)
        pid = project["id"]
        data_dir = Path(os.environ["DATA_DIR"])

        for raw_name, expected_name in (
            ("../../escape.png", "escape.png"),
            ("..\\..\\escape2.png", "escape2.png"),
            ("/etc/passwd/escape3.png", "escape3.png"),
            ("..", "upload.png"),
        ):
            response = _upload(
                client, headers, pid, name=raw_name, data=_make_png()
            )
            assert response.status_code == 202, (raw_name, response.text)
            asset = response.json()["asset"]
            assert asset["original_filename"] == expected_name, (raw_name, asset)
            assert ".." not in asset["original_filename"]
            assert "/" not in asset["original_filename"]
            assert "\\" not in asset["original_filename"]
            stored = (
                data_dir / "assets" / pid / asset["id"] / "upload.png"
            )
            assert stored.is_file()
            row = query(
                provider_configured,
                "SELECT storage_key FROM assets WHERE id = %s",
                (asset["id"],),
            )[0][0]
            assert row == f"assets/{pid}/{asset['id']}/upload.png"

        assert not (data_dir / "escape.png").exists()
        assert not (data_dir / "escape2.png").exists()
        assert not (data_dir / "assets" / "escape.png").exists()
        assert not (data_dir / "assets" / "escape2.png").exists()

        # AssetStore itself rejects traversal segments, control chars, symlinks.
        store = LocalDirAssetStore(data_dir, max_bytes=1024)
        for bad in ("..", ".hidden", "../x.png", "a%2e%2e.png", "sub/x.png"):
            with pytest.raises(AssetStoreError):
                store.put(
                    pid, "asset-x", bad, _make_png(), "image/png", validate_mime=False
                )
        outside = data_dir / "outside"
        outside.mkdir(parents=True, exist_ok=True)
        link_parent = data_dir / "assets" / "link-proj"
        link_parent.mkdir(parents=True, exist_ok=True)
        (link_parent / "asset-x").symlink_to(outside, target_is_directory=True)
        with pytest.raises(AssetStoreError):
            store.put(
                "link-proj",
                "asset-x",
                "x.png",
                _make_png(),
                "image/png",
                validate_mime=False,
            )


def test_upload_image_reencoded_exif_stripped_and_nosniff(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        project, headers = _setup_project(client, monkeypatch)
        pid = project["id"]
        secret = "w3-secret-gps-location"
        jpeg = _make_jpeg_with_exif(secret)
        assert secret.encode("utf-8") in jpeg

        response = _upload(
            client, headers, pid, name="camera.jpg", data=jpeg, mime="image/jpeg"
        )
        assert response.status_code == 202, response.text
        asset = response.json()["asset"]
        assert process_asset_job(response.json()["job_id"]) == "succeeded"

        detail = client.get(f"/api/assets/{asset['id']}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["status"] == "ready"
        assert detail.json()["width"] == 48 and detail.json()["height"] == 32
        assert secret not in detail.text

        content = client.get(f"/api/assets/{asset['id']}/content", headers=headers)
        assert content.status_code == 200
        assert content.headers["content-type"].startswith("image/jpeg")
        assert content.headers["x-content-type-options"] == "nosniff"
        assert content.headers["cache-control"].startswith("private")
        assert content.headers["etag"]
        assert content.content != jpeg
        assert secret.encode("utf-8") not in content.content
        with Image.open(io.BytesIO(content.content)) as img:
            assert img.size == (48, 32)
            assert len(img.getexif()) == 0

        thumb = client.get(
            f"/api/assets/{asset['id']}/thumbnail", headers=headers
        )
        assert thumb.status_code == 200
        assert thumb.headers["x-content-type-options"] == "nosniff"
        assert thumb.headers["content-type"].startswith("image/")
        assert secret.encode("utf-8") not in thumb.content

        download = client.get(
            f"/api/assets/{asset['id']}/content?download=true", headers=headers
        )
        assert download.status_code == 200
        assert download.headers["content-disposition"].startswith("attachment;")
        assert download.headers["x-content-type-options"] == "nosniff"
        assert secret not in download.headers["content-disposition"]
