import { useState } from "react";
import { CopyIcon, DownloadIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill, type PillTone } from "@/components/status-ui";
import { getEvalRunReportMarkdown } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import {
  caseResultLabel,
  evalRunReportUrl,
  formatMetricValue,
  isRunActive,
  markdownFilename,
  runStatusLabel,
  stringifyValue,
} from "@/lib/eval-helpers";
import { formatDateTime } from "@/lib/format";
import { useCancelEvalRun, useEvalRun } from "@/lib/eval-queries";
import type { EvalRun } from "@/lib/types";

const RUN_STATUS_TONES: Record<string, PillTone> = {
  queued: "info",
  running: "warning",
  succeeded: "success",
  failed: "danger",
  cancelled: "neutral",
};

const CASE_RESULT_TONES: Record<string, PillTone> = {
  pass: "success",
  fail: "danger",
  uncertain: "warning",
};

interface DetailNotice {
  tone: "success" | "error" | "info";
  text: string;
}

export function RunDetail({
  runId,
  onFeedback,
}: {
  runId: string;
  onFeedback: (run: EvalRun, caseId?: string) => void;
}) {
  const query = useEvalRun(runId);
  const cancelMutation = useCancelEvalRun();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [notice, setNotice] = useState<DetailNotice | null>(null);
  const [copied, setCopied] = useState<"idle" | "copied" | "error">("idle");

  const run = query.data;
  const metricEntries = run ? Object.entries(run.metrics ?? {}) : [];

  async function copyMarkdown() {
    if (!run) return;
    setCopied("idle");
    try {
      const markdown = await getEvalRunReportMarkdown(run.id);
      await navigator.clipboard.writeText(markdown);
      setCopied("copied");
    } catch {
      setCopied("error");
    }
  }

  async function confirmCancelRun() {
    if (!run || cancelMutation.isPending) return;
    setConfirmCancel(false);
    setNotice(null);
    try {
      const result = await cancelMutation.mutateAsync({ runId: run.id });
      setNotice({
        tone: "success",
        text: `取消请求已受理（当前状态：${runStatusLabel(result.run.status)}）。`,
      });
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  return (
    <PanelSection
      title="运行详情"
      description="metrics / cases / evidence / limitations / provider / model；报告导出需写明样本量、模型、日期与限制。"
      testId="run-detail"
      actions={
        run && (
          <>
            <Button
              size="xs"
              variant="outline"
              data-testid="eval-copy-markdown"
              onClick={() => void copyMarkdown()}
            >
              <CopyIcon className="size-3" aria-hidden="true" />
              {copied === "copied" ? "已复制" : "复制 Markdown"}
            </Button>
            <Button size="xs" variant="outline" asChild>
              <a
                href={evalRunReportUrl(run.id, "markdown")}
                download={markdownFilename(run)}
                data-testid="eval-export-markdown"
              >
                <DownloadIcon className="size-3" aria-hidden="true" />
                导出 Markdown
              </a>
            </Button>
            <Button
              size="xs"
              variant="outline"
              data-testid="run-feedback-button"
              onClick={() => onFeedback(run)}
            >
              记录反馈
            </Button>
          </>
        )
      }
    >
      {query.isLoading ? (
        <LoadingState label="正在加载运行详情…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : !run ? (
        <p className="text-xs text-muted-foreground">未找到运行详情。</p>
      ) : (
        <div className="space-y-4">
          {notice && (
            <Notice tone={notice.tone} data-testid="run-detail-notice">
              {notice.text}
            </Notice>
          )}
          {copied === "error" && (
            <Notice tone="error">复制失败：无法获取 Markdown 报告或剪贴板不可用。</Notice>
          )}

          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-foreground">{run.suite}</h3>
              <Pill tone={RUN_STATUS_TONES[run.status] ?? "neutral"}>{runStatusLabel(run.status)}</Pill>
              {run.cancel_requested && <Pill tone="warning">已请求取消</Pill>}
              <span className="font-mono text-[10px] text-muted-foreground">{run.id}</span>
            </div>
            <dl className="mt-2 grid gap-x-4 gap-y-1 text-[11px] text-muted-foreground sm:grid-cols-2">
              <div>
                <dt className="inline">Provider / Model：</dt>
                <dd className="inline text-body">
                  {run.provider ?? "—"} / {run.model ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="inline">范围：</dt>
                <dd className="inline text-body">{run.project_id ? `项目 ${run.project_id}` : "全局运行"}</dd>
              </div>
              <div>
                <dt className="inline">创建：</dt>
                <dd className="inline text-body">{formatDateTime(run.created_at)}</dd>
              </div>
              <div>
                <dt className="inline">结束：</dt>
                <dd className="inline text-body">{formatDateTime(run.finished_at)}</dd>
              </div>
            </dl>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Pill tone="info">样本 n={run.case_count}</Pill>
            <Pill tone="success">通过 {run.passed}</Pill>
            <Pill tone="danger">失败 {run.failed}</Pill>
            <Pill tone="warning">不确定 {run.uncertain}</Pill>
            {isRunActive(run) && (
              <>
                <Button
                  size="xs"
                  variant="outline"
                  data-testid="eval-cancel-run"
                  disabled={cancelMutation.isPending}
                  onClick={() => setConfirmCancel(true)}
                >
                  取消运行
                </Button>
                {confirmCancel && (
                  <span
                    data-testid="eval-cancel-confirm"
                    className="flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-2.5 py-1 text-[11px] text-warning"
                  >
                    确认取消该运行？
                    <Button
                      size="xs"
                      data-testid="eval-cancel-confirm-submit"
                      disabled={cancelMutation.isPending}
                      onClick={() => void confirmCancelRun()}
                    >
                      确认取消
                    </Button>
                    <Button size="xs" variant="outline" onClick={() => setConfirmCancel(false)}>
                      返回
                    </Button>
                  </span>
                )}
              </>
            )}
          </div>

          {run.summary && (
            <p className="rounded-lg bg-secondary/60 px-3 py-2 text-xs leading-relaxed text-body">
              {run.summary}
            </p>
          )}

          <section>
            <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">限制（limitations）</h4>
            {run.limitations.length === 0 ? (
              <p className="text-[11px] text-muted-foreground">未记录限制说明。</p>
            ) : (
              <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-body">
                {run.limitations.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">指标（metrics）</h4>
            {metricEntries.length === 0 ? (
              <p className="text-[11px] text-muted-foreground">
                暂无指标（运行未完成或失败时可能为空）。
              </p>
            ) : (
              <table className="w-full max-w-md text-left text-xs" data-testid="run-metrics">
                <tbody>
                  {metricEntries.map(([metric, value]) => (
                    <tr key={metric} className="border-b border-border last:border-b-0">
                      <th className="py-1 pr-3 font-mono text-[11px] font-normal text-muted-foreground">
                        {metric}
                      </th>
                      <td className="py-1 font-mono text-[11px] text-foreground">
                        {formatMetricValue(value)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section>
            <h4 className="mb-1 text-[11px] font-medium text-muted-foreground">
              用例（{run.cases.length}）
            </h4>
            {run.cases.length === 0 ? (
              <p className="text-[11px] text-muted-foreground">该运行没有用例明细。</p>
            ) : (
              <div>
                <p className="mb-1 text-[10px] text-muted-foreground sm:hidden">
                  表格可左右滑动查看全部列
                </p>
                <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-[11px]" data-testid="run-cases">
                  <thead className="text-muted-foreground">
                    <tr className="border-b border-border">
                      <th className="py-1.5 pr-2 font-normal">用例</th>
                      <th className="py-1.5 pr-2 font-normal">输入摘要</th>
                      <th className="py-1.5 pr-2 font-normal">预期</th>
                      <th className="py-1.5 pr-2 font-normal">实际</th>
                      <th className="py-1.5 pr-2 font-normal">结果</th>
                      <th className="py-1.5 pr-2 font-normal">证据</th>
                      <th className="py-1.5 font-normal">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {run.cases.map((item) => (
                      <tr key={item.id} className="border-b border-border align-top last:border-b-0">
                        <td className="py-1.5 pr-2">
                          <span className="font-mono text-[10px] text-foreground">{item.id}</span>
                          {item.category && (
                            <span className="mt-0.5 block text-[10px] text-muted-foreground">
                              {item.category}
                            </span>
                          )}
                        </td>
                        <td className="max-w-[240px] py-1.5 pr-2 break-words text-body">
                          {item.input_summary || "—"}
                        </td>
                        <td className="max-w-[120px] py-1.5 pr-2 break-words font-mono text-[10px] text-body">
                          {stringifyValue(item.expected)}
                        </td>
                        <td className="max-w-[120px] py-1.5 pr-2 break-words font-mono text-[10px] text-body">
                          {stringifyValue(item.actual)}
                        </td>
                        <td className="py-1.5 pr-2">
                          <Pill tone={CASE_RESULT_TONES[item.result] ?? "neutral"}>
                            {caseResultLabel(item.result)}
                          </Pill>
                          {typeof item.latency_ms === "number" && (
                            <span className="mt-0.5 block text-[10px] text-muted-foreground">
                              {item.latency_ms}ms
                            </span>
                          )}
                        </td>
                        <td className="max-w-[160px] py-1.5 pr-2">
                          {(item.evidence ?? []).length === 0 ? (
                            <span className="text-muted-foreground">—</span>
                          ) : (
                            <details>
                              <summary className="cursor-pointer text-body">
                                证据（{(item.evidence ?? []).length}）
                              </summary>
                              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[10px] text-muted-foreground">
                                {(item.evidence ?? []).map((evidence, index) => (
                                  <li key={index} className="break-words">
                                    {stringifyValue(evidence)}
                                  </li>
                                ))}
                              </ul>
                            </details>
                          )}
                        </td>
                        <td className="py-1.5">
                          <Button
                            size="xs"
                            variant="ghost"
                            data-testid={`case-feedback-${item.id}`}
                            onClick={() => onFeedback(run, item.id)}
                          >
                            反馈
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </PanelSection>
  );
}
