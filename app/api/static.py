"""Static hosting for the built frontend SPA (FRONTEND_DIST_DIR).

S0-04 copies the frontend build to ``/app/frontend-dist`` and sets
``FRONTEND_DIST_DIR``. When that directory exists and contains ``index.html``
the web process serves:

- ``/`` and SPA history routes (``/projects/123``, ``/eval``, ...) -> ``index.html``
- existing static files under the dist root (with correct MIME types)

API/health/docs/protocol prefixes are never hijacked by the static fallback;
unsafe paths (``..``, NUL, backslashes) and symlink escapes fall through to the
normal FastAPI 404 error envelope.
"""

from __future__ import annotations

import mimetypes
import threading
from collections import OrderedDict
from datetime import UTC, datetime
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path
from typing import Any

from anyio import to_thread
from starlette.datastructures import Headers
from starlette.responses import FileResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.compression import accepts_gzip, gzip_bytes, is_compressible_type

STATIC_CACHE_MAX = 128
_STATIC_CACHE_LOCK = threading.Lock()
_STATIC_CACHE: OrderedDict[tuple[str, int, int], dict[str, Any]] = OrderedDict()

PROTECTED_PREFIXES = (
    "/api",
    "/health",
    "/internal",
    "/mcp",
    "/artifacts",
    "/openapi.json",
    "/docs",
    "/redoc",
)

# ``/skills`` is a frontend SPA route; only nested ``/skills/...`` paths stay
# on the FastAPI side (future backend-owned endpoints never take the bare path).
PROTECTED_SUBTREES = ("/skills",)

_MIME_OVERRIDES = {
    ".html": "text/html",
    ".htm": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".wasm": "application/wasm",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".txt": "text/plain",
    ".xml": "application/xml",
    ".webmanifest": "application/manifest+json",
}


def is_protected_path(path: str) -> bool:
    """True for paths that must always reach FastAPI, never the SPA fallback."""
    if any(path == prefix or path.startswith(prefix + "/") for prefix in PROTECTED_PREFIXES):
        return True
    return any(path.startswith(subtree + "/") for subtree in PROTECTED_SUBTREES)


def has_unsafe_segments(path: str) -> bool:
    if "\x00" in path or "\\" in path:
        return True
    return any(segment == ".." for segment in path.split("/"))


def resolve_frontend_dist(frontend_dist_dir: Path | str | None) -> tuple[Path, Path] | None:
    """Return ``(root, index)`` when the dist dir exists and has a safe index.html."""
    if frontend_dist_dir is None:
        return None
    try:
        root = Path(frontend_dist_dir).expanduser().resolve()
        if not root.is_dir():
            return None
        index = (root / "index.html").resolve()
        if not index.is_relative_to(root) or not index.is_file():
            return None
        return root, index
    except OSError:
        return None


def resolve_safe_file(root: Path, url_path: str) -> tuple[str, Path | None]:
    """Classify a static URL path as ``ok``, ``missing`` or ``rejected``."""
    if has_unsafe_segments(url_path):
        return "rejected", None
    relative = url_path.lstrip("/")
    if not relative:
        return "missing", None
    try:
        candidate = (root / relative).resolve()
    except OSError:
        return "rejected", None
    if not candidate.is_relative_to(root):
        return "rejected", None
    if candidate.is_file():
        return "ok", candidate
    return "missing", None


def _looks_like_file(path: str) -> bool:
    last_segment = path.rsplit("/", 1)[-1]
    return "." in last_segment and last_segment not in {".", ".."}


def media_type_for_name(name: str) -> str:
    """Guess a Content-Type from a file name or relative path."""
    suffix = Path(name).suffix.lower()
    if suffix in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[suffix]
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def _media_type(path: Path) -> str:
    return media_type_for_name(path.name)


def _load_static(path: Path) -> dict[str, Any] | None:
    """Return cached file metadata/bytes (raw + optional gzip), stat-validated."""
    try:
        stat = path.stat()
    except OSError:
        return None
    cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
    with _STATIC_CACHE_LOCK:
        cached = _STATIC_CACHE.get(cache_key)
        if cached is not None:
            _STATIC_CACHE.move_to_end(cache_key)
            return cached
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) != stat.st_size:
        # File changed mid-read; let the next request retry with fresh stat.
        return None
    media_type = _media_type(path)
    compressible = is_compressible_type(media_type)
    gzipped = (
        gzip_bytes(raw)
        if compressible and len(raw) >= 512
        else None
    )
    entry: dict[str, Any] = {
        "raw": raw,
        "gzip": gzipped,
        "etag": f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"',
        "mtime": stat.st_mtime,
        "media_type": media_type,
        "compressible": compressible,
    }
    with _STATIC_CACHE_LOCK:
        _STATIC_CACHE[cache_key] = entry
        _STATIC_CACHE.move_to_end(cache_key)
        while len(_STATIC_CACHE) > STATIC_CACHE_MAX:
            _STATIC_CACHE.popitem(last=False)
    return entry


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    for candidate in header.split(","):
        value = candidate.strip()
        if value == "*":
            return True
        if value.startswith("W/"):
            value = value[2:]
        if value == etag:
            return True
    return False


