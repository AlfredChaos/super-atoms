from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import execute, query

from app.core.db import get_session_factory
from app.main import create_app

_RUNTIME_SUPPORT_DIR = Path(__file__).resolve().parent / "agent_runtime"
if str(_RUNTIME_SUPPORT_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNTIME_SUPPORT_DIR))

from runtime_support import MockLLMServer  # noqa: E402

SECRET = "sk-test-provider-secret-1234567890"


def _bootstrap(client: TestClient):
    body, cookie = bootstrap_cookie(client)
    return body, cookie, owner_headers(cookie)


def _owner_provider_payload(**overrides):
    payload = {
        "kind": "llm",
        "label": "My OpenAI-compatible",
        "adapter": "openai_like",
        "base_url": "https://api.example.com/v1",
        "api_key_ref": "OPENAI_API_KEY",
        "default_model": "gpt-4.1-mini",
        "capabilities": {"tool_calling": True, "structured_output": True},
        "params": {},
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def _create_provider(client: TestClient, headers: dict[str, str], **overrides) -> dict:
    response = client.post(
        "/api/providers", headers=headers, json=_owner_provider_payload(**overrides)
    )
    assert response.status_code == 201, response.text
    return response.json()


def _system_provider(client: TestClient, headers: dict[str, str]) -> dict:
    listed = client.get("/api/providers", headers=headers).json()
    return next(item for item in listed["items"] if item["scope"] == "system")


def test_provider_secret_refs_and_create_validation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for ref in (
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
    ):
        monkeypatch.delenv(ref, raising=False)
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)

        refs = client.get("/api/providers/secret-refs", headers=headers)
        assert refs.status_code == 200, refs.text
        assert SECRET not in refs.text
        by_ref = {item["ref"]: item for item in refs.json()["items"]}
        # Operator/system secret refs are not exposed or usable by owners.
        assert "SYSTEM_LLM_API_KEY" not in by_ref
        assert by_ref["DEEPSEEK_API_KEY"]["configured"] is False
        assert by_ref["DEEPSEEK_API_KEY"]["kind"] == "llm"
        assert "OPENAI_API_KEY" in by_ref
        assert all("value" not in item for item in refs.json()["items"])

        listed = client.get("/api/providers", headers=headers)
        assert listed.status_code == 200
        body = listed.json()
        assert body["kind"] == "llm"
        assert body["system_default_provider_id"]
        assert body["owner_default_provider_id"] is None
        system = _system_provider(client, headers)
        assert system["scope"] == "system"
        assert system["read_only"] is True
        assert system["is_default"] is True
        assert system["api_key_ref"] == "SYSTEM_LLM_API_KEY"
        assert SECRET not in listed.text
        assert "api_key" not in system
        assert client.get("/api/providers?kind=video", headers=headers).status_code == 422

        # Plaintext key fields and literal secret values are rejected without echo.
        plaintext = client.post(
            "/api/providers",
            headers=headers,
            json=_owner_provider_payload(api_key=SECRET),
        )
        assert plaintext.status_code == 422
        assert plaintext.json()["error"]["code"] == "invalid_api_key_ref"
        assert SECRET not in plaintext.text

        literal_ref = client.post(
            "/api/providers",
            headers=headers,
            json=_owner_provider_payload(api_key_ref=SECRET),
        )
        assert literal_ref.status_code == 422
        assert literal_ref.json()["error"]["code"] == "invalid_api_key_ref"
        assert SECRET not in literal_ref.text

        bad_cases = [
            (_owner_provider_payload(api_key_ref="NOT_ALLOWED_KEY"), "invalid_api_key_ref"),
            (
                _owner_provider_payload(api_key_ref="SYSTEM_LLM_API_KEY"),
                "invalid_api_key_ref",
            ),
            (_owner_provider_payload(base_url=None), "invalid_base_url"),
            (_owner_provider_payload(base_url="http://api.example.com/v1"), "invalid_base_url"),
            (
                _owner_provider_payload(base_url="https://user:pass@api.example.com/v1"),
                "invalid_base_url",
            ),
            (_owner_provider_payload(adapter="unknown_adapter"), "validation_error"),
            (_owner_provider_payload(capabilities={"tool_calling": True}), "validation_error"),
            (_owner_provider_payload(capabilities={"tool_calling": "yes"}), "validation_error"),
            (_owner_provider_payload(params={"blob": "x" * 5000}), "validation_error"),
            (
                _owner_provider_payload(params={"api_key": "sk-nested-secret-123456"}),
                "validation_error",
            ),
            (_owner_provider_payload(label=""), "validation_error"),
            (_owner_provider_payload(default_model=""), "validation_error"),
            (_owner_provider_payload(extra_field="nope"), "validation_error"),
            (_owner_provider_payload(kind="video"), "validation_error"),
        ]
        for payload, expected_code in bad_cases:
            response = client.post("/api/providers", headers=headers, json=payload)
            assert response.status_code == 422, (payload, response.text)
            assert response.json()["error"]["code"] == expected_code
            assert "sk-nested-secret-123456" not in response.text
            assert SECRET not in response.text

        assert query(provider_configured, "SELECT count(*) FROM provider_configs") == [(1,)]

        # Native Agno adapter is accepted; capabilities default when omitted.
        native = _create_provider(
            client,
            headers,
            label="Native DeepSeek",
            adapter="deepseek",
            base_url=None,
            api_key_ref="OPENAI_API_KEY",
            default_model="deepseek-chat",
            capabilities=None,
        )
        assert native["scope"] == "owner"
        assert native["read_only"] is False
        assert native["is_default"] is False
        assert native["capabilities"] == {
            "tool_calling": True,
            "structured_output": True,
            "streaming": True,
            "vision": False,
        }
        assert native["api_key_ref"] == "OPENAI_API_KEY"
        assert SECRET not in str(native)

        # Owner providers reject loopback/private base_url targets (SSRF guard).
        for blocked_url in ("http://127.0.0.1:9999/v1", "https://localhost/v1"):
            blocked = client.post(
                "/api/providers",
                headers=headers,
                json=_owner_provider_payload(base_url=blocked_url),
            )
            assert blocked.status_code == 422, (blocked_url, blocked.text)
            assert blocked.json()["error"]["code"] == "invalid_base_url"

        fetched = client.get(f"/api/providers/{native['id']}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["id"] == native["id"]

        patched = client.patch(
            f"/api/providers/{native['id']}",
            headers=headers,
            json={
                "label": "Renamed",
                "default_model": "deepseek-reasoner",
                "params": {"temperature": 0.1},
                "enabled": False,
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["label"] == "Renamed"
        assert patched.json()["default_model"] == "deepseek-reasoner"
        assert patched.json()["params"] == {"temperature": 0.1}
        assert patched.json()["enabled"] is False

        for field, value in (
            ("kind", "media"),
            ("scope", "system"),
            ("adapter", "openai"),
            ("is_default", True),
            ("read_only", True),
            ("id", str(uuid.uuid4())),
        ):
            rejected = client.patch(
                f"/api/providers/{native['id']}",
                headers=headers,
                json={field: value},
            )
            assert rejected.status_code == 422, (field, rejected.text)
            assert rejected.json()["error"]["code"] == "readonly_field"
            assert field in rejected.json()["error"]["details"]["fields"]

        patch_key = client.patch(
            f"/api/providers/{native['id']}",
            headers=headers,
            json={"api_key": SECRET},
        )
        assert patch_key.status_code == 422
        assert patch_key.json()["error"]["code"] == "invalid_api_key_ref"
        assert SECRET not in patch_key.text

        patch_bad_ref = client.patch(
            f"/api/providers/{native['id']}",
            headers=headers,
            json={"api_key_ref": SECRET},
        )
        assert patch_bad_ref.status_code == 422
        assert patch_bad_ref.json()["error"]["code"] == "invalid_api_key_ref"
        assert SECRET not in patch_bad_ref.text

        with TestClient(create_app()) as other:
            _, _other_cookie, other_headers = _bootstrap(other)
            assert (
                other.get(f"/api/providers/{native['id']}", headers=other_headers).status_code
                == 404
            )
            cross_patch = other.patch(
                f"/api/providers/{native['id']}",
                headers=other_headers,
                json={"label": "hijack"},
            )
            assert cross_patch.status_code == 404
            assert cross_patch.json()["error"]["code"] == "provider_not_found"
            cross_delete = other.delete(
                f"/api/providers/{native['id']}", headers=other_headers
            )
            assert cross_delete.status_code == 404
            other_list = other.get("/api/providers", headers=other_headers).json()
            assert all(item["id"] != native["id"] for item in other_list["items"])


def test_system_provider_read_only_and_delete_in_use(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        system = _system_provider(client, headers)

        for method, path, json_body in (
            ("patch", f"/api/providers/{system['id']}", {"label": "Nope"}),
            ("delete", f"/api/providers/{system['id']}", None),
            ("post", f"/api/providers/{system['id']}/set-default", None),
            ("patch", f"/api/providers/{system['id']}", {"api_key": SECRET}),
        ):
            response = getattr(client, method)(
                path,
                headers=headers,
                **({"json": json_body} if json_body is not None else {}),
            )
            assert response.status_code == 403, (method, path, response.text)
            assert response.json()["error"]["code"] == "system_provider_read_only"

        provider = _create_provider(client, headers)
        unused_delete = client.delete(
            f"/api/providers/{provider['id']}", headers=headers
        )
        assert unused_delete.status_code == 200
        assert unused_delete.json() == {"deleted": True, "id": provider["id"]}
        assert (
            client.get(f"/api/providers/{provider['id']}", headers=headers).status_code
            == 404
        )

        default_provider = _create_provider(
            client, headers, label="Default Candidate", default_model="candidate-model"
        )
        set_default = client.post(
            f"/api/providers/{default_provider['id']}/set-default", headers=headers
        )
        assert set_default.status_code == 200, set_default.text
        assert set_default.json()["is_default"] is True
        settings = client.get("/api/settings/llm", headers=headers).json()
        assert settings == {
            "owner_default_provider_id": default_provider["id"],
            "system_default_provider_id": system["id"],
            "effective_provider_id": default_provider["id"],
            "effective_model": "candidate-model",
        }

        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")
        patched_agent = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "model_config": {
                    "provider_config_id": default_provider["id"],
                    "model": "candidate-model",
                }
            },
        )
        assert patched_agent.status_code == 200, patched_agent.text
        assert patched_agent.json()["effective_model"]["provider_id"] == default_provider["id"]

        blocked = client.delete(
            f"/api/providers/{default_provider['id']}", headers=headers
        )
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "provider_in_use"
        assert set(blocked.json()["error"]["details"]["reasons"]) == {
            "owner_default",
            "agent_model_config",
        }

        cleared = client.put(
            "/api/settings/llm", headers=headers, json={"default_provider_id": None}
        )
        assert cleared.status_code == 200
        assert cleared.json()["owner_default_provider_id"] is None
        assert cleared.json()["effective_provider_id"] == system["id"]
        assert cleared.json()["effective_model"] == "deepseek-chat"

        still_agent = client.delete(
            f"/api/providers/{default_provider['id']}", headers=headers
        )
        assert still_agent.status_code == 409
        assert still_agent.json()["error"]["details"]["reasons"] == [
            "agent_model_config"
        ]

        cleared_agent = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={"model_config": None},
        )
        assert cleared_agent.status_code == 200, cleared_agent.text
        assert cleared_agent.json()["effective_model"]["source"] == "system_default"
        deleted = client.delete(
            f"/api/providers/{default_provider['id']}", headers=headers
        )
        assert deleted.status_code == 200

        # Media providers referenced by an agent_tool_grant cannot be deleted.
        media = _create_provider(
            client,
            headers,
            kind="media",
            label="Mock Media",
            adapter="mock",
            base_url=None,
            default_model="mock-image",
            capabilities={"image": True, "video": True},
        )
        session = get_session_factory()()
        try:
            from app.domain.models import AgentToolGrant

            session.add(
                AgentToolGrant(
                    agent_definition_id=uuid.UUID(nova["id"]),
                    kind="media",
                    provider_config_id=uuid.UUID(media["id"]),
                    toolkit="media",
                    tools=["generate_image"],
                    write_policy="approval",
                    enabled=True,
                )
            )
            session.commit()
        finally:
            session.close()
        media_blocked = client.delete(f"/api/providers/{media['id']}", headers=headers)
        assert media_blocked.status_code == 409
        assert media_blocked.json()["error"]["code"] == "provider_in_use"
        assert media_blocked.json()["error"]["details"]["reasons"] == [
            "agent_tool_grants"
        ]
        execute(
            provider_configured,
            "DELETE FROM agent_tool_grants WHERE provider_config_id = %s",
            (media["id"],),
        )
        media_deleted = client.delete(
            f"/api/providers/{media['id']}", headers=headers
        )
        assert media_deleted.status_code == 200


def test_provider_set_default_switches_and_settings_put(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        first = _create_provider(client, headers, label="First")
        second = _create_provider(client, headers, label="Second", default_model="second-model")

        assert (
            client.post(
                f"/api/providers/{first['id']}/set-default", headers=headers
            ).json()["is_default"]
            is True
        )
        switched = client.post(
            f"/api/providers/{second['id']}/set-default", headers=headers
        )
        assert switched.status_code == 200
        assert switched.json()["is_default"] is True
        listed = client.get("/api/providers", headers=headers).json()
        assert listed["owner_default_provider_id"] == second["id"]
        first_after = client.get(f"/api/providers/{first['id']}", headers=headers).json()
        assert first_after["is_default"] is False

        put = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": first["id"], "default_model": "override-model"},
        )
        assert put.status_code == 200, put.text
        assert put.json() == {
            "owner_default_provider_id": first["id"],
            "system_default_provider_id": _system_provider(client, headers)["id"],
            "effective_provider_id": first["id"],
            "effective_model": "override-model",
        }
        first_patched = client.get(f"/api/providers/{first['id']}", headers=headers).json()
        assert first_patched["default_model"] == "override-model"
        assert first_patched["is_default"] is True

        # Cross-owner and media/disabled providers are rejected by settings PUT.
        with TestClient(create_app()) as other:
            _, _other_cookie, other_headers = _bootstrap(other)
            foreign = _create_provider(other, other_headers, label="Foreign")
            cross = client.put(
                "/api/settings/llm",
                headers=headers,
                json={"default_provider_id": foreign["id"]},
            )
            assert cross.status_code == 404
            assert cross.json()["error"]["code"] == "provider_not_found"

        media = _create_provider(
            client,
            headers,
            kind="media",
            label="Media",
            adapter="mock",
            base_url=None,
            default_model="mock-image",
            capabilities={"image": True, "video": True},
        )
        media_put = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": media["id"]},
        )
        assert media_put.status_code == 422
        assert media_put.json()["error"]["code"] == "validation_error"

        disabled = _create_provider(client, headers, label="Disabled", enabled=False)
        disabled_put = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": disabled["id"]},
        )
        assert disabled_put.status_code == 422
        assert disabled_put.json()["error"]["code"] == "validation_error"

        system_put = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": _system_provider(client, headers)["id"]},
        )
        assert system_put.status_code == 403
        assert system_put.json()["error"]["code"] == "system_provider_read_only"

        null_with_model = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": None, "default_model": "x"},
        )
        assert null_with_model.status_code == 422
        assert null_with_model.json()["error"]["code"] == "validation_error"


