"""In-process rate limiting primitives for the single web/worker replica.

Design: ``docs/engineering/limits.md``. HTTP/API/message/webhook rates use an
exact sliding-window log per key; SSE connections and worker agent runs use a
counting semaphore (concurrency limiter). State lives in process memory, which
matches the current deployment (``replicas: 1`` for web and worker). Multi-
replica deployments must add a shared store (Redis or PostgreSQL); see the doc.

Owner keys are SHA-256 hashes of the ``sa_owner`` cookie token (never the raw
token); IP keys come from ``X-Real-IP``/``X-Forwarded-For`` when trusted.
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from starlette.datastructures import Headers
from starlette.types import Scope

from app.core.config import get_settings

OWNER_COOKIE_NAME = "sa_owner"


@dataclass(frozen=True)
class RateLimitConfig:
    """Thresholds loaded from ``RATE_LIMIT_*`` / ``DEMO_*`` environment fields."""

    enabled: bool = True
    trust_proxy_headers: bool = True
    api_requests: int = 300
    api_ip_requests: int = 600
    api_window_seconds: int = 60
    messages_per_owner: int = 30
    messages_per_conversation: int = 20
    messages_window_seconds: int = 60
    webhook_requests: int = 60
    webhook_ip_requests: int = 120
    webhook_window_seconds: int = 60
    sse_connections_per_owner: int = 10
    max_active_runs_per_owner: int = 2
    max_active_runs_global: int = 4
    active_run_retry_delay_seconds: int = 5

    @classmethod
    def from_settings(cls, settings: Any) -> RateLimitConfig:
        return cls(
            enabled=bool(settings.rate_limit_enabled),
            trust_proxy_headers=bool(settings.rate_limit_trust_proxy_headers),
            api_requests=int(settings.rate_limit_api_requests),
            api_ip_requests=int(settings.rate_limit_api_ip_requests),
            api_window_seconds=int(settings.rate_limit_api_window_seconds),
            messages_per_owner=int(settings.rate_limit_messages_per_owner),
            messages_per_conversation=int(settings.rate_limit_messages_per_conversation),
            messages_window_seconds=int(settings.rate_limit_messages_window_seconds),
            webhook_requests=int(settings.rate_limit_webhook_requests),
            webhook_ip_requests=int(settings.rate_limit_webhook_ip_requests),
            webhook_window_seconds=int(settings.rate_limit_webhook_window_seconds),
            sse_connections_per_owner=int(settings.rate_limit_sse_connections_per_owner),
            max_active_runs_per_owner=int(settings.rate_limit_max_active_runs_per_owner),
            max_active_runs_global=int(settings.rate_limit_max_active_runs_global),
            active_run_retry_delay_seconds=int(
                settings.rate_limit_active_run_retry_delay_seconds
            ),
        )

    @classmethod
    def from_env(cls) -> RateLimitConfig:
        try:
            return cls.from_settings(get_settings())
        except Exception:
            # Web app import/OpenAPI export must not require DATABASE_URL.
            return cls()


def load_rate_limit_config() -> RateLimitConfig:
    return RateLimitConfig.from_env()


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    scope: str
    limit: int
    remaining: int
    retry_after_seconds: float
    reset_after_seconds: float
    window_seconds: int
    message: str = ""

    @property
    def retry_after_int(self) -> int:
        return max(1, math.ceil(self.retry_after_seconds))

    @property
    def reset_after_int(self) -> int:
        return max(0, math.ceil(self.reset_after_seconds))


def allowed_decision(scope: str = "", limit: int = 0) -> RateLimitDecision:
    return RateLimitDecision(
        allowed=True,
        scope=scope,
        limit=limit,
        remaining=max(0, limit),
        retry_after_seconds=0.0,
        reset_after_seconds=0.0,
        window_seconds=0,
    )


def _denied_message(scope: str, retry_after_seconds: int) -> str:
    labels = {
        "api_owner": "Too many requests for this session",
        "api_ip": "Too many requests from this IP address",
        "messages_owner": "Too many messages queued for this session",
        "messages_conversation": "Too many messages queued for this conversation",
        "webhook_endpoint": "Too many inbound webhook requests for this endpoint",
        "webhook_ip": "Too many inbound webhook requests from this IP address",
        "sse_connections": "Too many concurrent event streams for this session",
        "runs_owner": "Too many concurrent agent runs for this owner",
        "runs_global": "Too many concurrent agent runs globally",
    }
    label = labels.get(scope, "Rate limit exceeded")
    return f"{label}; retry after {retry_after_seconds}s"


class SlidingWindowLimiter:
    """Exact sliding-window log: memory O(limit) per active key, no boundary burst."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._clock = clock
        self._checks = 0

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str,
    ) -> RateLimitDecision:
        if limit <= 0 or window_seconds <= 0:
            return allowed_decision(scope, limit)
        now = self._clock()
        cutoff = now - window_seconds
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry = max(0.001, window_seconds - (now - hits[0]))
                retry_int = max(1, math.ceil(retry))
                return RateLimitDecision(
                    allowed=False,
                    scope=scope,
                    limit=limit,
                    remaining=0,
                    retry_after_seconds=retry,
                    reset_after_seconds=retry,
                    window_seconds=window_seconds,
                    message=_denied_message(scope, retry_int),
                )
            hits.append(now)
            remaining = max(0, limit - len(hits))
            reset_after = max(0.0, window_seconds - (now - hits[0])) if hits else 0.0
            self._maybe_prune(cutoff)
            return RateLimitDecision(
                allowed=True,
                scope=scope,
                limit=limit,
                remaining=remaining,
                retry_after_seconds=0.0,
                reset_after_seconds=reset_after,
                window_seconds=window_seconds,
            )

    def _maybe_prune(self, cutoff: float) -> None:
        """Bound memory: every 512 accepted checks drop keys with stale hits."""
        self._checks += 1
        if self._checks % 512 != 0:
            return
        stale: list[str] = []
        for key, hits in self._hits.items():
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if not hits:
                stale.append(key)
        for key in stale:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._checks = 0


