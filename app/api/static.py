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
from pathlib import Path

from starlette.responses import FileResponse
from starlette.types import ASGIApp, Receive, Scope, Send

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
        response = FileResponse(
            path,
            media_type=_media_type(path),
            headers={"cache-control": cache_control},
        )
        await response(scope, receive, send)
