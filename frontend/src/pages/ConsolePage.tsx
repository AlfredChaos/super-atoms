import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ActivityIcon,
  InboxIcon,
  ListChecksIcon,
  ScaleIcon,
  SlidersHorizontalIcon,
} from "lucide-react";

import { EmptyState, LoadingState } from "@/components/states";
import { Select } from "@/components/ui/select";
import { ConsoleHealth } from "@/components/console/ConsoleHealth";
import { DecisionsPanel } from "@/components/console/DecisionsPanel";
import { InboxPanel } from "@/components/console/InboxPanel";
import { MemoryPanel } from "@/components/console/MemoryPanel";
import { NeedsYouPanel } from "@/components/console/NeedsYouPanel";
import { PolicyPanel } from "@/components/console/PolicyPanel";
import { TicketsPanel } from "@/components/console/TicketsPanel";
import { describeError } from "@/lib/error-text";
import { useProjects, useSession } from "@/lib/queries";
import { useProjectEventStream } from "@/lib/use-project-events";

type ConsoleTab = "needs-you" | "inbox" | "decisions" | "settings";
type InboxView = "events" | "tickets";

const CONSOLE_TABS: Array<{ id: ConsoleTab; label: string; icon: typeof InboxIcon }> = [
  { id: "needs-you", label: "待你处理", icon: ListChecksIcon },
  { id: "inbox", label: "收件箱", icon: InboxIcon },
  { id: "decisions", label: "决策", icon: ScaleIcon },
  { id: "settings", label: "策略与记忆", icon: SlidersHorizontalIcon },
];

const INBOX_VIEWS: Array<{ id: InboxView; label: string }> = [
  { id: "events", label: "事件" },
  { id: "tickets", label: "工单" },
];

/** 控制台内容：待你处理 / 收件箱（事件·工单） / 决策 / 策略与记忆。 */
export default function ConsolePage({ embedded = false }: { embedded?: boolean } = {}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const projectsQuery = useProjects();
  const session = useSession().data;
  const [tab, setTab] = useState<ConsoleTab>("needs-you");
  const [inboxView, setInboxView] = useState<InboxView>("events");
  const [highlightDecisionId, setHighlightDecisionId] = useState<string | null>(null);
  const [ticketFocusId, setTicketFocusId] = useState<string | null>(null);

  const projects = projectsQuery.data ?? [];
  const projectParam = searchParams.get("project");
  const fallbackProjectId =
    session?.default_project_id ??
    projects.find((project) => project.is_default)?.id ??
    projects[0]?.id ??
    "";
  const projectId = projectParam || fallbackProjectId;

  useProjectEventStream(projectId || undefined);

  function selectProject(nextProjectId: string) {
    const next = new URLSearchParams(searchParams);
    next.set("project", nextProjectId);
    setSearchParams(next, { replace: true });
    setHighlightDecisionId(null);
    setTicketFocusId(null);
  }

  function selectTab(next: ConsoleTab) {
    setTab(next);
    if (next !== "decisions") setHighlightDecisionId(null);
    if (next !== "inbox") {
      setTicketFocusId(null);
    } else {
      setInboxView("events");
    }
  }

  function selectInboxView(next: InboxView) {
    setInboxView(next);
    if (next !== "tickets") setTicketFocusId(null);
  }

  function openDecision(decisionId: string) {
    setHighlightDecisionId(decisionId);
    setTab("decisions");
  }

  function openTicket(ticketId: string) {
    setTicketFocusId(ticketId);
    setInboxView("tickets");
    setTab("inbox");
  }

  return (
    <div
      data-testid="console-page"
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
              : "flex flex-wrap items-center justify-between gap-3"
          }
        >
          {!embedded && (
            <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
              <ActivityIcon className="size-5 text-primary" aria-hidden="true" />
              控制台
            </h1>
          )}
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            项目
            <Select
              aria-label="选择项目"
              className="w-auto text-xs"
              value={projectId}
              onChange={selectProject}
              disabled={projects.length === 0}
            >
              {projects.length === 0 && projectId && <option value={projectId}>{projectId}</option>}
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name || "未命名项目"} · {project.key ?? project.id}
                </option>
              ))}
            </Select>
          </label>
        </div>

        <ConsoleHealth />

        <div
          role="tablist"
          aria-label="控制台分区"
          className="flex flex-wrap gap-1 border-b border-border pb-2"
        >
          {CONSOLE_TABS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`console-tab-${item.id}`}
                onClick={() => selectTab(item.id)}
                className={`ux-press flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs ${
                  active
                    ? "bg-secondary font-medium text-foreground"
                    : "text-body hover:bg-muted hover:text-foreground"
                }`}
              >
                <Icon className="size-3.5" aria-hidden="true" />
                {item.label}
              </button>
            );
          })}
        </div>

        {projectsQuery.isLoading && !projectId ? (
          <LoadingState label="正在加载项目…" />
        ) : projectsQuery.error && !projectId ? (
          <EmptyState
            title="无法加载项目"
            description={describeError(projectsQuery.error)}
            action={
              <button
                type="button"
                onClick={() => void projectsQuery.refetch()}
                className="rounded-full border border-border px-3 py-1 text-xs text-body hover:bg-muted"
              >
                重试
              </button>
            }
          />
        ) : !projectId ? (
          <EmptyState
            title="还没有项目"
            description="先在首页创建一个项目，控制台会展示它的收件箱、工单、决策与策略。"
          />
        ) : (
          <div
            key={tab}
            role="tabpanel"
            aria-label={CONSOLE_TABS.find((item) => item.id === tab)?.label}
            className="ux-panel-enter"
          >
            {tab === "needs-you" && (
              <NeedsYouPanel
                key={`needs-${projectId}`}
                projectId={projectId}
                onOpenTicket={openTicket}
              />
            )}
            {tab === "inbox" && (
              <div className="space-y-3">
                <div
                  role="tablist"
                  aria-label="收件箱类型"
                  className="inline-flex gap-1 rounded-full border border-border bg-card p-1"
                >
                  {INBOX_VIEWS.map((item) => {
                    const active = inboxView === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        data-testid={`inbox-segment-${item.id}`}
                        onClick={() => selectInboxView(item.id)}
                        className={`ux-press rounded-full px-3 py-1 text-xs ${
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
                {inboxView === "events" ? (
                  <InboxPanel
                    key={`inbox-${projectId}`}
                    projectId={projectId}
                    onOpenDecision={openDecision}
                  />
                ) : (
                  <TicketsPanel
                    key={`tickets-${projectId}:${ticketFocusId ?? ""}`}
                    projectId={projectId}
                    initialTicketId={ticketFocusId}
                  />
                )}
              </div>
            )}
            {tab === "decisions" && (
              <DecisionsPanel
                key={`decisions-${projectId}`}
                projectId={projectId}
                highlightDecisionId={highlightDecisionId}
              />
            )}
            {tab === "settings" && (
              <div key={`settings-${projectId}`} className="space-y-4">
                <PolicyPanel projectId={projectId} />
                <details
                  data-testid="memory-section"
                  className="rounded-xl border border-border bg-card"
                >
                  <summary
                    data-testid="memory-toggle"
                    className="cursor-pointer select-none px-4 py-3 text-sm font-semibold tracking-tight"
                  >
                    项目记忆
                  </summary>
                  <div className="border-t border-border px-4 py-4">
                    <MemoryPanel projectId={projectId} frameless />
                  </div>
                </details>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
