import { useMemo, useState } from "react";
import { FileTextIcon, SparklesIcon, Trash2Icon } from "lucide-react";

import { ErrorBanner, ErrorNote, InfoBanner, SuccessBanner } from "@/components/config/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  useInstalledSkills,
  useOwnerSkillFile,
  useProjectAgents,
  useUninstallSkill,
} from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { formatBytes, formatDateTime, shortHash } from "@/lib/format";
import { useSession } from "@/lib/queries";
import type { OwnerSkill } from "@/lib/types";

function sourceBadgeLabel(skill: OwnerSkill): string {
  if (skill.source_type === "builtin" || skill.source?.type === "builtin") return "内置";
  if (skill.source_type === "official") return "官方";
  if (skill.source_type === "community") return "社区";
  return skill.source_type ?? "技能";
}

function sourceUrl(skill: OwnerSkill): string | null {
  const repo = skill.source?.repo_url;
  if (!repo) return null;
  const base = repo.replace(/\.git$/, "").replace(/\/$/, "");
  const path = skill.source?.path;
  if (!path) return base;
  const ref = encodeURIComponent(skill.source?.ref || "main");
  return `${base}/tree/${ref}/${path
    .split("/")
    .filter(Boolean)
    .map(encodeURIComponent)
    .join("/")}`;
}

