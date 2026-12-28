"""Sandboxed file tools bound to a version draft root.

The model never receives shell access. Every path is validated (relative,
normalized, no ``..``, no absolute/backslash/NUL, no symlink escape) and
bounded (file count / per-file bytes / total bytes). Methods return structured
dicts instead of raising into the model.

Whitelist names: ``file.list``, ``file.read``, ``file.write``, ``file.delete``.
The Agno-facing function names are ``file_list`` / ``file_read`` /
``file_write`` / ``file_delete`` (function-calling safe); the recorder maps
them back to the whitelist names.
"""

from __future__ import annotations

import json
import os
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from app.agent_runtime.errors import FileToolError
from app.agent_runtime.recording import ToolCallRecord, summarize_payload

MAX_FILES = 200
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
MAX_PATH_LENGTH = 240
_BLOCKED_SEGMENTS = frozenset({"node_modules", "dist", ".git"})

FILE_TOOL_NAMES: dict[str, str] = {
    "file_list": "file.list",
    "file_read": "file.read",
    "file_write": "file.write",
    "file_delete": "file.delete",
}
ASSET_TOOL_NAMES: dict[str, str] = {"use_asset": "asset.use"}
WHITELIST_TO_FUNCTION: dict[str, str] = {value: key for key, value in FILE_TOOL_NAMES.items()}


@dataclass
class ToolContext:
    """Run-scoped metadata carried on every tool_call audit row."""

    run_id: str | None = None
    project_id: str | None = None
    ticket_id: str | None = None
    assignment_id: str | None = None
    agent_definition_id: str | None = None
    agent_key: str | None = None
    approved_by: str | None = None
    version_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


_ACTIVE_TOOLBOX: ContextVar[FileToolbox | None] = ContextVar(
    "super_atoms_active_file_toolbox", default=None
)


def set_active_toolbox(toolbox: FileToolbox | None) -> Any:
    return _ACTIVE_TOOLBOX.set(toolbox)


def reset_active_toolbox(token: Any) -> None:
    _ACTIVE_TOOLBOX.reset(token)


def get_active_toolbox() -> FileToolbox | None:
    return _ACTIVE_TOOLBOX.get()


def safe_root(root: str | Path) -> Path:
    """Resolve a draft root directory (creating it if needed)."""
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    resolved = path.resolve()
    if not resolved.is_dir():
        raise FileToolError("root_unavailable", "Draft root is not a directory.")
    return resolved


def normalize_relative_path(path: str, *, allow_root: bool = False) -> str:
    """Validate and normalize a version-tree relative path."""
    if not isinstance(path, str):
        raise FileToolError("path_invalid", "Path must be a string.")
    if "\x00" in path:
        raise FileToolError("path_invalid", "Path contains a NUL byte.")
    if "\\" in path:
        raise FileToolError("path_invalid", "Backslashes are not allowed in paths.")
    normalized = unicodedata.normalize("NFKC", path).strip()
    if not normalized:
        if allow_root:
            return ""
        raise FileToolError("path_invalid", "Path must not be empty.")
    if any(ord(char) < 32 for char in normalized):
        raise FileToolError("path_invalid", "Path contains control characters.")
    if normalized.startswith("/") or normalized.startswith("~"):
        raise FileToolError("path_invalid", "Absolute paths are not allowed.")
    if len(normalized) > MAX_PATH_LENGTH:
        raise FileToolError("path_invalid", "Path is too long.")
    pure = PurePosixPath(normalized)
    if pure.is_absolute():
        raise FileToolError("path_invalid", "Absolute paths are not allowed.")
    parts: list[str] = []
    for part in pure.parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise FileToolError("path_invalid", "Path traversal ('..') is not allowed.")
        if part.startswith("."):
            raise FileToolError("path_invalid", "Hidden path segments are not allowed.")
        if part.lower() in _BLOCKED_SEGMENTS:
            raise FileToolError("path_invalid", f"Reserved path segment: {part}.")
        parts.append(part)
    if not parts and not allow_root:
        raise FileToolError("path_invalid", "Path must name a file.")
    return "/".join(parts)


