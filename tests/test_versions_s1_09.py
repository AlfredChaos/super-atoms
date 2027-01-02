"""S1-09 version read/list/tree/files/diff/restore API tests (docs/api/05)."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from api_helpers import owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation
from s1_06_helpers import (
    APP_DOMAIN,
    bootstrap_project,
    default_dist_files,
    dist_total_bytes,
    events_of,
    insert_artifact,
)
from support import execute, query

from app.main import create_app

SUMMARY_KEYS = {
    "id",
    "project_id",
    "number",
    "status",
    "branch",
    "parent_version_id",
    "restored_from_version_id",
    "source_type",
    "source_id",
    "ticket_id",
    "conversation_id",
    "summary",
    "entry_file",
    "pages",
    "eval_score",
    "preview_slug",
    "preview_url",
    "preview_enabled",
    "preview_expires_at",
    "pinned",
    "created_at",
    "verified_at",
}


def insert_version(
    db_url: str,
    project_id: str,
    *,
    number: int = 1,
    status: str = "verified",
    branch: str = "main",
    parent_version_id: str | None = None,
    restored_from_version_id: str | None = None,
    source_type: str = "chat",
    source_id: str | None = None,
    conversation_id: str | None = None,
    summary: str = "版本",
    files: dict[str, Any] | None = None,
    entry_file: str = "index.html",
    pages: Any = None,
    eval_score: str | None = None,
    eval_detail: Any = None,
    preview_slug: str | None = None,
    preview_enabled: bool = True,
    created_at: datetime | None = None,
) -> str:
    created = created_at or datetime.now(UTC)
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, parent_version_id, "
        "restored_from_version_id, source_type, source_id, conversation_id, summary, "
        "files, entry_file, pages, eval_score, eval_detail, preview_slug, preview_enabled, "
        "verified_at, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, "
        "%s::jsonb, %s, %s, CASE WHEN %s = 'verified' THEN %s ELSE NULL END, %s, %s) "
        "RETURNING id::text",
        (
            project_id,
            number,
            status,
            branch,
            parent_version_id,
            restored_from_version_id,
            source_type,
            source_id,
            conversation_id,
            summary,
            json.dumps(files if files is not None else {}),
            entry_file,
            json.dumps(pages if pages is not None else [{"path": "/"}]),
            eval_score,
            None if eval_detail is None else json.dumps(eval_detail),
            preview_slug,
            preview_enabled,
            status,
            created,
            created,
            created,
        ),
    )[0][0]


def insert_build(
    db_url: str,
    project_id: str,
    version_id: str,
    *,
    status: str = "passed",
    duration_ms: int | None = 100,
    error: Any = None,
    created_at: datetime | None = None,
) -> str:
    created = created_at or datetime.now(UTC)
    return query(
        db_url,
        "INSERT INTO builds(project_id, version_id, status, duration_ms, error, created_at) "
        "VALUES (%s, %s, %s, %s, %s::jsonb, %s) RETURNING id::text",
        (
            project_id,
            version_id,
            status,
            duration_ms,
            None if error is None else json.dumps(error),
            created,
        ),
    )[0][0]


def insert_many_versions(
    db_url: str, project_id: str, *, count: int, prefix: str = "批量版本"
) -> None:
    execute(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, summary, files, pages, "
        "verified_at) "
        "SELECT %s, gs, 'verified', 'main', %s || ' ' || gs, '{}'::jsonb, "
        "'[{\"path\": \"/\"}]'::jsonb, now() FROM generate_series(1, %s) AS gs",
        (project_id, prefix, count),
    )


def _count_versions(db_url: str, project_id: str) -> int:
    return int(
        query(
            db_url,
            "SELECT count(*) FROM versions WHERE project_id = %s",
            (project_id,),
        )[0][0]
    )


def _set_project_pointers(
    db_url: str,
    project_id: str,
    *,
    head: str | None = None,
    published: str | None = None,
    slug: str | None = None,
) -> None:
    if slug is None:
        execute(
            db_url,
            "UPDATE projects SET head_version_id = %s, published_version_id = %s "
            "WHERE id = %s",
            (head, published, project_id),
        )
        return
    execute(
        db_url,
        "UPDATE projects SET head_version_id = %s, published_version_id = %s, "
        "slug = %s WHERE id = %s",
        (head, published, slug, project_id),
    )


def _new_owner_headers() -> dict[str, str]:
    with TestClient(create_app()) as other_client:
        _, cookie_pair = bootstrap_owner_cookie(other_client)
    return owner_headers(cookie_pair)


def bootstrap_owner_cookie(client: TestClient) -> tuple[dict, str]:
    response = client.post("/api/session/bootstrap")
    assert response.status_code == 200, response.text
    set_cookie = response.headers.get("set-cookie", "")
    pair = set_cookie.split(";", 1)[0]
    assert pair.startswith("sa_owner=")
    return response.json(), pair


# --------------------------------------------------------------------------- #
# List
# --------------------------------------------------------------------------- #
def test_list_versions_ordering_and_summary_shape(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        empty = client.get(f"/api/projects/{project_id}/versions", headers=headers)
        assert empty.status_code == 200, empty.text
        assert empty.json() == {"items": [], "next_cursor": None}

        v1 = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="draft",
            summary="草稿",
        )
        preview_slug = "a1b2c3d4e5f6a7b8"
        v2 = insert_version(
            provider_configured,
            project_id,
            number=2,
            status="verified",
            summary="第二版",
            preview_slug=preview_slug,
        )
        v3 = insert_version(
            provider_configured,
            project_id,
            number=3,
            status="verified",
            branch="feat/x",
            summary="第三版",
            preview_slug="deadbeefcafebabe",
            preview_enabled=False,
        )

        response = client.get(f"/api/projects/{project_id}/versions", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["next_cursor"] is None
        assert [item["number"] for item in body["items"]] == [3, 2, 1]
        assert [item["id"] for item in body["items"]] == [v3, v2, v1]
        by_id = {item["id"]: item for item in body["items"]}
        assert set(by_id[v2]) == SUMMARY_KEYS
        assert by_id[v2]["preview_url"] == f"https://pv-{preview_slug}.{APP_DOMAIN}"
        assert by_id[v2]["preview_enabled"] is True
        assert by_id[v2]["preview_slug"] == preview_slug
        assert by_id[v1]["preview_url"] is None
        assert by_id[v3]["preview_url"] is None
        assert by_id[v3]["preview_enabled"] is False
        assert by_id[v2]["project_id"] == project_id
        assert by_id[v2]["pages"] == [{"path": "/"}]
        assert by_id[v2]["source_type"] == "chat"


def test_list_versions_status_and_branch_filters(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        insert_version(provider_configured, project_id, number=1, status="draft")
        insert_version(provider_configured, project_id, number=2, status="verified")
        insert_version(
            provider_configured,
            project_id,
            number=3,
            status="verified",
            branch="feat/booking-form",
        )
        insert_version(
            provider_configured,
            project_id,
            number=4,
            status="failed",
            branch="feat/booking-form",
        )

        verified = client.get(
            f"/api/projects/{project_id}/versions?status=verified", headers=headers
        )
        assert verified.status_code == 200
        assert [item["number"] for item in verified.json()["items"]] == [3, 2]

        branch = client.get(
            f"/api/projects/{project_id}/versions?branch=feat/booking-form",
            headers=headers,
        )
        assert branch.status_code == 200
        assert [item["number"] for item in branch.json()["items"]] == [4, 3]

        combined = client.get(
            f"/api/projects/{project_id}/versions?status=verified&branch=feat/booking-form",
            headers=headers,
        )
        assert combined.status_code == 200
        assert [item["number"] for item in combined.json()["items"]] == [3]

        none_match = client.get(
            f"/api/projects/{project_id}/versions?status=draft&branch=feat/booking-form",
            headers=headers,
        )
        assert none_match.status_code == 200
        assert none_match.json() == {"items": [], "next_cursor": None}


def test_list_versions_owner_isolation_and_errors(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        insert_version(provider_configured, project_id, number=1)

        invalid_status = client.get(
            f"/api/projects/{project_id}/versions?status=bogus", headers=headers
        )
        assert invalid_status.status_code == 422
        assert invalid_status.json()["error"]["code"] == "validation_error"

        missing = client.get(
            "/api/projects/00000000-0000-0000-0000-000000000000/versions",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "project_not_found"

        malformed = client.get(
            "/api/projects/not-a-uuid/versions", headers=headers
        )
        assert malformed.status_code == 404
        assert malformed.json()["error"]["code"] == "project_not_found"

        other_headers = _new_owner_headers()
        forbidden = client.get(
            f"/api/projects/{project_id}/versions", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "project_not_found"

        unauthenticated = client.get(
            f"/api/projects/{project_id}/versions",
            headers={"Origin": "http://testserver"},
        )
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"


def test_list_versions_cursor_pagination_no_duplicates(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        for number in range(1, 6):
            insert_version(provider_configured, project_id, number=number)

        seen: list[int] = []
        cursor: str | None = None
        pages: list[list[int]] = []
        while True:
            url = f"/api/projects/{project_id}/versions?limit=2"
            if cursor:
                url += f"&cursor={cursor}"
            response = client.get(url, headers=headers)
            assert response.status_code == 200, response.text
            body = response.json()
            numbers = [item["number"] for item in body["items"]]
            pages.append(numbers)
            seen.extend(numbers)
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert pages == [[5, 4], [3, 2], [1]]
        assert seen == [5, 4, 3, 2, 1]


def test_list_versions_default_and_max_limit(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        insert_many_versions(provider_configured, project_id, count=205)

        default_page = client.get(
            f"/api/projects/{project_id}/versions", headers=headers
        )
        assert default_page.status_code == 200
        body = default_page.json()
        assert len(body["items"]) == 50
        assert body["items"][0]["number"] == 205
        assert body["items"][-1]["number"] == 156
        assert body["next_cursor"] is not None

        preview_tab_call = client.get(
            f"/api/projects/{project_id}/versions?limit=200", headers=headers
        )
        assert preview_tab_call.status_code == 200
        preview_body = preview_tab_call.json()
        assert len(preview_body["items"]) == 200
        assert preview_body["items"][0]["number"] == 205
        assert preview_body["items"][-1]["number"] == 6
        assert preview_body["next_cursor"] is not None

        clamped = client.get(
            f"/api/projects/{project_id}/versions?limit=500", headers=headers
        )
        assert clamped.status_code == 200
        clamped_body = clamped.json()
        assert len(clamped_body["items"]) == 200
        assert clamped_body["items"][0]["number"] == 205
        assert clamped_body["items"][-1]["number"] == 6
        assert clamped_body["next_cursor"] is not None

        rest = client.get(
            f"/api/projects/{project_id}/versions?limit=500"
            f"&cursor={clamped_body['next_cursor']}",
            headers=headers,
        )
        assert rest.status_code == 200
        rest_body = rest.json()
        assert [item["number"] for item in rest_body["items"]] == [5, 4, 3, 2, 1]
        assert rest_body["next_cursor"] is None


def test_list_versions_invalid_cursor_and_limit_clamp(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        for number in range(1, 4):
            insert_version(provider_configured, project_id, number=number)

        zero_limit = client.get(
            f"/api/projects/{project_id}/versions?limit=0", headers=headers
        )
        assert zero_limit.status_code == 200
        assert [item["number"] for item in zero_limit.json()["items"]] == [3]
        assert zero_limit.json()["next_cursor"] is not None

        negative_limit = client.get(
            f"/api/projects/{project_id}/versions?limit=-5", headers=headers
        )
        assert negative_limit.status_code == 200
        assert [item["number"] for item in negative_limit.json()["items"]] == [3]

        non_integer = client.get(
            f"/api/projects/{project_id}/versions?limit=abc", headers=headers
        )
        assert non_integer.status_code == 422
        assert non_integer.json()["error"]["code"] == "validation_error"

        bad_b64 = client.get(
            f"/api/projects/{project_id}/versions?cursor=!!!", headers=headers
        )
        assert bad_b64.status_code == 422
        assert bad_b64.json()["error"]["code"] == "validation_error"

        missing_number = base64.urlsafe_b64encode(
            json.dumps({"x": 1}).encode("utf-8")
        ).decode("ascii")
        bad_shape = client.get(
            f"/api/projects/{project_id}/versions?cursor={missing_number}",
            headers=headers,
        )
        assert bad_shape.status_code == 422
        assert bad_shape.json()["error"]["code"] == "validation_error"


# --------------------------------------------------------------------------- #
# Tree
# --------------------------------------------------------------------------- #
def test_version_tree_nodes_edges_and_order(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1, summary="根")
        v2 = insert_version(
            provider_configured,
            project_id,
            number=2,
            parent_version_id=v1,
            summary="第二版",
        )
        v3 = insert_version(
            provider_configured,
            project_id,
            number=3,
            branch="feat/a",
            parent_version_id=v2,
            status="draft",
            summary="第三版",
        )

        response = client.get(
            f"/api/projects/{project_id}/versions/tree", headers=headers
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert [node["number"] for node in body["nodes"]] == [1, 2, 3]
        assert [node["id"] for node in body["nodes"]] == [v1, v2, v3]
        for node in body["nodes"]:
            assert set(node) == {
                "id",
                "number",
                "status",
                "branch",
                "parent_version_id",
                "summary",
                "created_at",
            }
            assert node["created_at"] is not None
        assert body["nodes"][0]["parent_version_id"] is None
        assert body["nodes"][2]["status"] == "draft"
        assert body["edges"] == [
            {"from": v1, "to": v2, "edge_type": "parent"},
            {"from": v2, "to": v3, "edge_type": "parent"},
        ]


def test_version_tree_branch_filter_keeps_parent_edge(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        v2 = insert_version(
            provider_configured,
            project_id,
            number=2,
            branch="feat/a",
            parent_version_id=v1,
        )
        v3 = insert_version(
            provider_configured,
            project_id,
            number=3,
            branch="feat/a",
            parent_version_id=v2,
        )

        response = client.get(
            f"/api/projects/{project_id}/versions/tree?branch=feat/a",
            headers=headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert [node["id"] for node in body["nodes"]] == [v2, v3]
        # Parent v1 is outside the branch filter but its edge is still reported.
        assert body["edges"] == [
            {"from": v1, "to": v2, "edge_type": "parent"},
            {"from": v2, "to": v3, "edge_type": "parent"},
        ]


def test_version_tree_isolation_and_errors(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        own_version_id = insert_version(provider_configured, project_id, number=1)
        other, _other_headers, _ = bootstrap_project(client, name="另一个项目")
        insert_version(provider_configured, other["id"], number=1)

        tree = client.get(
            f"/api/projects/{project_id}/versions/tree", headers=headers
        ).json()
        assert len(tree["nodes"]) == 1
        assert tree["nodes"][0]["id"] == own_version_id

        other_headers = _new_owner_headers()
        forbidden = client.get(
            f"/api/projects/{project_id}/versions/tree", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "project_not_found"

        missing = client.get(
            "/api/projects/00000000-0000-0000-0000-000000000000/versions/tree",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "project_not_found"

        unauthenticated = client.get(
            f"/api/projects/{project_id}/versions/tree",
            headers={"Origin": "http://testserver"},
        )
        assert unauthenticated.status_code == 401


# --------------------------------------------------------------------------- #
# Detail
# --------------------------------------------------------------------------- #
def test_version_detail_artifact_build_eval(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        eval_detail = {
            "verdict": "pass",
            "hard_checks": {"console_errors": 0},
            "checks": [{"item": "布局", "result": "pass", "evidence": "ok"}],
        }
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            files={"a.txt": "hello"},
            eval_score="4/4",
            eval_detail=eval_detail,
        )
        dist_files = default_dist_files()
        insert_artifact(provider_configured, project_id, version_id, dist_files)
        old_build = insert_build(
            provider_configured,
            project_id,
            version_id,
            status="failed",
            duration_ms=50,
            error={"code": "build_failed", "message": "old"},
            created_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        latest_build = insert_build(
            provider_configured,
            project_id,
            version_id,
            status="passed",
            duration_ms=1234,
            error=None,
            created_at=datetime.now(UTC),
        )

        response = client.get(f"/api/versions/{version_id}", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) >= SUMMARY_KEYS
        assert body["file_count"] == len(dist_files)
        assert body["total_bytes"] == dist_total_bytes(dist_files)
        assert body["build"] == {
            "id": latest_build,
            "status": "passed",
            "duration_ms": 1234,
            "error": None,
        }
        assert body["build"]["id"] != old_build
        assert body["eval_detail"] == eval_detail
        assert body["eval_score"] == "4/4"
        assert body["restored_from"] is None


def test_version_detail_build_error_json_preserved(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured, project_id, number=1, status="failed"
        )
        error = {"code": "build_failed", "message": "boom", "exit_code": 1}
        build_id = insert_build(
            provider_configured,
            project_id,
            version_id,
            status="failed",
            duration_ms=250,
            error=error,
        )
        body = client.get(f"/api/versions/{version_id}", headers=headers).json()
        assert body["build"] == {
            "id": build_id,
            "status": "failed",
            "duration_ms": 250,
            "error": error,
        }


def test_version_detail_falls_back_to_files_without_artifact(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        with_files = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="draft",
            files={"a.txt": "héllo", "b.txt": "世界", "ignored": {"x": 1}},
        )
        empty = insert_version(provider_configured, project_id, number=2, status="draft")

        first = client.get(f"/api/versions/{with_files}", headers=headers)
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["file_count"] == 2
        assert first_body["total_bytes"] == len("héllo".encode()) + len("世界".encode())
        assert first_body["build"] is None
        assert first_body["eval_detail"] is None

        second = client.get(f"/api/versions/{empty}", headers=headers).json()
        assert second["file_count"] == 0
        assert second["total_bytes"] == 0
        assert second["build"] is None


def test_version_detail_restored_from_and_no_cross_project_leak(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, summary="源版本"
        )
        restored_id = insert_version(
            provider_configured,
            project_id,
            number=2,
            restored_from_version_id=source_id,
            source_type="restore",
            summary="恢复自 V1",
        )
        other, _other_headers, _ = bootstrap_project(client, name="另一个项目")
        foreign_version = insert_version(provider_configured, other["id"], number=1)
        cross_ref = insert_version(
            provider_configured,
            project_id,
            number=3,
            restored_from_version_id=foreign_version,
            source_type="restore",
        )

        restored = client.get(f"/api/versions/{restored_id}", headers=headers).json()
        assert restored["restored_from_version_id"] == source_id
        assert restored["restored_from"] == {
            "id": source_id,
            "number": 1,
            "status": "verified",
            "summary": "源版本",
        }

        cross = client.get(f"/api/versions/{cross_ref}", headers=headers).json()
        assert cross["restored_from_version_id"] == foreign_version
        assert cross["restored_from"] is None


def test_version_detail_errors_and_owner_isolation(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)

        missing = client.get(
            "/api/versions/00000000-0000-0000-0000-000000000000", headers=headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "version_not_found"

        malformed = client.get("/api/versions/not-a-uuid", headers=headers)
        assert malformed.status_code == 404
        assert malformed.json()["error"]["code"] == "version_not_found"

        other_headers = _new_owner_headers()
        forbidden = client.get(f"/api/versions/{version_id}", headers=other_headers)
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "version_not_found"

        unauthenticated = client.get(
            f"/api/versions/{version_id}", headers={"Origin": "http://testserver"}
        )
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def test_version_files_list_sorted_sha_bytes_and_skips_non_strings(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        files = {
            "src/App.tsx": "export default 1;\n",
            "index.html": "<html>你好</html>",
            "logo.png": {"encoding": "base64", "content": "AAAA"},
        }
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="draft",
            files=files,
        )
        response = client.get(f"/api/versions/{version_id}/files", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["version_id"] == version_id
        assert [item["path"] for item in body["items"]] == ["index.html", "src/App.tsx"]
        assert body["file_count"] == 2
        index_bytes = files["index.html"].encode("utf-8")
        app_bytes = files["src/App.tsx"].encode("utf-8")
        assert body["total_bytes"] == len(index_bytes) + len(app_bytes)
        assert body["items"][0] == {
            "path": "index.html",
            "bytes": len(index_bytes),
            "sha256": hashlib.sha256(index_bytes).hexdigest(),
        }
        assert body["items"][1]["sha256"] == hashlib.sha256(app_bytes).hexdigest()


def test_version_files_list_errors(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)

        missing = client.get(
            "/api/versions/00000000-0000-0000-0000-000000000000/files",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "version_not_found"

        other_headers = _new_owner_headers()
        forbidden = client.get(
            f"/api/versions/{version_id}/files", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "version_not_found"

        unauthenticated = client.get(
            f"/api/versions/{version_id}/files",
            headers={"Origin": "http://testserver"},
        )
        assert unauthenticated.status_code == 401


def test_version_file_content_languages_encoding_and_draft(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        files = {
            "index.html": "<!doctype html>\n",
            "src/App.tsx": "export default 1;\n",
            "src/main.ts": "const x = 1;\n",
            "src/a.jsx": "export const A = () => null;\n",
            "src/b.js": "console.log('你好');\n",
            "data.json": '{"ok":true}\n',
            "style.css": "body { color: red; }\n",
            "README.md": "# 标题\n",
            "main.py": "print('hi')\n",
            "run.sh": "echo hi\n",
            "config.yaml": "a: 1\n",
            "config.yml": "b: 2\n",
            "unknown.zzz": "raw\n",
            "Dockerfile": "FROM scratch\n",
        }
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="draft",
            files=files,
        )
        expected_languages = {
            "index.html": "html",
            "src/App.tsx": "tsx",
            "src/main.ts": "ts",
            "src/a.jsx": "jsx",
            "src/b.js": "js",
            "data.json": "json",
            "style.css": "css",
            "README.md": "md",
            "main.py": "py",
            "run.sh": "sh",
            "config.yaml": "yaml",
            "config.yml": "yml",
            "unknown.zzz": "text",
            "Dockerfile": "text",
        }
        for path, language in expected_languages.items():
            response = client.get(
                f"/api/versions/{version_id}/files/{path}", headers=headers
            )
            assert response.status_code == 200, (path, response.text)
            body = response.json()
            raw = files[path].encode("utf-8")
            assert body == {
                "version_id": version_id,
                "path": path,
                "content": files[path],
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "language": language,
            }

        encoded = client.get(
            f"/api/versions/{version_id}/files/src%2FApp.tsx", headers=headers
        )
        assert encoded.status_code == 200, encoded.text
        assert encoded.json()["path"] == "src/App.tsx"
        assert encoded.json()["content"] == files["src/App.tsx"]


def test_version_file_content_binary_415_and_missing(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="draft",
            files={
                "binary.bin": {"encoding": "base64", "content": "AAAA"},
                "num.txt": 123,
                "ok.txt": "hello",
            },
        )

        non_string = client.get(
            f"/api/versions/{version_id}/files/binary.bin", headers=headers
        )
        assert non_string.status_code == 415
        assert non_string.json()["error"]["code"] == "binary_file"

        numeric = client.get(
            f"/api/versions/{version_id}/files/num.txt", headers=headers
        )
        assert numeric.status_code == 415
        assert numeric.json()["error"]["code"] == "binary_file"

        missing_file = client.get(
            f"/api/versions/{version_id}/files/missing.txt", headers=headers
        )
        assert missing_file.status_code == 404
        assert missing_file.json()["error"]["code"] == "file_not_found"

        missing_version = client.get(
            "/api/versions/00000000-0000-0000-0000-000000000000/files/ok.txt",
            headers=headers,
        )
        assert missing_version.status_code == 404
        assert missing_version.json()["error"]["code"] == "version_not_found"

        other_headers = _new_owner_headers()
        forbidden = client.get(
            f"/api/versions/{version_id}/files/ok.txt", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "version_not_found"


def test_version_file_path_safety_rejections(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            files={"index.html": "ok", "src/App.tsx": "ok"},
        )
        bad_paths = [
            "%2e%2e%2findex.html",
            "src%2f%2e%2e%2findex.html",
            "%2Fetc%2Fpasswd",
            "src%5CApp.tsx",
            "index%00.html",
        ]
        for bad in bad_paths:
            response = client.get(
                f"/api/versions/{version_id}/files/{bad}", headers=headers
            )
            assert response.status_code == 404, (bad, response.text)
            assert response.json()["error"]["code"] == "file_not_found", bad


# --------------------------------------------------------------------------- #
# Diff
# --------------------------------------------------------------------------- #
def test_version_diff_modified_added_deleted_and_stats(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        parent_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            files={
                "index.html": "a\nb\nc\n",
                "keep.txt": "same\n",
                "src/App.tsx": "line1\nline2\n",
                "src/old.ts": "gone\n",
            },
        )
        version_id = insert_version(
            provider_configured,
            project_id,
            number=2,
            parent_version_id=parent_id,
            files={
                "index.html": "a\nB\nc\nd\n",
                "keep.txt": "same\n",
                "src/App.tsx": "line1\nchanged\n",
                "src/new.ts": "new\n",
            },
        )

        response = client.get(f"/api/versions/{version_id}/diff", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["version_id"] == version_id
        assert body["against_version_id"] == parent_id
        assert body["truncated"] is False
        files = {item["path"]: item for item in body["files"]}
        assert [item["path"] for item in body["files"]] == [
            "index.html",
            "src/App.tsx",
            "src/new.ts",
            "src/old.ts",
        ]
        assert "keep.txt" not in files
        assert files["index.html"]["status"] == "modified"
        assert files["index.html"]["additions"] == 2
        assert files["index.html"]["deletions"] == 1
        assert files["index.html"]["patch"].startswith(
            "--- a/index.html\n+++ b/index.html\n"
        )
        assert "\n-b\n" in files["index.html"]["patch"]
        assert "\n+B\n" in files["index.html"]["patch"]
        assert files["src/App.tsx"]["status"] == "modified"
        assert (files["src/App.tsx"]["additions"], files["src/App.tsx"]["deletions"]) == (
            1,
            1,
        )
        assert files["src/new.ts"]["status"] == "added"
        assert (files["src/new.ts"]["additions"], files["src/new.ts"]["deletions"]) == (
            1,
            0,
        )
        assert files["src/old.ts"]["status"] == "deleted"
        assert (files["src/old.ts"]["additions"], files["src/old.ts"]["deletions"]) == (
            0,
            1,
        )
        assert body["additions"] == 4
        assert body["deletions"] == 3


def test_version_diff_explicit_against_and_errors(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        first_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        second_id = insert_version(
            provider_configured,
            project_id,
            number=2,
            files={"a.txt": "two\n"},
        )
        other, _other_headers, _ = bootstrap_project(client, name="另一个项目")
        foreign_id = insert_version(
            provider_configured, other["id"], number=1, files={"a.txt": "foreign\n"}
        )

        explicit = client.get(
            f"/api/versions/{second_id}/diff?against={first_id}", headers=headers
        )
        assert explicit.status_code == 200, explicit.text
        body = explicit.json()
        assert body["against_version_id"] == first_id
        assert body["additions"] == 1
        assert body["deletions"] == 1

        cross_project = client.get(
            f"/api/versions/{second_id}/diff?against={foreign_id}", headers=headers
        )
        assert cross_project.status_code == 404
        assert cross_project.json()["error"]["code"] == "version_not_found"

        unknown = client.get(
            f"/api/versions/{second_id}/diff"
            "?against=00000000-0000-0000-0000-000000000000",
            headers=headers,
        )
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == "version_not_found"

        malformed = client.get(
            f"/api/versions/{second_id}/diff?against=not-a-uuid", headers=headers
        )
        assert malformed.status_code == 404
        assert malformed.json()["error"]["code"] == "version_not_found"

        missing_version = client.get(
            "/api/versions/00000000-0000-0000-0000-000000000000/diff",
            headers=headers,
        )
        assert missing_version.status_code == 404
        assert missing_version.json()["error"]["code"] == "version_not_found"

        other_headers = _new_owner_headers()
        forbidden = client.get(
            f"/api/versions/{second_id}/diff", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "version_not_found"


def test_version_diff_empty_baseline_without_parent(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            files={"index.html": "a\nb\n", "src/App.tsx": "one\n"},
        )
        response = client.get(f"/api/versions/{version_id}/diff", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["against_version_id"] is None
        assert [(item["path"], item["status"]) for item in body["files"]] == [
            ("index.html", "added"),
            ("src/App.tsx", "added"),
        ]
        assert body["additions"] == 3
        assert body["deletions"] == 0
        assert body["truncated"] is False


def test_version_diff_truncation_over_256kb(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        parent_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            files={"big.txt": "a" * 300_000},
        )
        version_id = insert_version(
            provider_configured,
            project_id,
            number=2,
            parent_version_id=parent_id,
            files={"big.txt": "b" * 300_000, "small.txt": "small\n"},
        )
        response = client.get(f"/api/versions/{version_id}/diff", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["truncated"] is True
        assert [item["path"] for item in body["files"]] == ["big.txt", "small.txt"]
        files = {item["path"]: item for item in body["files"]}
        assert files["big.txt"]["status"] == "modified"
        assert (files["big.txt"]["additions"], files["big.txt"]["deletions"]) == (1, 1)
        assert len(files["big.txt"]["patch"]) > 0
        assert files["small.txt"]["status"] == "added"
        assert (files["small.txt"]["additions"], files["small.txt"]["deletions"]) == (
            1,
            0,
        )
        total_patch_bytes = sum(
            len(item["patch"].encode("utf-8")) for item in body["files"]
        )
        assert total_patch_bytes <= 256 * 1024
        assert len(files["big.txt"]["patch"].encode("utf-8")) > 0
        assert files["small.txt"]["patch"] == ""
        assert body["additions"] == 2
        assert body["deletions"] == 1


# --------------------------------------------------------------------------- #
# Restore
# --------------------------------------------------------------------------- #
def test_restore_success_copies_data_updates_pointers_and_events(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        files = {"index.html": "<h1>源</h1>\n", "src/App.tsx": "export default 1;\n"}
        pages = [{"path": "/", "title": "首页"}, {"path": "/about", "title": "关于"}]
        eval_detail = {"verdict": "pass", "hard_checks": {"console_errors": 0}}
        source_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            branch="main",
            summary="源版本",
            files=files,
            entry_file="index.html",
            pages=pages,
            eval_score="4/4",
            eval_detail=eval_detail,
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured,
            project_id,
            head=source_id,
            published=source_id,
            slug="s1-09-app",
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        assert conversation["current_version_id"] == source_id
        assert conversation["current_branch"] == "main"

        response = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        new_id = body["id"]
        assert new_id != source_id
        assert body["number"] == 2
        assert body["status"] == "verified"
        assert body["branch"] == "main"
        assert body["parent_version_id"] == source_id
        assert body["restored_from_version_id"] == source_id
        assert body["source_type"] == "restore"
        assert body["conversation_id"] == conversation_id
        assert body["summary"] == "恢复自 V1：源版本"  # noqa: RUF001
        assert "files" not in body
        assert body["entry_file"] == "index.html"
        assert body["pages"] == pages
        assert body["eval_score"] == "4/4"
        assert body["eval_detail"] == eval_detail
        assert body["preview_enabled"] is True
        assert body["preview_slug"] is None
        assert body["preview_url"] is None
        assert body["build"] is None
        assert body["restored_from"] == {
            "id": source_id,
            "number": 1,
            "status": "verified",
            "summary": "源版本",
        }
        dist_files = default_dist_files()
        assert body["file_count"] == len(dist_files)
        assert body["total_bytes"] == dist_total_bytes(dist_files)

        # Source version and artifact remain untouched; new version/artifact copied.
        source_row = query(
            provider_configured,
            "SELECT status, files, pages, eval_score, eval_detail, preview_slug "
            "FROM versions WHERE id = %s",
            (source_id,),
        )[0]
        assert source_row[0] == "verified"
        assert source_row[1] == files
        assert source_row[2] == pages
        assert source_row[3] == "4/4"
        assert source_row[4] == eval_detail
        assert source_row[5] is None
        new_row = query(
            provider_configured,
            "SELECT status, files, pages, eval_score, eval_detail, source_type, "
            "parent_version_id::text, restored_from_version_id::text "
            "FROM versions WHERE id = %s",
            (new_id,),
        )[0]
        assert new_row == (
            "verified",
            files,
            pages,
            "4/4",
            eval_detail,
            "restore",
            source_id,
            source_id,
        )
        artifacts = query(
            provider_configured,
            "SELECT version_id::text, file_count, total_bytes, files "
            "FROM artifacts WHERE project_id = %s",
            (project_id,),
        )
        assert len(artifacts) == 2
        source_artifact = next(row for row in artifacts if row[0] == source_id)
        new_artifact = next(row for row in artifacts if row[0] == new_id)
        assert source_artifact[1:] == (len(dist_files), dist_total_bytes(dist_files), dist_files)
        assert new_artifact[1:] == source_artifact[1:]

        # Conversation current pointer + project head change; published is unchanged.
        conv_row = query(
            provider_configured,
            "SELECT current_version_id::text, current_branch FROM conversations "
            "WHERE id = %s",
            (conversation_id,),
        )[0]
        assert conv_row == (new_id, "main")
        project_row = query(
            provider_configured,
            "SELECT head_version_id::text, published_version_id::text, slug "
            "FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert project_row == (new_id, source_id, "s1-09-app")

        events = events_of(provider_configured, project_id)
        assert [event["type"] for event in events[-5:]] == [
            "version.created",
            "version.restored",
            "conversation.updated",
            "project.updated",
            "canvas.updated",
        ]
        created, restored, conv_event, proj_event = events[-5:-1]
        assert created["payload"]["version"]["id"] == new_id
        assert restored["payload"]["version"]["id"] == new_id
        assert restored["payload"]["restored_from_version_id"] == source_id
        assert restored["payload"]["conversation_id"] == conversation_id
        assert conv_event["payload"]["conversation"]["current_version_id"] == new_id
        assert conv_event["payload"]["conversation"]["current_branch"] == "main"
        assert proj_event["payload"]["head_version_id"] == new_id
        assert proj_event["payload"]["published_version_id"] == source_id


def test_restore_non_default_branch_keeps_head_and_skips_project_event(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured, project_id, head=source_id, published=None
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        execute(
            provider_configured,
            "UPDATE conversations SET current_branch = %s WHERE id = %s",
            ("feat/x", conversation_id),
        )

        response = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        new_id = body["id"]
        assert body["branch"] == "feat/x"
        assert body["parent_version_id"] == source_id
        assert body["number"] == 2

        conv_row = query(
            provider_configured,
            "SELECT current_version_id::text, current_branch FROM conversations "
            "WHERE id = %s",
            (conversation_id,),
        )[0]
        assert conv_row == (new_id, "feat/x")
        project_row = query(
            provider_configured,
            "SELECT head_version_id::text FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert project_row == (source_id,)
        event_types = [event["type"] for event in events_of(provider_configured, project_id)]
        assert "project.updated" not in event_types
        assert event_types[-4:] == [
            "version.created",
            "version.restored",
            "conversation.updated",
            "canvas.updated",
        ]


def test_restore_empty_branch_and_null_parent_falls_back_to_default_branch(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(provider_configured, project_id, head=None, published=None)
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        execute(
            provider_configured,
            "UPDATE conversations SET current_branch = %s, current_version_id = NULL "
            "WHERE id = %s",
            ("", conversation_id),
        )

        response = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["branch"] == "main"
        assert body["parent_version_id"] is None
        assert body["number"] == 2
        assert body["restored_from_version_id"] == source_id

        conv_row = query(
            provider_configured,
            "SELECT current_version_id::text, current_branch FROM conversations "
            "WHERE id = %s",
            (conversation_id,),
        )[0]
        assert conv_row == (body["id"], "main")
        project_row = query(
            provider_configured,
            "SELECT head_version_id::text FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert project_row == (body["id"],)
        event_types = [event["type"] for event in events_of(provider_configured, project_id)]
        assert event_types[-5:] == [
            "version.created",
            "version.restored",
            "conversation.updated",
            "project.updated",
            "canvas.updated",
        ]


def test_restore_errors_validation_and_ownership(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        draft_id = insert_version(provider_configured, project_id, number=1, status="draft")
        failed_id = insert_version(provider_configured, project_id, number=2, status="failed")
        no_artifact_id = insert_version(provider_configured, project_id, number=3)
        empty_artifact_id = insert_version(provider_configured, project_id, number=4)
        insert_artifact(provider_configured, project_id, empty_artifact_id, files=[])
        verified_id = insert_version(provider_configured, project_id, number=5)
        insert_artifact(provider_configured, project_id, verified_id)
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]

        def post(version_id: str, body: Any, extra_headers: dict[str, str] | None = None):
            merged = {**headers, **(extra_headers or {})}
            return client.post(
                f"/api/projects/{project_id}/versions/{version_id}/restore",
                headers=merged,
                json=body,
            )

        for unverified in (draft_id, failed_id):
            response = post(unverified, {"conversation_id": conversation_id})
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "version_not_verified"

        for missing_artifact in (no_artifact_id, empty_artifact_id):
            response = post(missing_artifact, {"conversation_id": conversation_id})
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "missing_artifact"

        missing_version = post(
            "00000000-0000-0000-0000-000000000000",
            {"conversation_id": conversation_id},
        )
        assert missing_version.status_code == 404
        assert missing_version.json()["error"]["code"] == "version_not_found"

        malformed_version = post("not-a-uuid", {"conversation_id": conversation_id})
        assert malformed_version.status_code == 404
        assert malformed_version.json()["error"]["code"] == "version_not_found"

        missing_project = client.post(
            f"/api/projects/00000000-0000-0000-0000-000000000000/versions/{verified_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        assert missing_project.status_code == 404
        assert missing_project.json()["error"]["code"] == "project_not_found"

        created_other = client.post(
            "/api/projects", headers=headers, json={"name": "另一个项目"}
        )
        assert created_other.status_code == 201, created_other.text
        other_project = created_other.json()
        other_conversation = create_conversation(client, headers, other_project["id"])
        wrong_project_conv = post(
            verified_id, {"conversation_id": other_conversation["id"]}
        )
        assert wrong_project_conv.status_code == 404
        assert wrong_project_conv.json()["error"]["code"] == "conversation_not_found"

        unknown_conv = post(
            verified_id,
            {"conversation_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert unknown_conv.status_code == 404
        assert unknown_conv.json()["error"]["code"] == "conversation_not_found"

        malformed_conv = post(verified_id, {"conversation_id": "not-a-uuid"})
        assert malformed_conv.status_code == 404
        assert malformed_conv.json()["error"]["code"] == "conversation_not_found"

        empty_conv = post(verified_id, {"conversation_id": "   "})
        assert empty_conv.status_code == 422
        assert empty_conv.json()["error"]["code"] == "validation_error"

        missing_field = post(verified_id, {})
        assert missing_field.status_code == 422
        assert missing_field.json()["error"]["code"] == "validation_error"

        no_body = client.post(
            f"/api/projects/{project_id}/versions/{verified_id}/restore",
            headers=headers,
        )
        assert no_body.status_code == 422
        assert no_body.json()["error"]["code"] == "validation_error"

        too_long_key = post(
            verified_id,
            {"conversation_id": conversation_id},
            {"Idempotency-Key": "k" * 129},
        )
        assert too_long_key.status_code == 422
        assert too_long_key.json()["error"]["code"] == "validation_error"

        other_owner_headers = _new_owner_headers()
        forbidden = client.post(
            f"/api/projects/{project_id}/versions/{verified_id}/restore",
            headers=other_owner_headers,
            json={"conversation_id": conversation_id},
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "project_not_found"

        unauthenticated = client.post(
            f"/api/projects/{project_id}/versions/{verified_id}/restore",
            headers={"Origin": "http://testserver"},
            json={"conversation_id": conversation_id},
        )
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"

        # No failed restore may create a version.
        assert _count_versions(provider_configured, project_id) == 5


def test_restore_without_idempotency_key_creates_multiple_versions(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured, project_id, head=source_id, published=None
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]

        first = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        second = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=headers,
            json={"conversation_id": conversation_id},
        )
        assert first.status_code == 201, first.text
        assert second.status_code == 201, second.text
        first_body = first.json()
        second_body = second.json()
        assert first_body["id"] != second_body["id"]
        assert first_body["number"] == 2
        assert second_body["number"] == 3
        assert second_body["parent_version_id"] == first_body["id"]
        assert second_body["restored_from_version_id"] == source_id
        assert _count_versions(provider_configured, project_id) == 3
        project_head = query(
            provider_configured,
            "SELECT head_version_id::text FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        assert project_head == second_body["id"]
        restored_events = events_of(provider_configured, project_id, "version.restored")
        assert len(restored_events) == 2


def test_restore_idempotency_key_replays_first_response(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured, project_id, head=source_id, published=None
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        other_conversation = create_conversation(client, headers, project_id)
        idem_headers = {**headers, "Idempotency-Key": "restore-key-1"}

        first = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=idem_headers,
            json={"conversation_id": conversation_id},
        )
        assert first.status_code == 201, first.text
        first_body = first.json()
        event_count_after_first = len(events_of(provider_configured, project_id))

        replay = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=idem_headers,
            json={"conversation_id": conversation_id},
        )
        assert replay.status_code == 201, replay.text
        assert replay.json() == first_body
        assert _count_versions(provider_configured, project_id) == 2
        assert len(events_of(provider_configured, project_id)) == event_count_after_first

        # Same key with a different payload is a conflict (docs/api/12).
        different_payload = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=idem_headers,
            json={"conversation_id": other_conversation["id"]},
        )
        assert different_payload.status_code == 409, different_payload.text
        assert different_payload.json()["error"]["code"] == (
            "idempotency_key_conflict"
        )
        assert _count_versions(provider_configured, project_id) == 2

        stored = query(
            provider_configured,
            "SELECT status_code, response_body FROM idempotency_keys",
        )
        assert len(stored) == 1
        assert stored[0][0] == 201
        assert stored[0][1]["id"] == first_body["id"]

        # A new key creates a new version explicitly.
        second_key = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers={**headers, "Idempotency-Key": "restore-key-2"},
            json={"conversation_id": conversation_id},
        )
        assert second_key.status_code == 201, second_key.text
        second_body = second_key.json()
        assert second_body["id"] != first_body["id"]
        assert second_body["number"] == 3
        assert _count_versions(provider_configured, project_id) == 3


def test_restore_idempotency_key_isolation_and_invalid_key(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured, project_id, head=source_id, published=None
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        invalid = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers={**headers, "Idempotency-Key": "k" * 129},
            json={"conversation_id": conversation_id},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"
        assert _count_versions(provider_configured, project_id) == 1
        assert query(provider_configured, "SELECT count(*) FROM idempotency_keys") == [(0,)]

        # Replayed idempotency responses are scoped to the owner.
        first = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers={**headers, "Idempotency-Key": "shared-key"},
            json={"conversation_id": conversation_id},
        )
        assert first.status_code == 201, first.text
        other_owner_headers = {
            **_new_owner_headers(),
            "Idempotency-Key": "shared-key",
        }
        forbidden = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=other_owner_headers,
            json={"conversation_id": conversation_id},
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "project_not_found"


def test_restore_idempotency_key_expires_after_24h(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_id = insert_version(
            provider_configured, project_id, number=1, files={"a.txt": "one\n"}
        )
        insert_artifact(provider_configured, project_id, source_id)
        _set_project_pointers(
            provider_configured, project_id, head=source_id, published=None
        )
        conversation = create_conversation(client, headers, project_id)
        conversation_id = conversation["id"]
        idem_headers = {**headers, "Idempotency-Key": "expiring-key"}

        first = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=idem_headers,
            json={"conversation_id": conversation_id},
        )
        assert first.status_code == 201, first.text
        execute(
            provider_configured,
            "UPDATE idempotency_keys SET created_at = now() - interval '25 hours'",
        )

        second = client.post(
            f"/api/projects/{project_id}/versions/{source_id}/restore",
            headers=idem_headers,
            json={"conversation_id": conversation_id},
        )
        assert second.status_code == 201, second.text
        second_body = second.json()
        assert second_body["id"] != first.json()["id"]
        assert second_body["number"] == 3
        assert _count_versions(provider_configured, project_id) == 3
        stored = query(
            provider_configured,
            "SELECT count(*), max(response_body->>'id') FROM idempotency_keys",
        )
        assert stored == [(1, second_body["id"])]
