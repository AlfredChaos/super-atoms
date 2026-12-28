from __future__ import annotations

import json
import time
from typing import Any

from fastapi.testclient import TestClient
from s1_06_helpers import (
    APP_DOMAIN,
    bootstrap_project,
    create_preview_host,
    insert_artifact,
    insert_version,
    publish_app,
)
from support import query

from app.main import create_app

MAX_VALUE_BYTES = 64 * 1024


def _assert_state_headers(response: Any) -> None:
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    for name in response.headers:
        assert not name.lower().startswith("access-control-")


def _setup_preview_app(
    client: TestClient, db_url: str, *, name: str = "atomsdb 测试项目"
) -> tuple[str, str, dict[str, str], str]:
    project, headers, cookie_pair = bootstrap_project(client, name=name)
    label, host = create_preview_host(client, headers, db_url, project["id"])
    return label, host, headers, cookie_pair


def _state_url(label: str, suffix: str = "", namespace: str | None = None) -> str:
    ns = namespace or label
    return f"/api/apps/{ns}/state{suffix}"


def test_apps_api_host_namespace_and_visibility_checks(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        label, host = create_preview_host(
            client, headers, provider_configured, project["id"]
        )
        client.cookies.clear()

        # Dashboard Host -> 404 namespace_host_mismatch for all state endpoints.
        dashboard_requests = (
            ("get", "/api/apps/foo/state?client_id=client-1", {}),
            ("get", "/api/apps/foo/state/k?client_id=client-1", {}),
            (
                "put",
                "/api/apps/foo/state/k",
                {"json": {"client_id": "client-1", "value": 1}},
            ),
            ("delete", "/api/apps/foo/state/k?client_id=client-1", {}),
            (
                "post",
                "/api/apps/foo/state/batch",
                {"json": {"client_id": "client-1", "operations": []}},
            ),
        )
        for method, path, kwargs in dashboard_requests:
            response = getattr(client, method)(
                path, headers={"Host": "testserver"}, **kwargs
            )
            assert response.status_code == 404, (path, response.text)
            assert response.json()["error"]["code"] == "namespace_host_mismatch"

        # App Host with a different namespace -> mismatch (before client_id/key validation).
        mismatched = client.get(
            _state_url(label, "?client_id=client-1", namespace="other-app"),
            headers={"Host": host},
        )
        assert mismatched.status_code == 404
        assert mismatched.json()["error"]["code"] == "namespace_host_mismatch"

        mismatched_put = client.put(
            _state_url(label, "/bad%20key", namespace="other-app"),
            headers={"Host": host},
            json={"client_id": "bad client", "value": 1},
        )
        assert mismatched_put.status_code == 404
        assert mismatched_put.json()["error"]["code"] == "namespace_host_mismatch"

        # Invisible app Host with matching namespace -> app_not_found.
        invisible = client.get(
            "/api/apps/ghost-app/state?client_id=client-1",
            headers={"Host": f"ghost-app.{APP_DOMAIN}"},
        )
        assert invisible.status_code == 404
        assert invisible.json()["error"]["code"] == "app_not_found"

        # Visible preview host + matching namespace passes.
        ok = client.get(
            _state_url(label, "?client_id=client-1"), headers={"Host": host}
        )
        assert ok.status_code == 200
        assert ok.json()["namespace"] == label
        _assert_state_headers(ok)


def test_client_id_key_and_body_validation(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}

        # Missing / invalid client_id.
        for url in (
            _state_url(label),
            _state_url(label, "?client_id="),
            _state_url(label, "?client_id=bad%20id"),
            _state_url(label, "?client_id=has/slash"),
            _state_url(label, "?client_id=" + "a" * 65),
        ):
            response = client.get(url, headers=h)
            assert response.status_code == 400, (url, response.text)
            assert response.json()["error"]["code"] == "invalid_client_id"

        # PUT client_id validation (body) and body shape.
        put_missing = client.put(
            _state_url(label, "/my-key"),
            headers=h,
            json={"value": 1},
        )
        assert put_missing.status_code == 400
        assert put_missing.json()["error"]["code"] == "invalid_client_id"

        put_bad = client.put(
            _state_url(label, "/my-key"),
            headers=h,
            json={"client_id": "bad id", "value": 1},
        )
        assert put_bad.status_code == 400
        assert put_bad.json()["error"]["code"] == "invalid_client_id"

        put_list_body = client.put(
            _state_url(label, "/my-key"),
            headers=h,
            json=[1, 2, 3],
        )
        assert put_list_body.status_code == 422
        assert put_list_body.json()["error"]["code"] == "validation_error"

        put_no_value = client.put(
            _state_url(label, "/my-key"),
            headers=h,
            json={"client_id": "client-1"},
        )
        assert put_no_value.status_code == 422
        assert put_no_value.json()["error"]["code"] == "validation_error"

        malformed = client.put(
            _state_url(label, "/my-key"),
            headers={**h, "Content-Type": "application/json"},
            content="{not json",
        )
        assert malformed.status_code == 422
        assert malformed.json()["error"]["code"] == "validation_error"

        # Invalid key (URL decoded) for GET/PUT/DELETE.
        for key in ("bad%20key", "bad%2Fkey", "bad*key", "a" * 129):
            response = client.get(
                _state_url(label, f"/{key}?client_id=client-1"), headers=h
            )
            assert response.status_code in (400, 404), (key, response.text)
            if response.status_code == 400:
                assert response.json()["error"]["code"] == "invalid_key"
            else:
                # `%2F` is decoded to a slash and does not match a single-key route.
                assert response.json()["error"]["code"] == "not_found"

        for key in ("bad%20key", "bad*key"):
            put = client.put(
                _state_url(label, f"/{key}"),
                headers=h,
                json={"client_id": "client-1", "value": 1},
            )
            assert put.status_code == 400
            assert put.json()["error"]["code"] == "invalid_key"
            delete = client.delete(
                _state_url(label, f"/{key}?client_id=client-1"), headers=h
            )
            assert delete.status_code == 400
            assert delete.json()["error"]["code"] == "invalid_key"

        missing_client_get_key = client.get(_state_url(label, "/my-key"), headers=h)
        assert missing_client_get_key.status_code == 400
        assert missing_client_get_key.json()["error"]["code"] == "invalid_client_id"

        missing_client_delete = client.delete(_state_url(label, "/my-key"), headers=h)
        assert missing_client_delete.status_code == 400
        assert missing_client_delete.json()["error"]["code"] == "invalid_client_id"


def test_put_get_list_delete_json_values_and_headers(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}
        cid = "client-abc_1"

        # Missing key -> 404 state_not_found.
        missing = client.get(
            _state_url(label, "/missing?client_id=" + cid), headers=h
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "state_not_found"
        _assert_state_headers(missing)

        samples: list[tuple[str, Any]] = [
            ("todos:1", [{"id": "1", "text": "买咖啡豆", "done": False}]),
            ("meta", {"count": 1, "nested": {"ok": True}}),
            ("nil", None),
            ("flag", False),
            ("num", 0),
            ("str", "hello 世界"),
        ]
        for key, value in samples:
            encoded = key.replace(":", "%3A")
            put = client.put(
                _state_url(label, f"/{encoded}"),
                headers=h,
                json={"client_id": cid, "value": value},
            )
            assert put.status_code == 200, (key, put.text)
            body = put.json()
            assert body["key"] == key
            assert body["value"] == value
            assert body["updated_at"].endswith("Z")
            _assert_state_headers(put)

            got = client.get(
                _state_url(label, f"/{encoded}?client_id={cid}"), headers=h
            )
            assert got.status_code == 200, (key, got.text)
            assert got.json()["key"] == key
            assert got.json()["value"] == value
            assert got.json()["updated_at"] == body["updated_at"]

        # Update upserts and refreshes updated_at.
        old_updated = client.get(
            _state_url(label, "/meta?client_id=" + cid), headers=h
        ).json()["updated_at"]
        time.sleep(0.01)
        upserted = client.put(
            _state_url(label, "/meta"),
            headers=h,
            json={"client_id": cid, "value": {"count": 2}},
        )
        assert upserted.status_code == 200
        assert upserted.json()["value"] == {"count": 2}
        assert upserted.json()["updated_at"] != old_updated
        assert upserted.json()["updated_at"] > old_updated

        listed = client.get(_state_url(label, "?client_id=" + cid), headers=h)
        assert listed.status_code == 200
        body = listed.json()
        assert body["namespace"] == label
        assert body["client_id"] == cid
        assert body["total"] == len(samples)
        keys = [item["key"] for item in body["items"]]
        assert keys == sorted(keys)
        assert keys == ["flag", "meta", "nil", "num", "str", "todos:1"]
        assert all("updated_at" in item for item in body["items"])
        _assert_state_headers(listed)

        # DELETE is idempotent.
        deleted = client.delete(
            _state_url(label, f"/todos%3A1?client_id={cid}"), headers=h
        )
        assert deleted.status_code == 200
        assert deleted.json() == {"key": "todos:1", "deleted": True}
        _assert_state_headers(deleted)
        deleted_again = client.delete(
            _state_url(label, f"/todos%3A1?client_id={cid}"), headers=h
        )
        assert deleted_again.status_code == 200
        assert deleted_again.json() == {"key": "todos:1", "deleted": False}
        gone = client.get(
            _state_url(label, f"/todos%3A1?client_id={cid}"), headers=h
        )
        assert gone.status_code == 404
        assert gone.json()["error"]["code"] == "state_not_found"

        listed_after = client.get(_state_url(label, "?client_id=" + cid), headers=h)
        assert listed_after.json()["total"] == len(samples) - 1


def test_list_prefix_limit_total_and_sorting(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}
        cid = "client-list"
        for key, value in (
            ("a:1", 1),
            ("a:2", 2),
            ("a:3", 3),
            ("b:1", 4),
            ("a_b", 5),
            ("axb", 6),
        ):
            put = client.put(
                _state_url(label, "/" + key),
                headers=h,
                json={"client_id": cid, "value": value},
            )
            assert put.status_code == 200, put.text

        limited = client.get(_state_url(label, f"?client_id={cid}&limit=2"), headers=h)
        assert limited.status_code == 200
        body = limited.json()
        assert [item["key"] for item in body["items"]] == ["a:1", "a:2"]
        assert body["total"] == 6

        prefixed = client.get(
            _state_url(label, f"?client_id={cid}&prefix=a%3A"), headers=h
        )
        assert [item["key"] for item in prefixed.json()["items"]] == [
            "a:1",
            "a:2",
            "a:3",
        ]
        assert prefixed.json()["total"] == 3

        # Prefix is literal: `_` is not a SQL wildcard (`axb` must not match `a_`).
        literal_underscore = client.get(
            _state_url(label, f"?client_id={cid}&prefix=a_"), headers=h
        )
        assert [item["key"] for item in literal_underscore.json()["items"]] == ["a_b"]
        assert literal_underscore.json()["total"] == 1

        single = client.get(
            _state_url(label, f"?client_id={cid}&prefix=a%3A2"), headers=h
        )
        assert [item["key"] for item in single.json()["items"]] == ["a:2"]
        assert single.json()["total"] == 1

        huge_limit = client.get(
            _state_url(label, f"?client_id={cid}&limit=5000"), headers=h
        )
        assert huge_limit.status_code == 200
        assert len(huge_limit.json()["items"]) == 6


def test_value_size_limit_64kb(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}
        cid = "client-size"

        exact_value = "x" * (MAX_VALUE_BYTES - 2)  # JSON string adds two quotes
        assert len(json.dumps(exact_value).encode("utf-8")) == MAX_VALUE_BYTES
        exact = client.put(
            _state_url(label, "/exact"),
            headers=h,
            json={"client_id": cid, "value": exact_value},
        )
        assert exact.status_code == 200, exact.text
        assert len(exact.json()["value"]) == MAX_VALUE_BYTES - 2

        too_big_value = "x" * (MAX_VALUE_BYTES - 1)
        assert len(json.dumps(too_big_value).encode("utf-8")) == MAX_VALUE_BYTES + 1
        too_big = client.put(
            _state_url(label, "/too-big"),
            headers=h,
            json={"client_id": cid, "value": too_big_value},
        )
        assert too_big.status_code == 413
        assert too_big.json()["error"]["code"] == "payload_too_large"
        _assert_state_headers(too_big)
        assert client.get(
            _state_url(label, f"/too-big?client_id={cid}"), headers=h
        ).status_code == 404

        # UTF-8 byte size (not character count) decides.
        utf8_value = "中" * 22000  # 66000 bytes + quotes > 64KB
        utf8_too_big = client.put(
            _state_url(label, "/utf8-big"),
            headers=h,
            json={"client_id": cid, "value": utf8_value},
        )
        assert utf8_too_big.status_code == 413
        assert utf8_too_big.json()["error"]["code"] == "payload_too_large"

        # Batch with an oversized value rejects the whole batch and writes nothing.
        batch = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "batch-ok", "value": 1},
                    {"op": "put", "key": "batch-big", "value": too_big_value},
                ],
            },
        )
        assert batch.status_code == 413
        assert batch.json()["error"]["code"] == "payload_too_large"
        assert client.get(
            _state_url(label, f"/batch-ok?client_id={cid}"), headers=h
        ).status_code == 404


