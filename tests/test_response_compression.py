from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import reset_settings_cache
from app.main import create_app


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        "<!doctype html><title>compression</title><div id='root'></div>",
        encoding="utf-8",
    )
    return root


def _make_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path) -> FastAPI:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:1/unused")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist))
    reset_settings_cache()
    return create_app()


def test_large_json_response_is_gzip_compressed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        compressed = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
        assert compressed.status_code == 200
        assert compressed.headers["content-encoding"] == "gzip"
        assert "accept-encoding" in compressed.headers["vary"].lower()
        assert int(compressed.headers["content-length"]) < len(compressed.content)
        assert isinstance(compressed.json()["paths"], dict)

        plain = client.get("/openapi.json", headers={"Accept-Encoding": "identity"})
        assert plain.status_code == 200
        assert "content-encoding" not in plain.headers
        assert plain.json() == compressed.json()


def test_static_assets_gzip_cache_validation_and_range(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    big_body = "console.log('big-asset');" * 200
    (dist / "assets" / "big.js").write_text(big_body, encoding="utf-8")
    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        gz = client.get("/assets/big.js", headers={"Accept-Encoding": "gzip"})
        assert gz.status_code == 200
        assert gz.headers["content-encoding"] == "gzip"
        assert gz.headers["vary"] == "Accept-Encoding"
        assert gz.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert int(gz.headers["content-length"]) < len(big_body.encode())
        assert gz.text == big_body

        raw = client.get("/assets/big.js", headers={"Accept-Encoding": "identity"})
        assert raw.status_code == 200
        assert "content-encoding" not in raw.headers
        assert raw.text == big_body
        assert raw.headers["etag"]
        assert raw.headers["last-modified"]

        cached = client.get(
            "/assets/big.js",
            headers={
                "Accept-Encoding": "identity",
                "If-None-Match": raw.headers["etag"],
            },
        )
        assert cached.status_code == 304
        assert cached.content == b""

        ranged = client.get(
            "/assets/big.js",
            headers={"Accept-Encoding": "identity", "Range": "bytes=0-9"},
        )
        assert ranged.status_code == 206
        assert ranged.text == big_body[:10]
