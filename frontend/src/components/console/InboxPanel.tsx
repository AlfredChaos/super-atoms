import { useState } from "react";
import { InboxIcon } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Notice, PanelSection, Pill, type PillTone } from "@/components/status-ui";
import { Select } from "@/components/ui/select";
import {
  CONSOLE_SOURCE_OPTIONS,
  INBOX_STATUS_OPTIONS,
  labelFor,
} from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { useInboxEvents } from "@/lib/console-queries";

const INBOX_STATUS_TONES: Record<string, PillTone> = {
  received: "info",
  processing: "warning",
  processed: "success",
  ignored: "neutral",
  failed: "danger",
};

export function InboxPanel({
  projectId,
  onOpenDecision,
}: {
  projectId: string;
  onOpenDecision: (decisionId: string) => void;
}) {
  const [source, setSource] = useState("");
  const [status, setStatus] = useState("");
  const query = useInboxEvents(projectId, source || undefined, status || undefined);
  const items = query.data ?? [];

  return (
    <PanelSection
      title="收件箱事件"
      testId="inbox-panel"
      actions={
        <>
          <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            来源
            <Select
              aria-label="来源筛选"
              className="w-auto text-xs"
              value={source}
              onChange={setSource}
            >
              <option value="">全部来源</option>
              {CONSOLE_SOURCE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            状态
            <Select
              aria-label="状态筛选"
              className="w-auto text-xs"
              value={status}
              onChange={setStatus}
            >
              <option value="">全部状态</option>
              {INBOX_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
          <Button size="xs" variant="outline" onClick={() => void query.refetch()} disabled={query.isFetching}>
            {query.isFetching ? "刷新中…" : "刷新"}
          </Button>
        </>
      }
    >
      {query.isLoading ? (
        <LoadingState label="正在加载收件箱事件…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<InboxIcon className="size-4" />}
          title="暂无收件箱事件"
          description="调整筛选，或等待新事件进入。"
        />
      ) : (
        <ul className="space-y-2" data-testid="inbox-list">
          {items.map((event) => (
            <li
              key={event.id}
              data-testid="inbox-item"
              data-source={event.source}
              data-status={event.status}
              className="rounded-lg border border-border bg-background/60 p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone="info">{labelFor(CONSOLE_SOURCE_OPTIONS, event.source)}</Pill>
                <Pill tone={INBOX_STATUS_TONES[event.status] ?? "neutral"}>
                  {labelFor(INBOX_STATUS_OPTIONS, event.status)}
                </Pill>
                <span className="ml-auto text-[11px] text-muted-foreground">
                  {formatDateTime(event.received_at)}
                </span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-foreground">
                {event.text?.trim() ? event.text : <span className="text-muted-foreground">（无文本）</span>}
              </p>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                {event.decision_id ? (
                  <Button
                    size="xs"
                    variant="outline"
                    data-testid="inbox-decision-link"
                    onClick={() => onOpenDecision(event.decision_id as string)}
                  >
                    查看决策
                  </Button>
                ) : (
                  <span>无关联决策</span>
                )}
              </div>
              <details className="mt-1.5 text-[11px] text-muted-foreground">
                <summary className="cursor-pointer select-none text-body hover:text-foreground">
                  详情
                </summary>
                <div className="mt-1 space-y-0.5">
                  <p>
                    事件编号：<span className="font-mono">{event.id}</span>
                  </p>
                  <p>
                    去重键：<span className="font-mono">{event.dedupe_key}</span>
                  </p>
                  {event.external_id && (
                    <p>
                      外部编号：<span className="font-mono">{event.external_id}</span>
                    </p>
                  )}
                </div>
                {event.payload && Object.keys(event.payload).length > 0 && (
                  <pre className="mt-1 max-h-40 overflow-auto rounded-md bg-muted p-2 font-mono text-[10px] leading-relaxed">
                    {JSON.stringify(event.payload, null, 2)}
                  </pre>
                )}
              </details>
            </li>
          ))}
        </ul>
      )}
      {query.error && query.data && (
        <Notice tone="error" className="mt-2">
          {describeError(query.error)}
        </Notice>
      )}
    </PanelSection>
  );
}
