import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  ChevronDownIcon,
  FileCodeIcon,
  GitCompareIcon,
  XIcon,
} from "lucide-react";
import { cn } from "cn";

import { FileTree } from "@/components/ai-elements/file-tree";
import { EmptyState, ErrorState, ListSkeleton, LoadingState } from "@/components/states";
import { StatusToast } from "@/components/status-ui";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { describeBuildError, describeWorkspaceError, formatUnknownValue } from "@/lib/workspace-errors";
import {
  buildDiffViewModel,
  buildFileTree,
  defaultDiffAgainst,
  defaultFileForVersion,
  diffAgainstOptions,
  fileNameForPath,
} from "@/lib/files";
import { formatDuration, VERDICT_LABELS, VERSION_STATUS_LABELS } from "@/lib/format";
import { qk } from "@/lib/query-keys";
import { useProject, useVersion, useVersions } from "@/lib/queries";
import {
  useSaveVersionFile,
  useVersionDiff,
  useVersionFile,
  useVersionFiles,
} from "@/lib/workspace-queries";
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

const BUILD_STATUS_LABELS: Record<string, string> = {
  passed: "构建通过",
  failed: "构建失败",
  running: "构建中",
  pending: "等待构建",
};

/**
 * Files tab (ADR-0013, docs/api/05): VS Code-style read-only file browser.
 * One compact toolbar (version / mode / stats / self-check), editor on the
 * left with tabs + breadcrumb + status bar, explorer tree on the right.
 * Diff shares the main surface; build/eval detail lives behind 「查看」.
 */
