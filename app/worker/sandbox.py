# ruff: noqa: RUF001 - Chinese error/evidence copy keeps its native punctuation.
"""HTTP client for the internal builder-sandbox (docs/api/11).

Stateless ``POST /internal/build-and-verify``: validates/normalizes dist and
verify payloads, maps HTTP/structured/timeout errors to build error codes and
retries once on 5xx/timeout/internal errors. Structured build/verify failures
(HTTP 200 ``status:"failed"``) are never auto-retried; Nova repair rounds
handle them.
"""

from __future__ import annotations

import base64
import binascii
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from app.domain.pip import is_safe_relative_path
from app.domain.profile import (
    DEFAULT_PROFILE_ID,
    SANDBOX_HTTP_TIMEOUT_SECONDS,
    SANDBOX_REQUEST_LIMITS,
    get_profile,
    profile_for_files,
)

DEFAULT_BASE_URL = "http://builder-sandbox.super-atoms.svc.cluster.local:8080"
DEFAULT_TIMEOUT_SECONDS = SANDBOX_HTTP_TIMEOUT_SECONDS

DEFAULT_LIMITS: dict[str, int] = dict(SANDBOX_REQUEST_LIMITS)

ALLOWED_ERROR_CODES = frozenset(
    {
        "bad_request",
        "limits_exceeded",
        "path_invalid",
        "dependency_not_allowed",
        "build_failed",
        "timeout",
        "verify_failed",
        "internal_error",
    }
)


@dataclass
class SandboxOutcome:
    """Normalized result of one sandbox build-and-verify call."""

    status: str  # "passed" | "failed"
    build_status: str  # "passed" | "failed"
    error: dict[str, Any] | None = None
    build_error: dict[str, Any] | None = None
    duration_ms: int | None = None
    log: str | None = None
    dist: dict[str, Any] | None = None
    verify: dict[str, Any] | None = None
    http_status: int | None = None
    attempts: int = 1


def build_payload(
    *,
    version: Any,
    build_id: Any,
    limits: dict[str, int] | None = None,
    request_id: str | None = None,
    assets: list[dict[str, Any]] | None = None,
    capture_screenshot: bool = False,
    profile_id: str | None = None,
) -> dict[str, Any]:
    """Build the docs/api/11 request body for ``POST /internal/build-and-verify``."""
    raw_files = getattr(version, "files", None)
    files = (
        {str(key): str(value) for key, value in raw_files.items() if isinstance(value, str)}
        if isinstance(raw_files, dict)
        else {}
    )
    resolved_profile_id = profile_id or profile_for_files(files)["id"]
    profile = get_profile(resolved_profile_id)
    profile_defaults = {key: int(profile["limits"][key]) for key in DEFAULT_LIMITS}
    return {
        "request_id": request_id or f"bvr_{uuid.uuid4().hex[:16]}",
        "version_id": str(getattr(version, "id", version)),
        "build_id": str(build_id),
        "profile_id": profile["id"],
        "entry_file": str(getattr(version, "entry_file", None) or profile["entry"]),
        "files": files,
        "assets": list(assets or []),
        "limits": dict(limits or profile_defaults),
        "options": {"capture_screenshot": bool(capture_screenshot)},
    }


def _payload_profile_id(payload: dict[str, Any]) -> str | None:
    raw = payload.get("profile_id")
    if isinstance(raw, str) and raw:
        return raw
    files = payload.get("files")
    if isinstance(files, dict):
        return profile_for_files(files)["id"]
    return None


def _env_base_url() -> str:
    try:
        from app.core.config import get_settings

        value = get_settings().builder_sandbox_url
        if isinstance(value, str) and value.strip():
            return value.strip()
    except Exception:
        pass
    return DEFAULT_BASE_URL


