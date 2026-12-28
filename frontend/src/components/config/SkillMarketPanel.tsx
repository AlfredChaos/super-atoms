import { useState, type SubmitEvent } from "react";
import { ExternalLinkIcon, SearchIcon, SparklesIcon } from "lucide-react";

import { ErrorBanner, SuccessBanner } from "@/components/config/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useInstallSkill, useSkillCatalog } from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { shortHash } from "@/lib/format";
import type { SkillCatalogItem } from "@/lib/types";

const CATEGORIES = [
  { value: "", label: "全部" },
  { value: "frontend", label: "前端" },
  { value: "design", label: "设计" },
  { value: "data", label: "数据" },
  { value: "research", label: "研究" },
  { value: "ops", label: "运维" },
  { value: "general", label: "通用" },
] as const;

const SOURCE_LABELS: Record<string, string> = {
  official: "官方",
  community: "社区",
  builtin: "内置",
};

function githubSourceUrl(item: SkillCatalogItem): string | null {
  if (!item.repo_url) return null;
  const base = item.repo_url.replace(/\.git$/, "").replace(/\/$/, "");
  if (!item.path) return base;
  const ref = encodeURIComponent(item.ref || "main");
  const path = item.path
    .split("/")
    .filter(Boolean)
    .map(encodeURIComponent)
    .join("/");
  return `${base}/tree/${ref}/${path}`;
}

export function SkillMarketPanel({ onOpenLibrary }: { onOpenLibrary?: () => void }) {
  const [category, setCategory] = useState("");
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [installingId, setInstallingId] = useState<string | null>(null);
  const [installError, setInstallError] = useState<{ skillId: string; error: unknown } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [installedLocally, setInstalledLocally] = useState<Record<string, true>>({});

  const catalogQuery = useSkillCatalog(category, q);
  const install = useInstallSkill();
  const items = catalogQuery.data ?? [];

  function handleSearch(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setQ(qInput.trim());
  }

  async function handleInstall(item: SkillCatalogItem) {
    setInstallError(null);
    setNotice(null);
    setInstallingId(item.id);
    try {
      const result = await install.mutateAsync(item.id);
      setInstalledLocally((previous) => ({ ...previous, [item.id]: true }));
      const skill = result.skill;
      setNotice(
        result.already_installed
          ? `「${skill.name}」此前已安装，未重复抓取（${skill.file_count} 个文件）。`
          : `已安装「${skill.name}」到技能库：${skill.file_count} 个文件，${
              skill.source?.commit ? `commit ${shortHash(skill.source.commit, 12)}` : "内置快照"
            }。`,
      );
    } catch (cause) {
      setInstallError({ skillId: item.id, error: cause });
    } finally {
      setInstallingId(null);
    }
  }

  return (
    <div className="space-y-4" data-testid="skill-market-panel">
      <div className="flex flex-wrap items-center gap-2">
        {CATEGORIES.map((option) => {
          const active = category === option.value;
          return (
            <button
              key={option.value || "all"}
              type="button"
              data-testid={`skill-category-${option.value || "all"}`}
              aria-pressed={active}
              onClick={() => setCategory(option.value)}
              className={
                active
                  ? "rounded-full bg-primary px-3 py-1 text-xs font-medium text-primary-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  : "rounded-full border border-border px-3 py-1 text-xs text-body outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
              }
            >
              {option.label}
            </button>
          );
        })}
        <form
          onSubmit={handleSearch}
          className="ml-auto flex min-w-0 flex-1 basis-full items-center gap-1.5 sm:basis-auto sm:min-w-[220px] sm:max-w-[320px]"
        >
          <Input
            aria-label="搜索技能"
            placeholder="按名称 / 描述 / slug 搜索"
            value={qInput}
            onChange={(event) => setQInput(event.target.value)}
          />
          <Button type="submit" size="sm" variant="outline">
            <SearchIcon className="size-3.5" aria-hidden="true" />
            搜索
          </Button>
        </form>
      </div>

      {notice && <SuccessBanner message={notice} testId="skill-install-success" />}

      {catalogQuery.isLoading ? (
        <LoadingState label="正在加载技能市场…" />
      ) : catalogQuery.error ? (
        <ErrorState
          title="无法加载技能市场"
          message={describeError(catalogQuery.error)}
          onRetry={() => void catalogQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<SparklesIcon className="size-4" />}
          title="没有匹配的技能"
          description="技能市场只保存 GitHub 链接与元数据；请调整分类或搜索关键词。"
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {items.map((item) => {
            const isInstalled = item.installed || Boolean(installedLocally[item.id]);
            const sourceUrl = githubSourceUrl(item);
            const isInstalling = installingId === item.id && install.isPending;
            const itemError = installError?.skillId === item.id ? installError.error : null;
            return (
              <article
                key={item.id}
                data-testid={`skill-card-${item.id}`}
                className="flex flex-col gap-2.5 rounded-xl border border-border bg-card p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="text-sm font-semibold text-foreground">{item.name}</h3>
                    <p className="font-mono text-[10px] text-muted-foreground">{item.slug}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="secondary">{SOURCE_LABELS[item.source_type] ?? item.source_type}</Badge>
                    <Badge variant="outline">{item.category}</Badge>
                    {isInstalled && (
                      <Badge variant="default" data-testid={`skill-installed-badge-${item.id}`}>
                        已安装
                      </Badge>
                    )}
                  </div>
                </div>

                <p className="text-xs leading-relaxed text-body">{item.description}</p>

                <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
                  <dt>来源路径</dt>
                  <dd className="truncate font-mono" title={`${item.repo_url ?? "内置"}${item.path ? ` · ${item.path}` : ""}`}>
                    {item.path || "—"}
                  </dd>
                  <dt>许可</dt>
                  <dd>{item.license ?? "未声明许可（安装前请自行确认）"}</dd>
                </dl>

                <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-1">
                  {sourceUrl ? (
                    <a
                      href={sourceUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      data-testid={`skill-source-${item.id}`}
                      className="inline-flex items-center gap-1 text-xs text-primary underline-offset-2 hover:underline"
                    >
                      查看 GitHub 来源
                      <ExternalLinkIcon className="size-3" aria-hidden="true" />
                    </a>
                  ) : (
                    <span className="text-[11px] text-muted-foreground">内置快照（无外部链接）</span>
                  )}

                  {isInstalled ? (
                    <div className="flex items-center gap-1.5">
                      {onOpenLibrary && (
                        <Button type="button" size="sm" variant="ghost" onClick={onOpenLibrary}>
                          查看技能库
                        </Button>
                      )}
                      <Button type="button" size="sm" variant="outline" disabled data-testid={`install-skill-${item.id}`}>
                        已安装
                      </Button>
                    </div>
                  ) : (
                    <Button
                      type="button"
                      size="sm"
                      data-testid={`install-skill-${item.id}`}
                      disabled={installingId !== null}
                      onClick={() => void handleInstall(item)}
                    >
                      {isInstalling && <Spinner className="size-3.5" />}
                      {isInstalling ? "安装中…" : "安装到技能库"}
                    </Button>
                  )}
                </div>

                {itemError != null && (
                  <ErrorBanner
                    error={itemError}
                    title="安装失败"
                    testId={`skill-install-error-${item.id}`}
                  />
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

