import { useState, type SubmitEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRightIcon, FolderKanbanIcon, PlusIcon } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { formatDateTime, PROJECT_STATUS_LABELS } from "@/lib/format";
import { useCreateProject, useProjects } from "@/lib/queries";

/** `/projects` list backed by GET /api/projects + POST /api/projects. */
export default function ProjectsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const projectsQuery = useProjects();
  const createProject = useCreateProject();
  const [showForm, setShowForm] = useState(searchParams.get("new") === "1");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);

  const projects = projectsQuery.data ?? [];

  function toggleForm(next: boolean) {
    setShowForm(next);
    setError(null);
    const params = new URLSearchParams(searchParams);
    if (next) params.set("new", "1");
    else params.delete("new");
    setSearchParams(params, { replace: true });
  }

  async function handleCreate(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createProject.isPending) return;
    setError(null);
    try {
      const project = await createProject.mutateAsync({
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(description.trim() ? { description: description.trim() } : {}),
        idempotencyKey: newIdempotencyKey(),
      });
      navigate(`/projects/${project.id}`);
    } catch (cause) {
      setError(cause);
    }
  }

  return (
    <div data-testid="projects-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[980px] px-6 py-8">
        <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">项目</h1>
            <p className="mt-1 text-sm text-body">状态 / 优先级 / 默认项目 / slug / 更新时间</p>
          </div>
          <Button size="sm" onClick={() => toggleForm(!showForm)} aria-expanded={showForm}>
            <PlusIcon className="size-3.5" aria-hidden="true" />
            {showForm ? "收起新建" : "新建项目"}
          </Button>
        </div>

        {showForm && (
          <form
            onSubmit={handleCreate}
            data-testid="projects-create-form"
            className="mb-4 rounded-xl border border-border bg-card p-4"
          >
            <h2 className="text-[13px] font-semibold">新建项目</h2>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              <label className="block text-xs">
                <span className="mb-1 block text-[11px] text-muted-foreground">项目名称（可选）</span>
                <input
                  aria-label="项目名称"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={120}
                  disabled={createProject.isPending}
                  placeholder="未命名项目"
                  className="h-8 w-full rounded-lg border border-input bg-background px-2.5 text-xs text-foreground outline-none focus-visible:border-ring"
                />
              </label>
              <label className="block text-xs">
                <span className="mb-1 block text-[11px] text-muted-foreground">简介（可选）</span>
                <input
                  aria-label="项目简介"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  maxLength={2000}
                  disabled={createProject.isPending}
                  placeholder="新品展示与预订"
                  className="h-8 w-full rounded-lg border border-input bg-background px-2.5 text-xs text-foreground outline-none focus-visible:border-ring"
                />
              </label>
            </div>
            {error != null && (
              <p role="alert" className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
                {describeError(error)}
              </p>
            )}
            <div className="mt-3 flex items-center justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => toggleForm(false)}>
                取消
              </Button>
              <Button type="submit" size="sm" disabled={createProject.isPending}>
                {createProject.isPending ? "创建中…" : "创建项目"}
              </Button>
            </div>
          </form>
        )}

        {projectsQuery.isLoading && <LoadingState label="正在加载项目…" className="min-h-60" />}
        {projectsQuery.error && (
          <ErrorState
            title="项目列表加载失败"
            message={describeError(projectsQuery.error)}
            onRetry={() => void projectsQuery.refetch()}
          />
        )}
        {!projectsQuery.isLoading && !projectsQuery.error && projects.length === 0 && (
          <EmptyState
            icon={<FolderKanbanIcon className="size-4" />}
            title="还没有项目"
            description="新建一个项目，或直接在首页输入需求，Milo 会在默认项目里开始工作。"
            action={
              <Button size="sm" onClick={() => toggleForm(true)}>
                新建项目
              </Button>
            }
          />
        )}

        {projects.length > 0 && (
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            <div className="hidden grid-cols-[minmax(0,2.2fr)_90px_70px_110px_120px_32px] items-center gap-3 border-b border-border bg-background/60 px-4 py-2.5 text-[11px] text-muted-foreground md:grid">
              <span>项目</span>
              <span>状态</span>
              <span>优先级</span>
              <span>slug</span>
              <span>更新时间</span>
              <span />
            </div>
            <ul className="divide-y divide-border">
              {projects.map((project) => (
                <li key={project.id}>
                  <Link
                    to={`/projects/${project.id}`}
                    className="grid grid-cols-1 items-center gap-2 px-4 py-3 transition-colors hover:bg-muted/60 md:grid-cols-[minmax(0,2.2fr)_90px_70px_110px_120px_32px] md:gap-3"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-secondary text-muted-foreground">
                        <FolderKanbanIcon className="size-4" aria-hidden="true" />
                      </span>
                      <span className="min-w-0">
                        <span className="flex items-center gap-1.5">
                          <span className="truncate text-sm font-medium text-foreground">
                            {project.name || "未命名项目"}
                          </span>
                          {project.is_default && <Badge variant="secondary">默认</Badge>}
                        </span>
                        <span className="block truncate text-[11px] text-muted-foreground">
                          {project.key}
                          {project.description ? ` · ${project.description}` : ""}
                        </span>
                      </span>
                    </div>
                    <span>
                      <Badge variant="secondary">
                        {PROJECT_STATUS_LABELS[project.status] ?? project.status}
                      </Badge>
                    </span>
                    <span className="text-xs text-body">{project.priority}</span>
                    <span className="truncate font-mono text-[11px] text-muted-foreground">
                      {project.slug ?? "—"}
                    </span>
                    <span className="text-[11px] tabular-nums text-muted-foreground">
                      {formatDateTime(project.updated_at ?? project.last_activity_at)}
                    </span>
                    <ArrowRightIcon className="hidden size-3.5 text-muted-foreground md:block" aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
