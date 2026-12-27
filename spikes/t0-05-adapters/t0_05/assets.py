"""LocalDirAssetStore spike (ADR-0010).

Layout: <DATA_DIR>/assets/<project_id>/<asset_id>/<filename>
Security: strict path segments, resolved-path containment (symlink safe),
project prefix isolation, MIME whitelist, content sniffing for SVG/HTML/script.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_BYTES = 25 * 1024 * 1024

ALLOWED_MIMES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "video/mp4",
        "video/webm",
        "audio/mpeg",
        "audio/wav",
        "text/plain",
        "text/markdown",
    }
)

# Explicitly called out by ADR-0010 / docs/api/06; always rejected.
BLOCKED_MIMES: frozenset[str] = frozenset(
    {
        "image/svg+xml",
        "text/html",
        "application/xhtml+xml",
        "application/javascript",
        "text/javascript",
        "application/x-javascript",
        "application/x-sh",
        "application/x-python-code",
        "text/x-python",
        "application/x-httpd-php",
    }
)

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_HEX = set("0123456789abcdefABCDEF")
_DANGEROUS_MARKERS = (
    b"<svg",
    b"<!doctype html",
    b"<html",
    b"<script",
    b"<iframe",
    b"<object",
    b"<embed",
)


class AssetStoreError(Exception):
    def __init__(self, code: str, message: str, **details: object) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = {k: v for k, v in details.items() if v is not None}

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass(frozen=True)
class AssetRecord:
    project_id: str
    asset_id: str
    filename: str
    storage_key: str
    mime: str
    bytes: int
    sha256: str


def _percent_decodes_to_traversal(value: str) -> bool:
    # Literal `%2e%2e` or `%2f` in a filename/path is never a legitimate asset name.
    lowered = value.lower()
    for i in range(len(lowered) - 2):
        if lowered[i] == "%" and lowered[i + 1 : i + 3] == "2e":
            return True
        if lowered[i] == "%" and lowered[i + 1 : i + 3] in {"2f", "5c"}:
            return True
    return False


def _validate_id(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise AssetStoreError("invalid_path", f"{field_name} must be a non-empty string.")
    normalized = unicodedata.normalize("NFKC", value)
    if normalized.startswith(".") or not _SAFE_SEGMENT_RE.fullmatch(normalized):
        raise AssetStoreError(
            "invalid_path",
            f"{field_name} contains disallowed characters or path traversal sequences.",
            field=field_name,
        )
    return normalized


def _validate_filename(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise AssetStoreError("invalid_path", "filename must be a non-empty string.")
    normalized = unicodedata.normalize("NFKC", value)
    if normalized != value:
        raise AssetStoreError("invalid_path", "filename must be normalized (NFKC).")
    if (
        normalized in {".", ".."}
        or normalized.startswith(".")
        or "/" in normalized
        or "\\" in normalized
        or "\x00" in normalized
        or _percent_decodes_to_traversal(normalized)
    ):
        raise AssetStoreError("invalid_path", "filename contains path traversal sequences.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
        raise AssetStoreError("invalid_path", "filename contains control characters.")
    if not _SAFE_SEGMENT_RE.fullmatch(normalized):
        raise AssetStoreError(
            "invalid_path",
            "filename must be 1-128 chars of letters, digits, dot, underscore or hyphen.",
        )
    return normalized


def _sniff_content(data: bytes, mime: str) -> None:
    lowered = data.lstrip(b"\xef\xbb\xbf \t\r\n\f").lower()
    head = lowered[:4096]
    if mime in BLOCKED_MIMES:
        raise AssetStoreError(
            "unsupported_media_type",
            f"MIME {mime} is explicitly blocked (SVG/HTML/script uploads are rejected).",
            mime=mime,
        )
    for marker in _DANGEROUS_MARKERS:
        if marker in head:
            raise AssetStoreError(
                "unsupported_media_type",
                "Content looks like SVG/HTML/script and is rejected regardless of declared MIME.",
                mime=mime,
            )

    def starts_with(*prefixes: bytes) -> bool:
        return any(data.startswith(prefix) for prefix in prefixes)

    if mime == "image/png":
        if not starts_with(b"\x89PNG\r\n\x1a\n"):
            raise AssetStoreError("unsupported_media_type", "Content is not a valid PNG file.", mime=mime)
    elif mime == "image/jpeg":
        if not starts_with(b"\xff\xd8\xff"):
            raise AssetStoreError("unsupported_media_type", "Content is not a valid JPEG file.", mime=mime)
    elif mime == "image/gif":
        if not starts_with(b"GIF87a", b"GIF89a"):
            raise AssetStoreError("unsupported_media_type", "Content is not a valid GIF file.", mime=mime)
    elif mime == "image/webp":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise AssetStoreError("unsupported_media_type", "Content is not a valid WebP file.", mime=mime)
    elif mime in {"text/plain", "text/markdown"}:
        if b"\x00" in data:
            raise AssetStoreError("unsupported_media_type", "Text upload contains NUL bytes.", mime=mime)
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssetStoreError(
                "unsupported_media_type", "Text upload is not valid UTF-8.", mime=mime
            ) from exc


class LocalDirAssetStore:
    """Filesystem-backed AssetStore for P0 (DATA_DIR/assets/<project>/<asset>/...)."""

    def __init__(
        self,
        data_dir: str | os.PathLike[str],
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        allowed_mimes: frozenset[str] | set[str] | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.assets_root = self.data_dir / "assets"
        self.assets_root.mkdir(parents=True, exist_ok=True)
        self._assets_root_resolved = self.assets_root.resolve()
        self.max_bytes = max_bytes
        self.allowed_mimes = frozenset(allowed_mimes) if allowed_mimes is not None else ALLOWED_MIMES

    # -- path helpers -----------------------------------------------------
    def _project_root(self, project_id: str) -> tuple[str, Path, Path]:
        project_id = _validate_id(project_id, "project_id")
        unresolved = self.assets_root / project_id
        resolved = unresolved.resolve()
        if not resolved.is_relative_to(self._assets_root_resolved):
            raise AssetStoreError("invalid_path", "Project directory resolves outside assets root.")
        return project_id, unresolved, resolved

    def _resolve_path(self, project_id: str, asset_id: str, filename: str) -> tuple[str, str, str, Path]:
        project_id, _unresolved_project, project_root_resolved = self._project_root(project_id)
        asset_id = _validate_id(asset_id, "asset_id")
        filename = _validate_filename(filename)
        candidate = self.assets_root / project_id / asset_id / filename
        resolved = candidate.resolve()
        if not resolved.is_relative_to(project_root_resolved):
            raise AssetStoreError(
                "invalid_path",
                "Resolved asset path escapes its project prefix.",
            )
        if resolved == project_root_resolved:
            raise AssetStoreError("invalid_path", "Asset path must name a file inside the project.")
        return project_id, asset_id, filename, resolved

    def storage_key(self, project_id: str, asset_id: str, filename: str) -> str:
        project_id, asset_id, filename, _path = self._resolve_path(project_id, asset_id, filename)
        return f"assets/{project_id}/{asset_id}/{filename}"

    # -- AssetStore contract ---------------------------------------------
    def put(
        self,
        project_id: str,
        asset_id: str,
        filename: str,
        data: bytes,
        mime: str,
        *,
        validate_mime: bool = True,
    ) -> AssetRecord:
        if not isinstance(data, (bytes, bytearray)):
            raise AssetStoreError("invalid_asset", "Asset data must be bytes.")
        raw = bytes(data)
        normalized_mime = (mime or "").split(";", 1)[0].strip().lower()
        if validate_mime:
            if normalized_mime in BLOCKED_MIMES:
                raise AssetStoreError(
                    "unsupported_media_type",
                    f"MIME {normalized_mime} is explicitly blocked (SVG/HTML/script uploads are rejected).",
                    mime=normalized_mime,
                )
            if normalized_mime not in self.allowed_mimes:
                raise AssetStoreError(
                    "unsupported_media_type",
                    f"MIME {normalized_mime or '<empty>'} is not in the upload whitelist.",
                    mime=normalized_mime,
                )
            if len(raw) > self.max_bytes:
                raise AssetStoreError(
                    "file_too_large",
                    f"File exceeds {self.max_bytes} bytes.",
                    bytes=len(raw),
                    max_bytes=self.max_bytes,
                )
            _sniff_content(raw, normalized_mime)

        project_id, asset_id, filename, target = self._resolve_path(project_id, asset_id, filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after mkdir in case a parent was swapped for a symlink.
        resolved_after_mkdir = target.resolve()
        _project_id, _unresolved, project_root_resolved = self._project_root(project_id)
        if not resolved_after_mkdir.is_relative_to(project_root_resolved):
            raise AssetStoreError("invalid_path", "Resolved asset path escapes its project prefix.")

        fd, tmp_name = tempfile.mkstemp(prefix=".upload-", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, resolved_after_mkdir)
        except Exception:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass
            raise

        digest = hashlib.sha256(raw).hexdigest()
        return AssetRecord(
            project_id=project_id,
            asset_id=asset_id,
            filename=filename,
            storage_key=f"assets/{project_id}/{asset_id}/{filename}",
            mime=normalized_mime,
            bytes=len(raw),
            sha256=digest,
        )

    def get(self, project_id: str, asset_id: str, filename: str) -> bytes:
        _project_id, _asset_id, _filename, path = self._resolve_path(project_id, asset_id, filename)
        if not path.is_file():
            raise AssetStoreError("not_found", "Asset file does not exist.")
        return path.read_bytes()

    def exists(self, project_id: str, asset_id: str, filename: str) -> bool:
        _project_id, _asset_id, _filename, path = self._resolve_path(project_id, asset_id, filename)
        return path.is_file()

    def delete(self, project_id: str, asset_id: str, filename: str) -> bool:
        project_id, asset_id, _filename, path = self._resolve_path(project_id, asset_id, filename)
        if not path.is_file():
            return False
        path.unlink()
        # Best-effort cleanup of now-empty asset directory only (never above project root).
        asset_dir = path.parent
        try:
            asset_dir.rmdir()
        except OSError:
            pass
        return True