def test_mock_media_provider_allows_omitted_or_empty_api_key_ref(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)

        media_base = {
            "kind": "media",
            "label": "Mock Media",
            "adapter": "mock",
            "default_model": "mock-image",
            "capabilities": {"image": True, "video": True},
        }

        omitted = client.post("/api/providers", headers=headers, json=media_base)
        assert omitted.status_code == 201, omitted.text
        omitted_body = omitted.json()
        assert omitted_body["api_key_ref"] == ""
        assert omitted_body["adapter"] == "mock"
        omitted_test = client.post(
            f"/api/providers/{omitted_body['id']}/test", headers=headers
        )
        assert omitted_test.status_code == 200
        assert omitted_test.json()["ok"] is True

        empty = client.post(
            "/api/providers", headers=headers, json={**media_base, "api_key_ref": ""}
        )
        assert empty.status_code == 201, empty.text
        assert empty.json()["api_key_ref"] == ""

        blank_patch = client.patch(
            f"/api/providers/{omitted_body['id']}",
            headers=headers,
            json={"api_key_ref": "   "},
        )
        assert blank_patch.status_code == 200, blank_patch.text
        assert blank_patch.json()["api_key_ref"] == ""

        invalid_ref = client.post(
            "/api/providers",
            headers=headers,
            json={**media_base, "api_key_ref": SECRET},
        )
        assert invalid_ref.status_code == 422
        assert invalid_ref.json()["error"]["code"] == "invalid_api_key_ref"
        assert SECRET not in invalid_ref.text

        # LLM (real adapter) still requires a non-empty allowed secret ref.
        llm_missing = client.post(
            "/api/providers",
            headers=headers,
            json={
                "kind": "llm",
                "label": "Missing ref",
                "adapter": "deepseek",
                "default_model": "deepseek-chat",
                "capabilities": {"tool_calling": True, "structured_output": True},
            },
        )
        assert llm_missing.status_code == 422
        assert llm_missing.json()["error"]["code"] == "validation_error"
        assert llm_missing.json()["error"]["details"]["field"] == "api_key_ref"

        llm_empty = client.post(
            "/api/providers",
            headers=headers,
            json={
                "kind": "llm",
                "label": "Empty ref",
                "adapter": "deepseek",
                "api_key_ref": "",
                "default_model": "deepseek-chat",
                "capabilities": {"tool_calling": True, "structured_output": True},
            },
        )
        assert llm_empty.status_code == 422
        assert llm_empty.json()["error"]["code"] == "validation_error"
        assert llm_empty.json()["error"]["details"]["field"] == "api_key_ref"


