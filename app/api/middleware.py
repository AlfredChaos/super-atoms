"""Request ID middleware: X-Request-Id propagation, access log, last-resort 500."""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.context import get_request_id, reset_request_id, set_request_id
from app.core.errors import error_envelope
from app.core.ratelimit import (
    RateLimitDecision,
    RateLimiter,
    client_ip_from_scope,
    load_rate_limit_config,
    owner_key_from_headers,
)

logger = logging.getLogger("super_atoms.http")

REQUEST_ID_HEADER = "X-Request-Id"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _request_id_from_scope(scope: Scope) -> str:
    incoming = Headers(scope=scope).get(REQUEST_ID_HEADER, "").strip()
    if incoming and _SAFE_REQUEST_ID_RE.fullmatch(incoming):
        return incoming
    return f"req_{uuid.uuid4().hex}"


WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# First-visit bootstrap is unauthenticated and documented with curl without Origin;
# if an Origin/Referer is present it is still validated.
ORIGIN_OPTIONAL_PATHS = frozenset({"/api/session/bootstrap"})
# Public application endpoints carry their own auth (S1-06).
ORIGIN_EXEMPT_PREFIXES = ("/api/apps/",)
# Only the inbound receiver (POST /api/webhooks/{id}) is public; management
# writes under /api/webhooks/ still require Cookie + Origin (docs/api/01, W2-S2).
_INBOUND_WEBHOOK_PATH_RE = re.compile(r"^/api/webhooks/[^/]+$")
_MESSAGE_ENQUEUE_PATH_RE = re.compile(r"^/api/conversations/([^/]+)/messages$")


def _origin_of(url: str) -> str | None:
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname.lower()
    default_port = 443 if parsed.scheme == "https" else 80
    if port and port != default_port:
        return f"{parsed.scheme.lower()}://{host}:{port}"
    return f"{parsed.scheme.lower()}://{host}"


def _request_origin(scope: Scope, headers: Headers) -> str | None:
    host = headers.get("host")
    if not host:
        return None
    forwarded = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = forwarded if forwarded in {"http", "https"} else scope.get("scheme", "http")
    return _origin_of(f"{scheme}://{host}")


def _allowed_origins(scope: Scope, headers: Headers) -> set[str]:
    allowed: set[str] = set()
    request_origin = _request_origin(scope, headers)
    if request_origin:
        allowed.add(request_origin)
        parsed = urlsplit(request_origin)
        if parsed.hostname in {"localhost", "127.0.0.1", "::1", "testserver"}:
            allowed.add(f"http://{parsed.netloc}")
            allowed.add(f"https://{parsed.netloc}")
    try:
        public_origin = _origin_of(get_settings().public_base_url)
    except Exception:
        public_origin = None
    if public_origin:
        allowed.add(public_origin)
    return allowed


