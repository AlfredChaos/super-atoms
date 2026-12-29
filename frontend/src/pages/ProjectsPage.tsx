import { useState, type SubmitEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FolderKanbanIcon, PlusIcon, StarIcon } from "lucide-react";
import { cn } from "cn";

import {
  ProjectOwnerBadge,
  ProjectPriorityTag,
  ProjectStatusPill,
} from "@/components/project/ProjectBadges";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { formatRelativeTime, projectOwnerName } from "@/lib/format";
import {
  PROJECT_PRIORITY_VALUES,
  emptyProjectForm,
  validateProjectForm,
  type FormErrors,
  type ProjectFormState,
} from "@/lib/issue-forms";
import { useCreateProject, useProjects, useSetDefaultProject } from "@/lib/queries";

const PROJ_GRID =
  "lg:grid-cols-[minmax(0,1fr)_78px_86px_104px_96px_116px] lg:gap-3";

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
      <div className="mx-auto w-full max-w-[1120px] px-4 pt-6 pb-16 sm:px-8 lg:px-10 lg:pt-8 lg:pb-12">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <div className="font-mono text-[10px] font-medium tracking-[0.14em] text-primary uppercase">
              PROJECTS
            </div>
            <h1 className="mt-1.5 text-[27px] leading-[1.15] font-extrabold tracking-[-0.022em] text-foreground">
              项目
            </h1>
            <p className="mt-1.5 max-w-[64ch] text-[13px] leading-[1.65] text-body">
              所有产品项目：状态、优先级、负责人、时间与 Issue 进度。点进任意项目查看 Issues 看板与依赖图。
            </p>
          </div>
          <button
            type="button"
            onClick={() => toggleForm(!showForm)}
            aria-expanded={showForm}
            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full bg-[#2A2320] px-3.5 text-xs font-semibold text-[#FFF8F2] outline-none transition-[filter] hover:brightness-110 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            <PlusIcon className="size-3.5" aria-hidden="true" />
            {showForm ? "收起新建" : "新建项目"}
          </button>
        </div>

        {showForm && (
          <form
            onSubmit={handleCreate}
            data-testid="projects-create-form"
            className="mb-4 rounded-[16px] border border-[#EDE4DA] bg-white p-4 shadow-[0_4px_14px_rgba(104,62,38,0.035)]"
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
                <Select
                  id="project-priority"
                  aria-label="项目优先级"
                  className="mt-1 text-xs"
                  value={form.priority}
                  onChange={(value) => patchForm({ priority: value })}
                  disabled={createProject.isPending}
                >
                  {PROJECT_PRIORITY_VALUES.map((priority) => (
                    <option key={priority} value={priority}>
                      {priority}
                    </option>
                  ))}
                </Select>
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

        {projectsQuery.isLoading && (
          <ListSkeleton rows={3} label="正在加载项目…" className="min-h-60" />
        )}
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
            description="新建一个项目，或在首页输入需求，Milo 会判断是新建项目还是在已有项目里继续。"
            action={
              <Button size="sm" onClick={() => toggleForm(true)}>
                新建项目
              </Button>
            }
          />
        )}

        {projects.length > 0 && (
          <div>
            <div
              data-testid="projects-table-header"
              className={cn(
                "hidden px-4 pb-2 font-mono text-[9.5px] tracking-[0.08em] text-muted-foreground uppercase lg:grid lg:items-center",
                PROJ_GRID,
              )}
            >
              <span>项目</span>
              <span>状态</span>
              <span>优先级</span>
              <span>负责人</span>
              <span>时间</span>
              <span>ISSUES</span>
            </div>
            <ul data-testid="projects-list" className="flex flex-col gap-2">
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
                const name = project.name || "未命名项目";
                const ownerName = projectOwnerName(project);
                return (
                  <li
                    key={project.id}
                    data-testid={`project-row-${project.id}`}
                    onClick={(event) => {
                      if ((event.target as HTMLElement).closest("a,button")) return;
                      navigate(`/projects/${project.id}`);
                    }}
                    className={cn(
                      "group relative grid cursor-pointer grid-cols-1 gap-3 rounded-[16px] border border-[#EDE4DA] bg-white px-4 py-[13px] shadow-[0_4px_14px_rgba(104,62,38,0.035)] transition-[transform,box-shadow,border-color] duration-150 hover:-translate-y-px hover:border-[#E2D0BE] hover:shadow-[0_10px_24px_rgba(104,62,38,0.08)] lg:items-center",
                      PROJ_GRID,
                    )}
                  >
                    <div className="min-w-0 pr-8 lg:pr-0">
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        <Link
                          to={`/projects/${project.id}`}
                          onClick={(event) => event.stopPropagation()}
                          className="truncate font-display text-[14.5px] leading-tight font-bold tracking-[-0.01em] text-foreground outline-none hover:underline hover:underline-offset-2 focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {name}
                        </Link>
                        {project.is_default && (
                          <span className="rounded-[5px] bg-[#E7F3EC] px-1.5 py-px text-[9px] font-medium text-[#2A6E52]">
                            默认
                          </span>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-1 text-[11.5px] leading-[1.5] text-body">
                        {project.description?.trim() || "暂无项目描述"}
                      </p>
                      {project.tags && project.tags.length > 0 && (
                        <span className="mt-1.5 flex flex-wrap gap-1">
                          {project.tags.map((tag) => (
                            <span
                              key={tag}
                              className="rounded-[5px] bg-[#2A2320]/[0.05] px-1.5 py-px text-[9.5px] text-muted-foreground"
                            >
                              {tag}
                            </span>
                          ))}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 lg:contents">
                      <div>
                        <ProjectStatusPill status={project.status} />
                      </div>
                      <div>
                        <ProjectPriorityTag priority={project.priority} />
                      </div>
                      <div className="min-w-0">
                        <ProjectOwnerBadge name={ownerName} className="text-[11.5px]" />
                      </div>
                      <div
                        data-testid={`project-updated-${project.id}`}
                        className="font-mono text-[10px] whitespace-nowrap text-muted-foreground tabular-nums"
                      >
                        {formatRelativeTime(project.updated_at ?? project.last_activity_at)}
                      </div>
                      <div className="min-w-0 lg:pr-8">
                        <span className="font-mono text-[9.5px] whitespace-nowrap text-muted-foreground">
                          {progress.done}/{progress.total} 完成
                        </span>
                        <div
                          role="progressbar"
                          aria-label={`${name} Issue 完成进度`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={percentage}
                          className="mt-1 h-1 w-full overflow-hidden rounded-full bg-[#2A2320]/[0.08]"
                        >
                          <div
                            className="h-full rounded-full bg-[#2A6E52]"
                            style={{ width: `${percentage}%` }}
                          />
                        </div>
                      </div>
                    </div>

                    {!project.is_default && (
                      <button
                        type="button"
                        aria-label={`设 ${name} 为默认项目`}
                        title="设为默认项目"
                        disabled={settingDefault}
                        onClick={(event) => {
                          event.stopPropagation();
                          handleSetDefault(project.id);
                        }}
                        className={cn(
                          "absolute top-3.5 right-3 flex size-6 items-center justify-center rounded-full text-muted-foreground outline-none transition-opacity hover:bg-secondary hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 lg:top-1/2 lg:right-2 lg:-translate-y-1/2 lg:opacity-0 lg:group-hover:opacity-100",
                        )}
                      >
                        <StarIcon
                          className={cn("size-3.5", settingDefault && "animate-pulse")}
                          aria-hidden="true"
                        />
                      </button>
                    )}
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
