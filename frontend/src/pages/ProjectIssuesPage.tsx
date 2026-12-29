import { lazy, Suspense, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeftIcon,
  NetworkIcon,
  PlusIcon,
  SquareKanbanIcon,
} from "lucide-react";
import { cn } from "cn";

import IssueBoard from "@/components/issues/IssueBoard";
import IssueDrawer from "@/components/issues/IssueDrawer";
import NewIssueForm from "@/components/issues/NewIssueForm";
import {
  ProjectPriorityTag,
  ProjectStatusPill,
} from "@/components/project/ProjectBadges";
import { EmptyState, ErrorState, ListSkeleton, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { describeError } from "@/lib/error-text";
import type { BoardDropTarget } from "@/lib/issue-board";
import {
  useMoveIssueStatus,
  useProject,
  useProjectAgents,
  useProjectIssueDag,
  useProjectIssues,
} from "@/lib/queries";
import { useProjectEventStream } from "@/lib/use-project-events";

const IssueDag = lazy(() => import("@/components/issues/IssueDag"));

type IssuesView = "board" | "dag";

/**
 * `/projects/:id/issues` — standalone Issues page: header, board / DAG
 * toggle, new-issue form, issue drawer. Project overview lives on
 * `/projects/:id`.
 */
export default function ProjectIssuesPage() {
  const { id } = useParams<{ id: string }>();
  const projectId = id ?? "";
  useProjectEventStream(projectId || undefined);

  const projectQuery = useProject(projectId);
  const issuesQuery = useProjectIssues(projectId);
  const agentsQuery = useProjectAgents(projectId);
  const [view, setView] = useState<IssuesView>("board");
  const dagQuery = useProjectIssueDag(projectId, view === "dag");
  const moveIssue = useMoveIssueStatus(projectId);

  const [showNewIssue, setShowNewIssue] = useState(false);
  const [selectedIssueId, setSelectedIssueId] = useState<string | null>(null);

  const issues = issuesQuery.data ?? [];
  const agents = agentsQuery.data ?? [];
  const agentNames = new Map(agents.map((agent) => [agent.id, agent.name]));

  function handleMoveIssue(target: BoardDropTarget) {
    moveIssue.mutate({ issueId: target.issueId, status: target.toStatus });
  }

  if (projectQuery.isLoading) {
    return (
      <div
        data-testid="project-issues-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <LoadingState label="正在加载项目…" className="min-h-80" />
      </div>
    );
  }

  if (projectQuery.error) {
    return (
      <div
        data-testid="project-issues-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <div className="mx-auto max-w-[1120px] px-4 py-8 sm:px-8 lg:px-10">
          <ErrorState
            title="项目加载失败"
            message={describeError(projectQuery.error)}
            onRetry={() => void projectQuery.refetch()}
          />
          <div className="mt-4">
            <Link to="/projects" className="text-xs text-primary underline-offset-2 hover:underline">
              返回项目列表
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const project = projectQuery.data;
  if (!project) {
    return (
      <div
        data-testid="project-issues-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <div className="mx-auto max-w-[1120px] px-4 py-8 sm:px-8 lg:px-10">
          <EmptyState
            title="项目不存在"
            description="未找到该项目，可能已被移除或当前会话无权访问。"
            action={
              <Button size="sm" asChild>
                <Link to="/projects">返回项目列表</Link>
              </Button>
            }
          />
        </div>
      </div>
    );
  }

  const name = project.name || "未命名项目";

  return (
    <div
      data-testid="project-issues-page"
      className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
    >
      <div className="mx-auto w-full max-w-[1120px] px-4 pt-6 pb-16 sm:px-8 lg:px-10 lg:pt-8 lg:pb-12">
        <nav
          aria-label="面包屑"
          className="mb-3.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted-foreground"
        >
          <Link
            to="/projects"
            className="-ml-1.5 inline-flex items-center gap-1 rounded-[7px] px-[7px] py-[3px] transition-colors hover:bg-[#2A2320]/[0.06] hover:text-foreground"
          >
            <ArrowLeftIcon className="size-3" aria-hidden="true" />
            所有项目
          </Link>
          <span aria-hidden="true" className="opacity-50">
            /
          </span>
          <Link
            to={`/projects/${project.id}`}
            data-testid="project-detail-link"
            className="truncate text-body hover:text-foreground hover:underline"
          >
            {name}
          </Link>
          <span aria-hidden="true" className="opacity-50">
            /
          </span>
          <span className="text-foreground">Issues</span>
        </nav>

        <section data-testid="project-issues-header" className="mb-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="flex items-center gap-2 font-display text-[27px] leading-[1.15] font-extrabold tracking-[-0.022em] text-foreground">
                  <SquareKanbanIcon className="size-5 text-primary" aria-hidden="true" />
                  Issues
                </h1>
                <ProjectStatusPill status={project.status} />
                <ProjectPriorityTag priority={project.priority} />
              </div>
              <p className="mt-1.5 max-w-[64ch] text-[13px] leading-[1.65] text-body">
                {name}：按状态查看看板，或切换到依赖图查看分层、并行与阻塞关系。
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2 pt-1">
              <Button size="sm" variant="outline" asChild>
                <Link to={`/projects/${project.id}/workspace`} data-testid="project-workspace-link">
                  打开工作台
                </Link>
              </Button>
              <Button
                size="sm"
                onClick={() => setShowNewIssue((value) => !value)}
                aria-expanded={showNewIssue}
              >
                <PlusIcon className="size-3.5" aria-hidden="true" />
                {showNewIssue ? "收起新建" : "新建 Issue"}
              </Button>
            </div>
          </div>
        </section>

        {showNewIssue && (
          <NewIssueForm
            projectId={projectId}
            issues={issues}
            agents={agents}
            onCancel={() => setShowNewIssue(false)}
            onCreated={(issue) => {
              setShowNewIssue(false);
              setSelectedIssueId(issue.id);
            }}
          />
        )}

        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-2">
            <h2 className="text-[13px] leading-none font-bold tracking-[-0.01em] text-foreground">
              {view === "board" ? "看板" : "依赖图"}
            </h2>
            <span className="font-mono text-[10px] text-muted-foreground">
              {issues.length} 个
            </span>
          </div>
          <div
            role="tablist"
            aria-label="Issue 视图"
            className="inline-flex h-7 items-center rounded-full bg-[#2A2320]/[0.06] p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={view === "board"}
              onClick={() => setView("board")}
              className={cn(
                "inline-flex h-6 items-center gap-1 rounded-full px-3 text-[11.5px] font-semibold transition-colors",
                view === "board"
                  ? "bg-white text-foreground shadow-[0_1px_4px_rgba(90,55,30,0.14)]"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <SquareKanbanIcon className="size-3" aria-hidden="true" />
              看板
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "dag"}
              onClick={() => setView("dag")}
              className={cn(
                "inline-flex h-6 items-center gap-1 rounded-full px-3 text-[11.5px] font-semibold transition-colors",
                view === "dag"
                  ? "bg-white text-foreground shadow-[0_1px_4px_rgba(90,55,30,0.14)]"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <NetworkIcon className="size-3" aria-hidden="true" />
              依赖图
            </button>
          </div>
        </div>

        {moveIssue.error != null && (
          <p
            role="alert"
            className="mb-3 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-xs text-destructive"
          >
            状态更新失败，已回滚：{describeError(moveIssue.error)}
          </p>
        )}

        {view === "board" ? (
          <>
            {issuesQuery.isLoading && (
              <ListSkeleton rows={3} label="正在加载 Issues…" className="min-h-60" />
            )}
            {issuesQuery.error && (
              <ErrorState
                title="Issues 加载失败"
                message={describeError(issuesQuery.error)}
                onRetry={() => void issuesQuery.refetch()}
              />
            )}
            {!issuesQuery.isLoading && !issuesQuery.error && issues.length === 0 && (
              <EmptyState
                icon={<SquareKanbanIcon className="size-4" />}
                title="还没有 Issue"
                description="新建第一个 Issue，指派 Agent 并添加依赖后会显示是否阻塞。"
                action={
                  <Button size="sm" onClick={() => setShowNewIssue(true)}>
                    <PlusIcon className="size-3.5" aria-hidden="true" />
                    新建 Issue
                  </Button>
                }
              />
            )}
            {!issuesQuery.isLoading && !issuesQuery.error && issues.length > 0 && (
              <IssueBoard
                issues={issues}
                agentNames={agentNames}
                onOpenIssue={setSelectedIssueId}
                onMoveIssue={handleMoveIssue}
              />
            )}
          </>
        ) : (
          <>
            {dagQuery.isLoading && (
              <LoadingState label="正在加载依赖图…" className="min-h-60" />
            )}
            {dagQuery.error && (
              <ErrorState
                title="依赖图加载失败"
                message={describeError(dagQuery.error)}
                onRetry={() => void dagQuery.refetch()}
              />
            )}
            {dagQuery.data && (
              <Suspense fallback={<LoadingState label="正在渲染依赖图…" className="min-h-60" />}>
                <IssueDag
                  issues={dagQuery.data.items}
                  edges={dagQuery.data.edges}
                  layers={dagQuery.data.layers}
                  onOpenIssue={setSelectedIssueId}
                />
              </Suspense>
            )}
          </>
        )}
      </div>

      {selectedIssueId && (
        <IssueDrawer
          key={selectedIssueId}
          projectId={projectId}
          issueId={selectedIssueId}
          agents={agents}
          onClose={() => setSelectedIssueId(null)}
        />
      )}
    </div>
  );
}