def _env_timeout() -> float:
    raw = os.environ.get("BUILDER_SANDBOX_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 3:
        return str(value)[:200]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value[:300] if isinstance(value, str) else value
    if isinstance(value, dict):
        return {
            str(key): _json_safe(item, depth + 1) for key, item in list(value.items())[:20]
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in list(value)[:20]]
    return str(value)[:200]


def normalize_error(
    raw: Any, default_code: str, default_message: str
) -> dict[str, Any]:
    code = default_code
    message = default_message
    details: Any = None
    if isinstance(raw, dict):
        candidate = raw.get("code")
        if isinstance(candidate, str) and candidate in ALLOWED_ERROR_CODES:
            code = candidate
        if raw.get("message"):
            message = str(raw["message"])[:500]
        if raw.get("details") is not None:
            details = _json_safe(raw["details"])
    # Sandbox-side build timeout (`limits.timeout_ms`) is the primary timeout
    # path; normalize it to the same retryable contract as worker HTTP timeouts.
    if code == "timeout":
        details = {**(details if isinstance(details, dict) else {}), "retryable": True}
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return error


def _normalize_verify_pwa(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    report: dict[str, Any] = {
        key: bool(raw.get(key))
        for key in (
            "ok",
            "secure_context",
            "manifest_linked",
            "manifest_ok",
            "icons_ok",
            "service_worker_registered",
            "offline_shell_ok",
        )
    }
    raw_errors = raw.get("errors")
    report["errors"] = (
        [str(item)[:500] for item in raw_errors[:20]]
        if isinstance(raw_errors, list)
        else []
    )
    return report


def _normalize_verify(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None

    def _entries(key: str, fields: tuple[tuple[str, int], ...]) -> list[dict[str, str]]:
        items = raw.get(key)
        if not isinstance(items, list):
            return []
        out: list[dict[str, str]] = []
        for item in items[:50]:
            if not isinstance(item, dict):
                out.append({name: "" for name, _ in fields})
                continue
            out.append(
                {
                    name: str(item.get(name) or "")[:limit]
                    for name, limit in fields
                }
            )
        return out

    dom_raw = raw.get("dom") if isinstance(raw.get("dom"), dict) else {}
    normalized: dict[str, Any] = {
        "console_errors": _entries(
            "console_errors", (("type", 50), ("text", 500), ("location", 300))
        ),
        "page_errors": _entries("page_errors", (("message", 1000), ("stack", 2000))),
        "failed_requests": [
            {
                "url": str(item.get("url") or "")[:500],
                "method": str(item.get("method") or "")[:50],
                "failure": str(item.get("failure") or "")[:300],
            }
            for item in (raw.get("failed_requests") or [])[:50]
            if isinstance(item, dict)
        ],
        "dom": {
            "title": str(dom_raw.get("title") or "")[:200],
            "text_excerpt": str(dom_raw.get("text_excerpt") or "")[:500],
        },
    }
    pwa = _normalize_verify_pwa(raw.get("pwa"))
    if pwa is not None:
        normalized["pwa"] = pwa
    return normalized


def validate_dist(
    raw: Any, *, limits: dict[str, int] | None = None, profile_id: str | None = None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Validate/normalize sandbox ``dist``; returns ``(dist, error)``."""
    profile = get_profile(profile_id or DEFAULT_PROFILE_ID)
    active_limits = limits or DEFAULT_LIMITS
    profile_limits = profile["limits"]
    max_files = int(active_limits.get("max_dist_files", profile_limits["max_dist_files"]))
    max_bytes = int(active_limits.get("max_dist_bytes", profile_limits["max_dist_bytes"]))
    if not isinstance(raw, dict):
        return None, {
            "code": "build_failed",
            "message": "沙箱未返回有效构建产物",
        }
    files = raw.get("files")
    if not isinstance(files, list) or not files:
        return None, {"code": "build_failed", "message": "沙箱返回的 dist.files 为空"}
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    total_bytes = 0
    for item in files:
        if not isinstance(item, dict):
            return None, {"code": "path_invalid", "message": "dist 条目不合法"}
        path = item.get("path")
        if not isinstance(path, str) or not is_safe_relative_path(path):
            return None, {
                "code": "path_invalid",
                "message": f"dist 路径不合法：{path!r}",
            }
        if path in seen:
            return None, {"code": "path_invalid", "message": f"dist 路径重复：{path}"}
        seen.add(path)
        encoding = item.get("encoding")
        content = item.get("content")
        if encoding == "utf8":
            if not isinstance(content, str):
                return None, {
                    "code": "path_invalid",
                    "message": f"dist 文本内容非法：{path}",
                }
            total_bytes += len(content.encode("utf-8"))
            normalized.append({"path": path, "encoding": "utf8", "content": content})
        elif encoding == "base64":
            if not isinstance(content, str):
                return None, {
                    "code": "path_invalid",
                    "message": f"dist base64 内容非法：{path}",
                }
            compact = "".join(content.split())
            try:
                decoded = base64.b64decode(compact, validate=True)
            except (binascii.Error, ValueError):
                return None, {
                    "code": "path_invalid",
                    "message": f"dist base64 解码失败：{path}",
                }
            total_bytes += len(decoded)
            normalized.append({"path": path, "encoding": "base64", "content": compact})
        else:
            return None, {
                "code": "path_invalid",
                "message": f"dist 编码不合法：{path}",
            }
        if len(normalized) > max_files:
            return None, {
                "code": "limits_exceeded",
                "message": f"dist 文件数超过上限 {max_files}",
            }
        if total_bytes > max_bytes:
            return None, {
                "code": "limits_exceeded",
                "message": f"dist 总大小超过上限 {max_bytes} 字节",
            }
    entry_file = str(profile["entry"])
    if entry_file not in seen:
        return None, {
            "code": "build_failed",
            "message": f"dist 缺少 {entry_file}",
        }
    return {
        "files": normalized,
        "file_count": len(normalized),
        "total_bytes": total_bytes,
    }, None


class SandboxClient:
    """Synchronous sandbox HTTP client with one retry for 5xx/timeout/internal."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout: float | None = None,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
        retries: int = 1,
        limits: dict[str, int] | None = None,
    ) -> None:
        self.base_url = (base_url or _env_base_url()).rstrip("/")
        self.timeout = timeout if timeout is not None else _env_timeout()
        self.retries = max(0, int(retries))
        self.limits = dict(limits or DEFAULT_LIMITS)
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self.timeout, transport=transport)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> SandboxClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def build_and_verify(self, payload: dict[str, Any]) -> SandboxOutcome:
        profile_id = _payload_profile_id(payload)
        url = f"{self.base_url}/internal/build-and-verify"
        attempts_allowed = self.retries + 1
        last_outcome: SandboxOutcome | None = None
        for attempt in range(1, attempts_allowed + 1):
            started = time.monotonic()
            try:
                response = self._client.post(url, json=payload)
            except httpx.TimeoutException:
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error={
                        "code": "timeout",
                        "message": "沙箱构建超时（worker 侧超时限制）",
                        "details": {"retryable": True},
                    },
                    duration_ms=int((time.monotonic() - started) * 1000),
                    http_status=None,
                    attempts=attempt,
                )
                last_outcome = outcome
                if attempt < attempts_allowed:
                    continue
                return outcome
            except httpx.HTTPError as exc:
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error=normalize_error(
                        None,
                        "internal_error",
                        f"沙箱调用失败：{exc.__class__.__name__}",
                    ),
                    duration_ms=int((time.monotonic() - started) * 1000),
                    http_status=None,
                    attempts=attempt,
                )
                last_outcome = outcome
                if attempt < attempts_allowed:
                    continue
                return outcome

            elapsed_ms = int((time.monotonic() - started) * 1000)
            http_status = response.status_code
            if http_status >= 500:
                data: Any = None
                try:
                    data = response.json()
                except ValueError:
                    data = None
                raw_error = data.get("error") if isinstance(data, dict) else None
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error=normalize_error(
                        raw_error, "internal_error", "沙箱内部错误"
                    ),
                    duration_ms=elapsed_ms,
                    http_status=http_status,
                    attempts=attempt,
                )
                last_outcome = outcome
                if attempt < attempts_allowed:
                    continue
                return outcome

            if http_status >= 400:
                data = None
                try:
                    data = response.json()
                except ValueError:
                    data = None
                raw_error = data.get("error") if isinstance(data, dict) else None
                default_code = {
                    400: "bad_request",
                    413: "limits_exceeded",
                    422: "path_invalid",
                }.get(http_status, "bad_request")
                default_message = {
                    400: "沙箱请求非法",
                    413: "请求或产物超出限额",
                    422: "沙箱预检未通过（路径或依赖）",
                }.get(http_status, "沙箱请求失败")
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error=normalize_error(raw_error, default_code, default_message),
                    duration_ms=elapsed_ms,
                    http_status=http_status,
                    attempts=attempt,
                )
                # 4xx are deterministic preflight failures: never retried.
                return outcome

            try:
                data = response.json()
            except ValueError:
                outcome = SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error={
                        "code": "internal_error",
                        "message": "沙箱返回非 JSON 响应",
                    },
                    duration_ms=elapsed_ms,
                    http_status=http_status,
                    attempts=attempt,
                )
                last_outcome = outcome
                if attempt < attempts_allowed:
                    continue
                return outcome
            if not isinstance(data, dict):
                return SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error={"code": "internal_error", "message": "沙箱响应格式非法"},
                    duration_ms=elapsed_ms,
                    http_status=http_status,
                    attempts=attempt,
                )

            top_status = str(data.get("status") or "")
            build_obj = data.get("build") if isinstance(data.get("build"), dict) else {}
            build_error = (
                normalize_error(build_obj.get("error"), "build_failed", "构建失败")
                if build_obj.get("error") is not None
                else None
            )
            duration_ms = build_obj.get("duration_ms")
            if not isinstance(duration_ms, int):
                duration_ms = elapsed_ms
            log = build_obj.get("log") if isinstance(build_obj.get("log"), str) else None
            verify = _normalize_verify(data.get("verify"))

            if top_status == "passed":
                dist, dist_error = validate_dist(
                    data.get("dist"), limits=self.limits, profile_id=profile_id
                )
                if dist_error is not None:
                    return SandboxOutcome(
                        status="failed",
                        build_status="failed",
                        error=dist_error,
                        duration_ms=duration_ms,
                        log=log,
                        http_status=http_status,
                        attempts=attempt,
                    )
                return SandboxOutcome(
                    status="passed",
                    build_status="passed",
                    error=None,
                    build_error=None,
                    duration_ms=duration_ms,
                    log=log,
                    dist=dist,
                    verify=verify,
                    http_status=http_status,
                    attempts=attempt,
                )

            if top_status == "failed":
                top_error = data.get("error")
                error = (
                    normalize_error(top_error, "build_failed", "构建或验证失败")
                    if top_error is not None
                    else build_error
                    or {"code": "build_failed", "message": "构建或验证失败"}
                )
                sandbox_build_status = str(build_obj.get("status") or "")
                if sandbox_build_status == "passed" and error.get("code") == "verify_failed":
                    dist, dist_error = validate_dist(
                        data.get("dist"), limits=self.limits, profile_id=profile_id
                    )
                    if dist_error is not None:
                        return SandboxOutcome(
                            status="failed",
                            build_status="failed",
                            error=dist_error,
                            duration_ms=duration_ms,
                            log=log,
                            verify=verify,
                            http_status=http_status,
                            attempts=attempt,
                        )
                    return SandboxOutcome(
                        status="failed",
                        build_status="passed",
                        error=error,
                        build_error=build_error,
                        duration_ms=duration_ms,
                        log=log,
                        dist=dist,
                        verify=verify,
                        http_status=http_status,
                        attempts=attempt,
                    )
                return SandboxOutcome(
                    status="failed",
                    build_status="failed",
                    error=error,
                    build_error=build_error,
                    duration_ms=duration_ms,
                    log=log,
                    dist=None,
                    verify=verify,
                    http_status=http_status,
                    attempts=attempt,
                )

            # status "error" or unknown: treat as sandbox internal error, retryable once.
            error = normalize_error(
                data.get("error"), "internal_error", "沙箱返回未知状态"
            )
            outcome = SandboxOutcome(
                status="failed",
                build_status="failed",
                error=error,
                duration_ms=duration_ms,
                log=log,
                verify=verify,
                http_status=http_status,
                attempts=attempt,
            )
            last_outcome = outcome
            if attempt < attempts_allowed:
                continue
            return outcome
        assert last_outcome is not None  # pragma: no cover - loop always returns
        return last_outcome


def get_sandbox_client() -> SandboxClient:
    """Factory seam: tests monkeypatch this to inject a fake/MockTransport client."""
    return SandboxClient()
