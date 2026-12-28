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
  branch?: string | null;
}

const FRIENDLY_LANGUAGE: Record<string, string> = {
  tsx: "TypeScript React",
  ts: "TypeScript",
  jsx: "JavaScript React",
  js: "JavaScript",
  json: "JSON",
  css: "CSS",
  scss: "SCSS",
  html: "HTML",
  md: "Markdown",
  py: "Python",
};

function extensionFor(name: string): string {
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "TXT";
  return name.slice(dot + 1).toUpperCase().slice(0, 4);
}

const EXT_TONES: Record<string, string> = {
  TSX: "text-[#2E6FD8]",
  TS: "text-[#2E6FD8]",
  JSX: "text-[#2E6FD8]",
  CSS: "text-[#7A5AF8]",
  HTML: "text-[#B04619]",
  JSON: "text-[#855800]",
  MD: "text-[#2A6E52]",
};

/** Read-only VS Code-style file viewer: tabs, breadcrumb, editor, status bar. */
export function CodeViewer({
  openTabs,
  activePath,
  onSelectTab,
  onCloseTab,
  content,
  loading,
  error,
  onRetry,
  branch,
}: CodeViewerProps) {
  const language = activePath ? languageForPath(activePath) : "text";
  const [extensions, setExtensions] = useState<Extension[]>([]);
  const breadcrumb = useMemo(
    () => (activePath ? breadcrumbForPath(activePath) : []),
    [activePath],
  );
  const lineCount = content ? content.split("\n").length : 0;
  const lines = useMemo(() => (content ? content.split("\n") : []), [content]);
  const friendlyLanguage = FRIENDLY_LANGUAGE[language] ?? languageLabel(language);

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
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-white"
      data-testid="file-viewer"
    >
      {openTabs.length > 0 && (
        <div
          role="tablist"
          aria-label="打开的文件"
          className="flex h-[33px] shrink-0 items-stretch overflow-x-auto border-b border-border bg-[#F8F4EF]"
        >
          {openTabs.map((path) => {
            const active = path === activePath;
            const name = fileNameForPath(path);
            const ext = extensionFor(name);
            return (
              <div
                key={path}
                role="tab"
                aria-selected={active}
                className={cn(
                  "inline-flex shrink-0 items-center gap-1.5 border-r border-[#EDE4DA] px-2.5 text-[11px] transition-colors",
                  active
                    ? "bg-white font-semibold text-foreground shadow-[inset_0_2px_0_var(--accent)]"
                    : "text-muted-foreground hover:bg-white/60 hover:text-foreground",
                )}
              >
                <button
                  type="button"
                  className="inline-flex items-center gap-1.5"
                  title={path}
                  onClick={() => onSelectTab(path)}
                >
                  <span
                    className={cn(
                      "font-mono text-[7.5px] font-semibold",
                      EXT_TONES[ext] ?? "text-muted-foreground",
                    )}
                    aria-hidden="true"
                  >
                    {ext}
                  </span>
                  {name}
                </button>
                <button
                  type="button"
                  aria-label={`关闭 ${path}`}
                  className="flex size-3.5 items-center justify-center rounded text-muted-foreground hover:bg-black/10 hover:text-foreground"
                  onClick={() => onCloseTab(path)}
                >
                  <XIcon className="size-2.5" aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </div>
      )}

      <div className="flex h-7 shrink-0 items-center gap-1 border-b border-[#EDE4DA]/60 px-3">
        <nav
          aria-label="文件路径"
          data-testid="file-breadcrumb"
          className="flex min-w-0 flex-1 items-center gap-1 overflow-hidden font-mono text-[9.5px] text-muted-foreground"
        >
          {breadcrumb.length === 0 ? (
            <span>未选择文件</span>
          ) : (
            breadcrumb.map((segment, index) => (
              <span key={`${segment}-${index}`} className="inline-flex items-center gap-1">
                {index > 0 && (
                  <ChevronRightIcon className="size-2.5 shrink-0" aria-hidden="true" />
                )}
                <span
                  className={cn(
                    "max-w-[180px] truncate",
                    index === breadcrumb.length - 1 && "font-medium text-body",
                  )}
                >
                  {segment}
                </span>
              </span>
            ))
          )}
        </nav>
      </div>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <div className="min-h-0 min-w-0 flex-1 overflow-auto" data-testid="file-code-viewer">
          {!activePath ? (
            <EmptyState
              className="m-3 min-h-[220px]"
              icon={<FileCodeIcon className="size-4" />}
              title="从右侧资源管理器选择文件"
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
              height="100%"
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
              className="min-h-full text-xs"
            />
          )}
        </div>
        {activePath && !error && content !== null && (
          <div
            aria-hidden="true"
            className="hidden w-8 shrink-0 flex-col gap-[2px] overflow-hidden border-l border-[#EDE4DA]/60 bg-[#FDFBF8] p-1.5 lg:flex"
          >
            {lines.slice(0, 90).map((line, index) => (
              <i
                key={index}
                className="block h-[2px] shrink-0 rounded-sm bg-foreground/10"
                style={{ width: `${Math.min(100, Math.max(8, line.trim().length * 3))}%` }}
              />
            ))}
          </div>
        )}
      </div>

      <div
        data-testid="file-status-bar"
        className="flex h-[22px] shrink-0 items-center gap-2 overflow-hidden bg-[#F2EBE2] px-2.5 font-mono text-[9px] text-body"
      >
        <span data-testid="file-language" className="truncate">
          {activePath ? `${friendlyLanguage} · ${lineCount} 行` : friendlyLanguage}
        </span>
        {activePath && !error && (
          <>
            <span className="ml-auto shrink-0">{branch || "main"}</span>
            <span className="shrink-0">UTF-8</span>
            <span className="shrink-0">LF</span>
            <span className="shrink-0">行 1</span>
          </>
        )}
      </div>
    </div>
  );
}
