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
};

/** Workspace-only (canvas/assets/files) error copy, kept out of the entry chunk. */
export function describeWorkspaceError(error: unknown, fallback = "操作失败，请重试"): string {
  if (error instanceof ApiError) {
    const mapped = WORKSPACE_ERROR_MESSAGES[error.code];
    if (mapped) return mapped;
  }
  return describeError(error, fallback);
}
