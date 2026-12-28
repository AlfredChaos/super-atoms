import { useState } from "react";
import { Link } from "react-router-dom";
import { CircleHelpIcon, InboxIcon, PlugIcon, ShieldAlertIcon } from "lucide-react";

import { ErrorState, EmptyState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Notice, PanelSection, Pill } from "@/components/status-ui";
import { NEEDS_YOU_KIND_LABELS, labelFor } from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { newIdempotencyKey } from "@/lib/contract";
import { useNeedsYou } from "@/lib/console-queries";
import { useRespondRequest } from "@/lib/queries";
import type { ConsoleNeedsYouItem } from "@/lib/types";

const KIND_ICONS: Record<string, typeof ShieldAlertIcon> = {
  approval: ShieldAlertIcon,
  question: CircleHelpIcon,
  oauth: PlugIcon,
  system_problem: ShieldAlertIcon,
};

const APPROVAL_ACTIONS = [
  { action: "approve", label: "批准" },
  { action: "always_allow", label: "总是允许" },
  { action: "deny", label: "拒绝" },
] as const;

interface PendingConfirm {
  requestId: string;
  action: string;
  label: string;
  value?: unknown;
}

interface PanelNotice {
  tone: "success" | "error" | "info";
  text: string;
}

export function NeedsYouPanel({
  projectId,
  onOpenTicket,
}: {
  projectId: string;
  onOpenTicket: (ticketId: string) => void;
}) {
  const query = useNeedsYou(projectId);
  const respond = useRespondRequest(projectId);
  const [confirm, setConfirm] = useState<PendingConfirm | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<PanelNotice | null>(null);

  const items = query.data?.items ?? [];

  function startConfirm(next: PendingConfirm) {
    setNotice(null);
    setConfirm(next);
    setIdempotencyKey(newIdempotencyKey());
  }

  function submitQuestion(item: ConsoleNeedsYouItem) {
    if (!item.request_id) return;
    const answer = (answers[item.request_id] ?? "").trim();
    if (!answer) {
      setNotice({ tone: "error", text: "请先填写回答内容。" });
      return;
    }
    startConfirm({ requestId: item.request_id, action: "answer", label: "提交回答", value: answer });
  }

  async function confirmAction() {
    if (!confirm || respond.isPending) return;
    const key = idempotencyKey ?? newIdempotencyKey();
    if (!idempotencyKey) setIdempotencyKey(key);
    try {
      const result = await respond.mutateAsync({
        requestId: confirm.requestId,
        action: confirm.action,
        value: confirm.value,
        idempotencyKey: key,
      });
      setNotice({
        tone: "success",
        text: result.idempotent
          ? `已处理（重复提交已幂等忽略）：${confirm.label}`
          : `已提交：${confirm.label}`,
      });
      setConfirm(null);
      setIdempotencyKey(null);
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  return (
    <PanelSection
      title="待你处理"
      description="pending 审批 / 提问 / OAuth 请求，以及卡住的 system_problem 卡片；处理后会写回请求与卡片状态。"
      testId="needs-you-panel"
      actions={
        <Button size="xs" variant="outline" onClick={() => void query.refetch()} disabled={query.isFetching}>
          {query.isFetching ? "刷新中…" : "刷新"}
        </Button>
      }
    >
      {notice && (
        <Notice tone={notice.tone} className="mb-3" data-testid="needs-you-notice">
          {notice.text}
        </Notice>
      )}

      {query.isLoading ? (
        <LoadingState label="正在加载待处理事项…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<InboxIcon className="size-4" />}
          title="暂无待你处理事项"
          description="新的审批、提问或 OAuth 请求会出现在这里。"
        />
      ) : (
        <ul className="space-y-2" data-testid="needs-you-list">
          {items.map((item, index) => {
            const Icon = KIND_ICONS[item.kind] ?? InboxIcon;
            const key = `${item.request_id ?? item.card_id ?? item.kind}-${index}`;
            const confirming = confirm && item.request_id && confirm.requestId === item.request_id;
            return (
              <li
                key={key}
                data-testid="needs-you-item"
                data-kind={item.kind}
                className="rounded-lg border border-border bg-background/60 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2">
                    <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Pill tone={item.kind === "system_problem" ? "danger" : "warning"}>
                          {labelFor(
                            Object.entries(NEEDS_YOU_KIND_LABELS).map(([value, label]) => ({ value, label })),
                            item.kind,
                          )}
                        </Pill>
                        <span className="text-sm font-medium text-foreground">{item.title}</span>
                      </div>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {formatDateTime(item.created_at)}
                        {item.ticket_id ? ` · 工单 ${item.ticket_id}` : ""}
                        {item.issue_id ? ` · Issue ${item.issue_id}` : ""}
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {item.conversation_id ? (
                      <Button size="xs" variant="outline" asChild>
                        <Link
                          to={`/projects/${encodeURIComponent(projectId)}/workspace?conversation=${encodeURIComponent(item.conversation_id)}`}
                          data-testid="needs-you-open-card"
                        >
                          打开会话卡片
                        </Link>
                      </Button>
                    ) : (
                      <span className="text-[11px] text-muted-foreground">无关联会话</span>
                    )}
                    {item.ticket_id && (
                      <Button
                        size="xs"
                        variant="ghost"
                        onClick={() => {
                          if (item.ticket_id) onOpenTicket(item.ticket_id);
                        }}
                      >
                        查看工单
                      </Button>
                    )}
                  </div>
                </div>

                {item.request_id && item.kind === "approval" && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {APPROVAL_ACTIONS.map((action) => (
                      <Button
                        key={action.action}
                        size="xs"
                        variant={action.action === "deny" ? "destructive" : action.action === "approve" ? "default" : "outline"}
                        disabled={respond.isPending}
                        onClick={() =>
                          startConfirm({
                            requestId: item.request_id as string,
                            action: action.action,
                            label: action.label,
                          })
                        }
                      >
                        {action.label}
                      </Button>
                    ))}
                  </div>
                )}

                {item.request_id && item.kind === "question" && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <Input
                      className="max-w-md"
                      aria-label="回答内容"
                      placeholder="输入回答"
                      value={answers[item.request_id] ?? ""}
                      onChange={(event) =>
                        setAnswers((previous) => ({
                          ...previous,
                          [item.request_id as string]: event.target.value,
                        }))
                      }
                      disabled={respond.isPending}
                    />
                    <Button size="xs" disabled={respond.isPending} onClick={() => submitQuestion(item)}>
                      提交回答
                    </Button>
                  </div>
                )}

                {item.request_id && item.kind === "oauth" && (
                  <div className="mt-2 space-y-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {item.auth_url && (
                        <Button size="xs" asChild>
                          <a
                            href={item.auth_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            data-testid="needs-you-oauth-link"
                          >
                            打开授权链接
                          </a>
                        </Button>
                      )}
                      <Button size="xs" variant="outline" asChild>
                        <Link to="/settings/connectors" data-testid="needs-you-oauth-connectors">
                          去连接器页面
                        </Link>
                      </Button>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {item.auth_url
                        ? "授权完成后账号状态会在服务端更新；授权成功也不会自动授予任何 Agent 工具权限。"
                        : "OAuth 授权需要在会话卡片的「连接器授权」卡片或连接器页面中完成或取消。"}
                    </p>
                  </div>
                )}

                {item.kind === "system_problem" && !item.request_id && (
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    该卡片无请求绑定；打开会话卡片查看详情或重试。
                  </p>
                )}

                {confirming && confirm && (
                  <div
                    className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
                    data-testid="needs-you-confirm"
                  >
                    <span>
                      确认执行「{confirm.label}」？
                      {confirm.action === "answer" && typeof confirm.value === "string"
                        ? `（回答：${confirm.value.slice(0, 40)}）`
                        : ""}
                    </span>
                    <Button
                      size="xs"
                      onClick={() => void confirmAction()}
                      disabled={respond.isPending}
                      data-testid="needs-you-confirm-submit"
                    >
                      {respond.isPending ? "提交中…" : "确认"}
                    </Button>
                    <Button
                      size="xs"
                      variant="outline"
                      onClick={() => {
                        setConfirm(null);
                        setIdempotencyKey(null);
                      }}
                      disabled={respond.isPending}
                    >
                      取消
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </PanelSection>
  );
}
