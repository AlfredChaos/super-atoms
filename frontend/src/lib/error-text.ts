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
  agent_not_found: "智能体不存在或已被移除。",
  readonly_field: "这些字段是只读的，不能修改。",
  invalid_agent: "智能体配置不合法：请检查系统提示词、Soul（最多 4000 字符）与模型配置（模型参数需为 ≤4KB 的 JSON 对象，且不能包含密钥字段）。",
  invalid_api_key_ref: "不接受明文 API key；这里只使用运维配置的 Secret 引用名，不会显示或保存密钥。",
  skill_not_installed: "该技能尚未安装到你的技能库，请先到技能市场安装后再绑定。",
  skill_not_found: "技能目录中找不到该技能。",
  owner_skill_not_found: "已安装的技能不存在，可能已被卸载。",
  file_not_found: "技能文件不存在。",
  skill_too_large: "技能快照超过大小限制（最多 100 个文件、2MB 文本）。",
  skill_fetch_failed: "从 GitHub 拉取技能失败（网络或上游错误），请稍后重试。",
  invalid_skill: "技能内容不符合规范：需要包含合法的 SKILL.md，且路径/编码安全。",
  invalid_schedule: "cron 或时区不合法：cron 需为 5 段（分 时 日 月 周），时区需为 IANA 名称（如 Asia/Shanghai）。",
  schedule_not_found: "定时任务不存在或已被删除。",
  schedule_disabled: "该定时任务已停用，请先启用后再立即运行。",
  connector_account_not_found: "连接器账号不存在或已被删除。",
  connector_account_not_connected: "连接器账号尚未连接成功，不能授权给智能体。",
  connector_unavailable: "当前部署没有可用的真实连接器配置（缺少 Composio key 或 OAuth 配置），无法发起连接。",
  unsupported_toolkit: "不支持的连接器工具包。",
  connector_auth_failed: "连接器验证失败，请检查账号状态或重新连接。",
  invalid_oauth_state: "OAuth 授权状态无效或已过期，请重新发起连接。",
  invalid_grant: "工具授权不合法：请检查账号/Provider、工具名（不能为空或使用通配符）与写策略。",
  tool_not_allowed: "授权中包含该工具包不支持的写/读工具。",
  provider_not_found: "Provider 配置不存在或当前账号不可用。",
  provider_in_use: "Provider 仍被智能体或默认配置引用，不能删除。",
  system_provider_read_only: "系统 Provider 为只读配置，不能修改或删除。",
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
  ticket_not_retryable: "该工单当前不能重试：只有可恢复的失败支持重试。",
  request_not_found: "请求不存在或已被移除。",
  suite_not_ready: "该评测套件尚未就绪（planned），暂时不能运行。",
  provider_not_configured: "未配置可用的模型 Provider，无法运行评测。",
  eval_run_not_found: "评测运行不存在或不可见。",
  eval_run_not_cancellable: "该评测运行已结束，不能取消。",
  disagreement_not_found: "分歧记录不存在。",
  disagreement_already_resolved: "该分歧已用不同结论裁决，请刷新查看最新结果。",
  payload_too_large: "内容超过大小限制（记忆文件上限 64 KB）。",
  // Runtime pipeline failures surfaced on chat messages (S1 SSE): never leave
  // raw English worker text as the only explanation.
  build_failed: "构建失败，请检查版本文件后重试。",
  verify_failed: "自检未通过，请查看自检详情或重试。",
  dependency_not_allowed: "使用了当前档位不支持的依赖或文件，请改用受支持的 React 或纯静态方案后重新发送。",
  capability_not_supported: "当前能力暂不支持这类请求，请调整技术栈或方案后重新发送。",
  run_failed: "运行失败，请稍后重试。",
  runtime_failed: "运行失败，请稍后重试。",
  agent_failed: "智能体执行失败，请稍后重试。",
  turn_failed: "本轮处理失败，请重试。",
  timed_out: "运行超时，请重试或换一种更具体的描述。",
  cancelled: "运行已停止。",
};

/** Human-readable message for an ApiError / unknown error; keeps the envelope code visible. */
export function describeError(error: unknown, fallback = "操作失败，请重试"): string {
  if (error instanceof ApiError) {
    if (error.code === "validation_error" && error.message) return error.message;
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

export interface MessageFailure {
  /** Primary sentence shown to the user (Chinese when the code is known). */
  text: string;
  /** Envelope code, rendered as a secondary mono chip instead of duplicated in prose. */
  code: string | null;
  /** Original worker text when it differs from `text`, folded under 技术详情. */
  raw: string | null;
}

const NON_RETRYABLE_MESSAGE_CODES: Record<string, true> = {
  dependency_not_allowed: true,
  capability_not_supported: true,
};

/** Capability mismatches cannot recover by resending the same message (#154). */
export function isMessageRetryable(
  error: { code?: string | null; message?: string | null; retryable?: boolean } | null | undefined,
): boolean {
  if (!error) return true;
  if (error.retryable === false) return false;
  return !(error.code && NON_RETRYABLE_MESSAGE_CODES[error.code]);
}

/** Map a chat message error to one Chinese sentence plus a separate code chip. */
export function describeMessageError(
  error: { code?: string | null; message?: string | null } | null | undefined,
): MessageFailure {
  const code = error?.code ?? null;
  const raw = (error?.message ?? "").trim();
  const mapped = code ? ERROR_MESSAGES[code] : undefined;
  if (mapped) {
    return {
      text: mapped,
      code,
      raw: raw && raw !== mapped ? raw : null,
    };
  }
  if (!raw) return { text: "消息处理失败，请重试。", code, raw: null };
  let text = raw.replace(/\s*[（(][a-z0-9_]+[）)]\s*$/i, "").trim();
  if (code && text.toLowerCase().startsWith(code.toLowerCase())) {
    text = text.slice(code.length).replace(/^[\s:：-]+/, "").trim();
  }
  return { text: text || "消息处理失败，请重试。", code, raw: text || null };
}