def test_quota_256_keys_per_client(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}
        cid = "client-quota"

        # Fill 250 keys using 5 atomic batches of 50.
        for batch_index in range(5):
            operations = [
                {
                    "op": "put",
                    "key": f"k-{batch_index * 50 + offset:03d}",
                    "value": offset,
                }
                for offset in range(50)
            ]
            response = client.post(
                _state_url(label, "/batch"),
                headers=h,
                json={"client_id": cid, "operations": operations},
            )
            assert response.status_code == 200, response.text
            assert response.json()["applied"] == 50

        for index in range(250, 256):
            response = client.put(
                _state_url(label, f"/k-{index:03d}"),
                headers=h,
                json={"client_id": cid, "value": index},
            )
            assert response.status_code == 200, (index, response.text)

        over = client.put(
            _state_url(label, "/k-256"),
            headers=h,
            json={"client_id": cid, "value": 256},
        )
        assert over.status_code == 413
        assert over.json()["error"]["code"] == "app_state_quota_exceeded"

        # Updating an existing key at the quota is still allowed.
        update = client.put(
            _state_url(label, "/k-000"),
            headers=h,
            json={"client_id": cid, "value": "updated"},
        )
        assert update.status_code == 200
        assert update.json()["value"] == "updated"

        # A batch that would add keys beyond 256 fails atomically.
        batch_over = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "k-000", "value": "changed-in-batch"},
                    {"op": "put", "key": "k-256", "value": 256},
                ],
            },
        )
        assert batch_over.status_code == 413
        assert batch_over.json()["error"]["code"] == "app_state_quota_exceeded"
        unchanged = client.get(
            _state_url(label, f"/k-000?client_id={cid}"), headers=h
        ).json()
        assert unchanged["value"] == "updated"

        # Deleting a key frees a slot.
        deleted = client.delete(
            _state_url(label, f"/k-000?client_id={cid}"), headers=h
        )
        assert deleted.json()["deleted"] is True
        freed = client.put(
            _state_url(label, "/k-256"),
            headers=h,
            json={"client_id": cid, "value": 256},
        )
        assert freed.status_code == 200

        listed = client.get(
            _state_url(label, f"?client_id={cid}&limit=1000"), headers=h
        )
        assert listed.json()["total"] == 256


