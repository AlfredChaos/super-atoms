import { useState, type SubmitEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRightIcon, FolderKanbanIcon, PlusIcon, StarIcon } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { formatDateTime, PROJECT_STATUS_LABELS } from "@/lib/format";
import {
  PROJECT_PRIORITY_VALUES,
  emptyProjectForm,
  validateProjectForm,
  type FormErrors,
  type ProjectFormState,
} from "@/lib/issue-forms";
import { useCreateProject, useProjects, useSetDefaultProject } from "@/lib/queries";

/** `/projects` list backed by GET /api/projects + POST /api/projects + set-default. */
export default function ProjectsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const projectsQuery = useProjects();
  const createProject = useCreateProject();
  const setDefaultProject = useSetDefaultProject();
  const [showForm, setShowForm] = useState(searchParams.get("new") === "1");
  const [form, setForm] = useState<ProjectFormState>(emptyProjectForm);
  const [errors, setErrors] = useState<FormErrors>({});
  const [error, setError] = useState<unknown>(null);

  const projects = projectsQuery.data ?? [];

  function patchForm(patch: Partial<ProjectFormState>) {
    setForm((previous) => ({ ...previous, ...patch }));
  }

  function toggleForm(next: boolean) {
    setShowForm(next);
    setError(null);
    setErrors({});
    if (next) setForm(emptyProjectForm());
    const params = new URLSearchParams(searchParams);
    if (next) params.set("new", "1");
    else params.delete("new");
    setSearchParams(params, { replace: true });
  }

  async function handleCreate(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createProject.isPending) return;
    const result = validateProjectForm(form);
    if (!result.ok) {
      setErrors(result.errors);
      setError(null);
      return;
    }
    setErrors({});
    setError(null);
    try {
      const project = await createProject.mutateAsync({
        ...result.data,
        idempotencyKey: newIdempotencyKey(),
      });
      navigate(`/projects/${project.id}`);
    } catch (cause) {
      setError(cause);
    }
  }

  function handleSetDefault(projectId: string) {
    setDefaultProject.mutate({ projectId });
  }

  return (
    <div data-testid="projects-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1100px] px-4 py-6 sm:px-6 sm:py-8">
        <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">项目</h1>
            <p className="mt-1 text-sm text-body">名称 / 描述 / 标签 / 状态 / 优先级 / Issue 进度 / 更新时间</p>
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
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] text-muted-foreground" htmlFor="project-name">
                  项目名称（可选）
                </label>
                <Input
                  id="project-name"
                  aria-label="项目名称"
                  value={form.name}
                  onChange={(event) => patchForm({ name: event.target.value })}
                  disabled={createProject.isPending}
                  placeholder="未命名项目"
                  className="mt-1"
                />
                {errors.name && <p className="mt-1 text-[11px] text-destructive">{errors.name}</p>}
              </div>
              <div>
                <label className="block text-[11px] text-muted-foreground" htmlFor="project-description">
                  简介（可选）
                </label>
                <Input
                  id="project-description"
                  aria-label="项目简介"
                  value={form.description}
                  onChange={(event) => patchForm({ description: event.target.value })}
                  disabled={createProject.isPending}
                  placeholder="新品展示与预订"
                  className="mt-1"
                />
                {errors.description && (
                  <p className="mt-1 text-[11px] text-destructive">{errors.description}</p>
                )}
              </div>
              <div>
                <label className="block text-[11px] text-muted-foreground" htmlFor="project-priority">
                  优先级
                </label>
                <select
                  id="project-priority"
                  aria-label="项目优先级"
                  value={form.priority}
                  onChange={(event) => patchForm({ priority: event.target.value })}
                  disabled={createProject.isPending}
                  className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
                >
                  {PROJECT_PRIORITY_VALUES.map((priority) => (
                    <option key={priority} value={priority}>
                      {priority}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-muted-foreground" htmlFor="project-tags">
                  标签（逗号分隔）
                </label>
                <Input
                  id="project-tags"
                  aria-label="项目标签"
                  value={form.tagsText}
                  onChange={(event) => patchForm({ tagsText: event.target.value })}
                  disabled={createProject.isPending}
                  placeholder="烘焙，官网"
                  className="mt-1"
                />
                {errors.tags && <p className="mt-1 text-[11px] text-destructive">{errors.tags}</p>}
              </div>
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

        {setDefaultProject.error != null && (
          <p role="alert" className="mb-3 rounded-lg bg-destructive/8 px-3 py-2 text-xs text-destructive">
            设为默认失败：{describeError(setDefaultProject.error)}
          </p>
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
            <div className="hidden grid-cols-[minmax(0,2.5fr)_88px_64px_150px_120px_auto] items-center gap-3 border-b border-border bg-background/60 px-4 py-2.5 text-[11px] text-muted-foreground lg:grid">
              <span>项目</span>
              <span>状态</span>
              <span>优先级</span>
              <span>Issue 进度</span>
              <span>更新时间</span>
              <span className="text-right">操作</span>
            </div>
            <ul className="divide-y divide-border">
              {projects.map((project) => {
                const progress = project.issue_progress ?? {
                  total: 0,
                  done: 0,
                  todo: 0,
                  in_progress: 0,
                  in_review: 0,
                };
                const percentage =
                  progress.total > 0
                    ? Math.round((progress.done / progress.total) * 100)
                    : 0;
                const settingDefault =
                  setDefaultProject.isPending &&
                  setDefaultProject.variables?.projectId === project.id;
                return (
                  <li
                    key={project.id}
                    data-testid={`project-row-${project.id}`}
                    className="grid grid-cols-1 items-center gap-2 px-4 py-3 transition-colors hover:bg-muted/40 lg:grid-cols-[minmax(0,2.5fr)_88px_64px_150px_120px_auto] lg:gap-3"
                  >
                    <div className="flex min-w-0 items-start gap-2.5">
                      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-secondary text-muted-foreground">
                        <FolderKanbanIcon className="size-4" aria-hidden="true" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <Link
                            to={`/projects/${project.id}`}
                            className="truncate text-sm font-medium text-foreground hover:underline hover:underline-offset-2"
                          >
                            {project.name || "未命名项目"}
                          </Link>
                          {project.is_default && <Badge variant="secondary">默认</Badge>}
                        </span>
                        <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
                          {project.key}
                          {project.description ? ` · ${project.description}` : ""}
                        </span>
                        {project.tags && project.tags.length > 0 && (
                          <span className="mt-1 flex flex-wrap gap-1">
                            {project.tags.map((tag) => (
                              <span
                                key={tag}
                                className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] text-secondary-foreground"
                              >
                                {tag}
                              </span>
                            ))}
                          </span>
                        )}
                      </span>
                    </div>
                    <span>
                      <Badge variant="secondary">
                        {PROJECT_STATUS_LABELS[project.status] ?? project.status}
                      </Badge>
                    </span>
                    <span className="text-xs text-body">{project.priority}</span>
                    <div className="min-w-0">
                      <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                        <span className="font-mono text-foreground">
                          {progress.done}/{progress.total}
                        </span>
                        <span>{percentage}%</span>
                      </div>
                      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-secondary">
                        <div
                          className="h-full rounded-full bg-primary"
                          style={{ width: `${percentage}%` }}
                        />
                      </div>
                    </div>
                    <span className="text-[11px] tabular-nums text-muted-foreground">
                      {formatDateTime(project.updated_at ?? project.last_activity_at)}
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5 lg:justify-end">
                      <Button size="xs" variant="outline" asChild>
                        <Link to={`/projects/${project.id}/issues`}>Issues</Link>
                      </Button>
                      <Button size="xs" variant="ghost" asChild>
                        <Link to={`/projects/${project.id}`}>
                          工作台
                          <ArrowRightIcon className="size-3" aria-hidden="true" />
                        </Link>
                      </Button>
                      {!project.is_default && (
                        <Button
                          size="xs"
                          variant="ghost"
                          aria-label={`设 ${project.name || "未命名项目"} 为默认项目`}
                          onClick={() => handleSetDefault(project.id)}
                          disabled={settingDefault}
                        >
                          <StarIcon className="size-3" aria-hidden="true" />
                          {settingDefault ? "设置中…" : "设为默认"}
                        </Button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
