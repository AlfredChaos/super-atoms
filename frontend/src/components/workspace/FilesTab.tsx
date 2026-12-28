import { lazy, Suspense, useMemo, useState } from "react";
import {
  CodeIcon,
  FileCodeIcon,
  GitCompareIcon,
} from "lucide-react";
import { cn } from "cn";

import { FileTree } from "@/components/ai-elements/file-tree";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { describeBuildError, describeWorkspaceError, formatUnknownValue } from "@/lib/workspace-errors";
import {
  buildDiffViewModel,
  buildFileTree,
  defaultDiffAgainst,
  defaultFileForVersion,
  diffAgainstOptions,
} from "@/lib/files";
import { formatDuration, VERDICT_LABELS, VERSION_STATUS_LABELS } from "@/lib/format";
import { useProject, useVersion, useVersions } from "@/lib/queries";
import { useVersionDiff, useVersionFile, useVersionFiles } from "@/lib/workspace-queries";
import type { VersionDetail, VersionSummary } from "@/lib/types";
// CodeMirror 6 and @codemirror/merge are heavy; keep them out of the FilesTab
// shell chunk and load each viewer only when its mode is actually opened.
const CodeViewer = lazy(() =>
  import("./files/CodeViewer").then((module) => ({ default: module.CodeViewer })),
);
const DiffPanel = lazy(() =>
  import("./files/DiffPanel").then((module) => ({ default: module.DiffPanel })),
);

export interface FilesTabProps {
  projectId: string;
}

type FilesMode = "code" | "diff";

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const BUILD_STATUS_LABELS: Record<string, string> = {
  passed: "构建通过",
  failed: "构建失败",
  running: "构建中",
  pending: "等待构建",
};

/**
 * Files tab (ADR-0013, docs/api/05): version selector, read-only file tree +
 * CodeMirror 6 viewer (tabs, breadcrumb, language), v1→v2 diff via
 * @codemirror/merge, and build/eval/entry-route status. Draft versions are
 * readable but clearly marked as not previewable/publishable.
 */