class OriginCheckMiddleware:
    """CSRF origin check for owner write APIs (docs/api/01, ADR-0016).

    Applies to ``POST/PUT/PATCH/DELETE`` under ``/api/``. GET/health/static
    requests are untouched. Missing/invalid Origin or Referer returns
    ``403 invalid_origin`` in the standard error envelope.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in WRITE_METHODS:
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "") or ""
        method = scope.get("method")
        if not path.startswith("/api/") or path.startswith(ORIGIN_EXEMPT_PREFIXES):
            await self.app(scope, receive, send)
            return
        if method == "POST" and _INBOUND_WEBHOOK_PATH_RE.fullmatch(path):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        raw_origin = headers.get("origin")
        referer = headers.get("referer")
        source = raw_origin or referer
        optional = path in ORIGIN_OPTIONAL_PATHS
        if not source:
            if optional:
                await self.app(scope, receive, send)
                return
            await self._reject(scope, receive, send)
            return

        candidate = _origin_of(source)
        if candidate is not None and candidate in _allowed_origins(scope, headers):
            await self.app(scope, receive, send)
            return
        await self._reject(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        request_id = get_request_id() or scope.get("state", {}).get("request_id")
        response_headers = {REQUEST_ID_HEADER: request_id} if request_id else {}
        response = JSONResponse(
            status_code=403,
            content=error_envelope(
                "invalid_origin",
                "Origin is not allowed for write requests",
                request_id=request_id,
            ),
            headers=response_headers,
        )
        await response(scope, receive, send)


class RequestIdMiddleware:
    """Pure ASGI middleware so the header is added to every response, including errors."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id_from_scope(scope)
        token = set_request_id(request_id)
        state: dict[str, Any] = scope.setdefault("state", {})
        state["request_id"] = request_id

        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logger.exception("unhandled exception while processing request")
            if response_started:
                raise
            status_code = 500
            response = JSONResponse(
                status_code=500,
                content=error_envelope(
                    "internal_error", "Internal server error", request_id=request_id
                ),
                headers={REQUEST_ID_HEADER: request_id},
            )
            await response(scope, receive, send)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 3)
            logger.info(
                "request completed",
                extra={
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            reset_request_id(token)


def _rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    return {
        "Retry-After": str(decision.retry_after_int),
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": "0",
        "X-RateLimit-Reset": str(decision.reset_after_int),
    }


def _allowed_rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(decision.reset_after_int),
    }


class RateLimitMiddleware:
    """Apply per-owner / per-IP rate limits to ``/api`` routes.

    Returns the standard error envelope with ``429 rate_limited`` plus
    ``Retry-After`` and ``X-RateLimit-*`` headers (docs/api/12,
    docs/engineering/limits.md). Runs inside ``RequestIdMiddleware`` so every
    rejection has a matching ``X-Request-Id``.
    """

    def __init__(self, app: ASGIApp, limiter: RateLimiter | None = None) -> None:
        self.app = app
        self.limiter = limiter or RateLimiter(load_rate_limit_config())

    def _decisions_for(
        self, method: str, path: str, headers: Headers, scope: Scope
    ) -> list[RateLimitDecision]:
        if not self.limiter.enabled:
            return []
        ip = client_ip_from_scope(
            scope, trust_proxy_headers=self.limiter.config.trust_proxy_headers
        )
        if method == "POST" and _INBOUND_WEBHOOK_PATH_RE.fullmatch(path):
            webhook_id = path.rsplit("/", 1)[-1]
            return self.limiter.check_webhook(webhook_id=webhook_id, ip=ip)
        owner_key = owner_key_from_headers(headers)
        match = _MESSAGE_ENQUEUE_PATH_RE.fullmatch(path) if method == "POST" else None
        if match is not None:
            conversation_id = match.group(1)
            decisions = self.limiter.check_general_api(owner_key=owner_key, ip=ip)
            decisions.extend(
                self.limiter.check_message(
                    owner_key=owner_key,
                    conversation_id=conversation_id,
                    ip=ip,
                )
            )
            return decisions
        return self.limiter.check_general_api(owner_key=owner_key, ip=ip)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "") or ""
        if not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "")).upper()
        headers = Headers(scope=scope)
        decisions = self._decisions_for(method, path, headers, scope)
        if not decisions:
            await self.app(scope, receive, send)
            return

        denied = next((item for item in decisions if not item.allowed), None)
        if denied is not None:
            request_id = get_request_id() or scope.get("state", {}).get("request_id")
            logger.warning(
                "request rate limited",
                extra={
                    "action": "rate_limit_rejected",
                    "method": method,
                    "path": path,
                    "scope": denied.scope,
                    "limit": denied.limit,
                    "window_seconds": denied.window_seconds,
                    "retry_after_seconds": denied.retry_after_int,
                },
            )
            response_headers = _rate_limit_headers(denied)
            if request_id:
                response_headers[REQUEST_ID_HEADER] = request_id
            response = JSONResponse(
                status_code=429,
                content=error_envelope(
                    "rate_limited",
                    denied.message,
                    details={
                        "scope": denied.scope,
                        "limit": denied.limit,
                        "remaining": 0,
                        "window_seconds": denied.window_seconds,
                        "retry_after_seconds": denied.retry_after_int,
                    },
                    request_id=request_id,
                ),
                headers=response_headers,
            )
            await response(scope, receive, send)
            return

        # Attach remaining quota headers to allowed API responses (min ratio wins).
        tightest = min(
            decisions,
            key=lambda item: (item.remaining / item.limit) if item.limit else 1.0,
        )
        extra_headers = _allowed_rate_limit_headers(tightest)

        async def send_with_limits(message: Message) -> None:
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                for header_name, header_value in extra_headers.items():
                    mutable.setdefault(header_name, header_value)
            await send(message)

        await self.app(scope, receive, send_with_limits)