export default function FilesTab({ projectId }: FilesTabProps) {
  const projectQuery = useProject(projectId);
  const versionsQuery = useVersions(projectId);
  const versions = useMemo(() => versionsQuery.data ?? [], [versionsQuery.data]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [awaitingVersionId, setAwaitingVersionId] = useState<string | null>(null);
  const [hasUnsavedDrafts, setHasUnsavedDrafts] = useState(false);
  const [pendingVersionId, setPendingVersionId] = useState<string | null>(null);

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

  // After an edit creates a new version, refresh until the async build/eval
  // finishes (SSE `version.updated` may also flip it to verified first).
  useEffect(() => {
    if (!awaitingVersionId) return;
    const awaiting = versions.find((version) => version.id === awaitingVersionId);
    if (!awaiting) return;
    if (awaiting.status === "verified" || awaiting.status === "failed") {
      setAwaitingVersionId(null);
      setNotice(
        awaiting.status === "verified"
          ? `新版本 V${awaiting.number} 已构建完成并通过验证，可以预览。`
          : `新版本 V${awaiting.number} 构建或验证失败，请查看「构建与验收」。`,
      );
    }
  }, [awaitingVersionId, versions]);

  function handleFileSaved(savedVersion: VersionSummary) {
    setSelectedVersionId(savedVersion.id);
    setAwaitingVersionId(
      savedVersion.status === "verified" || savedVersion.status === "failed"
        ? null
        : savedVersion.id,
    );
    setNotice(
      savedVersion.status === "failed"
        ? `已保存，新版本 V${savedVersion.number} 构建失败，请查看「构建与验收」。`
        : `已保存，正在构建新版本（V${savedVersion.number}）…`,
    );
  }

  function handleVersionSelect(nextId: string) {
    if (nextId === selectedId) return;
    if (hasUnsavedDrafts) {
      setPendingVersionId(nextId);
      return;
    }
    setSelectedVersionId(nextId);
  }

  if (versionsQuery.isLoading) {
    return <ListSkeleton rows={2} label="正在加载版本列表…" className="min-h-60 p-3" />;
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col" data-testid="files-tab">
      {versionsQuery.error ? (
        <div className="p-3">
          <ErrorState
            title="版本列表加载失败"
            message={describeWorkspaceError(versionsQuery.error)}
            onRetry={() => void versionsQuery.refetch()}
          />
        </div>
      ) : versions.length === 0 ? (
        <EmptyState
          className="m-3"
          title="暂无版本文件"
          description="生成版本并通过验收后，文件会显示在这里。"
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-3 pb-2 pt-2.5">
            <Select
              id="files-version-select"
              data-testid="files-version-selector"
              aria-label="选择版本"
              className="h-7 w-auto max-w-[200px] text-xs font-semibold"
              value={selectedId ?? ""}
              onChange={handleVersionSelect}
            >
              {versions.map((version) => (
                <option key={version.id} value={version.id}>
                  V{version.number} · {VERSION_STATUS_LABELS[version.status] ?? version.status}
                  {version.branch ? ` · ${version.branch}` : ""}
                  {version.summary ? ` · ${version.summary}` : ""}
                </option>
              ))}
            </Select>
            {selectedVersion && (
              <span
                data-testid="files-version-status"
                className={cn(
                  "pill",
                  selectedVersion.status === "verified" ? "pill-ok" : "",
                )}
              >
                {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
              </span>
            )}
            {selectedVersion && selectedVersion.status !== "verified" && (
              <span
                data-testid="files-unverified-note"
                className="text-[11px] text-warning"
              >
                V{selectedVersion.number} 尚未验证，可查看文件但不能预览或发布。
              </span>
            )}
          </div>
          {notice && (
            <StatusToast
              tone="success"
              data-testid="files-save-notice"
              onDismiss={() => setNotice(null)}
              className="mx-3 mb-2 flex items-start gap-2 px-2.5 py-1.5"
            >
              <span className="min-w-0 flex-1 break-words">{notice}</span>
              <button
                type="button"
                aria-label="关闭保存提示"
                data-testid="files-save-notice-close"
                className="shrink-0 rounded p-0.5 hover:bg-success/10"
                onClick={() => setNotice(null)}
              >
                <XIcon className="size-3" aria-hidden="true" />
              </button>
            </StatusToast>
          )}
          {pendingVersionId && (
            <div
              role="alertdialog"
              aria-label="切换版本前确认"
              data-testid="version-unsaved-confirm"
              className="mx-3 mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-2.5 py-1.5 text-[11px] text-warning"
            >
              <span className="min-w-0 flex-1">
                当前版本有未保存的修改，切换版本会放弃这些修改。
              </span>
              <Button
                type="button"
                size="xs"
                variant="destructive"
                data-testid="version-unsaved-discard"
                onClick={() => {
                  setSelectedVersionId(pendingVersionId);
                  setPendingVersionId(null);
                }}
              >
                放弃修改并切换
              </Button>
              <Button
                type="button"
                size="xs"
                variant="ghost"
                data-testid="version-unsaved-cancel"
                onClick={() => setPendingVersionId(null)}
              >
                取消
              </Button>
            </div>
          )}
          {selectedVersion && selectedId && (
            <FilesContent
              key={selectedId}
              projectId={projectId}
              version={selectedVersion}
              versionId={selectedId}
              versions={versions}
              polling={selectedId === awaitingVersionId}
              onSaved={handleFileSaved}
              onDirtyChange={setHasUnsavedDrafts}
            />
          )}
        </>
      )}
    </div>
  );
}

function BuildEvalSummary({
  detail,
  open,
  onToggle,
}: {
  detail: VersionDetail;
  open: boolean;
  onToggle: () => void;
}) {
  const build = detail.build ?? null;
  const evalDetail = detail.eval_detail ?? null;
  const checks = evalDetail?.checks ?? [];
  const buildError = describeBuildError(build?.error);
  const buildStatus = build?.status ?? "unknown";
  const buildTone =
    buildStatus === "passed"
      ? "text-success"
      : buildStatus === "failed"
        ? "text-destructive"
        : "text-muted-foreground";
  const verdict = evalDetail?.verdict ?? null;

  return (
    <div className="contents" data-testid="files-build-eval">
      <button
        type="button"
        data-testid="files-build-details-toggle"
        aria-expanded={open}
        onClick={onToggle}
        className="ml-auto inline-flex h-7 items-center gap-1.5 rounded-full border border-[#EDE4DA] bg-white px-2.5 text-[11px] transition-colors hover:border-[#E2D0BE] hover:bg-muted"
      >
        <span data-testid="build-status" className={cn("font-medium", buildTone)}>
          {BUILD_STATUS_LABELS[buildStatus] ?? buildStatus}
        </span>
        {detail.eval_score && (
          <span className="pill pill-ok">自检 {detail.eval_score}</span>
        )}
        {verdict && (
          <span
            data-testid="eval-verdict"
            className={cn(
              "font-medium",
              verdict === "pass"
                ? "text-success"
                : verdict === "fail"
                  ? "text-destructive"
                  : "text-warning",
            )}
          >
            {VERDICT_LABELS[verdict] ?? verdict}
          </span>
        )}
        <ChevronDownIcon
          className={cn("size-3 transition-transform", open && "rotate-180")}
          aria-hidden="true"
        />
      </button>

      {buildError && (
        <p
          role="alert"
          data-testid="build-error"
          className="order-last w-full rounded-lg bg-destructive/8 px-2.5 py-1.5 text-[11px] text-destructive"
        >
          构建错误：{buildError}
        </p>
      )}

      {open && (
        <div
          data-testid="files-build-details"
          className="order-last w-full rounded-xl border border-[#EDE4DA] bg-card px-3 py-2.5 text-[11px]"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
            <span className={cn("font-medium", buildTone)}>
              {BUILD_STATUS_LABELS[buildStatus] ?? buildStatus}
            </span>
            {build?.duration_ms !== undefined && build?.duration_ms !== null && (
              <span>{formatDuration(build.duration_ms)}</span>
            )}
            {detail.eval_score && <span>自检 {detail.eval_score}</span>}
            <span className="ml-auto">
              {detail.file_count ?? 0} 个文件
            </span>
          </div>
          {checks.length > 0 && (
            <ul className="mt-2 flex flex-col gap-1">
              {checks.slice(0, 8).map((check, index) => {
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
              {checks.length > 8 && (
                <li className="text-[10px] text-muted-foreground">还有 {checks.length - 8} 项…</li>
              )}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

type PendingAction =
  | { kind: "select"; path: string }
  | { kind: "close"; path: string };

function FilesContent({
  projectId,
  version,
  versionId,
  versions,
  polling,
  onSaved,
  onDirtyChange,
}: {
  projectId: string;
  version: VersionSummary;
  versionId: string;
  versions: VersionSummary[];
  polling: boolean;
  onSaved: (version: VersionSummary) => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const queryClient = useQueryClient();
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
  const [buildDetailsOpen, setBuildDetailsOpen] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const saveMutation = useSaveVersionFile();
  const saving = saveMutation.isPending;
  const dirtyPaths = useMemo(() => new Set(Object.keys(drafts)), [drafts]);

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
  const activeBaseline = contentQuery.data?.content ?? null;
  const activeDraft =
    effectiveActivePath !== null ? drafts[effectiveActivePath] : undefined;
  const editorValue = activeDraft !== undefined ? activeDraft : activeBaseline;

  useEffect(() => {
    onDirtyChange(Object.keys(drafts).length > 0);
  }, [drafts, onDirtyChange]);
  useEffect(() => () => onDirtyChange(false), [onDirtyChange]);

  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => {
      void queryClient.invalidateQueries({ queryKey: qk.version(versionId), exact: true });
      void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    }, 2000);
    return () => window.clearInterval(timer);
  }, [polling, projectId, queryClient, versionId]);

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

  function requestOpenFile(path: string) {
    if (path === effectiveActivePath) return;
    if (effectiveActivePath && drafts[effectiveActivePath] !== undefined) {
      setPendingAction({ kind: "select", path });
      return;
    }
    openFile(path);
  }

  function requestCloseTab(path: string) {
    if (drafts[path] !== undefined) {
      setPendingAction({ kind: "close", path });
      return;
    }
    closeTab(path);
  }

  function resolvePending(keepDraft: boolean) {
    if (!pendingAction) return;
    const action = pendingAction;
    if (!keepDraft) {
      const discardPath =
        action.kind === "select" ? effectiveActivePath : action.path;
      if (discardPath) {
        setDrafts((previous) => {
          if (!(discardPath in previous)) return previous;
          const next = { ...previous };
          delete next[discardPath];
          return next;
        });
      }
    }
    if (action.kind === "select") openFile(action.path);
    else closeTab(action.path);
    setPendingAction(null);
  }

  function handleEditorChange(next: string) {
    if (!effectiveActivePath) return;
    const path = effectiveActivePath;
    setDrafts((previous) => {
      if (next === activeBaseline) {
        if (!(path in previous)) return previous;
        const nextDrafts = { ...previous };
        delete nextDrafts[path];
        return nextDrafts;
      }
      if (previous[path] === next) return previous;
      return { ...previous, [path]: next };
    });
  }

  function handleReset() {
    if (!effectiveActivePath) return;
    const path = effectiveActivePath;
    setDrafts((previous) => {
      if (!(path in previous)) return previous;
      const next = { ...previous };
      delete next[path];
      return next;
    });
    setSaveError(null);
  }

  function handleSave() {
    if (!effectiveActivePath || saving) return;
    const path = effectiveActivePath;
    const draft = drafts[path];
    if (draft === undefined) return;
    setSaveError(null);
    saveMutation.mutate(
      { projectId, versionId, path, content: draft },
      {
        onSuccess: (response) => {
          const savedVersion = response.version;
          if (savedVersion?.id) {
            setDrafts((previous) => {
              if (!(path in previous)) return previous;
              const next = { ...previous };
              delete next[path];
              return next;
            });
            onSaved(savedVersion);
          } else {
            setSaveError("保存响应缺少新版本信息，请刷新后重试。");
          }
        },
        onError: (error) => {
          setSaveError(describeWorkspaceError(error, "保存失败，请重试"));
        },
      },
    );
  }

  const rootLabel =
    version.branch?.replace(/[^a-zA-Z0-9-]/g, "-").toUpperCase() || "PROJECT";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 px-3 pb-2">
        <div
          role="tablist"
          aria-label="文件视图"
          className="inline-flex rounded-full bg-secondary p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={mode === "code"}
            data-testid="files-mode-code"
            className={cn(
              "inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-semibold transition-colors",
              mode === "code"
                ? "bg-card text-foreground shadow-sm"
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
              "inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-semibold transition-colors",
              mode === "diff"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
            onClick={() => setMode("diff")}
          >
            <GitCompareIcon className="size-3" aria-hidden="true" />
            Diff
          </button>
        </div>

        {mode === "diff" && (
          <label className="flex min-w-0 items-center gap-1.5 text-[11px] text-muted-foreground">
            <span>基线</span>
            <Select
              data-testid="diff-against-select"
              aria-label="对比基线版本"
              className="h-7 w-auto min-w-0 text-xs"
              value={effectiveAgainst}
              onChange={setAgainstOverride}
            >
              {againstOptions.map((option) => (
                <option key={option.value || "empty"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
        )}

        {mode === "code" && filesQuery.data && (
          <span className="text-[11px] text-muted-foreground" data-testid="files-stats">
            {filesQuery.data.file_count} 个文件
          </span>
        )}

        {detailQuery.error ? (
          <ErrorState
            title="版本详情加载失败"
            message={describeWorkspaceError(detailQuery.error)}
            onRetry={() => void detailQuery.refetch()}
          />
        ) : detail ? (
          <BuildEvalSummary
            detail={{ ...detail, ...version }}
            open={buildDetailsOpen}
            onToggle={() => setBuildDetailsOpen((value) => !value)}
          />
        ) : null}
      </div>

      {pendingAction && (
        <div
          role="alertdialog"
          aria-label="未保存修改确认"
          data-testid="unsaved-confirm"
          className="mx-3 mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-2.5 py-1.5 text-[11px] text-warning"
        >
          <span className="min-w-0 flex-1">
            「{fileNameForPath(pendingAction.kind === "select" ? (effectiveActivePath ?? pendingAction.path) : pendingAction.path)}」
            有未保存的修改，
            {pendingAction.kind === "select" ? "切换文件" : "关闭标签页"}前请确认。
          </span>
          <Button
            type="button"
            size="xs"
            variant="outline"
            data-testid="unsaved-keep"
            onClick={() => resolvePending(true)}
          >
            {pendingAction.kind === "select" ? "保留草稿并切换" : "保留草稿并关闭"}
          </Button>
          <Button
            type="button"
            size="xs"
            variant="destructive"
            data-testid="unsaved-discard"
            onClick={() => resolvePending(false)}
          >
            放弃修改
          </Button>
          <Button
            type="button"
            size="xs"
            variant="ghost"
            data-testid="unsaved-cancel"
            onClick={() => setPendingAction(null)}
          >
            取消
          </Button>
        </div>
      )}

      {filesQuery.isLoading ? (
        <LoadingState label="正在加载版本文件树…" className="min-h-52" />
      ) : filesQuery.error ? (
        <div className="p-3">
          <ErrorState
            title="版本文件加载失败"
            message={describeWorkspaceError(filesQuery.error)}
            onRetry={() => void filesQuery.refetch()}
          />
        </div>
      ) : items.length === 0 ? (
        <EmptyState className="m-3" title="该版本没有文本源码文件" />
      ) : mode === "diff" ? (
        <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-3 pb-3">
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
        </div>
      ) : (
        <div
          className="flex min-h-0 flex-1 border-t border-[#EDE4DA]"
          data-testid="files-code-layout"
        >
          <Suspense
            fallback={<LoadingState label="正在加载代码视图…" className="min-h-[220px] flex-1" />}
          >
            <CodeViewer
              openTabs={openTabs}
              activePath={effectiveActivePath}
              onSelectTab={requestOpenFile}
              onCloseTab={requestCloseTab}
              content={activeBaseline}
              value={editorValue}
              dirtyPaths={dirtyPaths}
              onChange={handleEditorChange}
              onSave={handleSave}
              onReset={handleReset}
              saving={saving}
              saveError={saveError}
              onDismissSaveError={() => setSaveError(null)}
              loading={contentQuery.isLoading}
              error={
                contentQuery.error ? describeWorkspaceError(contentQuery.error) : null
              }
              onRetry={() => void contentQuery.refetch()}
              branch={version.branch}
            />
          </Suspense>
          <aside className="flex w-[184px] shrink-0 flex-col overflow-hidden border-l border-[#EDE4DA] bg-[#F8F4EF]">
            <div className="flex items-center justify-between px-3 pb-1.5 pt-2.5 font-mono text-[9px] uppercase tracking-[0.08em] text-muted-foreground">
              <span>资源管理器</span>
            </div>
            <div className="px-3 pb-1.5 font-mono text-[9px] font-semibold tracking-[0.05em] text-body">
              {rootLabel}
            </div>
            <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-1.5 pb-2.5">
              <FileTree
                nodes={tree}
                selectedPath={effectiveActivePath ?? ""}
                onSelect={requestOpenFile}
              />
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
