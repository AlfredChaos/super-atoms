export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function shortHash(value: string | null | undefined, length = 10): string {
  if (!value) return "—";
  return value.length > length ? `${value.slice(0, length)}…` : value;
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function formatRelativeTime(value: string | null | undefined, now: Date = new Date()): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const diff = now.getTime() - date.getTime();
  if (diff >= 0 && diff < 60_000) return "刚刚";
  if (diff >= 0 && diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  const pad = (n: number) => String(n).padStart(2, "0");
  const hhmm = `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  const isToday =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();
  if (isToday) return `今天 ${hhmm}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const isYesterday =
    date.getFullYear() === yesterday.getFullYear() &&
    date.getMonth() === yesterday.getMonth() &&
    date.getDate() === yesterday.getDate();
  if (isYesterday) return `昨天 ${hhmm}`;
  if (date.getFullYear() === now.getFullYear()) {
    return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${hhmm}`;
  }
  return formatDateTime(value);
}

export const PROJECT_STATUS_LABELS: Record<string, string> = {
  in_progress: "进行中",
  awaiting_confirm: "待确认",
  completed: "已完成",
  draft: "草稿",
};

export const PROJECT_PRIORITY_LABELS: Record<string, string> = {
  P0: "紧急",
  P1: "高",
  P2: "中",
  P3: "低",
};

export function projectOwnerName(project: {
  owner_name?: string | null;
  owner?: string | null;
}): string {
  const name = project.owner_name?.trim() || project.owner?.trim();
  return name || "匿名 Owner";
}

export const MESSAGE_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  processing: "处理中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export const CARD_STATE_LABELS: Record<string, string> = {
  pending: "待处理",
  answered: "已回答",
  completed: "已完成",
  dismissed: "已忽略",
  expired: "已过期",
  cancelled: "已取消",
};

export const VERSION_STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  building: "构建中",
  verified: "已验证",
  failed: "失败",
};

export const DECISION_OUTCOME_LABELS: Record<string, string> = {
  accept: "已接收",
  accepted: "已接收",
  ignore: "已忽略",
  ignored: "已忽略",
  would_accept: "观察中（would_accept）",
  clarify: "需要澄清",
  stop: "已停止",
  reject: "已拒绝",
  rejected: "已拒绝",
};

export const VERDICT_LABELS: Record<string, string> = {
  pass: "通过",
  fail: "未通过",
  uncertain: "待确认",
};
