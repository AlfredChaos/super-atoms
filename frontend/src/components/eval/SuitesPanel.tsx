import { useState } from "react";
import { FlaskConicalIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill } from "@/components/status-ui";
import { describeError } from "@/lib/error-text";
import {
  formatMetricValue,
  runStatusLabel,
  suitesForTab,
  type EvalTabId,
} from "@/lib/eval-helpers";
import { useCreateEvalRun, useEvalSuites } from "@/lib/eval-queries";

interface RunNotice {
  tone: "success" | "error";
  text: string;
}

export function SuitesPanel({
  tab,
  mockRun,
  onRunCreated,
}: {
  tab: EvalTabId;
  mockRun: boolean;
  onRunCreated: (runId: string) => void;
}) {
  const query = useEvalSuites();
  const createRun = useCreateEvalRun();
  const [notice, setNotice] = useState<RunNotice | null>(null);
  const suites = suitesForTab(query.data ?? [], tab);

  async function runSuite(suiteId: string) {
    setNotice(null);
    try {
      const result = await createRun.mutateAsync({ suite: suiteId, mock: mockRun });
      setNotice({
        tone: "success",
        text: `已创建运行 ${result.run.id}（${runStatusLabel(result.run.status)}）${
          result.run.provider === "mock" ? " · mock 确定性规则" : ""
        }`,
      });
      onRunCreated(result.run.id);
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  return (
    <PanelSection
      title="评测套件"
      testId="suites-panel"
      actions={
        <Button
          size="xs"
          variant="outline"
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          {query.isFetching ? "刷新中…" : "刷新套件"}
        </Button>
      }
    >
      {notice && (
        <Notice tone={notice.tone} className="mb-3" data-testid="eval-run-notice">
          {notice.text}
        </Notice>
      )}
      {query.isLoading ? (
        <LoadingState label="正在加载评测套件…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : suites.length === 0 ? (
        <EmptyState icon={<FlaskConicalIcon className="size-4" />} title="该分类暂无评测套件" />
      ) : (
        <ul className="space-y-2" data-testid="suite-list">
          {suites.map((suite) => {
            const ready = suite.status === "ready";
            const pending = createRun.isPending && createRun.variables?.suite === suite.id;
            const thresholds = Object.entries(suite.gate.thresholds ?? {});
            return (
              <li
                key={suite.id}
                data-testid="suite-card"
                data-suite-id={suite.id}
                data-suite-status={suite.status}
                className="rounded-lg border border-border bg-background/60 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-medium text-foreground">{suite.name}</h3>
                      <Pill tone={ready ? "success" : "neutral"}>{ready ? "就绪" : "计划中"}</Pill>
                    </div>
                  </div>
                  <Button
                    size="sm"
                    data-testid={`suite-run-${suite.id}`}
                    disabled={!ready || createRun.isPending}
                    title={ready ? "运行一次评测" : "暂不可运行"}
                    onClick={() => void runSuite(suite.id)}
                  >
                    {pending ? "创建中…" : "运行评测"}
                  </Button>
                </div>
                <details
                  data-testid="suite-metrics"
                  className="mt-2 rounded-lg border border-border bg-background/60 px-3 py-2 text-[11px] text-muted-foreground"
                >
                  <summary className="cursor-pointer select-none text-body">指标</summary>
                  {suite.description && (
                    <p className="mt-1.5 leading-relaxed text-body">{suite.description}</p>
                  )}
                  <dl className="mt-1.5 grid gap-x-4 gap-y-1 sm:grid-cols-2">
                    <div>
                      <dt className="inline">用例数：</dt>
                      <dd className="inline text-body">{suite.case_count}</dd>
                    </div>
                    <div>
                      <dt className="inline">指标：</dt>
                      <dd className="inline font-mono text-[10px] text-body">
                        {suite.metrics.length > 0 ? suite.metrics.join(" · ") : "—"}
                      </dd>
                    </div>
                    <div className="sm:col-span-2">
                      <dt className="inline">门禁阈值：</dt>
                      <dd className="inline text-body">
                        {!suite.gate.enabled
                          ? "无门禁"
                          : thresholds.length === 0
                            ? "未配置阈值"
                            : thresholds
                                .map(([metric, threshold]) => `${metric} = ${formatMetricValue(threshold)}`)
                                .join(" · ")}
                      </dd>
                    </div>
                  </dl>
                </details>
              </li>
            );
          })}
        </ul>
      )}
      {notice?.tone === "error" && !mockRun && (
        <p className="mt-2 text-[11px] text-muted-foreground">
          真实运行需要可用的模型服务；本地演示可勾选顶部「使用 mock 运行」。
        </p>
      )}
    </PanelSection>
  );
}
