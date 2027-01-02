"""Host routing middleware: app subdomains, static dist, /sdk.js and headers.

Runs inside ``RequestIdMiddleware`` (so every response still carries
``X-Request-Id``) and outside ``OriginCheckMiddleware`` /
``FrontendStaticMiddleware`` so that:

- dashboard Hosts keep existing API/SPA/static behavior; ``/api/apps/*`` always
  404 ``namespace_host_mismatch``; ``/sdk.js`` is not served.
- app Hosts (``pv-*`` / ``<slug>`` under ``PUBLIC_APP_DOMAIN``) serve the
  version's ``artifacts.files`` dist with CSP/no-store/immutable caching, never
  set ``sa_owner`` cookies, reject owner APIs with 401 ``unauthorized`` and
  expose ``/sdk.js`` plus ``/api/apps/{namespace}/state``.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.compression import accepts_gzip, gzip_bytes, is_compressible_type
from app.api.static import media_type_for_name
from app.core.config import Settings, get_settings
from app.core.context import get_request_id
from app.core.db import session_scope
from app.core.errors import error_envelope
from app.domain.host import (
    HostRoute,
    app_domain,
    classify_host,
    dashboard_origin,
    preview_is_expired,
    resolve_app_version,
    resolve_app_version_with_artifact,
)
from app.domain.models import Artifact, Version

logger = logging.getLogger("super_atoms.host")

SDK_PATH = Path(__file__).resolve().parents[1] / "static" / "sdk.js"
SDK_CONTENT_TYPE = "application/javascript; charset=utf-8"
ASSET_CACHE_MAX = 32

_ASSET_CACHE_LOCK = threading.Lock()
_ASSET_CACHE: OrderedDict[tuple[Any, ...], dict[str, bytes]] = OrderedDict()
DIST_GZIP_CACHE_MAX = 128
_DIST_GZIP_CACHE: OrderedDict[tuple[Any, ...], bytes] = OrderedDict()


@lru_cache(maxsize=1)
def sdk_script_bytes() -> bytes:
    return SDK_PATH.read_bytes()


def clear_app_asset_cache() -> None:
    """Drop cached decoded dist files (tests / future hot reload)."""
    with _ASSET_CACHE_LOCK:
        _ASSET_CACHE.clear()
        _DIST_GZIP_CACHE.clear()


def dashboard_frame_src(settings: Settings | None) -> str:
    """``frame-src`` limited to preview/publish subdomains of PUBLIC_APP_DOMAIN.

    CSP host-source ``https://*.<domain>`` matches subdomains at any depth;
    real app hosts only resolve at a single level because DNS/Ingress wildcards
    and TLS cover one level (see ``app_url`` / docs HA-12). Falls back to
    ``'none'`` only when settings are unavailable (``None``), since the default
    ``Settings.public_app_domain`` always yields a configured domain.
    """
    domain = app_domain(settings)
    return f"https://*.{domain}" if domain else "'none'"


def dashboard_csp(settings: Settings | None = None) -> str:
    return (
        "default-src 'self'; "
        "script-src 'self' https://static.cloudflareinsights.com; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "font-src 'self' data:; "
        "connect-src 'self' https://cloudflareinsights.com https://*.cloudflareinsights.com; "
        f"frame-src {dashboard_frame_src(settings)}; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )


def dashboard_security_headers(settings: Settings | None = None) -> dict[str, str]:
    """Dashboard CSP + baseline hardening headers (Cloudflare Insights allowed)."""
    return {
        "content-security-policy": dashboard_csp(settings),
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
    }


def app_security_headers(settings: Settings) -> dict[str, str]:
    domain = app_domain(settings)
    ancestors = ["'self'"]
    candidates = [dashboard_origin(settings)]
    if domain:
        candidates.append(f"https://super-atoms.{domain}")
    for origin in candidates:
        if origin and origin not in ancestors:
            ancestors.append(origin)
    csp = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "font-src 'self' data:; "
        "object-src 'none'; "
        "base-uri 'none'; "
        f"frame-ancestors {' '.join(ancestors)}"
    )
    return {
        "content-security-policy": csp,
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
    }


def _is_safe_dist_path(path: str) -> bool:
    if not path or len(path) > 1024 or "\x00" in path or "\\" in path:
        return False
    if path.startswith("/") or path.startswith("~"):
        return False
    for part in path.split("/"):
        if part in ("", ".", "..") or part.startswith("."):
            return False
        if any(ord(char) < 32 for char in part):
            return False
        if part.lower() in ("node_modules", "dist", ".git"):
            return False
    return True


def decode_artifact_files(files: Any) -> dict[str, bytes]:
    """Decode ``Artifact.files`` entries into ``{relative_path: bytes}``."""
    decoded: dict[str, bytes] = {}
    if not isinstance(files, list):
        return decoded
    for item in files:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        if not isinstance(path, str) or not _is_safe_dist_path(path):
            continue
        encoding = item.get("encoding")
        content = item.get("content")
        if encoding == "utf8" and isinstance(content, str):
            decoded[path] = content.encode("utf-8")
        elif encoding == "base64" and isinstance(content, str):
            try:
                decoded[path] = base64.b64decode("".join(content.split()), validate=True)
            except Exception:
                continue
    return decoded


def _dist_cache_key(
    version: Version, artifact_meta: tuple[Any, Any, Any, Any]
) -> tuple[Any, ...]:
    artifact_id, created_at, file_count, total_bytes = artifact_meta
    return (
        str(version.id),
        str(artifact_id),
        version.updated_at,
        created_at,
        int(file_count),
        int(total_bytes),
    )


def load_app_dist_entry(
    session: Any,
    version: Version,
    artifact_meta: tuple[Any, Any, Any, Any] | None,
) -> tuple[dict[str, bytes] | None, tuple[Any, ...] | None]:
    """Return ``(decoded_dist, cache_key)`` for pre-resolved artifact metadata."""
    if artifact_meta is None:
        return None, None
    artifact_id = artifact_meta[0]
    cache_key = _dist_cache_key(version, artifact_meta)
    with _ASSET_CACHE_LOCK:
        cached = _ASSET_CACHE.get(cache_key)
        if cached is not None:
            _ASSET_CACHE.move_to_end(cache_key)
            return cached, cache_key
    files = session.scalar(select(Artifact.files).where(Artifact.id == artifact_id))
    decoded = decode_artifact_files(files)
    if not decoded:
        return None, None
    with _ASSET_CACHE_LOCK:
        _ASSET_CACHE[cache_key] = decoded
        _ASSET_CACHE.move_to_end(cache_key)
        while len(_ASSET_CACHE) > ASSET_CACHE_MAX:
            _ASSET_CACHE.popitem(last=False)
    return decoded, cache_key


def _gzip_dist_body(
    body: bytes,
    *,
    relative: str,
    scope: Scope,
    cache_key: tuple[Any, ...],
) -> tuple[bytes, dict[str, str]]:
    """Return the gzip-cached representation for an app-host dist file."""
    if (
        scope.get("method") != "GET"
        or len(body) < 512
        or not is_compressible_type(_content_type_for(relative))
        or not accepts_gzip(scope)
    ):
        return body, {}
    cache_id = (*cache_key, relative)
    with _ASSET_CACHE_LOCK:
        cached = _DIST_GZIP_CACHE.get(cache_id)
        if cached is not None:
            _DIST_GZIP_CACHE.move_to_end(cache_id)
            return cached, {"content-encoding": "gzip", "vary": "Accept-Encoding"}
    compressed = gzip_bytes(body)
    with _ASSET_CACHE_LOCK:
        _DIST_GZIP_CACHE[cache_id] = compressed
        _DIST_GZIP_CACHE.move_to_end(cache_id)
        while len(_DIST_GZIP_CACHE) > DIST_GZIP_CACHE_MAX:
            _DIST_GZIP_CACHE.popitem(last=False)
    return compressed, {"content-encoding": "gzip", "vary": "Accept-Encoding"}


def _normalize_request_path(path: str) -> str | None:
    if not path.startswith("/"):
        return None
    if "\x00" in path or "\\" in path or "//" in path:
        return None
    trimmed = path[1:]
    if trimmed.endswith("/"):
        trimmed = trimmed[:-1]
    if not trimmed:
        return ""
    for segment in trimmed.split("/"):
        if segment in ("", ".", "..") or segment.startswith("."):
            return None
        if any(ord(char) < 32 for char in segment):
            return None
    return trimmed


def _looks_like_file(path: str) -> bool:
    last = path.rsplit("/", 1)[-1]
    return "." in last and last not in {".", ".."}


def _cache_control_for(relative: str) -> str:
    if relative == "index.html":
        return "no-store"
    name = relative.rsplit("/", 1)[-1].lower()
    # PWA manifests and service workers are fixed-name entry points: browsers
    # must revalidate them so deployments and SW updates are picked up.
    if name.endswith(".webmanifest") or name in {
        "sw.js",
        "sw.mjs",
        "service-worker.js",
        "serviceworker.js",
    }:
        return "no-cache"
    if relative.startswith("assets/"):
        return "public, max-age=31536000, immutable"
    # PWA icons under icons/* keep fixed names regenerated from profile colors,
    # so they share the short cache of other non-hashed static files.
    return "public, max-age=300"


def _content_type_for(relative: str) -> str:
    media = media_type_for_name(relative)
    if media.startswith("text/") or media in {
        "application/javascript",
        "application/json",
        "application/xml",
        "image/svg+xml",
    }:
        return f"{media}; charset=utf-8"
    return media


def _request_id_of(scope: Scope) -> str | None:
    return get_request_id() or scope.get("state", {}).get("request_id")


async def _send_bytes(
    send: Send,
    *,
    status: int,
    headers: dict[str, str],
    body: bytes,
    head: bool,
) -> None:
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in headers.items()
        if key.lower() != "content-length"
    ]
    raw_headers.append((b"content-length", str(len(body)).encode("ascii")))
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": raw_headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": b"" if head else body,
            "more_body": False,
        }
    )


async def _send_error(
    scope: Scope,
    send: Send,
    *,
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    cache_control: str = "no-store",
) -> None:
    request_id = _request_id_of(scope)
    body = json.dumps(
        error_envelope(code, message, details=details, request_id=request_id),
        ensure_ascii=False,
    ).encode("utf-8")
    headers: dict[str, str] = {
        "content-type": "application/json",
        "cache-control": cache_control,
    }
    if request_id:
        headers["x-request-id"] = request_id
    if extra_headers:
        headers.update(extra_headers)
    await _send_bytes(
        send,
        status=status,
        headers=headers,
        body=body,
        head=scope.get("method") == "HEAD",
    )


def _wrapped_send(
    send: Send,
    *,
    security_headers: dict[str, str] | None,
    no_store: bool,
    strip_cookies: bool,
):
    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            if strip_cookies:
                message["headers"] = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"set-cookie"
                ]
            if security_headers or no_store:
                headers = list(message.get("headers", []))
                existing = {key.lower() for key, _value in headers}

                def _set(name: str, value: str) -> None:
                    raw_name = name.lower().encode("latin-1")
                    if raw_name in existing:
                        headers[:] = [
                            (key, val)
                            for key, val in headers
                            if key.lower() != raw_name
                        ]
                    headers.append((raw_name, value.encode("latin-1")))
                    existing.add(raw_name)

                if security_headers:
                    for name, value in security_headers.items():
                        _set(name, value)
                if no_store:
                    _set("cache-control", "no-store")
                message["headers"] = headers
        await send(message)

    return wrapped


def _preview_expired_message() -> str:
    return "Preview link has expired; regenerate the preview link or republish."


def _preview_expired_details(version: Version) -> dict[str, Any]:
    expires_at = version.preview_expires_at
    return {
        "expired_at": expires_at.isoformat() if expires_at is not None else None,
        "hint": "regenerate_preview_link_or_republish",
    }


class HostRoutingMiddleware:
    """Classify Host and serve app subdomains ahead of dashboard routing."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def _visible_version(self, route: HostRoute) -> Version | None:
        try:
            with session_scope() as session:
                version = resolve_app_version(session, route)
                if version is not None:
                    # Touch attributes needed after the session closes.
                    _ = (
                        version.id,
                        version.updated_at,
                        version.project_id,
                        version.preview_expires_at,
                    )
                return version
        except Exception:
            logger.exception("failed to resolve app host version")
            raise

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        try:
            settings = get_settings()
        except Exception:
            settings = None
        headers = Headers(scope=scope)
        route = classify_host(headers.get("host"), settings)
        scope.setdefault("state", {})["host_route"] = route
        path = scope.get("path", "") or "/"
        method = scope.get("method", "GET")
        is_apps_api = path == "/api/apps" or path.startswith("/api/apps/")

        if route.kind == "dashboard":
            wrapped = _wrapped_send(
                send,
                security_headers=dashboard_security_headers(settings),
                no_store=False,
                strip_cookies=False,
            )
            if path == "/sdk.js":
                await _send_error(
                    scope,
                    send,
                    status=404,
                    code="not_found",
                    message="Not found",
                )
                return
            if is_apps_api:
                await _send_error(
                    scope,
                    send,
                    status=404,
                    code="namespace_host_mismatch",
                    message="Host does not match namespace",
                )
                return
            await self.app(scope, receive, wrapped)
            return

        # App host.
        security = app_security_headers(settings) if settings is not None else {}
        if is_apps_api:
            if route.app_kind == "preview":
                try:
                    apps_version = await self._visible_version(route)
                except Exception:
                    await _send_error(
                        scope,
                        send,
                        status=503,
                        code="service_unavailable",
                        message="Service unavailable",
                        extra_headers=security,
                    )
                    return
                if apps_version is not None and preview_is_expired(apps_version):
                    await _send_error(
                        scope,
                        send,
                        status=410,
                        code="preview_expired",
                        message=_preview_expired_message(),
                        details=_preview_expired_details(apps_version),
                        extra_headers=security,
                    )
                    return
            wrapped = _wrapped_send(
                send,
                security_headers=security,
                no_store=True,
                strip_cookies=True,
            )
            await self.app(scope, receive, wrapped)
            return
        if path == "/health" or path.startswith("/health/"):
            await _send_error(
                scope,
                send,
                status=404,
                code="not_found",
                message="Not found",
                extra_headers=security,
            )
            return

        is_api = path == "/api" or path.startswith("/api/")
        if is_api:
            try:
                version = await self._visible_version(route)
            except Exception:
                await _send_error(
                    scope,
                    send,
                    status=503,
                    code="service_unavailable",
                    message="Service unavailable",
                    extra_headers=security,
                )
                return
            if version is None:
                await _send_error(
                    scope,
                    send,
                    status=404,
                    code="app_not_found",
                    message="App not found",
                    extra_headers=security,
                )
                return
            if route.app_kind == "preview" and preview_is_expired(version):
                await _send_error(
                    scope,
                    send,
                    status=410,
                    code="preview_expired",
                    message=_preview_expired_message(),
                    details=_preview_expired_details(version),
                    extra_headers=security,
                )
                return
            await _send_error(
                scope,
                send,
                status=401,
                code="unauthorized",
                message="Authentication required",
                extra_headers=security,
            )
            return

        # Static app content and /sdk.js.
        needs_dist = method in ("GET", "HEAD") and path != "/sdk.js"
        version: Version | None = None
        dist: dict[str, bytes] | None = None
        dist_cache_key: tuple[Any, ...] | None = None
        expired_details: dict[str, Any] | None = None
        try:
            with session_scope() as session:
                version, artifact_meta = resolve_app_version_with_artifact(session, route)
                if (
                    version is not None
                    and route.app_kind == "preview"
                    and preview_is_expired(version)
                ):
                    expired_details = _preview_expired_details(version)
                if version is not None and needs_dist and expired_details is None:
                    dist, dist_cache_key = load_app_dist_entry(
                        session, version, artifact_meta
                    )
        except Exception:
            logger.exception("failed to load app dist")
            await _send_error(
                scope,
                send,
                status=503,
                code="service_unavailable",
                message="Service unavailable",
                extra_headers=security,
            )
            return

        if version is None:
            await _send_error(
                scope,
                send,
                status=404,
                code="app_not_found",
                message="App not found",
                extra_headers=security,
            )
            return

        if expired_details is not None:
            await _send_error(
                scope,
                send,
                status=410,
                code="preview_expired",
                message=_preview_expired_message(),
                details=expired_details,
                extra_headers=security,
            )
            return

        if method not in ("GET", "HEAD"):
            await _send_error(
                scope,
                send,
                status=405,
                code="bad_request",
                message="Method not allowed",
                extra_headers={**security, "allow": "GET, HEAD"},
            )
            return

        request_id = _request_id_of(scope)
        base_headers: dict[str, str] = {**security}
        if request_id:
            base_headers["x-request-id"] = request_id

        if path == "/sdk.js":
            try:
                sdk_body = sdk_script_bytes()
            except OSError:
                logger.exception("failed to read sdk.js")
                await _send_error(
                    scope,
                    send,
                    status=500,
                    code="internal_error",
                    message="Internal server error",
                    extra_headers=security,
                )
                return
            await _send_bytes(
                send,
                status=200,
                headers={
                    **base_headers,
                    "content-type": SDK_CONTENT_TYPE,
                    "cache-control": "no-store",
                },
                body=sdk_body,
                head=method == "HEAD",
            )
            return

        if dist is None:
            await _send_error(
                scope,
                send,
                status=404,
                code="not_found",
                message="Not found",
                extra_headers=security,
            )
            return

        relative = _normalize_request_path(path)
        if relative is None:
            await _send_error(
                scope,
                send,
                status=404,
                code="not_found",
                message="Not found",
                extra_headers=security,
            )
            return

        if relative == "" or relative == "index.html":
            target = "index.html"
            body = dist.get(target)
            if body is None:
                await _send_error(
                    scope,
                    send,
                    status=404,
                    code="not_found",
                    message="Not found",
                    extra_headers=security,
                )
                return
            encoded_body, encoding_headers = _gzip_dist_body(
                body,
                relative=target,
                scope=scope,
                cache_key=dist_cache_key or (),
            )
            await _send_bytes(
                send,
                status=200,
                headers={
                    **base_headers,
                    **encoding_headers,
                    "content-type": _content_type_for(target),
                    "cache-control": "no-store",
                },
                body=encoded_body,
                head=method == "HEAD",
            )
            return

        body = dist.get(relative)
        if body is not None:
            encoded_body, encoding_headers = _gzip_dist_body(
                body,
                relative=relative,
                scope=scope,
                cache_key=dist_cache_key or (),
            )
            await _send_bytes(
                send,
                status=200,
                headers={
                    **base_headers,
                    **encoding_headers,
                    "content-type": _content_type_for(relative),
                    "cache-control": _cache_control_for(relative),
                },
                body=encoded_body,
                head=method == "HEAD",
            )
            return

        if relative.startswith("assets/") or _looks_like_file(relative):
            await _send_error(
                scope,
                send,
                status=404,
                code="not_found",
                message="Not found",
                extra_headers=security,
            )
            return

        index_body = dist.get("index.html")
        if index_body is None:
            await _send_error(
                scope,
                send,
                status=404,
                code="not_found",
                message="Not found",
                extra_headers=security,
            )
            return
        encoded_body, encoding_headers = _gzip_dist_body(
            index_body,
            relative="index.html",
            scope=scope,
            cache_key=dist_cache_key or (),
        )
        await _send_bytes(
            send,
            status=200,
            headers={
                **base_headers,
                **encoding_headers,
                "content-type": _content_type_for("index.html"),
                "cache-control": "no-store",
            },
            body=encoded_body,
            head=method == "HEAD",
        )
