import { useState } from "react";
import { cn } from "cn";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { describeWorkspaceError } from "@/lib/workspace-errors";
import type { DiffViewModel } from "@/lib/files";
import { useVersionFile } from "@/lib/workspace-queries";
import { DiffMergeView } from "./DiffMergeView";

export interface DiffPanelProps {
  versionId: string;
  selectedNumber?: number;
  againstVersionId: string;
  againstNumber?: number | null;
  viewModel: DiffViewModel;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

function statusTone(status: string): string {
  if (status === "added") return "bg-success-soft text-success";
  if (status === "deleted") return "bg-destructive/10 text-destructive";
  return "bg-warning-soft text-warning";
}

/** v1→v2 diff panel: file summary list + @codemirror/merge two-way view. */
export function DiffPanel({
  versionId,
  selectedNumber,
  againstVersionId,
  againstNumber,
  viewModel,
  loading,
  error,
  onRetry,
}: DiffPanelProps) {
  const [activePath, setActivePath] = useState<string | null>(null);
  const files = viewModel.files;
  const effectivePath =
    activePath && files.some((file) => file.path === activePath)
      ? activePath
      : (files[0]?.path ?? null);
  const activeFile = files.find((file) => file.path === effectivePath) ?? null;

  const needsOld = Boolean(
    activeFile &&
      againstVersionId &&
      (activeFile.status === "modified" || activeFile.status === "deleted"),
  );
  const needsNew = Boolean(activeFile && activeFile.status !== "deleted");
  const oldQuery = useVersionFile(
    againstVersionId || null,
    activeFile?.path ?? null,
    needsOld,
  );
  const newQuery = useVersionFile(versionId, activeFile?.path ?? null, needsNew);

  const docsLoading =
    (needsOld && oldQuery.isLoading) || (needsNew && newQuery.isLoading);
  const docsError =
    (needsOld && oldQuery.error) || (needsNew && newQuery.error) || null;

  if (loading) {
    return <LoadingState label="正在计算版本差异…" className="min-h-[220px]" />;
  }
  if (error) {
    return (
      <ErrorState title="版本 diff 加载失败" message={error} onRetry={onRetry} />
    );
  }
  if (files.length === 0) {
    return (
      <EmptyState
        className="min-h-[200px]"
        title="两个版本文件一致"
        description="当前版本与所选基线的文件快照完全相同，没有可显示的 diff。"
      />
    );
  }

  const baseLabel = againstVersionId
    ? `V${againstNumber ?? "?"}`
    : "空基线";
  const targetLabel = `V${selectedNumber ?? "?"}`;
  const original = activeFile?.status === "added" ? "" : (oldQuery.data?.content ?? "");
  const modified = activeFile?.status === "deleted" ? "" : (newQuery.data?.content ?? "");

  return (
    <div className="flex min-w-0 flex-col gap-2.5" data-testid="diff-panel">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-2.5 py-2 text-xs">
        <span className="font-medium">
          {baseLabel} → {targetLabel}
        </span>
        <span className="text-muted-foreground">{files.length} 个文件</span>
        <span className="ml-auto font-mono text-[11px] text-success" data-testid="diff-additions">
          +{viewModel.additions}
        </span>
        <span className="font-mono text-[11px] text-destructive" data-testid="diff-deletions">
          -{viewModel.deletions}
        </span>
        {viewModel.truncated && (
          <span
            data-testid="diff-truncated"
            className="w-full rounded-md bg-warning-soft px-2 py-1 text-[11px] text-warning"
          >
            差异内容超过 256KB，部分 patch 已被服务端截断；文件列表与增删计数仍完整。
          </span>
        )}
      </div>

      <div
        role="listbox"
        aria-label="差异文件"
        className="flex max-h-40 flex-col gap-1 overflow-y-auto rounded-xl border border-border bg-card p-1.5"
      >
        {files.map((file) => {
          const active = file.path === effectivePath;
          return (
            <button
              key={file.path}
              type="button"
              role="option"
              aria-selected={active}
              data-testid={`diff-file-${file.path}`}
              onClick={() => setActivePath(file.path)}
              className={cn(
                "flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-[11px] transition-colors",
                active ? "bg-accent text-foreground" : "text-body hover:bg-muted",
              )}
            >
              <span className="min-w-0 flex-1 truncate font-mono">{file.path}</span>
              <span
                className={cn(
                  "shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium",
                  statusTone(file.status),
                )}
              >
                {file.statusLabel}
              </span>
              <span className="shrink-0 font-mono text-[10px] text-success">+{file.additions}</span>
              <span className="shrink-0 font-mono text-[10px] text-destructive">
                -{file.deletions}
              </span>
            </button>
          );
        })}
      </div>

      {activeFile && (
        <div className="flex min-w-0 flex-col gap-2 rounded-xl border border-border bg-card p-2.5">
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="truncate font-mono font-medium text-foreground">
              {activeFile.path}
            </span>
            <span className="ml-auto text-muted-foreground">
              {baseLabel} 原始 → {targetLabel} 当前
            </span>
            <span className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] text-muted-foreground">
              只读
            </span>
          </div>
          {docsError ? (
            <ErrorState
              title="对比文件内容加载失败"
              message={describeWorkspaceError(docsError)}
              onRetry={() => {
                if (needsOld) void oldQuery.refetch();
                if (needsNew) void newQuery.refetch();
              }}
            />
          ) : docsLoading ? (
            <LoadingState label="正在加载对比文件内容…" className="min-h-[220px]" />
          ) : (
            <DiffMergeView
              original={original}
              modified={modified}
              path={activeFile.path}
            />
          )}
        </div>
      )}
    </div>
  );
}
