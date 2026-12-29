import { useEffect, useMemo, useRef, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import type { Extension } from "@codemirror/state";
import {
  ChevronRightIcon,
  FileCodeIcon,
  LoaderCircleIcon,
  RotateCcwIcon,
  SaveIcon,
  XIcon,
} from "lucide-react";
import { cn } from "cn";

import { Button } from "@/components/ui/button";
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
  /** Loaded baseline content for the active file (from the version snapshot). */
  content: string | null;
  /** Current editor value: the unsaved draft when dirty, otherwise baseline. */
  value: string | null;
  dirtyPaths: ReadonlySet<string>;
  onChange: (value: string) => void;
  onSave: () => void;
  onReset: () => void;
  saving: boolean;
  saveError: string | null;
  onDismissSaveError: () => void;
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

/**
 * VS Code-style file editor: tabs with dirty dots, breadcrumb, editable
 * CodeMirror 6 surface, save/reset actions, status bar. Read-only diff views
 * stay in DiffMergeView.
 */
export function CodeViewer({
  openTabs,
  activePath,
  onSelectTab,
  onCloseTab,
  content,
  value,
  dirtyPaths,
  onChange,
  onSave,
  onReset,
  saving,
  saveError,
  onDismissSaveError,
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
  const editorValue = value ?? content ?? "";
  const lineCount = editorValue ? editorValue.split("\n").length : 0;
  const lines = useMemo(
    () => (editorValue ? editorValue.split("\n") : []),
    [editorValue],
  );
  const friendlyLanguage = FRIENDLY_LANGUAGE[language] ?? languageLabel(language);
  const activeDirty = activePath ? dirtyPaths.has(activePath) : false;
  const showEditor = Boolean(activePath && !error && content !== null);

  const saveRef = useRef(onSave);
  saveRef.current = onSave;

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

  // Cmd/Ctrl+S saves the active file; registered on window so CodeMirror's
  // contenteditable does not swallow the shortcut.
  useEffect(() => {
    if (!activePath) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        saveRef.current();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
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
            const dirty = dirtyPaths.has(path);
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
                  title={dirty ? `${path}（未保存）` : path}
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
                  {dirty && (
                    <span
                      data-testid="tab-dirty-dot"
                      aria-label="未保存"
                      title="未保存"
                      className="inline-block size-1.5 shrink-0 rounded-full bg-primary"
                    />
                  )}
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

      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-[#EDE4DA]/60 px-3">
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
        {showEditor && (
          <div className="flex shrink-0 items-center gap-1">
            {saving && (
              <span
                data-testid="file-saving"
                className="inline-flex items-center gap-1 text-[10px] text-muted-foreground"
              >
                <LoaderCircleIcon className="size-3 animate-spin" aria-hidden="true" />
                保存中…
              </span>
            )}
            <Button
              type="button"
              size="xs"
              variant="outline"
              data-testid="file-reset"
              disabled={!activeDirty || saving}
              onClick={onReset}
            >
              <RotateCcwIcon aria-hidden="true" />
              重置
            </Button>
            <Button
              type="button"
              size="xs"
              variant="default"
              data-testid="file-save"
              disabled={!activeDirty || saving}
              onClick={onSave}
            >
              {saving ? (
                <LoaderCircleIcon className="animate-spin" aria-hidden="true" />
              ) : (
                <SaveIcon aria-hidden="true" />
              )}
              {saving ? "保存中…" : "保存"}
            </Button>
          </div>
        )}
      </div>

      {saveError && (
        <div
          role="alert"
          data-testid="file-save-error"
          className="ux-toast flex items-start gap-2 border-b border-destructive/20 bg-destructive/8 px-3 py-1.5 text-[11px] text-destructive"
        >
          <span className="min-w-0 flex-1 break-words">保存失败：{saveError}</span>
          <button
            type="button"
            aria-label="关闭保存错误"
            className="shrink-0 rounded p-0.5 hover:bg-destructive/10"
            onClick={onDismissSaveError}
          >
            <XIcon className="size-3" aria-hidden="true" />
          </button>
        </div>
      )}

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
              key={activePath}
              value={editorValue}
              height="100%"
              editable
              readOnly={false}
              extensions={extensions}
              onChange={onChange}
              basicSetup={{
                lineNumbers: true,
                foldGutter: false,
                highlightActiveLine: true,
                highlightActiveLineGutter: true,
                autocompletion: false,
                tabSize: 2,
              }}
              className="min-h-full text-xs"
              data-testid="file-editor"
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
        {activeDirty && (
          <span
            data-testid="file-dirty-badge"
            className="shrink-0 rounded-full bg-warning-soft px-1.5 py-[1px] font-sans text-[9px] font-medium text-warning"
          >
            ● 未保存
          </span>
        )}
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
