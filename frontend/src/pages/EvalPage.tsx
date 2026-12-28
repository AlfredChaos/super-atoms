import { useEffect, useState } from "react";
import { FlaskConicalIcon } from "lucide-react";

import { DisagreementsPanel } from "@/components/eval/DisagreementsPanel";
import { FeedbackPanel, type FeedbackContext } from "@/components/eval/FeedbackPanel";
import { GateSummaryPanel } from "@/components/eval/GateSummaryPanel";
import { RunDetail } from "@/components/eval/RunDetail";
import { RunsPanel } from "@/components/eval/RunsPanel";
import { SuitesPanel } from "@/components/eval/SuitesPanel";
import { EVAL_TABS, type EvalTabId } from "@/lib/eval-helpers";
import { useProjects, useSession } from "@/lib/queries";
import type { EvalRun } from "@/lib/types";

/**
 * Eval 2.0: 产物评测 / Agent 评测 tabs, suites, runs, gate summary,
 * judge disagreements and human feedback. Gate thresholds are tentative
 * targets; unrun gates stay `unknown` (never rendered as pass).
 */
export default function EvalPage({ embedded = false }: { embedded?: boolean } = {}) {
  const [tab, setTab] = useState<EvalTabId>("artifact");
  const [mockRun, setMockRun] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [feedbackProjectId, setFeedbackProjectId] = useState("");
  const [feedbackContext, setFeedbackContext] = useState<FeedbackContext | null>(null);

  const projectsQuery = useProjects();
  const session = useSession().data;
  const projects = projectsQuery.data ?? [];
  const defaultFeedbackProjectId =
    session?.default_project_id ??
    projects.find((project) => project.is_default)?.id ??
    projects[0]?.id ??
    "";
  const effectiveFeedbackProjectId = feedbackProjectId || defaultFeedbackProjectId;

  useEffect(() => {
    if (!selectedRunId) return;
    document.getElementById("eval-run-detail")?.scrollIntoView({ block: "start" });
  }, [selectedRunId]);

  function openRun(runId: string) {
    setSelectedRunId(runId);
  }

  function openFeedback(run: EvalRun, caseId?: string) {
    setFeedbackContext({
      runId: run.id,
      suite: run.suite,
      caseId: caseId ?? null,
      projectId: run.project_id ?? null,
    });
    if (run.project_id) setFeedbackProjectId(run.project_id);
  }

  return (
    <div
      data-testid="eval-page"
      className={
        embedded
          ? "w-full"
          : "scrollbar-thin h-full w-full overflow-y-auto bg-background"
      }
    >
      <div
        className={
          embedded
            ? "space-y-4"
            : "mx-auto max-w-[1120px] space-y-4 px-4 py-5 sm:px-6 sm:py-8"
        }
      >
        <div
          className={
            embedded
              ? "flex flex-wrap items-center justify-end gap-3"
              : "flex flex-wrap items-start justify-between gap-3"
          }
        >
          {!embedded && (
            <div>
              <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
                <FlaskConicalIcon className="size-5 text-primary" aria-hidden="true" />
                评测
              </h1>
              <p className="mt-1 text-sm text-body">
                Eval 2.0：产物评测 / Agent 评测套件、运行报告、门禁、裁判分歧与人工反馈。
              </p>
            </div>
          )}
          <label className="flex max-w-sm items-start gap-2 rounded-lg border border-border bg-card px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
            <input
              type="checkbox"
              className="mt-0.5"
              data-testid="eval-mock-toggle"
              checked={mockRun}
              onChange={(event) => setMockRun(event.target.checked)}
            />
            <span>
              <span className="font-medium text-foreground">使用 mock 运行</span>
              （确定性规则，不调用 LLM；仅本地演示 / CI，结果会标注 limitations）
            </span>
          </label>
        </div>

        <div
          role="tablist"
          aria-label="评测分类"
          className="flex flex-wrap gap-1 border-b border-border pb-2"
        >
          {EVAL_TABS.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`eval-tab-${item.id}`}
                onClick={() => setTab(item.id)}
                className={`rounded-full px-3 py-1.5 text-xs transition-colors ${
                  active
                    ? "bg-secondary font-medium text-foreground"
                    : "text-body hover:bg-muted hover:text-foreground"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        <GateSummaryPanel onOpenRun={openRun} />

        <div
          role="tabpanel"
          aria-label={EVAL_TABS.find((item) => item.id === tab)?.label}
          className="grid gap-4 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]"
        >
          <SuitesPanel tab={tab} mockRun={mockRun} onRunCreated={openRun} />
          <RunsPanel tab={tab} selectedRunId={selectedRunId} onSelectRun={openRun} />
        </div>

        {selectedRunId && (
          <div id="eval-run-detail">
            <RunDetail key={selectedRunId} runId={selectedRunId} onFeedback={openFeedback} />
          </div>
        )}

        <DisagreementsPanel onOpenRun={openRun} />

        <FeedbackPanel
          key={feedbackContext ? `${feedbackContext.runId}:${feedbackContext.caseId ?? "run"}` : "no-context"}
          projects={projects}
          projectId={effectiveFeedbackProjectId}
          onProjectChange={(next) => setFeedbackProjectId(next)}
          context={feedbackContext}
          onClearContext={() => setFeedbackContext(null)}
        />
      </div>
    </div>
  );
}
