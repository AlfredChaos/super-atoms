"""W10-FIX-A security regressions: F-01, F-12, F-02 (issue #106)."""

from __future__ import annotations

import socket
import sys
import uuid
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import bootstrap_owner, create_project
from support import execute, query

from app.core.db import get_session_factory
from app.main import create_app

_RUNTIME_SUPPORT_DIR = Path(__file__).resolve().parent / "agent_runtime"
if str(_RUNTIME_SUPPORT_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNTIME_SUPPORT_DIR))

from runtime_support import MockLLMServer  # noqa: E402

SECRET = "sk-test-provider-secret-1234567890"
OWNER_API_REFS = (
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
)


def _bootstrap(client: TestClient):
    body, cookie = bootstrap_cookie(client)
    return body, cookie, owner_headers(cookie)


def _payload(**overrides):
    payload = {
        "kind": "llm",
        "label": "Owner SSRF probe",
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


def _clear_owner_refs(monkeypatch: pytest.MonkeyPatch) -> None:
    for ref in OWNER_API_REFS:
        monkeypatch.delenv(ref, raising=False)


def test_owner_secret_refs_hide_system_refs_and_reject_system_key(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_owner_refs(monkeypatch)
    with TestClient(create_app()) as client:
        _body, _cookie, headers = _bootstrap(client)

        refs = client.get("/api/providers/secret-refs", headers=headers)
        assert refs.status_code == 200, refs.text
        assert SECRET not in refs.text
        items = refs.json()["items"]
        names = {item["ref"] for item in items}
        assert "SYSTEM_LLM_API_KEY" not in names
        assert "OPENAI_API_KEY" in names
        assert all(item["configured"] is False for item in items)

        created = client.post("/api/providers", headers=headers, json=_payload())
        assert created.status_code == 201, created.text
        provider_id = created.json()["id"]

        for response in (
            client.post(
                "/api/providers",
                headers=headers,
                json=_payload(api_key_ref="SYSTEM_LLM_API_KEY"),
            ),
            client.patch(
                f"/api/providers/{provider_id}",
                headers=headers,
                json={"api_key_ref": "SYSTEM_LLM_API_KEY"},
            ),
        ):
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "invalid_api_key_ref"
            assert SECRET not in response.text

        system = next(
            item
            for item in client.get("/api/providers", headers=headers).json()["items"]
            if item["scope"] == "system"
        )
        assert system["api_key_ref"] == "SYSTEM_LLM_API_KEY"


def test_owner_base_url_rejects_private_loopback_and_metadata_targets(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_owner_refs(monkeypatch)
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "innocent.example":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    ("10.1.2.3", port),
                )
            ]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("app.domain.providers.socket.getaddrinfo", fake_getaddrinfo)

    blocked_urls = (
        "http://127.0.0.1:9999/v1",
        "https://localhost/v1",
        "https://10.0.0.5/v1",
        "https://172.16.0.5/v1",
        "https://192.168.1.10/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://0.0.0.0/v1",
        "https://[::1]/v1",
        "https://[fe80::1]/v1",
        "https://[fc00::1]/v1",
        "https://innocent.example/v1",
    )
    with TestClient(create_app()) as client:
        _body, _cookie, headers = _bootstrap(client)
        for url in blocked_urls:
            response = client.post(
                "/api/providers", headers=headers, json=_payload(base_url=url)
            )
            assert response.status_code == 422, (url, response.text)
            assert response.json()["error"]["code"] == "invalid_base_url", url

        public = client.post(
            "/api/providers",
            headers=headers,
            json=_payload(base_url="https://api.example.com/v1"),
        )
        assert public.status_code == 201, public.text


def test_owner_runtime_cannot_resolve_system_secret_and_no_leak(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_owner_refs(monkeypatch)
    from app.agent_runtime.errors import ProviderResolutionError
    from app.agent_runtime.models import resolve_secret
    from app.domain.models import ProviderConfig

    with pytest.raises(ProviderResolutionError) as exc:
        resolve_secret("SYSTEM_LLM_API_KEY", scope="owner")
    assert exc.value.code == "provider_key_missing"
    assert SECRET not in str(exc.value)
    assert resolve_secret("SYSTEM_LLM_API_KEY", scope="system") == SECRET

    with MockLLMServer() as mock_llm, TestClient(create_app()) as client:
        _body, _cookie, headers = _bootstrap(client)
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]

        session = get_session_factory()()
        try:
            legacy = ProviderConfig(
                id=uuid.uuid4(),
                kind="llm",
                scope="owner",
                owner_token_hash=owner_hash,
                adapter="openai_like",
                label="Legacy owner provider",
                base_url="https://api.example.com/v1",
                api_key_ref="SYSTEM_LLM_API_KEY",
                default_model="mock-model",
                params={},
                capabilities={"tool_calling": True, "structured_output": True},
                enabled=True,
                is_default=False,
                read_only=False,
            )
            loopback = ProviderConfig(
                id=uuid.uuid4(),
                kind="llm",
                scope="owner",
                owner_token_hash=owner_hash,
                adapter="openai_like",
                label="Loopback owner provider",
                base_url=mock_llm.base_url,
                api_key_ref="SYSTEM_LLM_API_KEY",
                default_model="mock-model",
                params={},
                capabilities={"tool_calling": True, "structured_output": True},
                enabled=True,
                is_default=False,
                read_only=False,
            )
            session.add_all([legacy, loopback])
            session.commit()
            legacy_id, loopback_id = str(legacy.id), str(loopback.id)
        finally:
            session.close()

        legacy_probe = client.post(
            f"/api/providers/{legacy_id}/test", headers=headers
        )
        assert legacy_probe.status_code == 200, legacy_probe.text
        assert legacy_probe.json()["ok"] is False
        assert legacy_probe.json()["error"]["code"] == "provider_key_missing"
        assert SECRET not in legacy_probe.text
        assert mock_llm.state.requests == []

        loopback_probe = client.post(
            f"/api/providers/{loopback_id}/test", headers=headers
        )
        assert loopback_probe.status_code == 200, loopback_probe.text
        assert loopback_probe.json()["ok"] is False
        assert loopback_probe.json()["error"]["code"] == "provider_config_invalid"
        assert SECRET not in loopback_probe.text
        assert mock_llm.state.requests == []

        # The system provider can still use the operator secret against the mock.
        system = next(
            item
            for item in client.get("/api/providers", headers=headers).json()["items"]
            if item["scope"] == "system"
        )
        execute(
            provider_configured,
            "UPDATE provider_configs SET adapter = 'openai_like', base_url = %s "
            "WHERE id = %s",
            (mock_llm.base_url, system["id"]),
        )
        system_probe = client.post(
            f"/api/providers/{system['id']}/test", headers=headers
        )
        assert system_probe.status_code == 200, system_probe.text
        assert system_probe.json()["ok"] is True
        assert SECRET not in system_probe.text
        assert len(mock_llm.state.requests) == 1
        assert (
            mock_llm.state.requests[-1]["headers"]["authorization"]
            == f"Bearer {SECRET}"
        )


def test_webhook_oversized_numeric_timestamp_returns_401(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.webhooks._enqueue_process_inbox", lambda **_: 1)
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, db_url, name="W10-FIX webhook")
        created = client.post(
            f"/api/projects/{project['id']}/webhooks",
            headers=headers,
            json={"label": "Oversized timestamp"},
        )
        assert created.status_code == 201, created.text
        webhook_id = created.json()["webhook"]["id"]

        raw = b'{"text":"oversized timestamp"}'
        for value in ("1" * 5000, "9" * 21):
            response = client.post(
                f"/api/webhooks/{webhook_id}",
                content=raw,
                headers={
                    "Content-Type": "application/json",
                    "X-Super-Atoms-Timestamp": value,
                },
            )
            assert response.status_code == 401, response.text
            assert response.json()["error"]["code"] == "webhook_timestamp_invalid"


def _csp_directives(csp: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for chunk in csp.split(";"):
        parts = chunk.strip().split()
        if not parts:
            continue
        directives[parts[0]] = parts[1:]
    return directives


def _test_settings(**overrides: object):
    from app.core.config import Settings

    values: dict[str, object] = {
        "database_url": "postgresql://postgres@127.0.0.1:1/unused",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_dashboard_security_headers_cover_baseline_directives() -> None:
    from app.api.app_host import dashboard_csp, dashboard_security_headers

    settings = _test_settings(public_app_domain="Apps.Example.Test.")
    headers = dashboard_security_headers(settings)
    csp = headers["content-security-policy"]
    assert csp == dashboard_csp(settings)
    for directive in (
        "default-src 'self'",
        "script-src 'self' https://static.cloudflareinsights.com",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
        "frame-src https://*.apps.example.test",
    ):
        assert directive in csp
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"


def test_dashboard_frame_src_only_allows_configured_app_subdomains() -> None:
    from app.api.app_host import dashboard_security_headers

    settings = _test_settings(
        public_app_domain="Apps.Example.Test.",
        public_base_url="https://super-atoms.apps.example.test",
    )
    csp = dashboard_security_headers(settings)["content-security-policy"]
    assert _csp_directives(csp)["frame-src"] == ["https://*.apps.example.test"]

    # Derived from configuration, not a fixed production domain.
    other = _test_settings(public_app_domain="preview.example.org")
    other_csp = dashboard_security_headers(other)["content-security-policy"]
    other_frame_src = _csp_directives(other_csp)["frame-src"]
    assert other_frame_src == ["https://*.preview.example.org"]
    assert "apps.example.test" not in other_csp

    # No arbitrary origins: only an https single-wildcard subdomain source.
    for token in other_frame_src:
        assert token.startswith("https://*.")
        assert token.count("://") == 1
        assert token not in {"*", "https:", "http:", "data:", "blob:"}


def test_dashboard_frame_src_fails_closed_without_configured_domain() -> None:
    from app.api.app_host import dashboard_csp, dashboard_security_headers

    assert _csp_directives(dashboard_csp(None))["frame-src"] == ["'none'"]
    headers = dashboard_security_headers(None)
    assert _csp_directives(headers["content-security-policy"])["frame-src"] == ["'none'"]


def test_app_subdomain_csp_is_not_loosened_by_dashboard_frame_src() -> None:
    from app.api.app_host import app_security_headers, dashboard_csp

    settings = _test_settings(
        public_base_url="https://super-atoms.example.test",
        public_app_domain="apps.example.test",
    )
    app_csp = app_security_headers(settings)["content-security-policy"]
    assert app_csp == (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "font-src 'self' data:; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "frame-ancestors 'self' https://super-atoms.example.test "
        "https://super-atoms.apps.example.test"
    )
    directives = _csp_directives(app_csp)
    assert "frame-src" not in directives
    assert "cloudflareinsights" not in app_csp
    assert "https://*.apps.example.test" not in app_csp
    assert dashboard_csp(settings).endswith("frame-ancestors 'none'")
