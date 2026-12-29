import { ApiError } from "@/lib/api";
import { describeError } from "@/lib/error-text";

const WORKSPACE_ERROR_MESSAGES: Record<string, string> = {
  canvas_revision_conflict: "画布已被其他操作更新，正在重新加载最新内容。",
  canvas_node_not_found: "画布节点不存在或已被移除。",
  canvas_group_not_found: "画布分组不存在或已被移除。",
  asset_not_found: "资产不存在或已被移除。",
  asset_not_ready: "资产尚未处理完成，请稍后再试。",
  asset_not_retryable: "当前资产状态不可重试。",
  unsupported_media_type:
    "不支持的文件类型：仅允许 PNG/JPEG/WebP/GIF、MP4/WebM、MP3/WAV、TXT/Markdown，且不接受 SVG/HTML/JS。",
  file_too_large: "文件超过大小上限（25MB）。",
  file_not_found: "文件不存在。",
  binary_file: "该文件不是可查看的文本源码（二进制文件不通过文件 API 提供）。",
  version_not_found: "版本不存在或已被移除。",
  version_building: "版本仍在构建中，请等待构建完成后再编辑或重试。",
  edit_in_progress: "当前版本已有保存操作正在进行，请稍后再试。",
  too_large: "文件内容超过大小限制，无法保存。",
  invalid_file: "文件路径或内容不合法，无法保存。",
};

function safeStringify(value: unknown): string | null {
  try {
    const json = JSON.stringify(value);
    if (!json || json === "{}" || json === "[]") return null;
    return json.replace(/\s*\r?\n\s*/g, " ");
  } catch {
    return null;
  }
}

/**
 * Render any server-provided value (string, object, array, number) as one
 * displayable string, or null when there is nothing meaningful to show.
 * JSX must never receive a raw object (React error #31).
 */
export function formatUnknownValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") {
    const text = value.trim();
    return text.length > 0 ? text : null;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (Object.keys(record).length === 0) return null;
    const message = typeof record.message === "string" ? record.message.trim() : "";
    const code = typeof record.code === "string" ? record.code.trim() : "";
    if (message) {
      if (code && code !== message && !message.startsWith(code)) return `${code}: ${message}`;
      return message;
    }
    if (code) return code;
    const details = typeof record.details === "string" ? record.details.trim() : "";
    if (details) return details;
    return safeStringify(value) ?? String(value);
  }
  return String(value);
}

/**
 * `builds.error` is a `{code, details, message}` object on build failures
 * (app/domain/builds.py). Prefer its message, fall back to a single-line
 * stringify, and hide empty values.
 */
export function describeBuildError(error: unknown): string | null {
  return formatUnknownValue(error);
}

/** Workspace-only (canvas/assets/files) error copy, kept out of the entry chunk. */
export function describeWorkspaceError(error: unknown, fallback = "操作失败，请重试"): string {
  if (error instanceof ApiError) {
    const mapped = WORKSPACE_ERROR_MESSAGES[error.code];
    if (mapped) return mapped;
  }
  return describeError(error, fallback);
}
