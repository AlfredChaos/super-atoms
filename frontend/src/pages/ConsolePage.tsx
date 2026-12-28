import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ActivityIcon,
  InboxIcon,
  ListChecksIcon,
  ScaleIcon,
  SlidersHorizontalIcon,
  TicketIcon,
} from "lucide-react";

import { EmptyState, LoadingState } from "@/components/states";
import { SELECT_CLASS } from "@/components/status-ui";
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

type ConsoleTab = "needs-you" | "inbox" | "tickets" | "decisions" | "settings";

const CONSOLE_TABS: Array<{ id: ConsoleTab; label: string; icon: typeof InboxIcon }> = [
  { id: "needs-you", label: "待你处理", icon: ListChecksIcon },
  { id: "inbox", label: "Inbox", icon: InboxIcon },
  { id: "tickets", label: "Tickets", icon: TicketIcon },
  { id: "decisions", label: "决策", icon: ScaleIcon },
  { id: "settings", label: "策略与记忆", icon: SlidersHorizontalIcon },
];

/** 控制台内容：待你处理 / Inbox / Tickets / 决策 / 策略与记忆。 */
export default function ConsolePage({ embedded = false }: { embedded?: boolean } = {}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const projectsQuery = useProjects();
  const session = useSession().data;
  const [tab, setTab] = useState<ConsoleTab>("needs-you");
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
    if (next !== "tickets") setTicketFocusId(null);
  }

  function openDecision(decisionId: string) {
    setHighlightDecisionId(decisionId);
    setTab("decisions");
  }

  function openTicket(ticketId: string) {
    setTicketFocusId(ticketId);
    setTab("tickets");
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
              : "flex flex-wrap items-start justify-between gap-3"
          }
        >
          {!embedded && (
            <div>
              <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
                <ActivityIcon className="size-5 text-primary" aria-hidden="true" />
                控制台
              </h1>
              <p className="mt-1 text-sm text-body">
                待你处理 / Inbox / Tickets / 决策 / 策略 / 记忆，以及系统健康状态。
              </p>
            </div>
          )}
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            项目
            <select
              aria-label="选择项目"
              className={SELECT_CLASS}
              value={projectId}
              onChange={(event) => selectProject(event.target.value)}
              disabled={projects.length === 0}
            >
              {projects.length === 0 && projectId && <option value={projectId}>{projectId}</option>}
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name || "未命名项目"} · {project.key ?? project.id}
                </option>
              ))}
            </select>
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
                className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs transition-colors ${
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
            description="先在首页创建一个项目，控制台会展示它的 Inbox、Tickets、决策与策略。"
          />
        ) : (
          <div role="tabpanel" aria-label={CONSOLE_TABS.find((item) => item.id === tab)?.label}>
            {tab === "needs-you" && (
              <NeedsYouPanel
                key={`needs-${projectId}`}
                projectId={projectId}
                onOpenTicket={openTicket}
              />
            )}
            {tab === "inbox" && (
              <InboxPanel key={`inbox-${projectId}`} projectId={projectId} onOpenDecision={openDecision} />
            )}
            {tab === "tickets" && (
              <TicketsPanel
                key={`tickets-${projectId}:${ticketFocusId ?? ""}`}
                projectId={projectId}
                initialTicketId={ticketFocusId}
              />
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
                <MemoryPanel projectId={projectId} />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
