import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { PanelSection, Pill, type PillTone } from "@/components/status-ui";
import { describeError } from "@/lib/error-text";
import {
  runMatchesTab,
  runStatusLabel,
  suiteKindLabel,
  type EvalTabId,
} from "@/lib/eval-helpers";
import { formatDateTime } from "@/lib/format";
import { useEvalRuns } from "@/lib/eval-queries";

const RUN_STATUS_TONES: Record<string, PillTone> = {
  queued: "info",
  running: "warning",
  succeeded: "success",
  failed: "danger",
  cancelled: "neutral",
};

export function RunsPanel({
  tab,
  selectedRunId,
  onSelectRun,
}: {
  tab: EvalTabId;
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
}) {
  const query = useEvalRuns();
  const runs = (query.data ?? []).filter((run) => runMatchesTab(run, tab));

  return (
    <PanelSection
      title="运行历史"
      description="最新在前；queued / running 会每 3 秒自动刷新，完成后展示 metrics 与 cases。"
      testId="runs-panel"
      actions={
        <Button
          size="xs"
          variant="outline"
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          {query.isFetching ? "刷新中…" : "刷新运行"}
        </Button>
      }
    >
      {query.isLoading ? (
        <LoadingState label="正在加载运行历史…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : runs.length === 0 ? (
        <EmptyState
          title="暂无评测运行"
          description="点击左侧 ready 套件的「运行评测」创建一次运行。"
        />
      ) : (
        <ul className="space-y-1.5" data-testid="run-list">
          {runs.map((run) => {
            const active = run.id === selectedRunId;
            return (
              <li key={run.id}>
                <button
                  type="button"
                  data-testid="run-row"
                  data-run-id={run.id}
                  data-run-status={run.status}
                  aria-pressed={active}
                  onClick={() => onSelectRun(run.id)}
                  className={`w-full rounded-lg border px-3 py-2 text-left transition-colors ${
                    active
                      ? "border-primary/50 bg-primary/5"
                      : "border-border bg-background/60 hover:bg-muted"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-medium text-foreground">{run.suite}</span>
                    <span className="text-[10px] text-muted-foreground">
                      {suiteKindLabel(run.suite_kind)}
                    </span>
                    <Pill tone={RUN_STATUS_TONES[run.status] ?? "neutral"}>
                      {runStatusLabel(run.status)}
                    </Pill>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {formatDateTime(run.created_at)}
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-x-2 text-[10px] text-muted-foreground">
                    <span className="font-mono">{run.id}</span>
                    <span>通过 {run.passed}</span>
                    <span>失败 {run.failed}</span>
                    <span>不确定 {run.uncertain}</span>
                    <span>n={run.case_count}</span>
                    <span>
                      {run.provider ?? "—"} / {run.model ?? "—"}
                    </span>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </PanelSection>
  );
}
