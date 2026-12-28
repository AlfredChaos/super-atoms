import { Link, useParams } from "react-router-dom";
import {
  ArrowLeftIcon,
  GitBranchIcon,
  MessageSquareIcon,
  SquareKanbanIcon,
} from "lucide-react";

import {
  ProjectOwnerBadge,
  ProjectPriorityTag,
  ProjectStatusPill,
} from "@/components/project/ProjectBadges";
import { ProjectBackground } from "@/components/project/ProjectBackground";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { describeError } from "@/lib/error-text";
import {
  formatRelativeTime,
  projectOwnerName,
  VERSION_STATUS_LABELS,
} from "@/lib/format";
import {
  ISSUE_COLUMNS,
  ISSUE_STATUS_LABELS,
  countIssueDistribution,
} from "@/lib/issue-board";
import {
  useConversations,
  useOverview,
  useProject,
  useProjectIssues,
} from "@/lib/queries";
import { useProjectEventStream } from "@/lib/use-project-events";

/**
 * `/projects/:id` — project detail: header, compact stats strip, long-form
 * background and linked conversations. The Issues board lives on its own
 * route (`/projects/:id/issues`).
 */
export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const projectId = id ?? "";
  useProjectEventStream(projectId || undefined);

  const projectQuery = useProject(projectId);
  const overviewQuery = useOverview(projectId);
  const issuesQuery = useProjectIssues(projectId);
  const conversationsQuery = useConversations(projectId);

  const issues = issuesQuery.data ?? [];
  const conversations = conversationsQuery.data ?? [];
  const distribution = countIssueDistribution(issues);
  const percentage =
    distribution.total > 0 ? Math.round((distribution.done / distribution.total) * 100) : 0;

  if (projectQuery.isLoading) {
    return (
      <div
        data-testid="project-detail-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <LoadingState label="正在加载项目…" className="min-h-80" />
      </div>
    );
  }

  if (projectQuery.error) {
    return (
      <div
        data-testid="project-detail-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <div className="mx-auto max-w-[1040px] px-4 py-8 sm:px-6">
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
        data-testid="project-detail-page"
        className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
      >
        <div className="mx-auto max-w-[1040px] px-4 py-8 sm:px-6">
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

  const overview = overviewQuery.data;
  const currentBranch = overview?.current?.branch ?? project.default_branch ?? "—";
  const headVersion = overview?.head_version;
  const currentVersion = headVersion
    ? `V${headVersion.number ?? "?"} · ${VERSION_STATUS_LABELS[headVersion.status ?? ""] ?? headVersion.status ?? "—"}${
        headVersion.eval_score ? ` · 自检 ${headVersion.eval_score}` : ""
      }`
    : overview?.current?.version_id
      ? overview.current.version_id
      : "尚未生成版本";
  const name = project.name || "未命名项目";

  return (
    <div
      data-testid="project-detail-page"
      className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
    >
      <div className="mx-auto max-w-[1040px] px-4 py-5 sm:px-6 sm:py-7">
        <nav
          aria-label="面包屑"
          className="mb-3 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted-foreground"
        >
          <Link
            to="/projects"
            className="inline-flex items-center gap-1 rounded-full px-2 py-1 transition-colors hover:bg-muted hover:text-foreground"
          >
            <ArrowLeftIcon className="size-3" aria-hidden="true" />
            所有项目
          </Link>
          <span aria-hidden="true">/</span>
          <span className="truncate text-body">{name}</span>
        </nav>

        <section data-testid="project-detail-header" className="mb-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-[24px] font-bold leading-tight tracking-tight text-foreground">
                  {name}
                </h1>
                <ProjectStatusPill status={project.status} />
                <ProjectPriorityTag priority={project.priority} />
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11.5px] text-muted-foreground">
                <code
                  data-testid="project-key"
                  className="rounded-md bg-primary/8 px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-primary"
                >
                  {project.key}
                </code>
                {project.tags && project.tags.length > 0 && (
                  <span data-testid="project-tags" className="flex flex-wrap gap-1">
                    {project.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-md bg-primary/8 px-1.5 py-0.5 text-[10px] font-medium text-primary"
                      >
                        {tag}
                      </span>
                    ))}
                  </span>
                )}
                <ProjectOwnerBadge name={projectOwnerName(project)} />
                {project.updated_at && <span>更新于 {formatRelativeTime(project.updated_at)}</span>}
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <Button size="sm" variant="outline" asChild>
                <Link to={`/projects/${project.id}/workspace`} data-testid="project-workspace-link">
                  打开工作台
                </Link>
              </Button>
              <Button size="sm" asChild>
                <Link to={`/projects/${project.id}/issues`} data-testid="project-issues-link">
                  <SquareKanbanIcon className="size-3.5" aria-hidden="true" />
                  Issues 看板
                </Link>
              </Button>
            </div>
          </div>
        </section>

        <section
          aria-label="项目概览"
          data-testid="project-meta"
          className="mb-4 overflow-hidden rounded-xl border border-[#EDE4DA] bg-card"
        >
          <div className="grid grid-cols-2 gap-px bg-[#EDE4DA] sm:grid-cols-4">
            <div className="bg-[#F8F3ED] px-3 py-2.5">
              <div className="kicker text-muted-foreground">当前分支</div>
              <div
                data-testid="project-current-branch"
                className="mt-1 flex items-center gap-1 truncate font-mono text-[11.5px] text-foreground"
              >
                <GitBranchIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="truncate">{currentBranch}</span>
              </div>
            </div>
            <div className="bg-[#F8F3ED] px-3 py-2.5">
              <div className="kicker text-muted-foreground">当前版本</div>
              <div
                data-testid="project-current-version"
                className="mt-1 truncate text-[11.5px] text-foreground"
              >
                {overviewQuery.isLoading ? "加载中…" : currentVersion}
              </div>
            </div>
            <div className="bg-[#F8F3ED] px-3 py-2.5 sm:col-span-2">
              <div className="flex items-center justify-between gap-2">
                <span className="kicker text-muted-foreground">Issue 进度</span>
                <span data-testid="issue-progress-text" className="text-[10.5px] text-body">
                  {distribution.done}/{distribution.total} 完成 · {percentage}%
                </span>
              </div>
              <div
                className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-background"
                role="progressbar"
                aria-label="Issue 完成进度"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={percentage}
              >
                <div className="h-full rounded-full bg-success" style={{ width: `${percentage}%` }} />
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5" data-testid="issue-distribution">
                {ISSUE_COLUMNS.map((column) => (
                  <span
                    key={column.status}
                    className="inline-flex items-center gap-1 rounded-full bg-card px-2 py-0.5 text-[10.5px] text-body"
                  >
                    {ISSUE_STATUS_LABELS[column.status]}
                    <b className="font-mono text-[10.5px] text-foreground">
                      {distribution[column.status]}
                    </b>
                  </span>
                ))}
              </div>
            </div>
          </div>
          <div
            data-testid="project-conversations"
            className="flex flex-wrap items-center gap-2 border-t border-[#EDE4DA] px-3 py-2.5"
          >
            <span className="kicker shrink-0 text-muted-foreground">关联会话</span>
            {conversationsQuery.isLoading && (
              <span className="text-[11px] text-muted-foreground">加载中…</span>
            )}
            {conversationsQuery.error && (
              <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
                会话加载失败：{describeError(conversationsQuery.error)}
                <button
                  type="button"
                  onClick={() => void conversationsQuery.refetch()}
                  className="rounded-full border border-border px-2 py-0.5 text-[10.5px] text-body outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
                >
                  重试
                </button>
              </span>
            )}
            {!conversationsQuery.isLoading &&
              !conversationsQuery.error &&
              conversations.length === 0 && (
                <span className="text-[11px] text-muted-foreground">
                  还没有会话，
                  <Link
                    to={`/projects/${project.id}/workspace`}
                    className="text-primary hover:underline"
                  >
                    打开工作台开始第一段对话
                  </Link>
                </span>
              )}
            {conversations.length > 0 && (
              <span className="flex flex-wrap gap-1.5">
                {conversations.map((conversation) => (
                  <Link
                    key={conversation.id}
                    to={`/projects/${project.id}/workspace?conversation=${encodeURIComponent(conversation.id)}`}
                    data-testid={`project-conversation-${conversation.id}`}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[11px] text-body outline-none transition-colors hover:border-primary/40 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <MessageSquareIcon
                      className="size-3 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <span className="truncate">{conversation.title || "未命名对话"}</span>
                  </Link>
                ))}
              </span>
            )}
          </div>
        </section>

        <ProjectBackground
          key={project.id}
          projectId={project.id}
          description={project.description ?? ""}
        />
      </div>
    </div>
  );
}