def safe_join(root: Path, relative: str, *, must_be_file: bool = False) -> Path:
    """Join a validated relative path under ``root`` with symlink containment."""
    candidate = root.joinpath(*relative.split("/")) if relative else root
    # Reject any symlink component between root and candidate.
    current = root
    for part in relative.split("/") if relative else []:
        current = current / part
        if current.is_symlink():
            raise FileToolError("path_invalid", "Symbolic links are not allowed in the draft tree.")
    resolved = candidate.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise FileToolError("path_invalid", "Path escapes the draft root.")
    if candidate.is_symlink():
        raise FileToolError("path_invalid", "Symbolic links are not allowed.")
    if must_be_file and candidate.exists() and candidate.is_dir():
        raise FileToolError("path_invalid", "Path refers to a directory.")
    return candidate


def _walk_files(root: Path) -> list[tuple[str, int]]:
    files: list[tuple[str, int]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".") and not (Path(dirpath) / name).is_symlink()
        )
        for filename in sorted(filenames):
            full = Path(dirpath) / filename
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(root).as_posix()
            files.append((rel, full.stat().st_size))
    return files


@dataclass
class FileToolbox:
    """File operations against a single isolated version draft tree."""

    root: Path
    context: ToolContext = field(default_factory=ToolContext)
    tool_recorder: Any | None = None
    max_files: int = MAX_FILES
    max_file_bytes: int = MAX_FILE_BYTES
    max_total_bytes: int = MAX_TOTAL_BYTES

    def __post_init__(self) -> None:
        self.root = safe_root(self.root)

    # -- audit ---------------------------------------------------------
    def _record(
        self,
        whitelist_name: str,
        *,
        ok: bool,
        arguments: Any = None,
        result: Any = None,
        error: dict[str, Any] | None = None,
        decision: str | None = "allow",
    ) -> None:
        if self.tool_recorder is None:
            return
        self.tool_recorder.record(
            ToolCallRecord(
                run_id=self.context.run_id,
                agent_definition_id=self.context.agent_definition_id,
                tool_name=whitelist_name,
                tool_kind=(
                    "write"
                    if whitelist_name in {"file.write", "file.delete", "asset.use"}
                    else "read"
                ),
                ok=ok,
                decision=decision,
                approved_by=self.context.approved_by,
                project_id=self.context.project_id,
                ticket_id=self.context.ticket_id,
                assignment_id=self.context.assignment_id,
                arguments_summary=summarize_payload(arguments) if arguments is not None else None,
                result_summary=summarize_payload(result) if result is not None else None,
                error_summary=summarize_payload(error) if error is not None else None,
            )
        )

    def _error(self, code: str, message: str) -> dict[str, Any]:
        return {"ok": False, "error": {"code": code, "message": message}}

    # -- tools ---------------------------------------------------------
    def list_files(self) -> dict[str, Any]:
        try:
            files = _walk_files(self.root)
            if len(files) > self.max_files:
                raise FileToolError(
                    "limits_exceeded",
                    f"Draft contains more than {self.max_files} files.",
                )
            items = [{"path": path, "bytes": size} for path, size in files]
            result = {"ok": True, "files": items, "count": len(items)}
            self._record("file.list", ok=True, result=result)
            return result
        except FileToolError as exc:
            error = exc.to_dict()
            self._record("file.list", ok=False, error=error)
            return {"ok": False, "error": error}

    def read_file(self, path: str) -> dict[str, Any]:
        try:
            relative = normalize_relative_path(path)
            target = safe_join(self.root, relative, must_be_file=True)
            if not target.exists():
                raise FileToolError("file_not_found", f"File not found: {relative}")
            size = target.stat().st_size
            if size > self.max_file_bytes:
                raise FileToolError(
                    "file_too_large",
                    f"File exceeds {self.max_file_bytes} bytes.",
                )
            try:
                content = target.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise FileToolError("binary_file", "File is not valid UTF-8 text.") from exc
            size_bytes = len(content.encode("utf-8"))
            result = {"ok": True, "path": relative, "content": content, "bytes": size_bytes}
            self._record(
                "file.read",
                ok=True,
                arguments={"path": relative},
                result={"bytes": size_bytes},
            )
            return result
        except FileToolError as exc:
            error = exc.to_dict()
            self._record("file.read", ok=False, arguments={"path": path}, error=error)
            return {"ok": False, "error": error}

    def write_file(self, path: str, content: str) -> dict[str, Any]:
        try:
            relative = normalize_relative_path(path)
            if not isinstance(content, str):
                raise FileToolError("invalid_content", "Content must be a string.")
            if "\x00" in content:
                raise FileToolError("binary_file", "Content must not contain NUL bytes.")
            encoded = content.encode("utf-8")
            if len(encoded) > self.max_file_bytes:
                raise FileToolError(
                    "file_too_large",
                    f"File exceeds {self.max_file_bytes} bytes.",
                )
            target = safe_join(self.root, relative, must_be_file=True)
            existing_files = _walk_files(self.root)
            existing = {item_path: size for item_path, size in existing_files}
            created = relative not in existing
            if created and len(existing) >= self.max_files:
                raise FileToolError(
                    "limits_exceeded",
                    f"File count limit reached ({self.max_files}).",
                )
            total_after = sum(existing.values()) - existing.get(relative, 0) + len(encoded)
            if total_after > self.max_total_bytes:
                raise FileToolError(
                    "limits_exceeded",
                    f"Total draft size limit exceeded ({self.max_total_bytes} bytes).",
                )
            parent = target.parent
            # Re-validate every existing parent for symlink escape before mkdir.
            safe_join(self.root, "/".join(relative.split("/")[:-1]))
            parent.mkdir(parents=True, exist_ok=True)
            if parent.resolve() != self.root and not parent.resolve().is_relative_to(self.root):
                raise FileToolError("path_invalid", "Parent escapes the draft root.")
            if target.is_symlink() or target.is_dir():
                raise FileToolError("path_invalid", "Destination is not a regular file.")
            tmp = parent / f".{target.name}.tmp"
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, target)
            result = {
                "ok": True,
                "path": relative,
                "bytes": len(encoded),
                "created": created,
            }
            self._record(
                "file.write",
                ok=True,
                arguments={"path": relative, "content": content},
                result={"path": relative, "bytes": len(encoded), "created": created},
            )
            return result
        except FileToolError as exc:
            error = exc.to_dict()
            self._record("file.write", ok=False, arguments={"path": path}, error=error)
            return {"ok": False, "error": error}

    def delete_file(self, path: str) -> dict[str, Any]:
        try:
            relative = normalize_relative_path(path)
            target = safe_join(self.root, relative, must_be_file=True)
            if target == self.root:
                raise FileToolError("path_invalid", "Refusing to delete the draft root.")
            if not target.exists():
                raise FileToolError("file_not_found", f"File not found: {relative}")
            if not target.is_file() or target.is_symlink():
                raise FileToolError("path_invalid", "Only regular files can be deleted.")
            target.unlink()
            # best-effort empty parent cleanup, never above root
            parent = target.parent
            while parent != self.root and parent.is_relative_to(self.root):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
            result = {"ok": True, "path": relative, "deleted": True}
            self._record("file.delete", ok=True, arguments={"path": relative}, result=result)
            return result
        except FileToolError as exc:
            error = exc.to_dict()
            self._record("file.delete", ok=False, arguments={"path": path}, error=error)
            return {"ok": False, "error": error}

    def use_asset(self, asset_id: str, target_path: str = "") -> dict[str, Any]:
        """Pin a project asset into the current version under public/assets/..."""
        arguments = {"asset_id": asset_id, "target_path": target_path}
        try:
            if not self.context.project_id or not self.context.version_id:
                raise FileToolError(
                    "asset_context_unavailable",
                    "No active version context for use_asset.",
                )
            import uuid as _uuid

            from app.core.db import session_scope
            from app.core.errors import AppError
            from app.domain.assets import use_asset_in_version

            project_uuid = _uuid.UUID(str(self.context.project_id))
            version_uuid = _uuid.UUID(str(self.context.version_id))
            ticket_uuid = (
                _uuid.UUID(str(self.context.ticket_id)) if self.context.ticket_id else None
            )
            try:
                with session_scope() as session:
                    result = use_asset_in_version(
                        session,
                        project_id=project_uuid,
                        version_id=version_uuid,
                        asset_id=str(asset_id),
                        target_path=target_path or None,
                        ticket_id=ticket_uuid,
                    )
            except AppError as exc:
                error = {"code": exc.code, "message": exc.message}
                self._record("asset.use", ok=False, arguments=arguments, error=error)
                return {"ok": False, "error": error}
            self._record(
                "asset.use",
                ok=True,
                arguments=arguments,
                result={
                    "asset_id": result["asset_id"],
                    "path": result["path"],
                    "sha256": result["sha256"],
                    "bytes": result["bytes"],
                },
            )
            return result
        except FileToolError as exc:
            error = exc.to_dict()
            self._record("asset.use", ok=False, arguments=arguments, error=error)
            return {"ok": False, "error": error}
        except (ValueError, TypeError) as exc:
            error = {"code": "asset_invalid", "message": str(exc)[:200]}
            self._record("asset.use", ok=False, arguments=arguments, error=error)
            return {"ok": False, "error": error}