def test_batch_operations_results_and_atomicity(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        label, host, _headers, _cookie = _setup_preview_app(
            client, provider_configured
        )
        client.cookies.clear()
        h = {"Host": host}
        cid = "client-batch"

        for key, value in (("k1", 1), ("k2", 2)):
            assert client.put(
                _state_url(label, f"/{key}"), headers=h, json={"client_id": cid, "value": value}
            ).status_code == 200

        applied = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "k1", "value": 10},
                    {"op": "put", "key": "k3", "value": 3},
                    {"op": "delete", "key": "k2"},
                    {"op": "put", "key": "k3", "value": 33},
                    {"op": "delete", "key": "k4"},
                    {"op": "put", "key": "k4", "value": 44},
                    {"op": "delete", "key": "k4"},
                ],
            },
        )
        assert applied.status_code == 200, applied.text
        assert applied.json() == {
            "applied": 7,
            "results": [
                {"op": "put", "key": "k1"},
                {"op": "put", "key": "k3"},
                {"op": "delete", "key": "k2"},
                {"op": "put", "key": "k3"},
                {"op": "delete", "key": "k4"},
                {"op": "put", "key": "k4"},
                {"op": "delete", "key": "k4"},
            ],
        }
        _assert_state_headers(applied)
        assert client.get(
            _state_url(label, f"/k1?client_id={cid}"), headers=h
        ).json()["value"] == 10
        assert client.get(
            _state_url(label, f"/k3?client_id={cid}"), headers=h
        ).json()["value"] == 33
        assert client.get(
            _state_url(label, f"/k2?client_id={cid}"), headers=h
        ).status_code == 404
        assert client.get(
            _state_url(label, f"/k4?client_id={cid}"), headers=h
        ).status_code == 404

        # Empty batch is a no-op.
        empty = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={"client_id": cid, "operations": []},
        )
        assert empty.status_code == 200
        assert empty.json() == {"applied": 0, "results": []}

        def _unchanged() -> bool:
            k1 = client.get(
                _state_url(label, f"/k1?client_id={cid}"), headers=h
            ).json()["value"]
            k3 = client.get(
                _state_url(label, f"/k3?client_id={cid}"), headers=h
            ).json()["value"]
            return k1 == 10 and k3 == 33

        # Invalid key inside batch -> 400 invalid_key, nothing written.
        bad_key = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "k1", "value": 999},
                    {"op": "put", "key": "bad key", "value": 1},
                ],
            },
        )
        assert bad_key.status_code == 400
        assert bad_key.json()["error"]["code"] == "invalid_key"
        assert _unchanged()

        # Invalid op -> 422 validation_error, nothing written.
        bad_op = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "k1", "value": 999},
                    {"op": "upsert", "key": "new-key", "value": 1},
                ],
            },
        )
        assert bad_op.status_code == 422
        assert bad_op.json()["error"]["code"] == "validation_error"
        assert _unchanged()

        # put missing value -> 422 validation_error, nothing written.
        missing_value = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": "k1", "value": 999},
                    {"op": "put", "key": "no-value"},
                ],
            },
        )
        assert missing_value.status_code == 422
        assert missing_value.json()["error"]["code"] == "validation_error"
        assert _unchanged()

        # Too many operations -> 413 payload_too_large, nothing written.
        too_many = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": f"op-{i}", "value": i} for i in range(51)
                ],
            },
        )
        assert too_many.status_code == 413
        assert too_many.json()["error"]["code"] == "payload_too_large"
        assert _unchanged()
        assert client.get(
            _state_url(label, f"/op-0?client_id={cid}"), headers=h
        ).status_code == 404

        # 50 operations exactly are allowed.
        fifty = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={
                "client_id": cid,
                "operations": [
                    {"op": "put", "key": f"op-{i}", "value": i} for i in range(50)
                ],
            },
        )
        assert fifty.status_code == 200
        assert fifty.json()["applied"] == 50

        # Missing client_id / invalid operations type.
        no_cid = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={"operations": []},
        )
        assert no_cid.status_code == 400
        assert no_cid.json()["error"]["code"] == "invalid_client_id"

        bad_ops = client.post(
            _state_url(label, "/batch"),
            headers=h,
            json={"client_id": cid, "operations": "nope"},
        )
        assert bad_ops.status_code == 422
        assert bad_ops.json()["error"]["code"] == "validation_error"