def _not_modified(headers: Headers, etag: str, mtime: float) -> bool:
    if "if-none-match" in headers:
        return _etag_matches(headers.get("if-none-match"), etag)
    raw_since = headers.get("if-modified-since")
    if not raw_since:
        return False
    try:
        since = parsedate_to_datetime(raw_since)
    except (TypeError, ValueError):
        return False
    if since is None:
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    modified = datetime.fromtimestamp(mtime, tz=UTC)
    return modified.replace(microsecond=0) <= since.replace(microsecond=0)


class FrontendStaticMiddleware:
    """Serve the built SPA for GET/HEAD before FastAPI routing."""

    def __init__(self, app: ASGIApp, *, root: Path, index: Path) -> None:
        self.app = app
        self.root = root
        self.index = index

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or "/"
        if is_protected_path(path):
            await self.app(scope, receive, send)
            return

        if path == "/":
            await self._serve_file(self.index, scope, receive, send, cache_control="no-cache")
            return

        state, target = resolve_safe_file(self.root, path)
        if state == "ok" and target is not None:
            await self._serve_file(
                target,
                scope,
                receive,
                send,
                cache_control=self._cache_control_for(target),
            )
            return
        if state == "rejected":
            await self.app(scope, receive, send)
            return

        # Missing file: only extensionless non-asset routes get the SPA shell.
        if path.startswith("/assets/") or _looks_like_file(path):
            await self.app(scope, receive, send)
            return
        await self._serve_file(self.index, scope, receive, send, cache_control="no-cache")

    def _cache_control_for(self, target: Path) -> str:
        relative = target.relative_to(self.root).as_posix()
        if relative.startswith("assets/"):
            return "public, max-age=31536000, immutable"
        if relative == "index.html":
            return "no-cache"
        return "public, max-age=300"

    async def _serve_file(
        self,
        path: Path,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        cache_control: str,
    ) -> None:
        request_headers = Headers(scope=scope)
        # Range responses keep the FileResponse path (byte ranges on gzip
        # variants would not line up with the raw file offsets).
        if "range" in request_headers:
            await self._serve_with_file_response(path, scope, receive, send, cache_control)
            return
        entry = _load_static(path)
        if entry is None:
            entry = await to_thread.run_sync(_load_static, path)
        if entry is None:
            await self._serve_with_file_response(path, scope, receive, send, cache_control)
            return

        use_gzip = bool(entry["gzip"] is not None and accepts_gzip(scope))
        body: bytes = entry["gzip"] if use_gzip else entry["raw"]
        etag = entry["etag"]
        if use_gzip:
            etag = f'{etag[:-1]}-gzip"'
        response_headers: dict[str, str] = {
            "content-type": entry["media_type"],
            "cache-control": cache_control,
            "etag": etag,
            "last-modified": formatdate(entry["mtime"], usegmt=True),
            "accept-ranges": "bytes",
        }
        if entry["compressible"]:
            response_headers["vary"] = "Accept-Encoding"
        if use_gzip:
            response_headers["content-encoding"] = "gzip"

        if _not_modified(request_headers, etag, entry["mtime"]):
            await _send_response(send, status=304, headers=response_headers, body=b"")
            return
        if scope.get("method") == "HEAD":
            await _send_response(
                send,
                status=200,
                headers=response_headers,
                body=b"",
                content_length=len(body),
            )
            return
        await _send_response(send, status=200, headers=response_headers, body=body)

    async def _serve_with_file_response(
        self,
        path: Path,
        scope: Scope,
        receive: Receive,
        send: Send,
        cache_control: str,
    ) -> None:
        response = FileResponse(
            path,
            media_type=_media_type(path),
            headers={"cache-control": cache_control},
        )
        await response(scope, receive, send)


async def _send_response(
    send: Send,
    *,
    status: int,
    headers: dict[str, str],
    body: bytes,
    content_length: int | None = None,
) -> None:
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in headers.items()
    ]
    if status != 304:
        length = len(body) if content_length is None else content_length
        raw_headers.append((b"content-length", str(length).encode("ascii")))
    await send({"type": "http.response.start", "status": status, "headers": raw_headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})
