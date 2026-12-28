import { ApiError } from "@/lib/api";

const ERROR_MESSAGES: Record<string, string> = {
  version_not_verified: "该版本尚未通过验证，不能预览或发布。",
  entry_route_not_found: "入口路由不在该版本的页面列表中。",
  slug_locked: "首次发布后 slug 已锁定，不能再修改。",
  slug_taken: "该 slug 已被占用，请换一个。",
  invalid_slug: "slug 格式不合法：需为 3–24 位小写字母、数字或连字符，且首尾不能是连字符。",
  slug_reserved: "该 slug 是保留词，请换一个。",
  message_queue_full: "排队消息已达上限（20 条），请等待或停止当前运行。",
  empty_message: "消息内容不能为空。",
  message_too_long: "消息超过最大长度限制。",
  request_already_answered: "该请求已被回答（答案与本次不同），已同步最新状态。",
  request_cancelled: "该请求已被取消。",
  request_expired: "该请求已过期，无法再响应。",
  invalid_action: "不支持的操作。",
  message_not_editable: "只有排队中的消息可以编辑。",
  message_not_cancellable: "只有排队中的消息可以取消。",
  unsupported_media_type: "不支持的附件类型：仅支持图片（PNG/JPEG/WebP/GIF）与文本/Markdown。",
  file_too_large: "附件过大，单个文件不能超过 25MB。",
  invalid_attachment: "附件无效：最多 4 个，且必须已上传完成并属于当前项目。",
  asset_not_found: "附件不存在或已被移除，请重新上传。",
  asset_processing: "附件仍在处理中，请稍候。",
  asset_not_ready: "附件尚未就绪，请稍候再发送。",
  conversation_busy: "会话正在运行中，暂时不能切换当前版本或分支。",
  project_not_found: "项目不存在或已被移除。",
  conversation_not_found: "会话不存在。",
  network_error: "无法连接服务器，请检查网络后重试。",
  card_action_not_supported: "该卡片不支持这个动作。",
  unauthenticated: "会话已失效，请刷新页面重新建立匿名会话。",
  forbidden: "没有权限执行该操作。",
  issue_not_found: "Issue 不存在或已被移除。",
  issue_blocked: "依赖尚未全部完成，暂时不能派发。",
  issue_not_assigned: "需要先把 Issue 指派给一个 Agent 才能派发。",
  issue_has_active_ticket: "该 Issue 已有活跃 Ticket，不能重复派发。",
  project_paused: "项目已暂停（paused=true），无法派发或自动处理。",
  invalid_assignee: "负责人必须是同项目的 Agent。",
  issue_dependency_cycle: "添加该依赖会形成循环依赖。",
  issue_dependency_exists: "该依赖已经存在。",
  issue_self_dependency: "Issue 不能依赖自身。",
  issue_not_in_project: "依赖项必须属于同一项目。",
  dependency_not_found: "依赖关系不存在。",
  ticket_not_found: "工单不存在或已被移除。",
  ticket_not_retryable: "只有 failed / blocked 状态的工单可以重试。",
  request_not_found: "请求不存在或已被移除。",
  suite_not_ready: "该评测套件尚未就绪（planned），暂时不能运行。",
  provider_not_configured: "未配置可用的模型 Provider，无法运行评测。",
  eval_run_not_found: "评测运行不存在或不可见。",
  eval_run_not_cancellable: "该评测运行已结束，不能取消。",
  disagreement_not_found: "分歧记录不存在。",
  disagreement_already_resolved: "该分歧已用不同结论裁决，请刷新查看最新结果。",
  payload_too_large: "内容超过大小限制（记忆文件上限 64 KB）。",
};

/** Human-readable message for an ApiError / unknown error; keeps the envelope code visible. */
export function describeError(error: unknown, fallback = "操作失败，请重试"): string {
  if (error instanceof ApiError) {
    const mapped = ERROR_MESSAGES[error.code];
    if (mapped) return mapped;
    return error.message || `${fallback}（${error.status}）`;
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null;
}
