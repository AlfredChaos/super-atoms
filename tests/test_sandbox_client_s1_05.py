
"""Offline unit tests for the builder-sandbox HTTP client (S1-05)."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any, ClassVar

import httpx

from app.worker.sandbox import (
    DEFAULT_LIMITS,
    SandboxClient,
    build_payload,
    validate_dist,
)


def _passed_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "request_id": "bvr_1",
        "version_id": "v1",
        "build_id": "b1",
        "status": "passed",
        "build": {"status": "passed", "duration_ms": 123, "log": "vite build ok", "error": None},
        "dist": {
            "files": [
                {"path": "index.html", "encoding": "utf8", "content": "<!doctype html>"},
                {"path": "assets/app.js", "encoding": "utf8", "content": "console.log(1)"},
                {
                    "path": "assets/logo.png",
                    "encoding": "base64",
                    "content": base64.b64encode(b"PNGDATA").decode(),
                },
            ],
            "file_count": 3,
            "total_bytes": 999,
        },
        "verify": {
            "console_errors": [],
            "page_errors": [],
            "failed_requests": [],
            "dom": {"title": "待办清单", "text_excerpt": "待办清单 添加"},
        },
        "error": None,
    }
    body.update(overrides)
    return body


def _make_client(responses: list[Any]) -> tuple[SandboxClient, dict[str, Any]]:
    state: dict[str, Any] = {"calls": 0, "requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        state["requests"].append(json.loads(request.content.decode("utf-8")))
        item = responses[min(state["calls"] - 1, len(responses) - 1)]
        if isinstance(item, Exception):
            raise item
        status, payload = item
        if isinstance(payload, str):
            return httpx.Response(status, text=payload)
        return httpx.Response(status, json=payload)

    transport = httpx.MockTransport(handler)
    return (
        SandboxClient(base_url="http://sandbox.test", transport=transport, retries=1),
        state,
    )


def _payload() -> dict[str, Any]:
    return {
        "request_id": "bvr_1",
        "version_id": "v1",
        "build_id": "b1",
        "entry_file": "index.html",
        "files": {"index.html": "<!doctype html>", "package.json": "{}"},
        "assets": [],
        "limits": dict(DEFAULT_LIMITS),
        "options": {"capture_screenshot": False},
    }


def test_passed_response_normalizes_dist_and_verify() -> None:
    client, state = _make_client([(200, _passed_body())])
    outcome = client.build_and_verify(_payload())
    assert outcome.status == "passed"
    assert outcome.build_status == "passed"
    assert outcome.error is None
    assert outcome.attempts == 1
    assert outcome.duration_ms == 123
    assert outcome.log == "vite build ok"
    assert outcome.dist is not None
    assert outcome.dist["file_count"] == 3
    expected_bytes = len("<!doctype html>") + len("console.log(1)") + len(b"PNGDATA")
    assert outcome.dist["total_bytes"] == expected_bytes
    assert outcome.verify == {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "待办清单", "text_excerpt": "待办清单 添加"},
    }
    sent = state["requests"][0]
    assert sent["limits"] == DEFAULT_LIMITS
    assert sent["assets"] == []


def test_worker_sandbox_base_url_uses_settings_and_env_override(
    monkeypatch,
) -> None:
    from app.core.config import reset_settings_cache
    from app.worker.sandbox import DEFAULT_BASE_URL, _env_base_url

    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.delenv("BUILDER_SANDBOX_URL", raising=False)
    reset_settings_cache()
    try:
        assert _env_base_url() == DEFAULT_BASE_URL
        monkeypatch.setenv("BUILDER_SANDBOX_URL", " http://127.0.0.1:8180 ")
        reset_settings_cache()
        assert _env_base_url() == "http://127.0.0.1:8180"
        client = SandboxClient(retries=0)
        try:
            assert client.base_url == "http://127.0.0.1:8180"
        finally:
            client.close()
    finally:
        reset_settings_cache()


def test_worker_sandbox_base_url_empty_env_falls_back_to_default(
    monkeypatch,
) -> None:
    from app.core.config import reset_settings_cache
    from app.worker.sandbox import DEFAULT_BASE_URL, _env_base_url

    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.setenv("BUILDER_SANDBOX_URL", "   ")
    reset_settings_cache()
    try:
        assert _env_base_url() == DEFAULT_BASE_URL
    finally:
        reset_settings_cache()


def test_build_payload_defaults_and_limits() -> None:
    class FakeVersion:
        id = uuid.UUID("11111111-1111-1111-1111-111111111111")
        files: ClassVar[dict[str, str]] = {
            "index.html": "<html>",
            "src/App.tsx": "export default () => null",
        }
        entry_file = "index.html"

    payload = build_payload(version=FakeVersion(), build_id="b_1")
    assert payload["request_id"].startswith("bvr_")
    assert payload["version_id"] == str(FakeVersion.id)
    assert payload["build_id"] == "b_1"
    assert payload["entry_file"] == "index.html"
    assert payload["files"] == FakeVersion.files
    assert payload["assets"] == []
    assert payload["limits"] == DEFAULT_LIMITS
    assert payload["limits"]["timeout_ms"] == 120000
    assert payload["options"] == {"capture_screenshot": False}
    custom = build_payload(
        version=FakeVersion(),
        build_id="b_1",
        limits={"max_files": 10},
        assets=[{"path": "public/assets/a.png"}],
        capture_screenshot=True,
    )
    assert custom["limits"] == {"max_files": 10}
    assert custom["options"]["capture_screenshot"] is True
    assert custom["assets"] == [{"path": "public/assets/a.png"}]


def test_build_payload_derives_and_overrides_profile_id() -> None:
    class FakeVersion:
        id = uuid.UUID("22222222-2222-2222-2222-222222222222")
        entry_file = "index.html"
        files: ClassVar[dict[str, str]] = {
            "index.html": "<html>",
            "package.json": "{}",
        }

    l1_payload = build_payload(version=FakeVersion(), build_id="b_1")
    assert l1_payload["profile_id"] == "l1-react-vite-ts"

    FakeVersion.files = {
        "index.html": "<html>",
        "styles.css": "body{}",
        "app.js": "localStorage.setItem('k','v')",
    }
    l0_payload = build_payload(version=FakeVersion(), build_id="b_1")
    assert l0_payload["profile_id"] == "l0-static"
    assert l0_payload["entry_file"] == "index.html"

    # manifest.webmanifest/sw.js alone must not switch L0/L1 fallback detection to L2.
    FakeVersion.files = {
        "index.html": "<html>",
        "styles.css": "body{}",
        "app.js": "localStorage.setItem('k','v')",
        "manifest.webmanifest": "{}",
        "sw.js": "// noop\n",
    }
    l0_with_pwa_files = build_payload(version=FakeVersion(), build_id="b_1")
    assert l0_with_pwa_files["profile_id"] == "l0-static"

    FakeVersion.files = {
        "index.html": "<html>",
        "package.json": "{}",
        "src/App.tsx": "export default () => null",
        "public/sw.js": "self.addEventListener('fetch', () => {})",
        "public/manifest.webmanifest": "{}",
    }
    l1_with_sw = build_payload(version=FakeVersion(), build_id="b_1")
    assert l1_with_sw["profile_id"] == "l1-react-vite-ts"

    explicit = build_payload(
        version=FakeVersion(), build_id="b_1", profile_id="l1-react-vite-ts"
    )
    assert explicit["profile_id"] == "l1-react-vite-ts"

    dist, error = validate_dist(
        {"files": [{"path": "index.html", "encoding": "utf8", "content": "<html>"}]},
        profile_id="l0-static",
    )
    assert error is None and dist is not None and dist["file_count"] == 1


def test_http_4xx_error_code_mapping_and_no_retry() -> None:
    cases = [
        (
            400,
            {"error": {"code": "bad_request", "message": "bad"}, "request_id": "r"},
            "bad_request",
        ),
        (
            413,
            {"error": {"code": "limits_exceeded", "message": "too large"}, "request_id": "r"},
            "limits_exceeded",
        ),
        (
            422,
            {
                "error": {"code": "dependency_not_allowed", "message": "evil-pkg"},
                "request_id": "r",
            },
            "dependency_not_allowed",
        ),
        (
            422,
            {"error": {"code": "path_invalid", "message": ".."}, "request_id": "r"},
            "path_invalid",
        ),
        (413, {"message": "no structured code"}, "limits_exceeded"),
        (422, {"message": "no structured code"}, "path_invalid"),
        (400, "not json at all", "bad_request"),
    ]
    for status_code, body, expected_code in cases:
        client, state = _make_client([(status_code, body)])
        outcome = client.build_and_verify(_payload())
        assert outcome.status == "failed"
        assert outcome.build_status == "failed"
        assert outcome.error is not None
        assert outcome.error["code"] == expected_code, (status_code, body, outcome.error)
        assert outcome.http_status == status_code
        assert outcome.dist is None
        assert state["calls"] == 1


def test_http_422_dependency_not_allowed_preserves_details() -> None:
    error = {
        "code": "dependency_not_allowed",
        "message": (
            "package.json contains rejected dependencies: "
            "react@^18.2.0 (cached 19.3.1; use react@19.3.1)"
        ),
        "details": {
            "rejected": [
                {
                    "name": "react",
                    "requested": "^18.2.0",
                    "reason": "version not covered by offline cache",
                    "cached_version": "19.3.1",
                    "accepted_range": "^19.3.1",
                    "suggestion": "react@19.3.1",
                }
            ],
            "allowed": ["react", "react-dom"],
        },
    }
    client, state = _make_client([(422, {"error": error, "request_id": "bvr_1"})])
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 1
    assert outcome.status == "failed"
    assert outcome.build_status == "failed"
    assert outcome.http_status == 422
    assert outcome.error is not None
    assert outcome.error["code"] == "dependency_not_allowed"
    rejected = outcome.error["details"]["rejected"][0]
    assert rejected["name"] == "react"
    assert rejected["cached_version"] == "19.3.1"
    assert rejected["suggestion"] == "react@19.3.1"
    assert outcome.dist is None


def test_http_500_retries_once_then_fails_internal_error() -> None:
    client, state = _make_client(
        [
            (500, {"error": {"code": "internal_error", "message": "boom"}}),
            (500, {"error": {"code": "internal_error", "message": "boom"}}),
        ]
    )
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 2
    assert outcome.attempts == 2
    assert outcome.status == "failed"
    assert outcome.error["code"] == "internal_error"
    assert outcome.http_status == 500


def test_http_500_then_passed_recovers() -> None:
    client, state = _make_client(
        [(500, {"error": {"code": "internal_error"}}), (200, _passed_body())]
    )
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 2
    assert outcome.status == "passed"
    assert outcome.attempts == 2


def test_timeout_retries_once_and_maps_timeout() -> None:
    request = httpx.Request("POST", "http://sandbox.test/internal/build-and-verify")
    timeout = httpx.ReadTimeout("timed out", request=request)
    client, state = _make_client([timeout, timeout])
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 2
    assert outcome.status == "failed"
    assert outcome.error["code"] == "timeout"
    assert outcome.build_status == "failed"

    client2, state2 = _make_client([timeout, (200, _passed_body())])
    outcome2 = client2.build_and_verify(_payload())
    assert state2["calls"] == 2
    assert outcome2.status == "passed"
    assert outcome2.attempts == 2


def test_structured_build_failure_is_not_retried() -> None:
    body = {
        "request_id": "bvr_1",
        "version_id": "v1",
        "build_id": "b1",
        "status": "failed",
        "build": {
            "status": "failed",
            "duration_ms": 50,
            "log": "error TS2304",
            "error": {
                "code": "build_failed",
                "message": "tsc failed",
                "details": {"stage": "build"},
            },
        },
        "dist": None,
        "verify": None,
        "error": None,
    }
    client, state = _make_client([(200, body)])
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 1
    assert outcome.status == "failed"
    assert outcome.build_status == "failed"
    assert outcome.error["code"] == "build_failed"
    assert outcome.error["details"] == {"stage": "build"}
    assert outcome.build_error is not None
    assert outcome.dist is None
    assert outcome.verify is None


def test_structured_verify_failed_keeps_build_passed_and_dist() -> None:
    verify = {
        "console_errors": [{"type": "error", "text": "Uncaught boom", "location": "app.js:1"}],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "待办清单", "text_excerpt": "内容"},
        "pwa": {
            "ok": False,
            "secure_context": True,
            "manifest_linked": True,
            "manifest_ok": False,
            "icons_ok": True,
            "service_worker_registered": False,
            "offline_shell_ok": False,
            "errors": ["manifest.display must be standalone", "service worker not ready"],
        },
    }
    body = {
        "request_id": "bvr_1",
        "version_id": "v1",
        "build_id": "b1",
        "status": "failed",
        "build": {"status": "passed", "duration_ms": 88, "log": "ok", "error": None},
        "dist": _passed_body()["dist"],
        "verify": verify,
        "error": {
            "code": "verify_failed",
            "message": "页面验证发现硬错误",
            "details": {"console_errors": 1, "page_errors": 0, "failed_requests": 0},
        },
    }
    client, state = _make_client([(200, body)])
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 1
    assert outcome.status == "failed"
    assert outcome.build_status == "passed"
    assert outcome.error["code"] == "verify_failed"
    assert outcome.dist is not None
    assert outcome.verify["console_errors"][0]["text"] == "Uncaught boom"
    assert outcome.verify["pwa"]["ok"] is False
    assert outcome.verify["pwa"]["manifest_ok"] is False
    assert outcome.verify["pwa"]["service_worker_registered"] is False
    assert outcome.verify["pwa"]["errors"] == [
        "manifest.display must be standalone",
        "service worker not ready",
    ]
    assert outcome.duration_ms == 88


def test_status_error_retries_once_and_maps_internal_error() -> None:
    body = {
        "request_id": "bvr_1",
        "status": "error",
        "error": {"code": "internal_error", "message": "sandbox crashed"},
    }
    client, state = _make_client([(200, body), (200, body)])
    outcome = client.build_and_verify(_payload())
    assert state["calls"] == 2
    assert outcome.status == "failed"
    assert outcome.error["code"] == "internal_error"


def test_dist_validation_limits_and_paths() -> None:
    files = [{"path": "index.html", "encoding": "utf8", "content": "x"}]
    dist, error = validate_dist({"files": files})
    assert error is None and dist["file_count"] == 1 and dist["total_bytes"] == 1

    _, error = validate_dist({"files": []})
    assert error["code"] == "build_failed"

    _, error = validate_dist(
        {"files": [{"path": "assets/app.js", "encoding": "utf8", "content": "x"}]}
    )
    assert error["code"] == "build_failed"

    _, error = validate_dist(
        {"files": [*files, {"path": "../evil.js", "encoding": "utf8", "content": "x"}]}
    )
    assert error["code"] == "path_invalid"

    _, error = validate_dist(
        {"files": [*files, {"path": "assets/a.png", "encoding": "base64", "content": "!!!"}]}
    )
    assert error["code"] == "path_invalid"

    _, error = validate_dist({"files": files}, limits={"max_dist_files": 0, "max_dist_bytes": 10})
    assert error["code"] == "limits_exceeded"

    _, error = validate_dist({"files": files}, limits={"max_dist_files": 10, "max_dist_bytes": 0})
    assert error["code"] == "limits_exceeded"


def _add_custom_entry_profile(monkeypatch: Any) -> str:
    import copy

    from app.domain.profile import PROFILES, get_profile

    profile = copy.deepcopy(get_profile("l0-static"))
    profile["id"] = "l0-custom-entry"
    profile["entry"] = "app.html"
    profile["build"]["required_output"] = ["dist/app.html"]
    profile["acceptance"]["static"]["required_files"] = ["app.html"]
    monkeypatch.setitem(PROFILES, profile["id"], profile)
    return str(profile["id"])


def test_build_and_verify_validates_dist_with_payload_profile_entry(
    monkeypatch: Any,
) -> None:
    profile_id = _add_custom_entry_profile(monkeypatch)
    body = _passed_body()
    body["dist"] = {
        "files": [
            {"path": "app.html", "encoding": "utf8", "content": "<!doctype html>"},
            {"path": "assets/app.js", "encoding": "utf8", "content": "console.log(1)"},
        ]
    }
    payload = {**_payload(), "profile_id": profile_id}
    client, state = _make_client([(200, body)])
    outcome = client.build_and_verify(payload)
    assert outcome.status == "passed"
    assert outcome.error is None
    assert outcome.dist is not None and outcome.dist["file_count"] == 2
    assert state["requests"][0]["profile_id"] == profile_id

    # The same payload/draft must not be validated against the L1 default entry.
    client_default, _ = _make_client([(200, _passed_body())])
    rejected = client_default.build_and_verify(payload)
    assert rejected.status == "failed"
    assert rejected.error == {"code": "build_failed", "message": "dist 缺少 app.html"}


def test_build_and_verify_verify_failed_uses_payload_profile_entry(
    monkeypatch: Any,
) -> None:
    profile_id = _add_custom_entry_profile(monkeypatch)
    body = {
        "status": "failed",
        "build": {"status": "passed", "duration_ms": 12, "log": "ok", "error": None},
        "dist": {
            "files": [
                {"path": "app.html", "encoding": "utf8", "content": "<!doctype html>"}
            ]
        },
        "verify": {
            "console_errors": [],
            "page_errors": [],
            "failed_requests": [],
            "dom": {"title": "t", "text_excerpt": "x"},
        },
        "error": {"code": "verify_failed", "message": "验证失败"},
    }
    payload = {**_payload(), "profile_id": profile_id}
    client, state = _make_client([(200, body)])
    outcome = client.build_and_verify(payload)
    assert state["calls"] == 1
    assert outcome.status == "failed"
    assert outcome.build_status == "passed"
    assert outcome.error is not None and outcome.error["code"] == "verify_failed"
    assert outcome.dist is not None and outcome.dist["file_count"] == 1


def test_oversized_dist_response_maps_limits_exceeded() -> None:
    big_files = [{"path": "index.html", "encoding": "utf8", "content": "x" * 10} for _ in range(3)]
    # Duplicate paths are invalid; build a distinct oversized file list instead.
    big_files = [
        {"path": f"assets/f{i}.js", "encoding": "utf8", "content": "x"} for i in range(5)
    ] + [{"path": "index.html", "encoding": "utf8", "content": "x"}]
    body = _passed_body()
    body["dist"] = {"files": big_files}
    client = SandboxClient(
        base_url="http://sandbox.test",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)),
        retries=0,
        limits={**DEFAULT_LIMITS, "max_dist_files": 3},
    )
    outcome = client.build_and_verify(_payload())
    assert outcome.status == "failed"
    assert outcome.error["code"] == "limits_exceeded"
    assert outcome.dist is None
