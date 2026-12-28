import { useEffect, useMemo, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import type { Extension } from "@codemirror/state";
import { ChevronRightIcon, FileCodeIcon, XIcon } from "lucide-react";
import { cn } from "cn";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import {
  breadcrumbForPath,
  fileNameForPath,
  languageForPath,
  languageLabel,
} from "@/lib/files";
import { loadEditorExtensions } from "./editor-setup";

export interface CodeViewerProps {
  openTabs: string[];
  activePath: string | null;
  onSelectTab: (path: string) => void;
  onCloseTab: (path: string) => void;
  content: string | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

/** Read-only VS Code-style file viewer: tabs, breadcrumb, language badge, status bar. */
export function CodeViewer({
  openTabs,
  activePath,
  onSelectTab,
  onCloseTab,
  content,
  loading,
  error,
  onRetry,
}: CodeViewerProps) {
  const language = activePath ? languageForPath(activePath) : "text";
  const [extensions, setExtensions] = useState<Extension[]>([]);
  const breadcrumb = useMemo(
    () => (activePath ? breadcrumbForPath(activePath) : []),
    [activePath],
  );
  const lineCount = content ? content.split("\n").length : 0;

  useEffect(() => {
    let cancelled = false;
    if (!activePath) {
      setExtensions([]);
      return;
    }
    loadEditorExtensions(activePath)
      .then((next) => {
        if (!cancelled) setExtensions(next);
      })
      .catch(() => {
        if (!cancelled) setExtensions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activePath]);

  return (
    <div
      className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-border bg-card"
      data-testid="file-viewer"
    >
      {openTabs.length > 0 && (
        <div
          role="tablist"
          aria-label="打开的文件"
          className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-border bg-muted/50 px-1.5 py-1"
        >
          {openTabs.map((path) => {
            const active = path === activePath;
            return (
              <div
                key={path}
                role="tab"
                aria-selected={active}
                className={cn(
                  "inline-flex shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px]",
                  active
                    ? "border-border bg-card text-foreground shadow-sm"
                    : "border-transparent text-muted-foreground hover:bg-muted",
                )}
              >
                <button
                  type="button"
                  className="inline-flex items-center gap-1"
                  title={path}
                  onClick={() => onSelectTab(path)}
                >
                  <FileCodeIcon className="size-3" aria-hidden="true" />
                  {fileNameForPath(path)}
                </button>
                <button
                  type="button"
                  aria-label={`关闭 ${path}`}
                  className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                  onClick={() => onCloseTab(path)}
                >
                  <XIcon className="size-2.5" aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </div>
      )}

      <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-border px-2.5 py-1.5">
        <nav
          aria-label="文件路径"
          data-testid="file-breadcrumb"
          className="flex min-w-0 flex-1 flex-wrap items-center gap-0.5 text-[11px] text-muted-foreground"
        >
          {breadcrumb.length === 0 ? (
            <span>未选择文件</span>
          ) : (
            breadcrumb.map((segment, index) => (
              <span key={`${segment}-${index}`} className="inline-flex items-center gap-0.5">
                {index > 0 && <ChevronRightIcon className="size-3" aria-hidden="true" />}
                <span
                  className={cn(
                    "max-w-[180px] truncate",
                    index === breadcrumb.length - 1 && "font-medium text-foreground",
                  )}
                >
                  {segment}
                </span>
              </span>
            ))
          )}
        </nav>
        {activePath && (
          <div className="flex shrink-0 items-center gap-1.5">
            <span
              data-testid="file-language"
              className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] font-medium text-body"
            >
              {languageLabel(language)}
            </span>
            <span className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] text-muted-foreground">
              只读
            </span>
          </div>
        )}
      </div>

      <div className="min-h-[280px] flex-1 overflow-auto" data-testid="file-code-viewer">
        {!activePath ? (
          <EmptyState
            className="m-3 min-h-[220px]"
            icon={<FileCodeIcon className="size-4" />}
            title="选择左侧文件查看源码"
            description="文件 tab 为只读查看；修改代码请回到聊天让 Nova 执行。"
          />
        ) : error ? (
          <div className="p-3">
            <ErrorState title="文件加载失败" message={error} onRetry={onRetry} />
          </div>
        ) : loading && content === null ? (
          <LoadingState label="正在读取文件…" className="min-h-[220px]" />
        ) : (
          <CodeMirror
            value={content ?? ""}
            height="360px"
            readOnly
            editable={false}
            extensions={extensions}
            basicSetup={{
              lineNumbers: true,
              foldGutter: false,
              highlightActiveLine: false,
              highlightActiveLineGutter: false,
              autocompletion: false,
            }}
            className="text-xs"
          />
        )}
      </div>

      {activePath && !error && (
        <div
          data-testid="file-status-bar"
          className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-0.5 border-t border-border bg-muted/30 px-2.5 py-1 text-[10px] text-muted-foreground"
        >
          <span className="truncate font-mono">{activePath}</span>
          <span className="ml-auto tabular-nums">{lineCount} 行</span>
          <span className="tabular-nums">{content ? content.length : 0} 字符</span>
          <span>{languageLabel(language)}</span>
        </div>
      )}
    </div>
  );
}
