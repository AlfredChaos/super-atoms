import { useState } from "react";

import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Notice, PanelSection } from "@/components/status-ui";
import {
  MAX_MEMORY_BYTES,
  memoryByteLength,
  memoryFileLabel,
  validateMemoryContent,
} from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { useMemoryFiles, usePutMemoryFile } from "@/lib/console-queries";
import type { MemoryFile } from "@/lib/types";

interface MemoryNotice {
  tone: "success" | "error" | "info";
  text: string;
}

export function MemoryPanel({ projectId }: { projectId: string }) {
  const query = useMemoryFiles(projectId);
  const mutation = usePutMemoryFile(projectId);
  const [selectedName, setSelectedName] = useState("instructions");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [confirmSave, setConfirmSave] = useState(false);
  const [notice, setNotice] = useState<MemoryNotice | null>(null);

  const files: MemoryFile[] = query.data ?? [];
  const currentFile = files.find((file) => file.name === selectedName) ?? files[0];
  const activeName = currentFile?.name ?? selectedName;
  const edit = edits[activeName];
  const content = edit ?? currentFile?.content ?? "";
  const dirty = edit !== undefined && edit !== currentFile?.content;
  const bytes = memoryByteLength(content);
  const validation = validateMemoryContent(content);
  const tooLarge = !validation.ok;

  function selectFile(name: string) {
    setSelectedName(name);
    setConfirmSave(false);
    setNotice(null);
  }

  function updateContent(value: string) {
    setEdits((previous) => ({ ...previous, [activeName]: value }));
    setConfirmSave(false);
    setNotice(null);
  }

  function discard() {
    setEdits((previous) => {
      const next = { ...previous };
      delete next[activeName];
      return next;
    });
    setConfirmSave(false);
    setNotice(null);
  }

  async function confirmWrite() {
    if (mutation.isPending || tooLarge || !currentFile) return;
    try {
      const updated = await mutation.mutateAsync({ file: activeName, content });
      setEdits((previous) => {
        const next = { ...previous };
        delete next[activeName];
        return next;
      });
      setConfirmSave(false);
      setNotice({
        tone: "success",
        text: `已保存 ${memoryFileLabel(updated.name)}（${updated.bytes} 字节）；已写入审计事件。`,
      });
    } catch (cause) {
      setConfirmSave(false);
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  return (
    <PanelSection
      title="项目记忆（Memory）"
      description="四个文件：instructions / notes / progress / reported；单个文件上限 64 KB（UTF-8 字节）。保存会追加 project_events 审计（project.updated · memory_file）。"
      testId="memory-panel"
    >
      {query.isLoading ? (
        <LoadingState label="正在加载记忆文件…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : files.length === 0 ? (
        <p className="text-xs text-muted-foreground">暂无记忆文件。</p>
      ) : (
        <div className="space-y-3">
          {notice && (
            <Notice tone={notice.tone} data-testid="memory-notice">
              {notice.text}
            </Notice>
          )}

          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="记忆文件">
            {files.map((file) => {
              const active = file.name === activeName;
              const pending = edits[file.name] !== undefined && edits[file.name] !== file.content;
              return (
                <button
                  key={file.name}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-testid={`memory-file-${file.name}`}
                  onClick={() => selectFile(file.name)}
                  className={`rounded-full border px-3 py-1 text-[11px] transition-colors ${
                    active
                      ? "border-primary/50 bg-primary/10 font-medium text-foreground"
                      : "border-border bg-background/60 text-body hover:bg-muted"
                  }`}
                >
                  {memoryFileLabel(file.name)}
                  <span className="ml-1 text-muted-foreground">{file.bytes}B</span>
                  {pending && <span className="ml-1 text-warning">●</span>}
                </button>
              );
            })}
          </div>

          {currentFile && (
            <>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                <span>
                  最近更新：{formatDateTime(currentFile.updated_at)}（UTC 存储）
                </span>
                <span
                  data-testid="memory-bytes"
                  className={tooLarge ? "font-medium text-destructive" : ""}
                >
                  {bytes} / {MAX_MEMORY_BYTES} 字节
                </span>
                {dirty && <span className="text-warning">有未保存修改</span>}
              </div>

              <Textarea
                aria-label={`${memoryFileLabel(activeName)} 内容`}
                value={content}
                onChange={(event) => updateContent(event.target.value)}
                spellCheck={false}
                className="min-h-56 font-mono text-xs"
                placeholder="（空）"
              />

              {tooLarge && (
                <Notice tone="error" data-testid="memory-limit-error">
                  {validation.ok ? "" : validation.message} 请精简内容后再保存。
                </Notice>
              )}

              {confirmSave && (
                <div
                  data-testid="memory-confirm"
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
                >
                  <span>
                    确认保存 {memoryFileLabel(activeName)}（{bytes} 字节）？保存会追加项目审计事件。
                  </span>
                  <Button
                    size="xs"
                    data-testid="memory-confirm-save"
                    disabled={mutation.isPending}
                    onClick={() => void confirmWrite()}
                  >
                    {mutation.isPending ? "保存中…" : "确认保存"}
                  </Button>
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={mutation.isPending}
                    onClick={() => setConfirmSave(false)}
                  >
                    取消
                  </Button>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  data-testid="memory-save"
                  disabled={!dirty || tooLarge || mutation.isPending}
                  onClick={() => {
                    setNotice(null);
                    setConfirmSave(true);
                  }}
                >
                  保存文件
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  data-testid="memory-discard"
                  disabled={!dirty || mutation.isPending}
                  onClick={discard}
                >
                  放弃修改
                </Button>
                <span className="text-[11px] text-muted-foreground">
                  审计语义：只记录文件名与字节数，不触发自动重放；Bot 级记忆为 P1，不在本版。
                </span>
              </div>
            </>
          )}
        </div>
      )}
    </PanelSection>
  );
}
