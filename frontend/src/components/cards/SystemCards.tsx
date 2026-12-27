import { useState } from "react";
import {
  AlertTriangleIcon,
  CalendarClockIcon,
  CircleHelpIcon,
  MessageCircleIcon,
  WrenchIcon,
} from "lucide-react";

import { CardError, CardShell } from "@/components/cards/CardShell";
import { asString, normalizeSuggestions } from "@/components/cards/helpers";
import type { CardRenderProps } from "@/components/cards/types";
import { Button } from "@/components/ui/button";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import type {
  ScheduleCreatedPayload,
  SystemProblemPayload,
  ToolResultPayload,
} from "@/lib/types";

/** `system_problem` card: human-readable failure detail with retry/dismiss actions. */
export function SystemProblemCard({ card, payload, state, actions }: CardRenderProps) {
  const problem = payload as SystemProblemPayload;
  const title = asString(problem.title) ?? "执行遇到问题";
  const detail = asString(problem.detail);
  const retryable = problem.retryable !== false;
  const retryTarget = asString(problem.retry_target);
  const [pending, setPending] = useState<"retry" | "dismiss" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closed = state === "dismissed" || state === "expired" || state === "cancelled";

  async function run(action: "retry" | "dismiss") {
    if (pending) return;
    setPending(action);
    setError(null);
    try {
      await actions.cardAction(
        card.id,
        action,
        action === "retry" && retryTarget ? { retry_target: retryTarget } : {},
      );
      setNotice(action === "retry" ? "已请求重试，进度会在聊天中更新。" : "已忽略该问题。");
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setPending(null);
    }
  }

  return (
    <CardShell
      kind="system_problem"
      title={title}
      icon={<AlertTriangleIcon className="size-3.5 text-destructive" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      {detail && <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-body">{detail}</p>}
      {!closed && (
        <div className="flex flex-wrap items-center gap-2">
          {retryable ? (
            <Button size="sm" disabled={pending !== null} onClick={() => void run("retry")}>
              {pending === "retry" ? "重试中…" : "重试"}
            </Button>
          ) : (
            <span className="text-[11px] text-muted-foreground">该问题不可重试，请调整输入后重新发送。</span>
          )}
          <Button size="sm" variant="outline" disabled={pending !== null} onClick={() => void run("dismiss")}>
            {pending === "dismiss" ? "处理中…" : "忽略"}
          </Button>
        </div>
      )}
      {notice && (
        <p role="status" className="text-xs text-success">
          {notice}
        </p>
      )}
      {closed && !notice && <p className="text-xs text-muted-foreground">该问题已关闭。</p>}
      {error && <CardError message={error} />}
    </CardShell>
  );
}

/** `suggestion_chips` card: each chip sends a follow-up user message via `POST /messages`. */
export function SuggestionChipsCard({ card, payload, state, actions }: CardRenderProps) {
  const suggestions = normalizeSuggestions(payload.suggestions);
  const [busy, setBusy] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const disabled = state === "dismissed" || state === "cancelled";

  async function send(label: string, prompt: string) {
    if (busy) return;
    setBusy(label);
    setError(null);
    try {
      await actions.sendMessage(prompt);
      setSent(label);
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <CardShell
      kind="suggestion_chips"
      title="建议的下一步"
      icon={<MessageCircleIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      {suggestions.length === 0 ? (
        <p className="text-xs text-muted-foreground">没有建议操作。</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {suggestions.map((suggestion) => (
            <button
              key={`${suggestion.label}-${suggestion.prompt}`}
              type="button"
              disabled={disabled || busy !== null}
              onClick={() => void send(suggestion.label, suggestion.prompt)}
              className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-body transition-colors hover:bg-muted disabled:opacity-50"
            >
              {busy === suggestion.label ? "发送中…" : suggestion.label}
            </button>
          ))}
        </div>
      )}
      {sent && (
        <p role="status" className="text-xs text-success">
          已发送：{sent}
        </p>
      )}
      {error && <CardError message={error} />}
    </CardShell>
  );
}

/** `tool_result` card (compact S1 renderer, full detail on W2-F5). */
export function ToolResultCard({ card, payload, state }: CardRenderProps) {
  const result = payload as ToolResultPayload;
  const tool = asString(result.tool) ?? "工具";
  const ok = result.ok === true;
  const summary = asString(result.summary);
  return (
    <CardShell
      kind="tool_result"
      title={`工具结果 · ${tool}`}
      icon={<WrenchIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      stateLabel={ok ? "成功" : "失败"}
      createdAt={card.created_at}
    >
      {summary && <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-body">{summary}</p>}
      {!summary && <p className="text-xs text-muted-foreground">工具未返回摘要。</p>}
    </CardShell>
  );
}

/** `schedule_created` card (compact S1 renderer). */
export function ScheduleCreatedCard({ card, payload, state }: CardRenderProps) {
  const schedule = payload as ScheduleCreatedPayload;
  const title = asString(schedule.title) ?? "定时任务已创建";
  const nextRun = asString(schedule.next_run_at);
  return (
    <CardShell
      kind="schedule_created"
      title={title}
      icon={<CalendarClockIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      <p className="text-xs text-body">
        下次运行：{nextRun ? formatDateTime(nextRun) : "—"}
      </p>
      {schedule.schedule_id && (
        <p className="font-mono text-[11px] text-muted-foreground">{schedule.schedule_id}</p>
      )}
    </CardShell>
  );
}

/** Safe fallback for unknown card kinds (never renders raw HTML). */
export function UnknownCard({ card, payload, state }: CardRenderProps) {
  const kind = asString(card.kind) ?? "unknown";
  return (
    <CardShell
      kind={kind}
      title={`未识别的卡片：${kind}`}
      icon={<CircleHelpIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      <p className="text-xs leading-relaxed text-muted-foreground">
        此卡片类型可能由更新版本的界面提供，已安全降级展示。
      </p>
      <details className="text-[11px] text-muted-foreground">
        <summary className="cursor-pointer select-none text-body hover:text-foreground">查看原始数据</summary>
        <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-background p-2 font-mono text-[11px]">
          {JSON.stringify(payload, null, 2)}
        </pre>
      </details>
    </CardShell>
  );
}
