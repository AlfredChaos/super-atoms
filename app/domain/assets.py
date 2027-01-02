# ruff: noqa: RUF001 - Chinese error copy keeps its native punctuation.
"""Asset domain: local AssetStore, upload processing, mock AIGC and version pinning.

Binary content never enters PostgreSQL: ``assets.storage_key`` points into
``DATA_DIR/assets/<project_id>/<asset_id>/<filename>`` (ADR-0010). Text assets
may keep a <=256KB UTF-8 snapshot in ``assets.meta.text``.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import logging
import os
import re
import shutil
import tempfile
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain.canvas import ensure_asset_node, remove_asset_node, validate_canvas_group
from app.domain.events import append_event
from app.domain.locks import lock_project
from app.domain.models import (
    Asset,
    AssetJob,
    CanvasItem,
    Project,
    ProviderConfig,
    Version,
    VersionAsset,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.quotas import check_storage_quota, ensure_asset_quota
from app.domain.serialize import iso

logger = logging.getLogger("super_atoms.assets")

_POST_COMMIT_ASSET_FILE_DELETIONS = "_super_atoms_asset_file_deletions"


def schedule_asset_file_deletion(
    session: Session,
    *,
    store: Any,
    project_id: Any,
    asset_id: Any,
    on_error: Callable[[Exception], None] | None = None,
) -> None:
    """Delete asset files only after the owning transaction commits.

    DB rows are removed first; a rollback (deadlock, constraint error, etc.)
    discards the callback so a surviving asset row never loses its bytes. If
    the unlink fails after commit the row is already gone and the leftover
    directory is reclaimed by the retention orphan-file scan.
    """
    project_key = str(project_id)
    asset_key = str(asset_id)

    def _delete() -> None:
        try:
            store.delete_asset(project_key, asset_key)
        except (AssetStoreError, OSError) as exc:
            if on_error is not None:
                on_error(exc)
            else:
                logger.warning(
                    "failed to delete asset files for %s", asset_key, exc_info=True
                )

    session.info.setdefault(_POST_COMMIT_ASSET_FILE_DELETIONS, []).append(_delete)


@event.listens_for(Session, "after_commit")
def _run_post_commit_asset_file_deletions(session: Session) -> None:
    callbacks = session.info.pop(_POST_COMMIT_ASSET_FILE_DELETIONS, None)
    if not callbacks:
        return
    for callback in callbacks:
        try:
            callback()
        except Exception:
            logger.warning("post-commit asset file deletion failed", exc_info=True)


@event.listens_for(Session, "after_rollback")
def _discard_post_commit_asset_file_deletions(session: Session) -> None:
    session.info.pop(_POST_COMMIT_ASSET_FILE_DELETIONS, None)

DEFAULT_MAX_BYTES = 25 * 1024 * 1024
TEXT_SNAPSHOT_LIMIT = 256 * 1024

ALLOWED_UPLOAD_MIMES: frozenset[str] = frozenset(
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
IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
VIDEO_MIMES = frozenset({"video/mp4", "video/webm"})
AUDIO_MIMES = frozenset({"audio/mpeg", "audio/wav"})
TEXT_MIMES = frozenset({"text/plain", "text/markdown"})

MIME_EXT: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "video/mp4": "mp4",
    "video/webm": "webm",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "text/plain": "txt",
    "text/markdown": "md",
}
# Extensions accepted by builder-sandbox ``assets[]``.
BAKEABLE_MIMES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "video/mp4",
        "video/webm",
        "audio/mpeg",
        "audio/wav",
    }
)

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_DANGEROUS_MARKERS = (
    b"<svg",
    b"<!doctype html",
    b"<html",
    b"<script",
    b"<iframe",
    b"<object",
    b"<embed",
)

SYSTEM_DEFAULT_MEDIA_ID = uuid.uuid5(uuid.NAMESPACE_URL, "super-atoms:system:media:default")


# --------------------------------------------------------------------------- #
# AssetStore (ADR-0010) + LocalDirAssetStore (T0-05 reference)
# --------------------------------------------------------------------------- #
class AssetStoreError(Exception):
    def __init__(self, code: str, message: str, **details: object) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = {key: value for key, value in details.items() if value is not None}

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


class AssetStore(Protocol):
    def put(
        self,
        project_id: str,
        asset_id: str,
        filename: str,
        data: bytes,
        mime: str,
        *,
        validate_mime: bool = True,
    ) -> AssetRecord: ...

    def get(self, project_id: str, asset_id: str, filename: str) -> bytes: ...

    def exists(self, project_id: str, asset_id: str, filename: str) -> bool: ...

    def delete(self, project_id: str, asset_id: str, filename: str) -> bool: ...

    def read_key(self, storage_key: str) -> bytes: ...

    def delete_key(self, storage_key: str) -> bool: ...

    def delete_asset(self, project_id: str, asset_id: str) -> bool: ...


def _percent_decodes_to_traversal(value: str) -> bool:
    lowered = value.lower()
    for index in range(len(lowered) - 2):
        if lowered[index] == "%" and lowered[index + 1 : index + 3] == "2e":
            return True
        if lowered[index] == "%" and lowered[index + 1 : index + 3] in {"2f", "5c"}:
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

    def bad(label: str) -> AssetStoreError:
        return AssetStoreError(
            "unsupported_media_type", f"Content is not a valid {label} file.", mime=mime
        )

    if mime == "image/png":
        if not starts_with(b"\x89PNG\r\n\x1a\n"):
            raise bad("PNG")
    elif mime == "image/jpeg":
        if not starts_with(b"\xff\xd8\xff"):
            raise bad("JPEG")
    elif mime == "image/gif":
        if not starts_with(b"GIF87a", b"GIF89a"):
            raise bad("GIF")
    elif mime == "image/webp":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise bad("WebP")
    elif mime == "video/mp4":
        if not (len(data) >= 12 and data[4:8] == b"ftyp"):
            raise bad("MP4")
    elif mime == "video/webm":
        if not starts_with(b"\x1a\x45\xdf\xa3"):
            raise bad("WebM")
    elif mime == "audio/mpeg":
        mp3_sync = len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
        if not (starts_with(b"ID3") or mp3_sync):
            raise bad("MP3")
    elif mime == "audio/wav":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
            raise bad("WAV")
    elif mime in TEXT_MIMES:
        if b"\x00" in data:
            raise AssetStoreError(
                "unsupported_media_type", "Text upload contains NUL bytes.", mime=mime
            )
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssetStoreError(
                "unsupported_media_type", "Text upload is not valid UTF-8.", mime=mime
            ) from exc


class LocalDirAssetStore:
    """Filesystem-backed AssetStore: ``DATA_DIR/assets/<project>/<asset>/<file>``."""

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
        self.allowed_mimes = (
            frozenset(allowed_mimes) if allowed_mimes is not None else ALLOWED_UPLOAD_MIMES
        )

    def _project_root(self, project_id: str) -> tuple[str, Path, Path]:
        project_id = _validate_id(project_id, "project_id")
        unresolved = self.assets_root / project_id
        resolved = unresolved.resolve()
        if not resolved.is_relative_to(self._assets_root_resolved):
            raise AssetStoreError("invalid_path", "Project directory resolves outside assets root.")
        return project_id, unresolved, resolved

    def _resolve_path(
        self, project_id: str, asset_id: str, filename: str
    ) -> tuple[str, str, str, Path]:
        project_id, _unresolved_project, project_root_resolved = self._project_root(project_id)
        asset_id = _validate_id(asset_id, "asset_id")
        filename = _validate_filename(filename)
        candidate = self.assets_root / project_id / asset_id / filename
        resolved = candidate.resolve()
        if not resolved.is_relative_to(project_root_resolved):
            raise AssetStoreError("invalid_path", "Resolved asset path escapes its project prefix.")
        if resolved == project_root_resolved:
            raise AssetStoreError("invalid_path", "Asset path must name a file inside the project.")
        return project_id, asset_id, filename, resolved

    def storage_key(self, project_id: str, asset_id: str, filename: str) -> str:
        project_id, asset_id, filename, _path = self._resolve_path(project_id, asset_id, filename)
        return f"assets/{project_id}/{asset_id}/{filename}"

    def _parse_key(self, storage_key: str) -> tuple[str, str, str]:
        if not isinstance(storage_key, str) or "\x00" in storage_key or "\\" in storage_key:
            raise AssetStoreError("invalid_path", "storage_key is invalid.")
        parts = storage_key.split("/")
        if len(parts) != 4 or parts[0] != "assets":
            raise AssetStoreError(
                "invalid_path", "storage_key must be assets/<project>/<asset>/<file>."
            )
        return parts[1], parts[2], parts[3]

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
                    f"MIME {normalized_mime} is blocked (SVG/HTML/script uploads are rejected).",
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
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp_name)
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
        with contextlib.suppress(OSError):
            path.parent.rmdir()
        return True

    def read_key(self, storage_key: str) -> bytes:
        project_id, asset_id, filename = self._parse_key(storage_key)
        return self.get(project_id, asset_id, filename)

    def delete_key(self, storage_key: str) -> bool:
        project_id, asset_id, filename = self._parse_key(storage_key)
        return self.delete(project_id, asset_id, filename)

    def delete_asset(self, project_id: str, asset_id: str) -> bool:
        _project_id, _unresolved, project_root = self._project_root(project_id)
        asset_id = _validate_id(asset_id, "asset_id")
        directory = (project_root / asset_id).resolve()
        if directory == project_root or not directory.is_relative_to(project_root):
            raise AssetStoreError("invalid_path", "Asset directory escapes its project prefix.")
        if not directory.is_dir():
            return False
        shutil.rmtree(directory)
        return True


def max_asset_bytes() -> int:
    raw = os.environ.get("ASSET_MAX_BYTES", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return DEFAULT_MAX_BYTES


def get_asset_store(
    settings: Settings | None = None, *, max_bytes: int | None = None
) -> LocalDirAssetStore:
    active = settings or get_settings()
    return LocalDirAssetStore(
        active.data_dir,
        max_bytes=max_bytes if max_bytes is not None else max_asset_bytes(),
    )


# --------------------------------------------------------------------------- #
# Validation + image processing
# --------------------------------------------------------------------------- #
def normalize_mime(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def kind_for_mime(mime: str) -> str:
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime in TEXT_MIMES:
        return "text"
    return "other"


def sanitize_original_filename(value: str | None, mime: str) -> str:
    raw = value or ""
    raw = raw.replace("\\", "/").split("/")[-1]
    cleaned = "".join(
        ch for ch in unicodedata.normalize("NFKC", raw) if ord(ch) >= 32 and ord(ch) != 127
    ).strip()
    if not cleaned or cleaned in {".", ".."}:
        cleaned = f"upload.{MIME_EXT.get(mime, 'bin')}"
    return cleaned[:255]


def validate_upload(data: bytes, mime: str, *, max_bytes: int | None = None) -> str:
    """Validate an upload payload against the whitelist; returns normalized MIME."""
    normalized = normalize_mime(mime)
    limit = max_bytes if max_bytes is not None else max_asset_bytes()
    if len(data) > limit:
        raise AppError(
            "file_too_large",
            f"File exceeds {limit} bytes",
            status_code=413,
            details={"bytes": len(data), "max_bytes": limit},
        )
    if normalized in BLOCKED_MIMES:
        raise AppError(
            "unsupported_media_type",
            f"MIME {normalized} is explicitly blocked (SVG/HTML/script uploads are rejected)",
            status_code=415,
            details={"mime": normalized},
        )
    if normalized not in ALLOWED_UPLOAD_MIMES:
        raise AppError(
            "unsupported_media_type",
            f"MIME {normalized or '<empty>'} is not in the upload whitelist",
            status_code=415,
            details={"mime": normalized},
        )
    try:
        _sniff_content(data, normalized)
        if normalized in IMAGE_MIMES:
            _verify_image_decodable(data)
    except AssetStoreError as exc:
        raise AppError(exc.code, exc.message, status_code=415, details=exc.details or None) from exc
    return normalized


def _verify_image_decodable(data: bytes) -> None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except Exception as exc:
        raise AssetStoreError(
            "unsupported_media_type", "Image content could not be decoded.", mime=None
        ) from exc


@dataclass(frozen=True)
class ProcessedAsset:
    content: bytes
    mime: str
    ext: str
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    thumbnail: bytes | None = None
    thumbnail_mime: str | None = None
    thumbnail_ext: str | None = None
    text_snapshot: str | None = None
    has_text: bool = False


def _clean_image(img: Any) -> Any:
    from PIL import Image

    return Image.frombytes(img.mode, img.size, img.tobytes())


def _reencode_image(data: bytes, mime: str) -> ProcessedAsset:
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as raw:
            raw.load()
            frames: list[Any] = []
            durations: list[int] = []
            loop = int(raw.info.get("loop", 0) or 0)
            if getattr(raw, "is_animated", False) and mime == "image/gif":
                for frame in range(raw.n_frames):
                    raw.seek(frame)
                    durations.append(int(raw.info.get("duration", 100) or 100))
                    transposed = ImageOps.exif_transpose(raw.copy())
                    frames.append(_clean_image(transposed.convert("RGBA")))
            transposed = ImageOps.exif_transpose(raw.copy())
            first = _clean_image(transposed)
            width, height = first.size
            out = io.BytesIO()
            if mime == "image/gif" and frames:
                frames[0].save(
                    out,
                    format="GIF",
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=loop,
                    disposal=2,
                )
            elif mime == "image/jpeg":
                first.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
            elif mime == "image/png":
                first.save(out, format="PNG")
            elif mime == "image/webp":
                first.save(out, format="WEBP", quality=88, method=4)
            else:
                first.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
                mime = "image/jpeg"
            content = out.getvalue()

            thumb_source = frames[0] if frames else first
            if thumb_source.mode not in ("RGB", "RGBA"):
                thumb_source = thumb_source.convert("RGBA")
            thumb_source.thumbnail((512, 512), Image.LANCZOS)
            thumb_out = io.BytesIO()
            try:
                thumb_source.save(thumb_out, format="WEBP", quality=80, method=4)
                thumb_mime = "image/webp"
            except Exception:
                thumb_out = io.BytesIO()
                thumb_source.convert("RGB").save(thumb_out, format="JPEG", quality=80)
                thumb_mime = "image/jpeg"
            thumb_bytes = thumb_out.getvalue()
    except Exception as exc:
        raise AssetStoreError(
            "unsupported_media_type", "Image content could not be processed.", mime=mime
        ) from exc
    return ProcessedAsset(
        content=content,
        mime=mime,
        ext=MIME_EXT.get(mime, "bin"),
        width=width,
        height=height,
        thumbnail=thumb_bytes,
        thumbnail_mime=thumb_mime,
        thumbnail_ext=MIME_EXT.get(thumb_mime, "jpg"),
    )


def process_asset_bytes(data: bytes, mime: str) -> ProcessedAsset:
    """Re-encode images (strip EXIF), snapshot text, validate media containers."""
    normalized = normalize_mime(mime)
    if normalized in IMAGE_MIMES:
        return _reencode_image(data, normalized)
    if normalized in VIDEO_MIMES:
        return ProcessedAsset(content=data, mime=normalized, ext=MIME_EXT[normalized])
    if normalized in AUDIO_MIMES:
        return ProcessedAsset(content=data, mime=normalized, ext=MIME_EXT[normalized])
    if normalized in TEXT_MIMES:
        text = data.decode("utf-8")
        encoded = text.encode()
        snapshot = text if len(encoded) <= TEXT_SNAPSHOT_LIMIT else None
        return ProcessedAsset(
            content=encoded,
            mime=normalized,
            ext=MIME_EXT[normalized],
            text_snapshot=snapshot,
            has_text=snapshot is not None,
        )
    raise AssetStoreError(
        "unsupported_media_type", f"MIME {normalized} cannot be processed.", mime=normalized
    )


def make_mock_image(prompt: str, *, seed: str = "") -> ProcessedAsset:
    """Deterministic mock AIGC image (explicitly marked is_mock in metadata)."""
    from PIL import Image, ImageDraw

    digest = hashlib.sha256(f"{seed}:{prompt}".encode()).digest()
    width, height = 512, 384
    base = (digest[0], digest[1], digest[2])
    accent = (digest[3], digest[4], digest[5])
    img = Image.new("RGB", (width, height), base)
    draw = ImageDraw.Draw(img)
    for index in range(0, height, 8):
        ratio = index / max(height - 1, 1)
        color = tuple(int(base[c] * (1 - ratio) + accent[c] * ratio) for c in range(3))
        draw.rectangle([0, index, width, index + 8], fill=color)
    draw.ellipse([96, 64, 416, 320], fill=accent, outline=(250, 250, 250), width=6)
    draw.rectangle([176, 160, 336, 240], fill=(250, 250, 250))
    out = io.BytesIO()
    img.save(out, format="PNG")
    content = out.getvalue()
    thumb = img.copy()
    thumb.thumbnail((512, 512), Image.LANCZOS)
    thumb_out = io.BytesIO()
    thumb.save(thumb_out, format="WEBP", quality=80, method=4)
    return ProcessedAsset(
        content=content,
        mime="image/png",
        ext="png",
        width=width,
        height=height,
        thumbnail=thumb_out.getvalue(),
        thumbnail_mime="image/webp",
        thumbnail_ext="webp",
    )


def make_mock_video(prompt: str, *, seed: str = "", duration_ms: int = 3000) -> ProcessedAsset:
    """Deterministic mock AIGC MP4 placeholder + generated poster image."""
    digest = hashlib.sha256(f"{seed}:{prompt}".encode()).digest()
    ftyp = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    payload = (digest * 64)[:2048]
    mdat_header = (len(payload) + 8).to_bytes(4, "big") + b"mdat"
    content = ftyp + mdat_header + payload
    poster = make_mock_image(prompt, seed=f"{seed}:poster")
    return ProcessedAsset(
        content=content,
        mime="video/mp4",
        ext="mp4",
        width=640,
        height=360,
        duration_ms=int(duration_ms) if str(duration_ms).isdigit() else 3000,
        thumbnail=poster.thumbnail,
        thumbnail_mime=poster.thumbnail_mime,
        thumbnail_ext=poster.thumbnail_ext,
    )


# --------------------------------------------------------------------------- #
# Serialization
# --------------------------------------------------------------------------- #
def _parse_error(value: str | None) -> Any:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
        if isinstance(parsed, (dict, list)):
            return parsed
    except (TypeError, ValueError):
        pass
    return value


def asset_job_dict(job: AssetJob) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "project_id": str(job.project_id),
        "asset_id": str(job.asset_id),
        "type": job.kind,
        "provider_config_id": str(job.provider_config_id) if job.provider_config_id else None,
        "prompt": job.prompt,
        "params": job.params if isinstance(job.params, dict) else {},
        "status": job.status,
        "error": _parse_error(job.error),
        "attempts": int(job.attempts),
        "created_at": iso(job.created_at),
        "started_at": iso(job.started_at),
        "finished_at": iso(job.finished_at),
    }


def asset_dict(session: Session, asset: Asset) -> dict[str, Any]:
    latest_job = session.scalar(
        select(AssetJob)
        .where(AssetJob.asset_id == asset.id)
        .order_by(AssetJob.created_at.desc(), AssetJob.id.desc())
        .limit(1)
    )
    node = session.scalar(
        select(CanvasItem).where(
            CanvasItem.project_id == asset.project_id,
            CanvasItem.item_type == "asset",
            CanvasItem.ref_id == asset.id,
        )
    )
    references = session.execute(
        select(VersionAsset, Version)
        .join(Version, Version.id == VersionAsset.version_id)
        .where(
            VersionAsset.asset_id == asset.id,
            Version.deleted_at.is_(None),
        )
        .order_by(Version.number.asc(), VersionAsset.path.asc())
    ).all()
    thumbnail_url = (
        f"/api/assets/{asset.id}/thumbnail"
        if asset.kind in ("image", "video")
        and asset.status in ("pending", "processing", "ready", "archived")
        else None
    )
    meta = dict(asset.meta) if isinstance(asset.meta, dict) else {}
    return {
        "id": str(asset.id),
        "project_id": str(asset.project_id),
        "kind": asset.kind,
        "source": asset.source,
        "status": asset.status,
        "original_filename": asset.original_filename,
        "mime": asset.mime,
        "bytes": int(asset.bytes or 0),
        "sha256": asset.sha256,
        "width": asset.width,
        "height": asset.height,
        "duration_ms": asset.duration_ms,
        "meta": meta,
        "created_by": asset.created_by,
        "created_by_agent_id": (
            str(asset.created_by_agent_id) if asset.created_by_agent_id else None
        ),
        "ticket_id": str(asset.ticket_id) if asset.ticket_id else None,
        "run_id": asset.run_id,
        "latest_job_id": str(latest_job.id) if latest_job is not None else None,
        "canvas_node_id": str(node.id) if node is not None else None,
        "referenced_by_versions": [
            {
                "id": str(version.id),
                "number": int(version.number),
                "path": version_asset.path,
                "sha256": version_asset.sha256,
            }
            for version_asset, version in references
        ],
        "content_url": f"/api/assets/{asset.id}/content",
        "thumbnail_url": thumbnail_url,
        "archived_at": iso(asset.archived_at),
        "created_at": iso(asset.created_at),
        "updated_at": iso(asset.updated_at),
    }


def asset_event_payload(session: Session, asset: Asset, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"asset": asset_dict(session, asset)}
    payload.update(extra)
    return payload


def emit_asset_created(session: Session, asset: Asset) -> None:
    append_event(
        session,
        asset.project_id,
        "asset.created",
        ticket_id=asset.ticket_id,
        data=asset_event_payload(session, asset),
    )


def emit_asset_updated(session: Session, asset: Asset, *, summary: str | None = None) -> None:
    data = asset_event_payload(session, asset)
    if summary:
        data["summary"] = summary
    append_event(
        session,
        asset.project_id,
        "asset.updated",
        ticket_id=asset.ticket_id,
        data=data,
    )


def emit_job_created(session: Session, job: AssetJob) -> None:
    append_event(
        session,
        job.project_id,
        "asset_job.created",
        data={"job": asset_job_dict(job)},
    )


def emit_job_updated(session: Session, job: AssetJob) -> None:
    append_event(
        session,
        job.project_id,
        "asset_job.updated",
        data={"job": asset_job_dict(job)},
    )


# --------------------------------------------------------------------------- #
# Listing helpers
# --------------------------------------------------------------------------- #
def _paginate(
    session: Session,
    query: Any,
    model: Any,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[Any], str | None]:
    bounded = min(max(limit, 1), 200)
    data = decode_cursor(cursor)
    query = query.order_by(model.created_at.desc(), model.id.desc())
    if data:
        try:
            created = datetime.fromisoformat(str(data["t"]))
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            row_id = uuid.UUID(str(data["i"]))
        except Exception as exc:
            raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
        query = query.where(
            (model.created_at < created.astimezone(UTC))
            | ((model.created_at == created.astimezone(UTC)) & (model.id < row_id))
        )
    rows = list(session.scalars(query.limit(bounded + 1)).all())
    has_more = len(rows) > bounded
    page = rows[:bounded]
    next_cursor: str | None = None
    if has_more and page:
        oldest = page[-1]
        created_at = oldest.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        next_cursor = encode_cursor(
            {"t": created_at.astimezone(UTC).isoformat(), "i": str(oldest.id)}
        )
    return page, next_cursor


def list_assets(
    session: Session,
    project: Project,
    *,
    kind: str | None,
    source: str | None,
    status: str | None,
    include_archived: bool,
    limit: int,
    cursor: str | None,
) -> tuple[list[Asset], str | None]:
    if kind is not None and kind not in ("image", "video", "audio", "text", "other"):
        raise AppError(
            "validation_error", "Invalid kind filter", status_code=422, details={"field": "kind"}
        )
    if source is not None and source not in ("upload", "aigc", "app"):
        raise AppError(
            "validation_error",
            "Invalid source filter",
            status_code=422,
            details={"field": "source"},
        )
    if status is not None and status not in (
        "pending",
        "processing",
        "ready",
        "failed",
        "archived",
    ):
        raise AppError(
            "validation_error",
            "Invalid status filter",
            status_code=422,
            details={"field": "status"},
        )
    query = select(Asset).where(Asset.project_id == project.id)
    if kind is not None:
        query = query.where(Asset.kind == kind)
    if source is not None:
        query = query.where(Asset.source == source)
    if status is not None:
        query = query.where(Asset.status == status)
    if not include_archived:
        query = query.where(Asset.status != "archived")
    return _paginate(session, query, Asset, limit=limit, cursor=cursor)


def list_asset_jobs(
    session: Session,
    project: Project,
    *,
    asset_id: str | None,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AssetJob], str | None]:
    if status is not None and status not in (
        "queued",
        "running",
        "succeeded",
        "failed",
        "cancelled",
    ):
        raise AppError(
            "validation_error",
            "Invalid status filter",
            status_code=422,
            details={"field": "status"},
        )
    query = select(AssetJob).where(AssetJob.project_id == project.id)
    if asset_id is not None:
        try:
            parsed_asset = uuid.UUID(str(asset_id))
        except (TypeError, ValueError) as exc:
            raise AppError("validation_error", "Invalid asset_id filter", status_code=422) from exc
        query = query.where(AssetJob.asset_id == parsed_asset)
    if status is not None:
        query = query.where(AssetJob.status == status)
    return _paginate(session, query, AssetJob, limit=limit, cursor=cursor)


# --------------------------------------------------------------------------- #
# Ownership lookups
# --------------------------------------------------------------------------- #
def get_asset_for_owner(
    session: Session, owner_token_hash: str, asset_id: str
) -> Asset:
    try:
        parsed = uuid.UUID(str(asset_id))
    except (TypeError, ValueError) as exc:
        raise AppError("asset_not_found", "Asset not found", status_code=404) from exc
    asset = session.scalar(
        select(Asset)
        .join(Project, Project.id == Asset.project_id)
        .where(Asset.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    return asset


def get_asset_job_for_owner(
    session: Session, owner_token_hash: str, job_id: str
) -> AssetJob:
    try:
        parsed = uuid.UUID(str(job_id))
    except (TypeError, ValueError) as exc:
        raise AppError("asset_not_found", "Asset job not found", status_code=404) from exc
    job = session.scalar(
        select(AssetJob)
        .join(Project, Project.id == AssetJob.project_id)
        .where(AssetJob.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if job is None:
        raise AppError("asset_not_found", "Asset job not found", status_code=404)
    return job


# --------------------------------------------------------------------------- #
# Media provider resolution
# --------------------------------------------------------------------------- #
def _ensure_system_default_media(session: Session) -> ProviderConfig | None:
    existing = session.get(ProviderConfig, SYSTEM_DEFAULT_MEDIA_ID)
    if existing is not None:
        if (
            existing.kind == "media"
            and existing.scope == "system"
            and existing.enabled
            and existing.is_default
        ):
            return existing
        return None
    provider = ProviderConfig(
        id=SYSTEM_DEFAULT_MEDIA_ID,
        kind="media",
        scope="system",
        owner_token_hash=None,
        adapter="mock",
        label="Mock Media",
        base_url=None,
        api_key_ref="MOCK_MEDIA_API_KEY",
        default_model="mock-media-1",
        params={},
        capabilities={"image": True, "video": True, "is_mock": True},
        enabled=True,
        is_default=True,
        read_only=True,
    )
    session.add(provider)
    session.flush()
    return provider


def resolve_media_provider(
    session: Session,
    *,
    owner_token_hash: str,
    provider_config_id: str | None,
) -> ProviderConfig:
    if provider_config_id:
        try:
            parsed = uuid.UUID(str(provider_config_id))
        except (TypeError, ValueError) as exc:
            raise AppError(
                "media_provider_unavailable",
                "Media provider is not available",
                status_code=409,
            ) from exc
        provider = session.scalar(
            select(ProviderConfig).where(
                ProviderConfig.id == parsed,
                ProviderConfig.kind == "media",
                ProviderConfig.enabled.is_(True),
                (
                    (ProviderConfig.scope == "system")
                    | (
                        (ProviderConfig.scope == "owner")
                        & (ProviderConfig.owner_token_hash == owner_token_hash)
                    )
                ),
            )
        )
        if provider is None:
            raise AppError(
                "media_provider_unavailable",
                "Media provider is not available",
                status_code=409,
            )
        return provider
    owner_default = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.kind == "media",
            ProviderConfig.scope == "owner",
            ProviderConfig.owner_token_hash == owner_token_hash,
            ProviderConfig.enabled.is_(True),
            ProviderConfig.is_default.is_(True),
        )
    )
    if owner_default is not None:
        return owner_default
    system_default = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.kind == "media",
            ProviderConfig.scope == "system",
            ProviderConfig.enabled.is_(True),
            ProviderConfig.is_default.is_(True),
        )
    )
    if system_default is not None:
        return system_default
    ensured = _ensure_system_default_media(session)
    if ensured is None:
        raise AppError(
            "media_provider_unavailable",
            "Media provider is not available",
            status_code=409,
        )
    return ensured


def media_provider_is_mock(provider: ProviderConfig) -> bool:
    return provider.adapter == "mock"


# --------------------------------------------------------------------------- #
# Asset / job creation
# --------------------------------------------------------------------------- #
def create_uploaded_asset(
    session: Session,
    project: Project,
    *,
    filename: str | None,
    mime: str | None,
    data: bytes,
    place_on_canvas: bool = True,
    group_id: str | None = None,
    purpose: str = "canvas",
) -> tuple[Asset, AssetJob]:
    # Serialize with asset GC/cleanup and quota checks before any asset/job row
    # or project_events FK write.
    lock_project(session, project.id)
    if purpose not in ("canvas", "message"):
        raise AppError(
            "validation_error",
            "purpose must be canvas or message",
            status_code=422,
            details={"field": "purpose"},
        )
    normalized_mime = validate_upload(data, mime or "")
    target_group = validate_canvas_group(session, project, group_id)
    check_storage_quota(
        session, project=project, additional_bytes=len(data), phase="asset_upload"
    )
    ensure_asset_quota(session, project)
    kind = kind_for_mime(normalized_mime)
    asset_id = uuid.uuid4()
    store = get_asset_store()
    storage_name = f"upload.{MIME_EXT.get(normalized_mime, 'bin')}"
    try:
        record = store.put(
            str(project.id), str(asset_id), storage_name, data, normalized_mime
        )
    except AssetStoreError as exc:
        status_code = 413 if exc.code == "file_too_large" else 415
        raise AppError(exc.code, exc.message, status_code=status_code) from exc
    meta: dict[str, Any] = {
        "purpose": purpose,
        "place_on_canvas": bool(place_on_canvas),
        "group_id": str(target_group) if target_group else None,
        "has_text": False,
    }
    asset = Asset(
        id=asset_id,
        project_id=project.id,
        kind=kind,
        source="upload",
        status="pending",
        original_filename=sanitize_original_filename(filename, normalized_mime),
        storage_key=record.storage_key,
        mime=normalized_mime,
        bytes=len(data),
        sha256=record.sha256,
        meta=meta,
        created_by="owner",
    )
    session.add(asset)
    session.flush()
    job = AssetJob(
        project_id=project.id,
        asset_id=asset.id,
        kind="upload_process",
        params={},
        status="queued",
    )
    session.add(job)
    session.flush()
    emit_asset_created(session, asset)
    emit_job_created(session, job)
    return asset, job


def create_generation(
    session: Session,
    project: Project,
    *,
    owner_token_hash: str,
    kind: str,
    prompt: str,
    params: dict[str, Any] | None = None,
    provider_config_id: str | None = None,
    place_on_canvas: bool = True,
    group_id: str | None = None,
    created_by: str = "owner",
    created_by_agent_id: uuid.UUID | None = None,
    ticket_id: uuid.UUID | None = None,
    run_id: str | None = None,
) -> tuple[Asset, AssetJob]:
    # Global order: project advisory before owner advisory/row/event writes.
    lock_project(session, project.id)
    if kind not in ("image", "video"):
        raise AppError(
            "validation_error",
            "kind must be image or video",
            status_code=422,
            details={"field": "kind"},
        )
    prompt_text = (prompt or "").strip() if isinstance(prompt, str) else ""
    if not 1 <= len(prompt_text) <= 4000:
        raise AppError(
            "validation_error",
            "prompt must be 1-4000 characters",
            status_code=422,
            details={"field": "prompt"},
        )
    clean_params = dict(params) if isinstance(params, dict) else {}
    if params is not None and not isinstance(params, dict):
        raise AppError(
            "validation_error",
            "params must be an object",
            status_code=422,
            details={"field": "params"},
        )
    encoded_params = json.dumps(clean_params, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    if len(encoded_params) > 4096:
        raise AppError(
            "validation_error",
            "params must not exceed 4KB",
            status_code=422,
            details={"field": "params"},
        )
    target_group = validate_canvas_group(session, project, group_id)
    check_storage_quota(session, project=project, phase="asset_generate")
    ensure_asset_quota(session, project)
    provider = resolve_media_provider(
        session, owner_token_hash=owner_token_hash, provider_config_id=provider_config_id
    )
    is_mock = media_provider_is_mock(provider)
    model_name = provider.default_model or ("mock-media-1" if is_mock else provider.adapter)
    meta: dict[str, Any] = {
        "prompt": prompt_text,
        "provider": provider.adapter,
        "model": model_name,
        "params": clean_params,
        "is_mock": is_mock,
        "place_on_canvas": bool(place_on_canvas),
        "group_id": str(target_group) if target_group else None,
        "has_text": False,
    }
    asset = Asset(
        project_id=project.id,
        kind=kind,
        source="aigc",
        status="pending",
        original_filename=None,
        storage_key="",
        mime=None,
        bytes=0,
        sha256=None,
        meta=meta,
        created_by=created_by,
        created_by_agent_id=created_by_agent_id,
        ticket_id=ticket_id,
        run_id=run_id,
    )
    session.add(asset)
    session.flush()
    job = AssetJob(
        project_id=project.id,
        asset_id=asset.id,
        provider_config_id=provider.id,
        kind="generate_image" if kind == "image" else "generate_video",
        prompt=prompt_text,
        params=clean_params,
        status="queued",
    )
    session.add(job)
    session.flush()
    emit_asset_created(session, asset)
    emit_job_created(session, job)
    return asset, job


# --------------------------------------------------------------------------- #
# Retry / cancel / delete
# --------------------------------------------------------------------------- #
def _new_job_from(
    session: Session, asset: Asset, source_job: AssetJob
) -> AssetJob:
    job = AssetJob(
        project_id=asset.project_id,
        asset_id=asset.id,
        provider_config_id=source_job.provider_config_id,
        kind=source_job.kind,
        prompt=source_job.prompt,
        params=dict(source_job.params) if isinstance(source_job.params, dict) else {},
        status="queued",
    )
    session.add(job)
    asset.status = "pending"
    asset.updated_at = datetime.now(UTC)
    session.flush()
    emit_asset_updated(session, asset, summary="重试资产任务")
    emit_job_created(session, job)
    return job


def retry_job(session: Session, job: AssetJob) -> tuple[AssetJob, Asset]:
    lock_project(session, job.project_id)
    job = session.get(AssetJob, job.id, populate_existing=True)
    if job is None:
        raise AppError("asset_not_found", "Asset job not found", status_code=404)
    asset = session.get(Asset, job.asset_id, populate_existing=True)
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    if job.status not in ("failed", "cancelled") or asset.status in ("ready", "archived"):
        raise AppError(
            "job_not_retryable",
            "Job is not retryable",
            status_code=409,
            details={"status": job.status, "asset_status": asset.status},
        )
    new_job = _new_job_from(session, asset, job)
    return new_job, asset


def retry_asset(session: Session, asset: Asset) -> tuple[Asset, AssetJob]:
    lock_project(session, asset.project_id)
    asset = session.get(Asset, asset.id, populate_existing=True)
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    latest = session.scalar(
        select(AssetJob)
        .where(AssetJob.asset_id == asset.id)
        .order_by(AssetJob.created_at.desc(), AssetJob.id.desc())
        .limit(1)
    )
    if (
        asset.status != "failed"
        or latest is None
        or latest.status not in ("failed", "cancelled")
    ):
        raise AppError(
            "asset_not_retryable",
            "Asset is not retryable",
            status_code=409,
            details={"asset_status": asset.status},
        )
    new_job = _new_job_from(session, asset, latest)
    return asset, new_job


def _cancel_job(session: Session, job: AssetJob, asset: Asset) -> AssetJob:
    now = datetime.now(UTC)
    job.status = "cancelled"
    job.finished_at = now
    job.error = json.dumps(
        {"code": "cancelled", "message": "任务已取消"}, ensure_ascii=False
    )
    if asset.status != "archived":
        asset.status = "failed"
        asset.updated_at = now
    session.flush()
    emit_job_updated(session, job)
    emit_asset_updated(session, asset, summary="资产任务已取消")
    return job


def cancel_job(session: Session, job: AssetJob) -> AssetJob:
    lock_project(session, job.project_id)
    job = session.get(AssetJob, job.id, populate_existing=True)
    if job is None:
        raise AppError("asset_not_found", "Asset job not found", status_code=404)
    asset = session.get(Asset, job.asset_id, populate_existing=True)
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    if job.status == "cancelled":
        return job
    if job.status not in ("queued", "running"):
        raise AppError(
            "job_not_cancellable",
            "Job is not cancellable",
            status_code=409,
            details={"status": job.status},
        )
    return _cancel_job(session, job, asset)


def cancel_active_asset_jobs(session: Session, asset: Asset) -> AssetJob | None:
    lock_project(session, asset.project_id)
    asset = session.get(Asset, asset.id, populate_existing=True)
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    active = list(
        session.scalars(
            select(AssetJob)
            .where(AssetJob.asset_id == asset.id, AssetJob.status.in_(("queued", "running")))
            .order_by(AssetJob.created_at.desc(), AssetJob.id.desc())
        ).all()
    )
    if not active:
        return None
    last: AssetJob | None = None
    for job in active:
        last = _cancel_job(session, job, asset)
    return last


def delete_asset(
    session: Session, project: Project, asset: Asset
) -> str:
    """Archive referenced assets; physically delete unreferenced ones."""
    lock_project(session, project.id)
    asset = session.get(Asset, asset.id, populate_existing=True)
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    reference_count = int(
        session.scalar(
            select(func.count())
            .select_from(VersionAsset)
            .where(VersionAsset.asset_id == asset.id)
        )
        or 0
    )
    if reference_count > 0:
        if asset.status != "archived":
            now = datetime.now(UTC)
            asset.status = "archived"
            asset.archived_at = now
            asset.updated_at = now
            session.flush()
            emit_asset_updated(session, asset, summary="资产被版本引用，已归档")
        return "archived"

    asset_id = asset.id
    store = get_asset_store()
    remove_asset_node(session, project, asset_id)
    append_event(
        session,
        project.id,
        "asset.updated",
        data={
            "asset_id": str(asset_id),
            "project_id": str(project.id),
            "status": "deleted",
            "deleted": True,
        },
    )
    session.delete(asset)
    session.flush()
    schedule_asset_file_deletion(
        session, store=store, project_id=project.id, asset_id=asset_id
    )
    return "deleted"


# --------------------------------------------------------------------------- #
# Content access helpers
# --------------------------------------------------------------------------- #
def asset_thumbnail_key(asset: Asset) -> str | None:
    meta = asset.meta if isinstance(asset.meta, dict) else {}
    thumb_mime = meta.get("thumbnail_mime")
    if not isinstance(thumb_mime, str):
        return None
    ext = MIME_EXT.get(thumb_mime)
    if ext is None:
        return None
    return f"assets/{asset.project_id}/{asset.id}/thumbnail.{ext}"


def read_asset_content(asset: Asset) -> bytes:
    if not asset.storage_key:
        raise AppError("asset_not_found", "Asset content is not available", status_code=404)
    store = get_asset_store()
    try:
        return store.read_key(asset.storage_key)
    except AssetStoreError as exc:
        raise AppError(
            "asset_not_found", "Asset content is not available", status_code=404
        ) from exc


def read_asset_thumbnail(asset: Asset) -> tuple[bytes, str]:
    if asset.kind not in ("image", "video"):
        raise AppError("thumbnail_not_available", "Thumbnail is not available", status_code=404)
    key = asset_thumbnail_key(asset)
    if key is None:
        raise AppError("thumbnail_not_available", "Thumbnail is not available", status_code=404)
    meta = asset.meta if isinstance(asset.meta, dict) else {}
    store = get_asset_store()
    try:
        data = store.read_key(key)
    except AssetStoreError as exc:
        raise AppError(
            "thumbnail_not_available", "Thumbnail is not available", status_code=404
        ) from exc
    return data, str(meta.get("thumbnail_mime") or "image/webp")


# --------------------------------------------------------------------------- #
# Version pinning (use_asset) + build payload
# --------------------------------------------------------------------------- #
def _normalize_asset_target(target_path: str | None, asset: Asset) -> str:
    normalized_mime = normalize_mime(asset.mime)
    ext = MIME_EXT.get(normalized_mime)
    if normalized_mime not in BAKEABLE_MIMES or ext is None:
        raise AppError(
            "asset_not_bakeable",
            "Asset kind cannot be baked into a version build",
            status_code=422,
            details={"mime": asset.mime},
        )
    if target_path is None or not str(target_path).strip():
        candidate = f"public/assets/asset-{str(asset.id)[:8]}.{ext}"
    else:
        candidate = unicodedata.normalize("NFKC", str(target_path)).strip()
    if (
        "\\" in candidate
        or "\x00" in candidate
        or candidate.startswith("/")
        or candidate.startswith("~")
    ):
        raise AppError("path_invalid", "Invalid asset target path", status_code=422)
    if any(ord(ch) < 32 for ch in candidate):
        raise AppError("path_invalid", "Invalid asset target path", status_code=422)
    parts = candidate.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        raise AppError("path_invalid", "Invalid asset target path", status_code=422)
    if len(parts) < 3 or parts[0] != "public" or parts[1] != "assets":
        raise AppError(
            "path_invalid",
            "Asset target path must be under public/assets/",
            status_code=422,
        )
    if len("/".join(parts)) > 240:
        raise AppError("path_invalid", "Asset target path is too long", status_code=422)
    filename = parts[-1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", filename):
        raise AppError("path_invalid", "Invalid asset filename", status_code=422)
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    allowed_exts = {ext}
    if normalized_mime == "image/jpeg":
        allowed_exts.add("jpeg")
    if suffix not in allowed_exts:
        raise AppError(
            "path_invalid",
            f"Asset target extension must match {normalized_mime}",
            status_code=422,
            details={"mime": normalized_mime},
        )
    return "/".join(parts)


def use_asset_in_version(
    session: Session,
    *,
    project_id: uuid.UUID,
    version_id: uuid.UUID | None,
    asset_id: str,
    target_path: str | None = None,
    ticket_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    # Serialize with asset GC/cleanup before VersionAsset FK checks and events.
    lock_project(session, project_id)
    if version_id is None:
        raise AppError("version_not_found", "No active draft version for this run", status_code=404)
    version = session.scalar(
        select(Version).where(
            Version.id == version_id,
            Version.project_id == project_id,
            Version.deleted_at.is_(None),
        )
    )
    if version is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    try:
        parsed_asset = uuid.UUID(str(asset_id))
    except (TypeError, ValueError) as exc:
        raise AppError("asset_not_found", "Asset not found", status_code=404) from exc
    asset = session.scalar(
        select(Asset).where(Asset.id == parsed_asset, Asset.project_id == project_id)
    )
    if asset is None:
        raise AppError("asset_not_found", "Asset not found", status_code=404)
    if asset.status not in ("ready", "archived"):
        raise AppError(
            "asset_not_ready",
            "Asset is not ready yet",
            status_code=409,
            details={"status": asset.status},
        )
    path = _normalize_asset_target(target_path, asset)
    store = get_asset_store()
    try:
        data = store.read_key(asset.storage_key)
    except AssetStoreError as exc:
        raise AppError(
            "asset_not_found", "Asset content is not available", status_code=404
        ) from exc
    digest = hashlib.sha256(data).hexdigest()
    if asset.sha256 and digest != asset.sha256:
        raise AppError(
            "asset_checksum_mismatch",
            "Asset content no longer matches its recorded sha256",
            status_code=409,
        )
    existing = session.get(VersionAsset, (version.id, asset.id, path))
    created = existing is None
    if existing is None:
        session.add(
            VersionAsset(
                version_id=version.id,
                asset_id=asset.id,
                path=path,
                sha256=digest,
            )
        )
    else:
        existing.sha256 = digest
    session.flush()
    if created:
        emit_asset_updated(session, asset, summary="资产已引用到版本")
        project = session.get(Project, project_id)
        append_event(
            session,
            project_id,
            "canvas.updated",
            ticket_id=ticket_id,
            data={
                "revision": int(project.canvas_revision) if project is not None else 0,
                "changed": {
                    "edge_type": "asset_version",
                    "asset_id": str(asset.id),
                    "version_id": str(version.id),
                    "changed": "edge_updated",
                },
            },
        )
    return {
        "ok": True,
        "asset_id": str(asset.id),
        "version_id": str(version.id),
        "path": path,
        "sha256": digest,
        "bytes": len(data),
        "mime": normalize_mime(asset.mime),
    }


def load_version_asset_payloads(
    session: Session,
    version_id: uuid.UUID,
    *,
    max_assets: int = 30,
    max_bytes: int = 20 * 1024 * 1024,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Read pinned version assets from AssetStore for the sandbox payload."""
    rows = session.execute(
        select(VersionAsset, Asset)
        .join(Asset, Asset.id == VersionAsset.asset_id)
        .where(VersionAsset.version_id == version_id)
        .order_by(VersionAsset.path.asc())
    ).all()
    if len(rows) > max_assets:
        return [], {
            "code": "limits_exceeded",
            "message": f"版本引用资产数超过上限 {max_assets}",
        }
    store = get_asset_store()
    payloads: list[dict[str, Any]] = []
    total = 0
    for version_asset, asset in rows:
        try:
            data = store.read_key(asset.storage_key)
        except AssetStoreError:
            return [], {
                "code": "asset_not_found",
                "message": f"版本引用的资产文件不可用：{version_asset.path}",
            }
        total += len(data)
        if total > max_bytes:
            return [], {
                "code": "limits_exceeded",
                "message": f"版本引用资产总大小超过上限 {max_bytes} 字节",
            }
        mime = normalize_mime(asset.mime)
        expected_ext = MIME_EXT.get(mime)
        suffix = version_asset.path.rsplit(".", 1)[-1].lower() if "." in version_asset.path else ""
        allowed = {expected_ext} if expected_ext else set()
        if mime == "image/jpeg":
            allowed.add("jpeg")
        if mime not in BAKEABLE_MIMES or suffix not in allowed:
            return [], {
                "code": "asset_mime_not_bakeable",
                "message": f"资产类型不可烘焙到构建产物：{version_asset.path}",
            }
        if version_asset.sha256 and hashlib.sha256(data).hexdigest() != version_asset.sha256:
            return [], {
                "code": "asset_checksum_mismatch",
                "message": f"资产内容与记录 sha256 不一致：{version_asset.path}",
            }
        payloads.append(
            {
                "path": version_asset.path,
                "asset_id": str(asset.id),
                "mime": mime,
                "content_base64": base64.b64encode(data).decode("ascii"),
            }
        )
    return payloads, None


# --------------------------------------------------------------------------- #
# Worker-side readiness transition helpers
# --------------------------------------------------------------------------- #
def asset_placement(asset: Asset) -> tuple[bool, uuid.UUID | None]:
    meta = asset.meta if isinstance(asset.meta, dict) else {}
    place = meta.get("place_on_canvas", True)
    raw_group = meta.get("group_id")
    group_uuid: uuid.UUID | None = None
    if isinstance(raw_group, str) and raw_group:
        try:
            group_uuid = uuid.UUID(raw_group)
        except ValueError:
            group_uuid = None
    return bool(place), group_uuid


def place_ready_asset(session: Session, asset: Asset) -> CanvasItem | None:
    place, group_id = asset_placement(asset)
    if not place:
        return None
    project = session.get(Project, asset.project_id)
    if project is None:
        return None
    return ensure_asset_node(
        session, project, asset_id=asset.id, group_id=group_id
    )