export default function FilesTab({ projectId }: FilesTabProps) {
  const projectQuery = useProject(projectId);
  const versionsQuery = useVersions(projectId);
  const versions = useMemo(() => versionsQuery.data ?? [], [versionsQuery.data]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);

  const fallbackId = useMemo(() => {
    const headId = projectQuery.data?.head_version_id ?? null;
    if (headId && versions.some((version) => version.id === headId)) return headId;
    return versions[0]?.id ?? null;
  }, [projectQuery.data?.head_version_id, versions]);

  const selectedId =
    selectedVersionId && versions.some((version) => version.id === selectedVersionId)
      ? selectedVersionId
      : fallbackId;
  const selectedVersion = versions.find((version) => version.id === selectedId) ?? null;

  if (versionsQuery.isLoading) {
    return <LoadingState label="正在加载版本列表…" className="min-h-60" />;
  }

  return (
    <div className="flex min-w-0 flex-col gap-3" data-testid="files-tab">
      <section className="rounded-xl border border-border bg-card p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="files-version-select" className="text-[13px] font-semibold">
            版本文件
          </label>
          {selectedVersion && (
            <Badge
              variant={selectedVersion.status === "verified" ? "secondary" : "outline"}
              data-testid="files-version-status"
            >
              {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
            </Badge>
          )}
        </div>
        {versionsQuery.error ? (
          <div className="mt-2">
            <ErrorState
              title="版本列表加载失败"
              message={describeWorkspaceError(versionsQuery.error)}
              onRetry={() => void versionsQuery.refetch()}
            />
          </div>
        ) : versions.length === 0 ? (
          <div className="mt-2">
            <EmptyState
              title="暂无版本文件"
              description="在聊天中生成版本并通过 Pip 验收后，文件树、diff 与构建状态会显示在这里。"
            />
          </div>
        ) : (
          <>
            <select
              id="files-version-select"
              data-testid="files-version-selector"
              aria-label="选择版本"
              value={selectedId ?? ""}
              onChange={(event) => setSelectedVersionId(event.target.value)}
              className="mt-2 h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
            >
              {versions.map((version) => (
                <option key={version.id} value={version.id}>
                  V{version.number} · {VERSION_STATUS_LABELS[version.status] ?? version.status}
                  {version.branch ? ` · ${version.branch}` : ""}
                  {version.summary ? ` · ${version.summary}` : ""}
                </option>
              ))}
            </select>
            {selectedVersion && selectedVersion.status !== "verified" && (
              <p
                data-testid="files-unverified-note"
                className="mt-2 rounded-lg bg-warning-soft px-2.5 py-2 text-[11px] leading-relaxed text-warning"
              >
                V{selectedVersion.number} 当前为「
                {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
                」：可以查看文件与 diff，但只有已验证版本可以预览或发布。
              </p>
            )}
          </>
        )}
      </section>

      {selectedVersion && selectedId && (
        <FilesContent
          key={selectedId}
          version={selectedVersion}
          versionId={selectedId}
          versions={versions}
        />
      )}
    </div>
  );
}

function BuildEvalSummary({ detail }: { detail: VersionDetail }) {
  const build = detail.build ?? null;
  const evalDetail = detail.eval_detail ?? null;
  const checks = evalDetail?.checks ?? [];
  const failedChecks = checks.filter(
    (check) => (check.result ?? check.status ?? check.verdict) === "fail",
  );
  const pages = detail.pages ?? [];
  const buildError = describeBuildError(build?.error);
  const buildStatus = build?.status ?? "unknown";
  const buildTone =
    buildStatus === "passed"
      ? "bg-success-soft text-success"
      : buildStatus === "failed"
        ? "bg-destructive/10 text-destructive"
        : "bg-secondary text-muted-foreground";
  const verdict = evalDetail?.verdict ?? null;

  return (
    <section
      className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3"
      data-testid="files-build-eval"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-[13px] font-semibold">构建与验收</h2>
        <span
          data-testid="build-status"
          className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", buildTone)}
        >
          {BUILD_STATUS_LABELS[buildStatus] ?? buildStatus}
        </span>
        {build?.duration_ms !== undefined && build?.duration_ms !== null && (
          <span className="text-[11px] text-muted-foreground">
            {formatDuration(build.duration_ms)}
          </span>
        )}
        {verdict && (
          <span
            data-testid="eval-verdict"
            className={cn(
              "rounded-full px-2 py-0.5 text-[11px] font-medium",
              verdict === "pass"
                ? "bg-success-soft text-success"
                : verdict === "fail"
                  ? "bg-destructive/10 text-destructive"
                  : "bg-warning-soft text-warning",
            )}
          >
            验收：{VERDICT_LABELS[verdict] ?? verdict}
          </span>
        )}
        {detail.eval_score && (
          <span className="text-[11px] text-muted-foreground">自检 {detail.eval_score}</span>
        )}
        <span className="ml-auto text-[11px] text-muted-foreground">
          {detail.file_count ?? 0} 个文件 · {formatBytes(detail.total_bytes ?? 0)}
        </span>
      </div>

      {buildError && (
        <p
          role="alert"
          data-testid="build-error"
          className="rounded-lg bg-destructive/8 px-2.5 py-2 text-[11px] text-destructive"
        >
          构建错误：{buildError}
        </p>
      )}

      {checks.length > 0 && (
        <ul className="flex flex-col gap-1 text-[11px]">
          {checks.slice(0, 4).map((check, index) => {
            const result = check.result ?? check.status ?? check.verdict ?? "uncertain";
            const evidenceText = Array.isArray(check.evidence)
              ? check.evidence
                  .map((item) => formatUnknownValue(item) ?? "")
                  .filter(Boolean)
                  .join("；")
              : formatUnknownValue(check.evidence);
            return (
              <li key={`${check.item ?? check.name ?? index}`} className="flex items-start gap-1.5">
                <span
                  className={cn(
                    "mt-0.5 rounded-full px-1.5 py-0.5 text-[10px] font-medium",
                    result === "pass"
                      ? "bg-success-soft text-success"
                      : result === "fail"
                        ? "bg-destructive/10 text-destructive"
                        : "bg-warning-soft text-warning",
                  )}
                >
                  {VERDICT_LABELS[result] ?? result}
                </span>
                <span className="min-w-0 flex-1 text-body">
                  {check.item ?? check.name ?? check.label ?? "验收项"}
                  {evidenceText && (
                    <span className="block text-[10px] text-muted-foreground">{evidenceText}</span>
                  )}
                </span>
              </li>
            );
          })}
          {failedChecks.length === 0 && checks.length > 4 && (
            <li className="text-[10px] text-muted-foreground">还有 {checks.length - 4} 项验收记录…</li>
          )}
        </ul>
      )}

      <div
        className="rounded-lg border border-dashed border-border bg-background px-2.5 py-2 text-[11px] leading-relaxed text-body"
        data-testid="entry-route-hint"
      >
        <span className="font-medium text-foreground">入口路由提示：</span>
        入口文件{" "}
        <span className="font-mono">{detail.entry_file ?? "index.html"}</span>；页面{" "}
        {pages.length > 0
          ? pages.map((page) => `${page.path}${page.title ? `（${page.title}）` : ""}`).join(" · ")
          : "/"}
        。发布时入口路由必须是这些页面之一，否则服务端返回{" "}
        <span className="font-mono">entry_route_not_found</span>；预览/发布只对已验证版本开放。
      </div>
    </section>
  );
}

function FilesContent({
  version,
  versionId,
  versions,
}: {
  version: VersionSummary;
  versionId: string;
  versions: VersionSummary[];
}) {
  const detailQuery = useVersion(versionId);
  const filesQuery = useVersionFiles(versionId);
  const detail = detailQuery.data ?? null;
  const items = useMemo(() => filesQuery.data?.items ?? [], [filesQuery.data?.items]);
  const tree = useMemo(() => buildFileTree(items), [items]);
  const defaultPath = useMemo(
    () => defaultFileForVersion(items, detail?.entry_file ?? version.entry_file),
    [items, detail?.entry_file, version.entry_file],
  );

  const [mode, setMode] = useState<FilesMode>("code");
  const [openTabsState, setOpenTabsState] = useState<string[]>([]);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [autoOpenDismissed, setAutoOpenDismissed] = useState(false);
  const [againstOverride, setAgainstOverride] = useState<string | null>(null);

  const openTabs = useMemo(() => {
    if (openTabsState.length > 0) return openTabsState;
    if (!autoOpenDismissed && defaultPath) return [defaultPath];
    return [];
  }, [openTabsState, autoOpenDismissed, defaultPath]);
  const candidateActive = activePath ?? (!autoOpenDismissed ? defaultPath : null);
  const effectiveActivePath =
    candidateActive && items.some((item) => item.path === candidateActive)
      ? candidateActive
      : null;

  const contentQuery = useVersionFile(
    versionId,
    effectiveActivePath,
    mode === "code" && Boolean(effectiveActivePath),
  );

  const againstOptions = useMemo(
    () => diffAgainstOptions(versions, version),
    [versions, version],
  );
  const defaultAgainst = useMemo(
    () => defaultDiffAgainst(version, versions),
    [version, versions],
  );
  const effectiveAgainst =
    againstOverride !== null && againstOptions.some((option) => option.value === againstOverride)
      ? againstOverride
      : defaultAgainst;

  const diffQuery = useVersionDiff(
    versionId,
    effectiveAgainst || null,
    mode === "diff",
  );
  const diffViewModel = useMemo(
    () => buildDiffViewModel(diffQuery.data),
    [diffQuery.data],
  );
  const againstVersion = versions.find((item) => item.id === effectiveAgainst) ?? null;

  function openFile(path: string) {
    setOpenTabsState(openTabs.includes(path) ? openTabs : [...openTabs, path]);
    setActivePath(path);
  }

  function closeTab(path: string) {
    const index = openTabs.indexOf(path);
    const next = openTabs.filter((item) => item !== path);
    setOpenTabsState(next);
    if (effectiveActivePath === path) {
      if (next.length === 0) {
        setAutoOpenDismissed(true);
        setActivePath(null);
      } else {
        setActivePath(next[Math.min(Math.max(index, 0), next.length - 1)] ?? null);
      }
    }
  }

  return (
    <>
      <section className="rounded-xl border border-border bg-card p-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <div
            role="tablist"
            aria-label="文件视图"
            className="inline-flex rounded-lg border border-border bg-background p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === "code"}
              data-testid="files-mode-code"
              className={cn(
                "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] transition-colors",
                mode === "code"
                  ? "bg-card font-medium text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
              onClick={() => setMode("code")}
            >
              <FileCodeIcon className="size-3" aria-hidden="true" />
              代码
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "diff"}
              data-testid="files-mode-diff"
              className={cn(
                "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] transition-colors",
                mode === "diff"
                  ? "bg-card font-medium text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
              onClick={() => setMode("diff")}
            >
              <GitCompareIcon className="size-3" aria-hidden="true" />
              Diff
            </button>
          </div>

          {mode === "diff" && (
            <label className="ml-auto flex min-w-0 items-center gap-1.5 text-[11px] text-muted-foreground">
              <span>对比基线</span>
              <select
                data-testid="diff-against-select"
                aria-label="对比基线版本"
                value={effectiveAgainst}
                onChange={(event) => setAgainstOverride(event.target.value)}
                className="h-7 min-w-0 rounded-lg border border-input bg-background px-1.5 text-xs text-foreground outline-none focus-visible:border-ring"
              >
                {againstOptions.map((option) => (
                  <option key={option.value || "empty"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          )}

          {mode === "code" && filesQuery.data && (
            <span className="ml-auto text-[11px] text-muted-foreground" data-testid="files-stats">
              {filesQuery.data.file_count} 个文件 · {formatBytes(filesQuery.data.total_bytes)}
            </span>
          )}
        </div>
      </section>

      {detailQuery.error ? (
        <ErrorState
          title="版本详情加载失败"
          message={describeWorkspaceError(detailQuery.error)}
          onRetry={() => void detailQuery.refetch()}
        />
      ) : detail ? (
        <BuildEvalSummary detail={{ ...detail, ...version }} />
      ) : detailQuery.isLoading ? (
        <LoadingState label="正在加载版本详情…" className="min-h-24" />
      ) : null}

      {filesQuery.isLoading ? (
        <LoadingState label="正在加载版本文件树…" className="min-h-52" />
      ) : filesQuery.error ? (
        <ErrorState
          title="版本文件加载失败"
          message={describeWorkspaceError(filesQuery.error)}
          onRetry={() => void filesQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="该版本没有文本源码文件"
          description="版本文件树只包含文本源文件；构建产物在 artifacts 中，不通过文件 API 读取。"
        />
      ) : mode === "diff" ? (
        <Suspense fallback={<LoadingState label="正在加载差异视图…" className="min-h-[220px]" />}>
          <DiffPanel
            key={`${versionId}:${effectiveAgainst}`}
            versionId={versionId}
            selectedNumber={version.number}
            againstVersionId={effectiveAgainst}
            againstNumber={againstVersion?.number ?? null}
            viewModel={diffViewModel}
            loading={diffQuery.isLoading}
            error={diffQuery.error ? describeWorkspaceError(diffQuery.error) : null}
            onRetry={() => void diffQuery.refetch()}
          />
        </Suspense>
      ) : (
        <div className="flex min-h-[360px] gap-2.5" data-testid="files-code-layout">
          <aside className="flex w-44 shrink-0 flex-col overflow-hidden rounded-xl border border-border bg-card">
            <div className="flex items-center gap-1 border-b border-border px-2 py-1.5 text-[11px] font-medium text-muted-foreground">
              <CodeIcon className="size-3" aria-hidden="true" />
              文件树（只读）
            </div>
            <div className="scrollbar-thin max-h-[420px] overflow-auto p-1.5">
              <FileTree
                nodes={tree}
                selectedPath={effectiveActivePath ?? ""}
                onSelect={openFile}
              />
            </div>
          </aside>
          <Suspense fallback={<LoadingState label="正在加载代码视图…" className="min-h-[220px] flex-1" />}>
            <CodeViewer
              openTabs={openTabs}
              activePath={effectiveActivePath}
              onSelectTab={setActivePath}
              onCloseTab={closeTab}
              content={contentQuery.data?.content ?? null}
              loading={contentQuery.isLoading}
              error={contentQuery.error ? describeWorkspaceError(contentQuery.error) : null}
              onRetry={() => void contentQuery.refetch()}
            />
          </Suspense>
        </div>
      )}
    </>
  );
}