class ConcurrencyLimiter:
    """Counting semaphore per key; acquire returns an idempotent release callback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {}

    def current(self, key: str) -> int:
        with self._lock:
            return self._counts.get(key, 0)

    def acquire(self, key: str, *, limit: int) -> tuple[bool, Callable[[], None] | None]:
        if limit <= 0:
            return True, None
        with self._lock:
            current = self._counts.get(key, 0)
            if current >= limit:
                return False, None
            self._counts[key] = current + 1
        return True, self._release_for(key)

    def acquire_many(
        self, requests: list[tuple[str, int]]
    ) -> tuple[str | None, Callable[[], None] | None]:
        """Atomically acquire several slots; returns (failed_key, release)."""
        active = [(key, limit) for key, limit in requests if limit > 0]
        if not active:
            return None, None
        with self._lock:
            for key, limit in active:
                if self._counts.get(key, 0) >= limit:
                    return key, None
            for key, _limit in active:
                self._counts[key] = self._counts.get(key, 0) + 1
        return None, self._release_many([key for key, _limit in active])

    def _release_for(self, key: str) -> Callable[[], None]:
        released = False
        lock = threading.Lock()

        def _release() -> None:
            nonlocal released
            with lock:
                if released:
                    return
                released = True
            with self._lock:
                remaining = self._counts.get(key, 0) - 1
                if remaining <= 0:
                    self._counts.pop(key, None)
                else:
                    self._counts[key] = remaining

        return _release

    def _release_many(self, keys: list[str]) -> Callable[[], None]:
        released = False
        lock = threading.Lock()

        def _release() -> None:
            nonlocal released
            with lock:
                if released:
                    return
                released = True
            with self._lock:
                for key in keys:
                    remaining = self._counts.get(key, 0) - 1
                    if remaining <= 0:
                        self._counts.pop(key, None)
                    else:
                        self._counts[key] = remaining

        return _release

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


def hash_owner_cookie(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]


def owner_key_from_headers(headers: Headers) -> str | None:
    """Extract the hashed owner key from the Cookie header (never stores raw)."""
    raw_cookie = headers.get("cookie")
    if not raw_cookie:
        return None
    for part in raw_cookie.split(";"):
        name, separator, value = part.strip().partition("=")
        if separator and name.strip() == OWNER_COOKIE_NAME:
            token = value.strip().strip('"')
            if token:
                return hash_owner_cookie(token)
    return None


def client_ip_from_scope(scope: Scope, *, trust_proxy_headers: bool = True) -> str:
    """Resolve the client IP, preferring ingress-nginx's non-spoofable X-Real-IP."""
    headers = Headers(scope=scope)
    if trust_proxy_headers:
        real_ip = headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip[:64]
        forwarded = headers.get("x-forwarded-for", "").strip()
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first[:64]
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client and client[0]:
        return str(client[0])[:64]
    return "unknown"


def owner_key_from_hash(owner_token_hash: str | None) -> str | None:
    if not owner_token_hash:
        return None
    return hashlib.sha256(f"key:{owner_token_hash}".encode()).hexdigest()[:32]


def run_owner_key(owner_token_hash: str | None) -> str:
    return f"run:owner:{owner_key_from_hash(owner_token_hash) or 'anonymous'}"


RUN_GLOBAL_KEY = "run:global"


