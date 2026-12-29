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
import { EmptyState, ErrorState, ListSkeleton } from "@/components/states";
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

const ISSUE_DOT_COLORS = {
  todo: "#B9ADA0",
  in_progress: "#B04619",
  in_review: "#B5852E",
  done: "#2A6E52",
} as const;

/**
 * `/projects/:id` — project detail: header, six light stat cells, long-form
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
        <ListSkeleton rows={3} label="正在加载项目…" className="min-h-80 p-4 sm:p-8" />
      </div>
    );
  }

  if (projectQuery.error) {
    return (
      <div
        data-testid="project-detail-page"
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
        data-testid="project-detail-page"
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
  const description = project.description?.trim() ?? "";

  return (
    <div
      data-testid="project-detail-page"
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
          <span className="truncate text-body">{name}</span>
        </nav>

        <section data-testid="project-detail-header" className="mb-[22px]">
          <div className="flex flex-wrap items-start gap-4 sm:gap-5">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="font-display text-[26px] leading-[1.2] font-extrabold tracking-[-0.022em] text-foreground">
                  {name}
                </h1>
                <ProjectStatusPill status={project.status} />
                <ProjectPriorityTag priority={project.priority} />
              </div>
              {description && (
                <p className="mt-1.5 line-clamp-2 max-w-[64ch] text-[13px] leading-[1.65] text-body">
                  {description}
                </p>
              )}
              <div className="mt-2.5 flex flex-wrap items-center gap-x-3.5 gap-y-1.5 text-[11.5px] text-muted-foreground">
                <span className="inline-flex items-center gap-1.5">
                  <span className="text-muted-foreground">负责人</span>
                  <span aria-hidden="true">·</span>
                  <ProjectOwnerBadge name={projectOwnerName(project)} className="text-[11.5px]" />
                </span>
                {project.updated_at && (
                  <span>更新于 {formatRelativeTime(project.updated_at)}</span>
                )}
                <span className="inline-flex items-center gap-1">
                  <code className="rounded-[5px] bg-[#2A2320]/[0.05] px-1.5 py-px font-mono text-[10.5px] text-body">
                    {distribution.done}/{distribution.total}
                  </code>
                  已完成
                </span>
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2 pt-1">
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
          className="mb-5 grid grid-cols-2 gap-2 lg:grid-cols-3"
        >
          <div className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2">
            <div className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
              项目 KEY
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <code
                data-testid="project-key"
                className="rounded-[5px] bg-primary/[0.07] px-1.5 py-px font-mono text-[10.5px] font-medium text-primary"
              >
                {project.key}
              </code>
              {project.is_default && (
                <span className="rounded-full bg-[#E7F3EC] px-1.5 py-px text-[9px] font-medium text-[#2A6E52]">
                  默认项目
                </span>
              )}
            </div>
          </div>

          <div className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2">
            <div className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
              标签
            </div>
            <div className="mt-1 flex min-h-[18px] flex-wrap items-center gap-1">
              {project.tags && project.tags.length > 0 ? (
                <span data-testid="project-tags" className="flex flex-wrap gap-1">
                  {project.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-[5px] bg-[#FBEDE1] px-1.5 py-px text-[10px] font-medium text-primary"
                    >
                      {tag}
                    </span>
                  ))}
                </span>
              ) : (
                <span className="text-[12px] text-muted-foreground">—</span>
              )}
            </div>
          </div>

          <div
            data-testid="project-conversations"
            className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2"
          >
            <div className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
              关联会话
            </div>
            <div className="mt-1 flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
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
                <>
                  <span className="text-[12px] font-semibold text-foreground">
                    {conversations.length} 个会话
                  </span>
                  <span className="flex w-full flex-wrap gap-x-2 text-[10.5px] leading-[1.5] text-muted-foreground">
                    {conversations.map((conversation, index) => (
                      <Link
                        key={conversation.id}
                        to={`/projects/${project.id}/workspace?conversation=${encodeURIComponent(conversation.id)}`}
                        data-testid={`project-conversation-${conversation.id}`}
                        className="inline-flex max-w-[160px] items-center gap-1 truncate outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        {index > 0 && <span aria-hidden="true">·</span>}
                        <MessageSquareIcon className="hidden size-3 shrink-0" aria-hidden="true" />
                        <span className="truncate">{conversation.title || "未命名对话"}</span>
                      </Link>
                    ))}
                  </span>
                </>
              )}
            </div>
          </div>

          <div className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2">
            <div className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
              当前分支
            </div>
            <div
              data-testid="project-current-branch"
              className="mt-1 flex items-center gap-1 font-mono text-[10.5px] font-medium text-primary"
            >
              <GitBranchIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="truncate">{currentBranch}</span>
            </div>
          </div>

          <div className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2">
            <div className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
              当前版本
            </div>
            <div
              data-testid="project-current-version"
              className="mt-1 truncate text-[12px] leading-[1.5] font-semibold text-foreground"
            >
              {overviewQuery.isLoading ? "加载中…" : currentVersion}
            </div>
          </div>

          <div className="min-w-0 rounded-[10px] bg-[#2A2320]/[0.03] px-[11px] py-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[9px] tracking-[0.08em] text-muted-foreground uppercase">
                ISSUE 分布
              </span>
              <span data-testid="issue-progress-text" className="text-[10px] text-body">
                {distribution.done}/{distribution.total} 完成 · {percentage}%
              </span>
            </div>
            <div
              data-testid="issue-distribution"
              className="mt-1 flex flex-wrap gap-x-2 gap-y-0.5"
            >
              {ISSUE_COLUMNS.map((column) => (
                <span
                  key={column.status}
                  className="inline-flex items-center gap-1 text-[10.5px] font-medium whitespace-nowrap text-body"
                >
                  <i
                    className="inline-block size-1.5 shrink-0 rounded-full"
                    style={{ backgroundColor: ISSUE_DOT_COLORS[column.status] }}
                    aria-hidden="true"
                  />
                  <span>
                    {ISSUE_STATUS_LABELS[column.status]}
                    <b className="ml-1 font-mono text-[10.5px] font-semibold text-foreground">
                      {distribution[column.status]}
                    </b>
                  </span>
                </span>
              ))}
            </div>
            <div
              className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-[#2A2320]/[0.08]"
              role="progressbar"
              aria-label="Issue 完成进度"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percentage}
            >
              <div className="h-full rounded-full bg-[#2A6E52]" style={{ width: `${percentage}%` }} />
            </div>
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
