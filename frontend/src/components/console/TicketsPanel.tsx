import { useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Notice, PanelSection, Pill, type PillTone } from "@/components/status-ui";
import { Select } from "@/components/ui/select";
import {
  CONSOLE_SOURCE_OPTIONS,
  TICKET_OUTCOME_LABELS,
  TICKET_STAGE_OPTIONS,
  labelFor,
  ticketActions,
} from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { useStopTicket, useRetryTicket, useTicket, useTickets } from "@/lib/console-queries";
import type { Ticket } from "@/lib/types";

const ASSIGNMENT_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  working: "执行中",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const STAGE_TONES: Record<string, PillTone> = {
  queued: "info",
  working: "warning",
  awaiting_answer: "warning",
  awaiting_review: "warning",
  blocked: "warning",
  failed: "danger",
  done: "success",
};

type TicketConfirm = "stop" | "retry";

interface TicketNotice {
  tone: "success" | "error" | "info";
  text: string;
}

function stageLabel(stage: string | null | undefined): string {
  return labelFor(TICKET_STAGE_OPTIONS, stage);
}

function outcomeLabel(outcome: string | null | undefined): string {
  if (!outcome) return "—";
  return TICKET_OUTCOME_LABELS[outcome] ?? outcome;
}

export function TicketsPanel({
  projectId,
  initialTicketId,
}: {
  projectId: string;
  initialTicketId?: string | null;
}) {
  const [stage, setStage] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(initialTicketId ?? null);
  const [confirm, setConfirm] = useState<TicketConfirm | null>(null);
  const [notice, setNotice] = useState<TicketNotice | null>(null);

  const ticketsQuery = useTickets(projectId, stage || undefined);
  const detailQuery = useTicket(selectedId);
  const stopMutation = useStopTicket(projectId);
  const retryMutation = useRetryTicket(projectId);
  const tickets = ticketsQuery.data ?? [];
  const detail = detailQuery.data;
  const selectedTicket = detail?.ticket;
  const actions = ticketActions(selectedTicket);
  const busy = stopMutation.isPending || retryMutation.isPending;

  function selectTicket(ticketId: string) {
    setSelectedId(ticketId);
    setConfirm(null);
    setNotice(null);
  }

  async function runStop(ticket: Ticket) {
    setConfirm(null);
    setNotice(null);
    try {
      const result = await stopMutation.mutateAsync({ ticketId: ticket.id });
      if (result.stopping) {
        setNotice({
          tone: "success",
          text: "已请求停止；worker 收尾后工单会变为 done / stopped。",
        });
      } else {
        setNotice({
          tone: "info",
          text: `工单已是终态（${stageLabel(result.stage)} / ${outcomeLabel(result.outcome)}），无需停止。`,
        });
      }
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  async function runRetry(ticket: Ticket) {
    setConfirm(null);
    setNotice(null);
    try {
      const updated = await retryMutation.mutateAsync({ ticketId: ticket.id });
      setNotice({
        tone: "success",
        text: `已重新入队（attempt ${updated.latest_assignment?.attempt ?? "新"}）；重试会重新过权限/审批。`,
      });
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,340px)_minmax(0,1fr)]" data-testid="tickets-panel">
      <PanelSection
        title="工单"
        actions={
          <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            阶段
            <Select
              aria-label="阶段筛选"
              className="w-auto text-xs"
              value={stage}
              onChange={setStage}
            >
              <option value="">全部阶段</option>
              {TICKET_STAGE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
        }
      >
        {ticketsQuery.isLoading ? (
          <LoadingState label="正在加载工单…" className="min-h-24" />
        ) : ticketsQuery.error ? (
          <ErrorState message={describeError(ticketsQuery.error)} onRetry={() => void ticketsQuery.refetch()} />
        ) : tickets.length === 0 ? (
          <EmptyState title="暂无工单" />
        ) : (
          <ul className="space-y-1.5" data-testid="ticket-list">
            {tickets.map((ticket) => {
              const active = ticket.id === selectedId;
              return (
                <li key={ticket.id}>
                  <button
                    type="button"
                    data-testid="ticket-row"
                    data-ticket-id={ticket.id}
                    data-stage={ticket.stage}
                    aria-pressed={active}
                    onClick={() => selectTicket(ticket.id)}
                    className={`w-full rounded-lg border px-3 py-2 text-left transition-colors ${
                      active
                        ? "border-primary/50 bg-primary/5"
                        : "border-border bg-background/60 hover:bg-muted"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-xs font-medium text-foreground">
                        {ticket.title || ticket.id}
                      </span>
                      <Pill tone={STAGE_TONES[ticket.stage] ?? "neutral"}>{stageLabel(ticket.stage)}</Pill>
                      {ticket.outcome && (
                        <Pill tone={ticket.outcome === "failed" ? "danger" : "neutral"}>
                          {outcomeLabel(ticket.outcome)}
                        </Pill>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap gap-x-2 text-[10px] text-muted-foreground">
                      <span>{labelFor(CONSOLE_SOURCE_OPTIONS, ticket.source_type)}</span>
                      {ticket.latest_assignment && (
                        <span>
                          {ticket.latest_assignment.worker} · 第 {ticket.latest_assignment.attempt} 次 ·{" "}
                          {ASSIGNMENT_STATUS_LABELS[ticket.latest_assignment.status] ??
                            ticket.latest_assignment.status}
                        </span>
                      )}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="工单详情" testId="ticket-detail">
        {!selectedId ? (
          <EmptyState title="未选择工单" />
        ) : detailQuery.isLoading ? (
          <LoadingState label="正在加载工单详情…" className="min-h-24" />
        ) : detailQuery.error ? (
          <ErrorState message={describeError(detailQuery.error)} onRetry={() => void detailQuery.refetch()} />
        ) : detail && selectedTicket ? (
          <div className="space-y-4">
            {notice && (
              <Notice tone={notice.tone} data-testid="ticket-notice">
                {notice.text}
              </Notice>
            )}
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-foreground">
                  {selectedTicket.title || selectedTicket.id}
                </h3>
                <Pill tone={STAGE_TONES[selectedTicket.stage] ?? "neutral"}>
                  {stageLabel(selectedTicket.stage)}
                </Pill>
                {selectedTicket.outcome && (
                  <Pill tone={selectedTicket.outcome === "failed" ? "danger" : "neutral"}>
                    {outcomeLabel(selectedTicket.outcome)}
                  </Pill>
                )}
                {actions.waitingStop && <Pill tone="warning">停止中…</Pill>}
              </div>
              <dl className="mt-2 grid gap-x-4 gap-y-1 text-[11px] text-muted-foreground sm:grid-cols-2">
                <div>
                  <dt className="inline">来源：</dt>
                  <dd className="inline text-body">
                    {labelFor(CONSOLE_SOURCE_OPTIONS, selectedTicket.source_type)}
                  </dd>
                </div>
                <div>
                  <dt className="inline">创建：</dt>
                  <dd className="inline text-body">{formatDateTime(selectedTicket.created_at)}</dd>
                </div>
                <div>
                  <dt className="inline">关闭：</dt>
                  <dd className="inline text-body">{formatDateTime(selectedTicket.closed_at)}</dd>
                </div>
                {selectedTicket.cancel_requested_at && (
                  <div>
                    <dt className="inline">停止请求时间：</dt>
                    <dd className="inline text-body">{formatDateTime(selectedTicket.cancel_requested_at)}</dd>
                  </div>
                )}
              </dl>
              <details className="mt-2 rounded-lg border border-border bg-background/60 px-3 py-2 text-[11px] text-muted-foreground">
                <summary className="cursor-pointer select-none text-body">技术详情</summary>
                <dl className="mt-1.5 space-y-1">
                  <div>
                    <dt className="inline">工单编号：</dt>
                    <dd className="inline font-mono">{selectedTicket.id}</dd>
                  </div>
                  <div>
                    <dt className="inline">决策：</dt>
                    <dd className="inline font-mono">{selectedTicket.decision_id ?? "—"}</dd>
                  </div>
                  <div>
                    <dt className="inline">授权范围：</dt>
                    <dd className="inline font-mono">
                      {JSON.stringify(selectedTicket.mandate ?? {})}
                    </dd>
                  </div>
                </dl>
              </details>
              {selectedTicket.conversation_id && (
                <div className="mt-2">
                  <Button size="xs" variant="outline" asChild>
                    <Link
                      to={`/projects/${encodeURIComponent(projectId)}/workspace?conversation=${encodeURIComponent(selectedTicket.conversation_id)}`}
                    >
                      打开关联会话
                    </Link>
                  </Button>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
              {actions.canStop && (
                <Button
                  size="sm"
                  variant="destructive"
                  data-testid="ticket-stop-button"
                  disabled={busy}
                  onClick={() => setConfirm("stop")}
                >
                  停止工单
                </Button>
              )}
              {actions.canRetry && (
                <Button
                  size="sm"
                  variant="outline"
                  data-testid="ticket-retry-button"
                  disabled={busy}
                  onClick={() => setConfirm("retry")}
                >
                  重试工单
                </Button>
              )}
              {!actions.canStop && !actions.canRetry && !actions.waitingStop && (
                <span className="text-[11px] text-muted-foreground">
                  当前状态（{stageLabel(selectedTicket.stage)}）没有可执行的操作。
                </span>
              )}
              {actions.waitingStop && (
                <span className="text-[11px] text-warning">已请求停止，等待 worker 收尾（done / stopped）。</span>
              )}
              {confirm && (
                <div
                  data-testid="ticket-confirm"
                  className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
                >
                  <span>
                    {confirm === "stop"
                      ? "确认停止该工单？会取消 pending 请求并尽快中断当前执行（保留 draft）。"
                      : "确认重试该工单？将创建新的 attempt 并重新过权限/审批。"}
                  </span>
                  <Button
                    size="xs"
                    data-testid="ticket-confirm-submit"
                    disabled={busy}
                    onClick={() => void (confirm === "stop" ? runStop(selectedTicket) : runRetry(selectedTicket))}
                  >
                    {busy ? "提交中…" : confirm === "stop" ? "确认停止" : "确认重试"}
                  </Button>
                  <Button size="xs" variant="outline" disabled={busy} onClick={() => setConfirm(null)}>
                    取消
                  </Button>
                </div>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <section>
                <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">
                  执行记录（{detail.assignments.length}）
                </h4>
                {detail.assignments.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">无</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-[11px]">
                      <thead className="text-muted-foreground">
                        <tr>
                          <th className="py-1 pr-2 font-normal">次数</th>
                          <th className="py-1 pr-2 font-normal">执行者</th>
                          <th className="py-1 pr-2 font-normal">状态</th>
                          <th className="py-1 font-normal">运行</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.assignments.map((assignment) => (
                          <tr key={assignment.id} className="border-t border-border">
                            <td className="py-1 pr-2">#{assignment.attempt}</td>
                            <td className="py-1 pr-2">{assignment.worker}</td>
                            <td className="py-1 pr-2">
                              {ASSIGNMENT_STATUS_LABELS[assignment.status] ?? assignment.status}
                            </td>
                            <td className="py-1 font-mono text-[10px] text-muted-foreground">
                              {assignment.run_id ?? "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section>
                <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">
                  请求（{detail.requests.length}）
                </h4>
                {detail.requests.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">无</p>
                ) : (
                  <ul className="space-y-1 text-[11px]">
                    {detail.requests.map((request) => (
                      <li key={request.id} className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[10px] text-muted-foreground">{request.id}</span>
                        <Pill tone="info">{request.kind}</Pill>
                        <Pill tone={request.status === "pending" ? "warning" : "neutral"}>
                          {request.status}
                        </Pill>
                        {request.card_id && (
                          <span className="font-mono text-[10px] text-muted-foreground">
                            card {request.card_id}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section>
                <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">
                  卡片（{detail.cards.length}）
                </h4>
                {detail.cards.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">无</p>
                ) : (
                  <ul className="space-y-1 text-[11px]">
                    {detail.cards.map((card) => (
                      <li key={card.id} className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[10px] text-muted-foreground">{card.id}</span>
                        <Pill tone="info">{card.kind}</Pill>
                        <Pill tone={card.state === "pending" ? "warning" : "neutral"}>{card.state}</Pill>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section>
                <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">
                  版本（{detail.versions.length}）
                </h4>
                {detail.versions.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground">无</p>
                ) : (
                  <ul className="space-y-1 text-[11px]">
                    {detail.versions.map((version) => (
                      <li key={version.id} className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">V{version.number}</span>
                        <Pill tone={version.status === "verified" ? "success" : "neutral"}>
                          {version.status}
                        </Pill>
                        {version.preview_url && (
                          <a
                            href={version.preview_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-primary underline-offset-2 hover:underline"
                          >
                            预览
                          </a>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </div>
        ) : null}
      </PanelSection>
    </div>
  );
}