def make_asset_tools() -> list[Any]:
    """Build the Agno-facing asset tools bound to the active draft toolbox."""
    from agno.tools import tool

    @tool(name="use_asset")
    def use_asset(asset_id: str, target_path: str = "") -> str:
        """Bake a project asset into the current version under public/assets/...

        Args:
            asset_id: Asset id (as_...) belonging to this project.
            target_path: Target path under public/assets/..., e.g. ``public/assets/hero.jpg``.
        """
        toolbox = get_active_toolbox()
        if toolbox is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "toolbox_unavailable",
                        "message": "No active draft root.",
                    },
                }
            )
        return json.dumps(toolbox.use_asset(asset_id, target_path), ensure_ascii=False)

    return [use_asset]


def make_file_tools() -> list[Any]:
    """Build the four Agno file tools bound to the active run's toolbox.

    Imported lazily so importing app.agent_runtime never loads agno eagerly.
    """
    from agno.tools import tool

    def _toolbox() -> FileToolbox | None:
        return get_active_toolbox()

    @tool(name="file_list")
    def file_list() -> str:
        """List all files in the current version draft tree with their byte sizes."""
        toolbox = _toolbox()
        if toolbox is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "toolbox_unavailable",
                        "message": "No active draft root.",
                    },
                }
            )
        return json.dumps(toolbox.list_files(), ensure_ascii=False)

    @tool(name="file_read")
    def file_read(path: str) -> str:
        """Read a UTF-8 text file from the current version draft tree.

        Args:
            path: Relative path inside the draft tree, e.g. ``src/App.tsx``.
        """
        toolbox = _toolbox()
        if toolbox is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "toolbox_unavailable",
                        "message": "No active draft root.",
                    },
                }
            )
        return json.dumps(toolbox.read_file(path), ensure_ascii=False)

    @tool(name="file_write")
    def file_write(path: str, content: str) -> str:
        """Create or overwrite a UTF-8 text file in the current version draft tree.

        Args:
            path: Relative path inside the draft tree, e.g. ``src/App.tsx``.
            content: Complete UTF-8 file content.
        """
        toolbox = _toolbox()
        if toolbox is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "toolbox_unavailable",
                        "message": "No active draft root.",
                    },
                }
            )
        return json.dumps(toolbox.write_file(path, content), ensure_ascii=False)

    @tool(name="file_delete")
    def file_delete(path: str) -> str:
        """Delete a file from the current version draft tree.

        Args:
            path: Relative path inside the draft tree.
        """
        toolbox = _toolbox()
        if toolbox is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "toolbox_unavailable",
                        "message": "No active draft root.",
                    },
                }
            )
        return json.dumps(toolbox.delete_file(path), ensure_ascii=False)

    return [file_list, file_read, file_write, file_delete]