export function SkillLibraryPanel({ onOpenMarket }: { onOpenMarket?: () => void }) {
  const session = useSession();
  const projectId = session.data?.default_project_id;
  const installedQuery = useInstalledSkills();
  const agentsQuery = useProjectAgents(projectId);
  const uninstall = useUninstallSkill();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filePath, setFilePath] = useState<string | null>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [uninstallingId, setUninstallingId] = useState<string | null>(null);
  const [uninstallError, setUninstallError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const skills = useMemo(() => installedQuery.data ?? [], [installedQuery.data]);
  const agents = agentsQuery.data ?? [];
  const skillById = useMemo(() => new Map(skills.map((skill) => [skill.id, skill])), [skills]);
  const selected = (selectedId ? skillById.get(selectedId) : undefined) ?? skills[0] ?? null;

  const fileQuery = useOwnerSkillFile(selected?.id ?? null, filePath);

  const boundAgentsFor = (skillId: string) => agents.filter((agent) => agent.skills.some((skill) => skill.owner_skill_id === skillId));
  const agentName = (agentId: string) => agents.find((agent) => agent.id === agentId)?.name ?? agentId;

  async function handleUninstall(skill: OwnerSkill) {
    setUninstallError(null);
    setNotice(null);
    setUninstallingId(skill.id);
    try {
      const result = await uninstall.mutateAsync(skill.id);
      const names = result.affected_agents.map(agentName);
      const suffix =
        names.length > 0
          ? `受影响智能体（已解绑）：${names.join("、")}。`
          : "没有智能体绑定该技能。";
      setNotice(`已卸载「${skill.name}」。${suffix}运行中的任务不受影响，下次运行生效。`);
      setConfirmingId(null);
      if (selectedId === skill.id) {
        const next = skills.find((item) => item.id !== skill.id);
        setSelectedId(next?.id ?? null);
        setFilePath(null);
      }
    } catch (cause) {
      setUninstallError(cause);
    } finally {
      setUninstallingId(null);
    }
  }

  if (installedQuery.isLoading) {
    return <LoadingState label="正在加载我的技能库…" />;
  }
  if (installedQuery.error) {
    return (
      <ErrorState
        title="无法加载我的技能库"
        message={describeError(installedQuery.error)}
        onRetry={() => void installedQuery.refetch()}
      />
    );
  }
  if (skills.length === 0) {
    return (
      <div className="space-y-3">
        {notice && <SuccessBanner message={notice} testId="skill-uninstall-success" />}
        <EmptyState
          icon={<SparklesIcon className="size-4" />}
          title="我的技能库为空"
          description="到技能市场安装技能后，会以不可变文本快照保存在技能库；随后可在智能体配置中绑定。"
          action={
            onOpenMarket ? (
              <Button type="button" size="sm" onClick={onOpenMarket}>
                去技能市场
              </Button>
            ) : undefined
          }
        />
      </div>
    );
  }

  const selectedBoundAgents = selected ? boundAgentsFor(selected.id) : [];

  return (
    <div className="space-y-3" data-testid="skill-library-panel">
      {notice && <SuccessBanner message={notice} testId="skill-uninstall-success" />}
      {agentsQuery.error && (
        <InfoBanner tone="warning" testId="library-agents-warning">
          无法加载智能体绑定信息（{describeError(agentsQuery.error)}），卸载后的受影响智能体以服务端返回为准。
        </InfoBanner>
      )}

      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <ul className="space-y-2" aria-label="已安装技能列表">
          {skills.map((skill) => {
            const active = selected?.id === skill.id;
            const bound = boundAgentsFor(skill.id).length;
            return (
              <li key={skill.id}>
                <button
                  type="button"
                  data-testid={`installed-skill-${skill.id}`}
                  aria-pressed={active}
                  onClick={() => {
                    setSelectedId(skill.id);
                    setFilePath(null);
                    setConfirmingId(null);
                    setUninstallError(null);
                  }}
                  className={
                    active
                      ? "w-full rounded-xl border border-primary/40 bg-card p-3 text-left shadow-sm"
                      : "w-full rounded-xl border border-border bg-card p-3 text-left transition-colors hover:bg-muted/40"
                  }
                >
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="text-sm font-semibold text-foreground">{skill.name}</span>
                    <Badge variant="outline">{sourceBadgeLabel(skill)}</Badge>
                  </span>
                  <span className="mt-0.5 block font-mono text-[10px] text-muted-foreground">{skill.slug}</span>
                  <span className="mt-1 block text-[11px] text-muted-foreground">
                    {skill.file_count} 个文件 · {formatBytes(skill.total_bytes)} · 绑定 {bound} 个 Agent
                  </span>
                </button>
              </li>
            );
          })}
        </ul>

        {selected && (
          <article data-testid="skill-detail" className="space-y-4 rounded-xl border border-border bg-card p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <h2 className="text-base font-semibold tracking-tight">{selected.name}</h2>
                  <Badge variant="secondary">{sourceBadgeLabel(selected)}</Badge>
                  {selected.catalog_id && (
                    <span className="font-mono text-[10px] text-muted-foreground">{selected.catalog_id}</span>
                  )}
                </div>
                <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">{selected.slug}</p>
                <p className="mt-1 text-xs leading-relaxed text-body">{selected.description}</p>
              </div>
            </div>

            <dl className="grid gap-2 rounded-lg border border-border bg-background/60 p-3 text-xs sm:grid-cols-2">
              <div>
                <dt className="text-muted-foreground">许可（license）</dt>
                <dd className="mt-0.5">{selected.license ?? "未声明许可"}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">安装时间</dt>
                <dd className="mt-0.5">{formatDateTime(selected.installed_at)}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">文件 / 大小</dt>
                <dd className="mt-0.5">
                  {selected.file_count} 个文件 · {formatBytes(selected.total_bytes)}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">内容哈希</dt>
                <dd className="mt-0.5 font-mono" title={selected.content_sha256 ?? undefined}>
                  {shortHash(selected.content_sha256, 16)}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="text-muted-foreground">来源</dt>
                <dd className="mt-0.5 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11px]">{selected.source?.path ?? "—"}</span>
                    {selected.source?.ref && <Badge variant="outline">ref: {selected.source.ref}</Badge>}
                    {selected.source?.commit && (
                      <span className="font-mono text-[10px] text-muted-foreground" title={selected.source.commit}>
                        commit {shortHash(selected.source.commit, 16)}
                      </span>
                    )}
                  </div>
                  {sourceUrl(selected) ? (
                    <a
                      href={sourceUrl(selected) ?? "#"}
                      target="_blank"
                      rel="noopener noreferrer"
                      data-testid="skill-detail-source-link"
                      className="break-all text-[11px] text-primary underline-offset-2 hover:underline"
                    >
                      {selected.source?.repo_url}
                    </a>
                  ) : (
                    <span className="text-[11px] text-muted-foreground">内置快照（来自镜像）</span>
                  )}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="text-muted-foreground">绑定智能体</dt>
                <dd className="mt-0.5 flex flex-wrap gap-1.5">
                  {selectedBoundAgents.length === 0 ? (
                    <span className="text-muted-foreground">暂无</span>
                  ) : (
                    selectedBoundAgents.map((agent) => (
                      <Badge key={agent.id} variant="secondary">
                        {agent.name}
                      </Badge>
                    ))
                  )}
                </dd>
              </div>
            </dl>

            <section className="space-y-2">
              <h3 className="text-xs font-medium text-foreground">快照文件（{selected.files.length}）</h3>
              {selected.files.length === 0 ? (
                <p className="text-xs text-muted-foreground">该技能快照没有文件记录。</p>
              ) : (
                <ul className="space-y-1">
                  {selected.files.map((file) => {
                    const active = filePath === file.path;
                    return (
                      <li key={file.path}>
                        <button
                          type="button"
                          data-testid={`skill-file-${file.path}`}
                          aria-pressed={active}
                          onClick={() => {
                            setFilePath(file.path);
                            setUninstallError(null);
                          }}
                          className={
                            active
                              ? "flex w-full items-center justify-between gap-2 rounded-lg border border-primary/40 bg-secondary/60 px-2.5 py-1.5 text-left text-xs"
                              : "flex w-full items-center justify-between gap-2 rounded-lg border border-border px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted/50"
                          }
                        >
                          <span className="flex min-w-0 items-center gap-1.5">
                            <FileTextIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                            <span className="truncate font-mono text-[11px]">{file.path}</span>
                          </span>
                          <span className="shrink-0 text-[10px] text-muted-foreground">
                            {formatBytes(file.bytes)}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {filePath && (
              <section className="space-y-2" data-testid="skill-file-viewer">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-mono text-xs text-foreground">{filePath}</h3>
                  {fileQuery.data && (
                    <span className="text-[10px] text-muted-foreground">
                      {formatBytes(fileQuery.data.bytes)} · sha256 {shortHash(fileQuery.data.sha256, 12)}
                    </span>
                  )}
                </div>
                {fileQuery.isLoading ? (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Spinner className="size-3.5" />
                    正在加载文件内容…
                  </div>
                ) : fileQuery.error ? (
                  <ErrorNote message={`读取文件失败：${describeError(fileQuery.error)}`} testId="skill-file-error" />
                ) : (
                  <pre
                    data-testid="skill-file-content"
                    className="scrollbar-thin max-h-80 overflow-auto rounded-lg border border-border bg-background p-3 font-mono text-[11px] leading-relaxed text-foreground"
                  >
                    {fileQuery.data?.content}
                  </pre>
                )}
              </section>
            )}

            <section className="space-y-2 border-t border-border pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-medium text-foreground">卸载技能</h3>
                  <p className="text-[11px] text-muted-foreground">
                    删除技能快照并级联清理所有智能体的技能绑定；运行中的任务不受影响，下次运行生效。
                  </p>
                </div>
                {confirmingId !== selected.id && (
                  <Button
                    type="button"
                    size="sm"
                    variant="destructive"
                    data-testid="uninstall-skill"
                    onClick={() => {
                      setConfirmingId(selected.id);
                      setUninstallError(null);
                    }}
                  >
                    <Trash2Icon className="size-3.5" aria-hidden="true" />
                    卸载
                  </Button>
                )}
              </div>

              {confirmingId === selected.id && (
                <div
                  data-testid="uninstall-confirm"
                  className="space-y-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs"
                >
                  <p className="font-medium text-foreground">确认卸载「{selected.name}」？</p>
                  <p className="text-body">
                    {selectedBoundAgents.length > 0 ? (
                      <>
                        将从以下 {selectedBoundAgents.length} 个智能体解绑：
                        <strong>{selectedBoundAgents.map((agent) => agent.name).join("、")}</strong>。
                      </>
                    ) : (
                      "当前没有智能体绑定该技能。"
                    )}{" "}
                    卸载后技能文件快照会被删除，内置技能可之后从市场重新安装。
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="destructive"
                      data-testid="confirm-uninstall-skill"
                      disabled={uninstallingId === selected.id && uninstall.isPending}
                      onClick={() => void handleUninstall(selected)}
                    >
                      {uninstallingId === selected.id && uninstall.isPending && <Spinner className="size-3.5" />}
                      {uninstallingId === selected.id && uninstall.isPending ? "卸载中…" : "确认卸载"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setConfirmingId(null);
                        setUninstallError(null);
                      }}
                    >
                      取消
                    </Button>
                  </div>
                </div>
              )}

              {uninstallError != null && (
                <ErrorBanner error={uninstallError} title="卸载失败" testId="skill-uninstall-error" />
              )}
            </section>
          </article>
        )}
      </div>
    </div>
  );
}
