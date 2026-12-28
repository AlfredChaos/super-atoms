"""Shared helpers for S1-06 preview/publish/host/atomsdb tests."""

from __future__ import annotations

import base64
import json
from typing import Any

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

APP_DOMAIN = "alfred-develop.online"
INDEX_SENTINEL = "ATOMS_APP_INDEX_SENTINEL"
ASSET_SENTINEL = "console.log('s1-06-asset');"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRs1-06"


def app_host(label: str) -> dict[str, str]:
    return {"Host": f"{label}.{APP_DOMAIN}"}


def default_dist_files(*, title: str = INDEX_SENTINEL) -> list[dict[str, str]]:
    index_html = (
        f"<!doctype html><html><head><title>{title}</title>"
        "<script src='/sdk.js'></script>"
        "<script type='module' src='/assets/app-abc123.js'></script>"
        "</head><body><div id='root'>" + title + "</div></body></html>"
    )
    return [
        {"path": "index.html", "encoding": "utf8", "content": index_html},
        {
            "path": "assets/app-abc123.js",
            "encoding": "utf8",
            "content": ASSET_SENTINEL,
        },
        {
            "path": "assets/logo.png",
            "encoding": "base64",
            "content": base64.b64encode(PNG_BYTES).decode("ascii"),
        },
    ]


def dist_total_bytes(files: list[dict[str, str]]) -> int:
    total = 0
    for item in files:
        if item["encoding"] == "utf8":
            total += len(item["content"].encode("utf-8"))
        else:
            try:
                total += len(base64.b64decode(item["content"]))
            except Exception:
                total += len(item["content"])
    return total


def bootstrap_project(
    client: TestClient, name: str = "S1-06 测试项目"
) -> tuple[dict, dict[str, str], str]:
    _, cookie_pair = bootstrap_cookie(client)
    headers = owner_headers(cookie_pair)
    response = client.post("/api/projects", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json(), headers, cookie_pair


def insert_version(
    db_url: str,
    project_id: str,
    *,
    number: int = 1,
    status: str = "verified",
    pages: Any = None,
    preview_slug: str | None = None,
    preview_enabled: bool = True,
    branch: str = "main",
    summary: str = "版本",
    files: dict[str, str] | None = None,
) -> str:
    pages_json = json.dumps(pages if pages is not None else [{"path": "/"}])
    files_json = json.dumps(files or {})
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, summary, files, "
        "pages, preview_slug, preview_enabled, verified_at) "
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, "
        "CASE WHEN %s = 'verified' THEN now() ELSE NULL END) RETURNING id::text",
        (
            project_id,
            number,
            status,
            branch,
            summary,
            files_json,
            pages_json,
            preview_slug,
            preview_enabled,
            status,
        ),
    )[0][0]


def insert_artifact(
    db_url: str,
    project_id: str,
    version_id: str,
    files: list[dict[str, Any]] | None = None,
) -> str:
    active = files if files is not None else default_dist_files()
    return query(
        db_url,
        "INSERT INTO artifacts(project_id, version_id, files, total_bytes, file_count) "
        "VALUES (%s, %s, %s::jsonb, %s, %s) RETURNING id::text",
        (
            project_id,
            version_id,
            json.dumps(active),
            dist_total_bytes(active),
            len(active),
        ),
    )[0][0]


def events_of(db_url: str, project_id: str, event_type: str | None = None) -> list[dict]:
    if event_type is None:
        rows = query(
            db_url,
            "SELECT type, payload FROM project_events WHERE project_id = %s "
            "ORDER BY seq ASC",
            (project_id,),
        )
    else:
        rows = query(
            db_url,
            "SELECT type, payload FROM project_events WHERE project_id = %s "
            "AND type = %s ORDER BY seq ASC",
            (project_id, event_type),
        )
    return [{"type": row[0], "payload": row[1]} for row in rows]


def create_preview_host(
    client: TestClient,
    headers: dict[str, str],
    db_url: str,
    project_id: str,
    *,
    version_id: str | None = None,
    files: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Ensure a verified version with dist exists, enable preview; return (slug, host)."""
    version_id = version_id or insert_version(db_url, project_id, number=1)
    insert_artifact(db_url, project_id, version_id, files)
    response = client.post(
        f"/api/projects/{project_id}/versions/{version_id}/preview-link",
        headers=headers,
        json={"rotate": False},
    )
    assert response.status_code == 200, response.text
    slug = response.json()["preview_slug"]
    return f"pv-{slug}", f"pv-{slug}.{APP_DOMAIN}"


def publish_app(
    client: TestClient,
    headers: dict[str, str],
    db_url: str,
    project_id: str,
    *,
    slug: str,
    version_id: str | None = None,
    files: list[dict[str, Any]] | None = None,
) -> str:
    version_id = version_id or insert_version(db_url, project_id, number=1)
    insert_artifact(db_url, project_id, version_id, files)
    response = client.post(
        f"/api/projects/{project_id}/publish",
        headers=headers,
        json={"version_id": version_id, "slug": slug, "entry_route": "/"},
    )
    assert response.status_code == 200, response.text
    return version_id