class RateLimiter:
    """Facade combining window limits and concurrency limits for one app process."""

    def __init__(
        self,
        config: RateLimitConfig | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or RateLimitConfig()
        self.window = SlidingWindowLimiter(clock=clock)
        self.concurrency = ConcurrencyLimiter()

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def check_general_api(
        self, *, owner_key: str | None, ip: str
    ) -> list[RateLimitDecision]:
        if not self.enabled:
            return []
        cfg = self.config
        decisions: list[RateLimitDecision] = []
        if owner_key:
            decisions.append(
                self.window.check(
                    f"api:owner:{owner_key}",
                    limit=cfg.api_requests,
                    window_seconds=cfg.api_window_seconds,
                    scope="api_owner",
                )
            )
        decisions.append(
            self.window.check(
                f"api:ip:{ip}",
                limit=cfg.api_ip_requests,
                window_seconds=cfg.api_window_seconds,
                scope="api_ip",
            )
        )
        return decisions

    def check_message(
        self, *, owner_key: str | None, conversation_id: str, ip: str
    ) -> list[RateLimitDecision]:
        if not self.enabled:
            return []
        cfg = self.config
        owner_subject = owner_key or f"ip:{ip}"
        return [
            self.window.check(
                f"messages:owner:{owner_subject}",
                limit=cfg.messages_per_owner,
                window_seconds=cfg.messages_window_seconds,
                scope="messages_owner",
            ),
            self.window.check(
                f"messages:conversation:{conversation_id}:{owner_subject}",
                limit=cfg.messages_per_conversation,
                window_seconds=cfg.messages_window_seconds,
                scope="messages_conversation",
            ),
        ]

    def check_webhook(self, *, webhook_id: str, ip: str) -> list[RateLimitDecision]:
        if not self.enabled:
            return []
        cfg = self.config
        return [
            self.window.check(
                f"webhook:endpoint:{webhook_id}",
                limit=cfg.webhook_requests,
                window_seconds=cfg.webhook_window_seconds,
                scope="webhook_endpoint",
            ),
            self.window.check(
                f"webhook:ip:{ip}",
                limit=cfg.webhook_ip_requests,
                window_seconds=cfg.webhook_window_seconds,
                scope="webhook_ip",
            ),
        ]

    def acquire_sse(
        self, owner_token_hash: str | None
    ) -> tuple[RateLimitDecision, Callable[[], None] | None]:
        if not self.enabled:
            return allowed_decision("sse_connections"), None
        limit = self.config.sse_connections_per_owner
        key = f"sse:owner:{owner_key_from_hash(owner_token_hash) or 'anonymous'}"
        acquired, release = self.concurrency.acquire(key, limit=limit)
        if acquired:
            decision = RateLimitDecision(
                allowed=True,
                scope="sse_connections",
                limit=limit,
                remaining=max(0, limit - self.concurrency.current(key)) if limit else 0,
                retry_after_seconds=0.0,
                reset_after_seconds=0.0,
                window_seconds=0,
            )
            return decision, release
        decision = RateLimitDecision(
            allowed=False,
            scope="sse_connections",
            limit=limit,
            remaining=0,
            retry_after_seconds=1.0,
            reset_after_seconds=1.0,
            window_seconds=0,
            message=_denied_message("sse_connections", 1),
        )
        return decision, None

    def acquire_run_slots(
        self, owner_token_hash: str | None
    ) -> tuple[RateLimitDecision, Callable[[], None] | None]:
        """Atomically admit one agent run under per-owner and global caps."""
        if not self.enabled:
            return allowed_decision("runs"), None
        cfg = self.config
        requests = [
            (run_owner_key(owner_token_hash), cfg.max_active_runs_per_owner),
            (RUN_GLOBAL_KEY, cfg.max_active_runs_global),
        ]
        failed_key, release = self.concurrency.acquire_many(requests)
        if failed_key is None:
            return (
                RateLimitDecision(
                    allowed=True,
                    scope="runs",
                    limit=max(cfg.max_active_runs_per_owner, cfg.max_active_runs_global),
                    remaining=0,
                    retry_after_seconds=0.0,
                    reset_after_seconds=0.0,
                    window_seconds=0,
                ),
                release,
            )
        scope = (
            "runs_owner" if failed_key.startswith("run:owner:") else "runs_global"
        )
        limit = (
            cfg.max_active_runs_per_owner
            if scope == "runs_owner"
            else cfg.max_active_runs_global
        )
        retry = max(1, cfg.active_run_retry_delay_seconds)
        return (
            RateLimitDecision(
                allowed=False,
                scope=scope,
                limit=limit,
                remaining=0,
                retry_after_seconds=float(retry),
                reset_after_seconds=float(retry),
                window_seconds=0,
                message=_denied_message(scope, retry),
            ),
            None,
        )

    def reset(self) -> None:
        self.window.reset()
        self.concurrency.reset()