def test_namespace_isolation_preview_publish_and_rotate(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)
        insert_artifact(provider_configured, project_id, version_id)
        preview = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert preview.status_code == 200
        preview_label = f"pv-{preview.json()['preview_slug']}"
        preview_host = f"{preview_label}.{APP_DOMAIN}"
        publish = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "iso-app"},
        )
        assert publish.status_code == 200, publish.text
        publish_host = f"iso-app.{APP_DOMAIN}"
        client.cookies.clear()

        cid = "shared-client"
        for ns, host, value in (
            (preview_label, preview_host, "preview-value"),
            ("iso-app", publish_host, "live-value"),
        ):
            put = client.put(
                f"/api/apps/{ns}/state/shared",
                headers={"Host": host},
                json={"client_id": cid, "value": value},
            )
            assert put.status_code == 200, (host, put.text)

        preview_get = client.get(
            f"/api/apps/{preview_label}/state/shared?client_id={cid}",
            headers={"Host": preview_host},
        )
        assert preview_get.status_code == 200
        assert preview_get.json()["value"] == "preview-value"
        publish_get = client.get(
            f"/api/apps/iso-app/state/shared?client_id={cid}",
            headers={"Host": publish_host},
        )
        assert publish_get.status_code == 200
        assert publish_get.json()["value"] == "live-value"

        preview_list = client.get(
            f"/api/apps/{preview_label}/state?client_id={cid}",
            headers={"Host": preview_host},
        ).json()
        assert preview_list["total"] == 1
        assert preview_list["items"][0]["value"] == "preview-value"

        # Second app shares neither namespace nor data.
        project2, headers2, _ = bootstrap_project(client, name="第二应用")
        publish_app(
            client,
            headers2,
            provider_configured,
            project2["id"],
            slug="other-app",
        )
        other_host = f"other-app.{APP_DOMAIN}"
        other_list = client.get(
            f"/api/apps/other-app/state?client_id={cid}",
            headers={"Host": other_host},
        )
        assert other_list.status_code == 200
        assert other_list.json()["total"] == 0

        # Mismatched namespace on an otherwise visible host -> 404 mismatch.
        mismatch = client.get(
            f"/api/apps/iso-app/state?client_id={cid}",
            headers={"Host": preview_host},
        )
        assert mismatch.status_code == 404
        assert mismatch.json()["error"]["code"] == "namespace_host_mismatch"

        # Rotating preview hides the old namespace entirely and starts a fresh one.
        rotated = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert rotated.status_code == 200
        new_label = f"pv-{rotated.json()['preview_slug']}"
        new_host = f"{new_label}.{APP_DOMAIN}"
        assert new_label != preview_label
        old_host = client.get(
            "/", headers={"Host": preview_host}
        )
        assert old_host.status_code == 404
        assert old_host.json()["error"]["code"] == "app_not_found"
        old_state = client.get(
            f"/api/apps/{preview_label}/state?client_id={cid}",
            headers={"Host": preview_host},
        )
        assert old_state.status_code == 404
        assert old_state.json()["error"]["code"] == "app_not_found"
        fresh = client.get(
            f"/api/apps/{new_label}/state?client_id={cid}",
            headers={"Host": new_host},
        )
        assert fresh.status_code == 200
        assert fresh.json()["total"] == 0

        # Published namespace survives unpublish + republish (data retained).
        assert client.post(
            f"/api/projects/{project_id}/unpublish", headers=headers, json={}
        ).status_code == 200
        offline = client.get(
            f"/api/apps/iso-app/state?client_id={cid}",
            headers={"Host": publish_host},
        )
        assert offline.status_code == 404
        assert offline.json()["error"]["code"] == "app_not_found"
        assert client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id},
        ).status_code == 200
        retained = client.get(
            f"/api/apps/iso-app/state/shared?client_id={cid}",
            headers={"Host": publish_host},
        )
        assert retained.status_code == 200
        assert retained.json()["value"] == "live-value"
        assert query(
            provider_configured,
            "SELECT count(*) FROM app_state WHERE namespace = 'iso-app'",
        ) == [(1,)]