def test_provider_test_endpoint_success_failure_and_no_secret_leak(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with MockLLMServer() as mock_llm, TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        # Owner providers may not target loopback or use operator secrets; the
        # system provider stays operable and points at the mock server here.
        provider = _system_provider(client, headers)
        execute(
            provider_configured,
            "UPDATE provider_configs SET adapter = 'openai_like', base_url = %s, "
            "default_model = 'mock-model' WHERE id = %s",
            (mock_llm.base_url, provider["id"]),
        )

        ok = client.post(f"/api/providers/{provider['id']}/test", headers=headers)
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["ok"] is True
        assert body["adapter"] == "openai_like"
        assert body["model"] == "mock-model"
        assert body["error"] is None
        assert isinstance(body["latency_ms"], int)
        assert mock_llm.state.requests
        assert mock_llm.state.requests[-1]["model"] == "mock-model"
        assert mock_llm.state.requests[-1]["has_auth_header"] is True

        override = client.post(
            f"/api/providers/{provider['id']}/test",
            headers=headers,
            json={"model": "other-model"},
        )
        assert override.status_code == 200
        assert override.json()["ok"] is True
        assert override.json()["model"] == "other-model"
        assert mock_llm.state.requests[-1]["model"] == "other-model"

        bad_override = client.post(
            f"/api/providers/{provider['id']}/test",
            headers=headers,
            json={"model": "   "},
        )
        assert bad_override.status_code == 422

        # Failure returns 200 {ok:false} and scrubs the configured secret.
        mock_llm.state.fail_status = 401
        mock_llm.state.fail_message = f"401 unauthorized {SECRET}"
        failed = client.post(f"/api/providers/{provider['id']}/test", headers=headers)
        assert failed.status_code == 200, failed.text
        failed_body = failed.json()
        assert failed_body["ok"] is False
        assert failed_body["error"]["code"] == "provider_auth_failed"
        assert failed_body["error"]["message"]
        assert SECRET not in failed.text
        assert SECRET not in str(failed_body)

        # Missing secret ref fails fast with {ok:false} and no network hit.
        mock_llm.state.fail_status = None
        no_key = _create_provider(
            client,
            headers,
            label="No Key",
            base_url="https://api.example.com/v1",
            api_key_ref="OPENAI_API_KEY",
        )
        before_requests = len(mock_llm.state.requests)
        missing = client.post(f"/api/providers/{no_key['id']}/test", headers=headers)
        assert missing.status_code == 200
        assert missing.json()["ok"] is False
        assert missing.json()["error"]["code"] == "provider_key_missing"
        assert "OPENAI_API_KEY" in missing.json()["error"]["message"]
        assert len(mock_llm.state.requests) == before_requests

        disabled = _create_provider(client, headers, label="Off", enabled=False)
        turned_off = client.post(f"/api/providers/{disabled['id']}/test", headers=headers)
        assert turned_off.status_code == 200
        assert turned_off.json()["ok"] is False
        assert turned_off.json()["error"]["code"] == "provider_disabled"

        media = _create_provider(
            client,
            headers,
            kind="media",
            label="Mock Media",
            adapter="mock",
            base_url=None,
            default_model="mock-image",
            capabilities={"image": True, "video": True},
        )
        media_test = client.post(f"/api/providers/{media['id']}/test", headers=headers)
        assert media_test.status_code == 200
        assert media_test.json() == {
            "ok": True,
            "latency_ms": 0,
            "adapter": "mock",
            "model": "mock-image",
            "error": None,
        }

        allowed_refs = client.get("/api/providers/secret-refs", headers=headers).json()
        assert all(SECRET not in str(item) for item in allowed_refs["items"])
