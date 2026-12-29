"""Gzip response compression for single-chunk HTTP responses.

Compresses complete API JSON payloads (and any other single-chunk response
with a declared content-length above the minimum size) when the client accepts
gzip. Streaming responses (SSE, chunked file bodies) are passed through
untouched, so event streams keep their low-latency framing.

Static files served from memory use :func:`gzip_bytes` and cache the compressed
representation themselves; this middleware skips responses that already carry
``content-encoding``.
"""

from __future__ import annotations

import gzip

from starlette.types import ASGIApp, Message, Receive, Scope, Send

MIN_COMPRESS_BYTES = 512
DEFAULT_GZIP_LEVEL = 6

_COMPRESSIBLE_EXACT = frozenset(
    {
        "application/json",
        "application/javascript",
        "application/x-javascript",
        "application/xml",
        "application/xhtml+xml",
        "application/manifest+json",
        "image/svg+xml",
    }
)


def gzip_bytes(data: bytes, level: int = DEFAULT_GZIP_LEVEL) -> bytes:
    """Deterministic gzip encoding (zero mtime) so cached variants stay byte-stable."""
    return gzip.compress(data, compresslevel=level, mtime=0)


def is_compressible_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media = content_type.split(";", 1)[0].strip().lower()
    if not media or media == "text/event-stream":
        return False
    if media in _COMPRESSIBLE_EXACT:
        return True
    if media.startswith("text/"):
        return True
    return media.endswith("+json") or media.endswith("+xml")


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for key, value in headers:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def _accepts_gzip_value(value: str | None) -> bool:
    if not value:
        return False
    wildcard: bool | None = None
    explicit: bool | None = None
    for part in value.split(","):
        pieces = part.strip().lower().split(";")
        coding = pieces[0].strip()
        if not coding:
            continue
        weight = 1.0
        for param in pieces[1:]:
            key, _, raw = param.strip().partition("=")
            if key.strip() == "q":
                try:
                    weight = float(raw)
                except ValueError:
                    weight = 0.0
        if coding == "gzip":
            explicit = weight > 0
        elif coding == "*":
            wildcard = weight > 0
    if explicit is not None:
        return explicit
    return bool(wildcard)


def accepts_gzip(scope: Scope) -> bool:
    headers = scope.get("headers") or []
    if isinstance(headers, list):
        return _accepts_gzip_value(_header(headers, b"accept-encoding"))
    return False


def _can_compress(scope: Scope, message: Message) -> bool:
    status = int(message.get("status", 0))
    if status < 200 or status >= 300 or status in (204, 206):
        return False
    headers = message.get("headers") or []
    if _header(headers, b"content-encoding"):
        return False
    content_type = _header(headers, b"content-type")
    if not is_compressible_type(content_type):
        return False
    raw_length = _header(headers, b"content-length")
    if raw_length is None:
        return False
    try:
        length = int(raw_length)
    except ValueError:
        return False
    if length < MIN_COMPRESS_BYTES:
        return False
    return accepts_gzip(scope)


def _compressed_start(message: Message, compressed: bytes) -> Message:
    headers: list[tuple[bytes, bytes]] = []
    vary_raw: bytes | None = None
    for key, value in message.get("headers") or []:
        lower = key.lower()
        if lower == b"content-length":
            continue
        if lower == b"vary":
            vary_raw = value
            continue
        headers.append((key, value))
    headers.append((b"content-length", str(len(compressed)).encode("ascii")))
    headers.append((b"content-encoding", b"gzip"))
    if vary_raw and b"accept-encoding" in vary_raw.lower():
        headers.append((b"vary", vary_raw))
    elif vary_raw:
        headers.append((b"vary", vary_raw + b", Accept-Encoding"))
    else:
        headers.append((b"vary", b"Accept-Encoding"))
    updated = dict(message)
    updated["headers"] = headers
    return updated


class ResponseCompressionMiddleware:
    """Pure ASGI gzip middleware that only compresses single-chunk responses."""

    def __init__(self, app: ASGIApp, *, level: int = DEFAULT_GZIP_LEVEL) -> None:
        self.app = app
        self.level = level

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") == "HEAD":
            await self.app(scope, receive, send)
            return

        pending_start: Message | None = None
        compress = False

        async def send_wrapper(message: Message) -> None:
            nonlocal pending_start, compress
            if message["type"] == "http.response.start":
                if _can_compress(scope, message):
                    pending_start = message
                    compress = True
                    return
                await send(message)
                return
            if message["type"] == "http.response.body":
                if pending_start is None:
                    await send(message)
                    return
                start = pending_start
                pending_start = None
                body = message.get("body", b"")
                more_body = bool(message.get("more_body", False))
                if compress and not more_body:
                    compressed = gzip_bytes(body, self.level)
                    await send(_compressed_start(start, compressed))
                    await send({**message, "body": compressed, "more_body": False})
                else:
                    await send(start)
                    await send(message)
                return
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if pending_start is not None:
                # Defensive: an app that sent response.start without a body message.
                await send(pending_start)
