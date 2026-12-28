import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill, type PillTone } from "@/components/status-ui";
import { describeError } from "@/lib/error-text";
import {
  formatMetricValue,
  gateStatusDetail,
  gateStatusKind,
  gateStatusLabel,
} from "@/lib/eval-helpers";
import { useEvalSummary } from "@/lib/eval-queries";

const GATE_TONES: Record<string, PillTone> = {
  pass: "success",
  fail: "danger",
  unknown: "warning",
};

export function GateSummaryPanel({ onOpenRun }: { onOpenRun: (runId: string) => void }) {
  const query = useEvalSummary();
  const data = query.data;
  const gates = data?.gates ?? [];
  const suites = data?.suites ?? [];

  return (
    <PanelSection
      title="门禁总览"
      description="阈值是暂定目标（未实测）；未运行或无有效结果的套件显示为「未知」，不能视为通过。"
      testId="gate-summary"
      actions={
        <Button
          size="xs"
          variant="outline"
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          {query.isFetching ? "刷新中…" : "刷新门禁"}
        </Button>
      }
    >
      {query.isLoading ? (
        <LoadingState label="正在加载门禁状态…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Notice tone="info">暂无门禁数据。</Notice>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Pill
              tone={data.disagreements_open > 0 ? "warning" : "neutral"}
              data-testid="disagreements-open-count"
            >
              未解决分歧 {data.disagreements_open}
            </Pill>
            <span className="text-[11px] text-muted-foreground">
              共 {gates.length} 项门禁 · 套件状态以最新一次运行评估
            </span>
          </div>

          {suites.length > 0 && (
            <div className="flex flex-wrap gap-1.5" aria-label="套件门禁状态">
              {suites.map((suite) => {
                const kind = gateStatusKind(suite.gate_status);
                return (
                  <Pill
                    key={suite.suite}
                    tone={GATE_TONES[kind]}
                    data-testid="suite-gate-status"
                    data-suite={suite.suite}
                    data-gate-status={kind}
                    title={gateStatusDetail(suite.gate_status)}
                  >
                    {suite.suite}：{gateStatusLabel(suite.gate_status)}
                  </Pill>
                );
              })}
            </div>
          )}

          {gates.length === 0 ? (
            <p className="text-xs text-muted-foreground">暂无门禁定义。</p>
          ) : (
            <div>
              <p className="mb-1 text-[10px] text-muted-foreground sm:hidden">
                表格可左右滑动查看全部列
              </p>
              <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-xs" data-testid="gate-table">
                <thead className="text-[11px] text-muted-foreground">
                  <tr className="border-b border-border">
                    <th className="py-1.5 pr-3 font-normal">门禁</th>
                    <th className="py-1.5 pr-3 font-normal">状态</th>
                    <th className="py-1.5 pr-3 font-normal">当前值</th>
                    <th className="py-1.5 pr-3 font-normal">阈值</th>
                    <th className="py-1.5 font-normal">运行</th>
                  </tr>
                </thead>
                <tbody>
                  {gates.map((gate, index) => {
                    const kind = gateStatusKind(gate.status);
                    return (
                      <tr
                        key={`${gate.name}-${index}`}
                        data-testid="gate-row"
                        data-gate-name={gate.name}
                        data-gate-status={kind}
                        className="border-b border-border last:border-b-0"
                      >
                        <td className="py-1.5 pr-3 font-medium text-foreground">{gate.name}</td>
                        <td className="py-1.5 pr-3">
                          <Pill
                            tone={GATE_TONES[kind]}
                            data-testid="gate-status"
                            title={gateStatusDetail(gate.status)}
                          >
                            {gateStatusLabel(gate.status)}
                          </Pill>
                          <span className="ml-2 text-[10px] text-muted-foreground">
                            {gateStatusDetail(gate.status)}
                          </span>
                        </td>
                        <td className="py-1.5 pr-3 font-mono text-[11px]">
                          {formatMetricValue(gate.value)}
                        </td>
                        <td className="py-1.5 pr-3 font-mono text-[11px]">
                          {gate.threshold === null || gate.threshold === undefined
                            ? "—"
                            : formatMetricValue(gate.threshold)}
                        </td>
                        <td className="py-1.5">
                          {gate.run_id ? (
                            <button
                              type="button"
                              className="font-mono text-[10px] text-primary underline-offset-2 hover:underline"
                              data-testid="gate-run-link"
                              onClick={() => {
                                if (gate.run_id) onOpenRun(gate.run_id);
                              }}
                            >
                              {gate.run_id}
                            </button>
                          ) : (
                            <span className="font-mono text-[10px] text-muted-foreground">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
            </div>
          )}
        </div>
      )}
    </PanelSection>
  );
}
