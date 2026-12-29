import { useState, type SubmitEvent } from "react";
import { PencilIcon } from "lucide-react";
import { cn } from "cn";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { describeError } from "@/lib/error-text";
import { useUpdateProject } from "@/lib/queries";

/** Long-form project background with inline description editing. */
export function ProjectBackground({
  projectId,
  description,
}: {
  projectId: string;
  description: string;
}) {
  const updateProject = useUpdateProject(projectId);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(description);
  const [expanded, setExpanded] = useState(false);
  const [saved, setSaved] = useState(false);

  const isLong = description.length > 180 || description.split("\n").length > 4;

  function startEditing() {
    setDraft(description);
    setSaved(false);
    updateProject.reset();
    setEditing(true);
  }

  function cancelEditing() {
    updateProject.reset();
    setEditing(false);
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (updateProject.isPending) return;
    updateProject.mutate(
      { description: draft },
      {
        onSuccess: () => {
          setEditing(false);
          setSaved(true);
        },
      },
    );
  }

  return (
    <section
      data-testid="project-background"
      className="mb-4 rounded-[16px] border border-[#EDE4DA] bg-white px-4 py-3.5 shadow-[0_4px_14px_rgba(104,62,38,0.035)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-[13px] font-bold text-foreground">项目背景</h2>
          {saved && !editing && (
            <span role="status" className="text-[10.5px] text-success">
              已保存
            </span>
          )}
        </div>
        {!editing && (
          <Button type="button" size="xs" variant="ghost" onClick={startEditing}>
            <PencilIcon className="size-3" aria-hidden="true" />
            编辑
          </Button>
        )}
      </div>

      {editing ? (
        <form onSubmit={handleSubmit} className="mt-2.5">
          <label htmlFor="project-background-input" className="sr-only">
            项目背景描述
          </label>
          <Textarea
            id="project-background-input"
            aria-label="项目背景描述"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            disabled={updateProject.isPending}
            rows={8}
            placeholder="写下项目目标、范围、关键约束与背景；新会话和 Agent 会读取这段描述。"
            className="min-h-[160px] resize-y text-[13px] leading-6"
          />
          {updateProject.error != null && (
            <p
              role="alert"
              className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive"
            >
              保存失败：{describeError(updateProject.error)}
            </p>
          )}
          <div className="mt-2 flex items-center justify-end gap-1.5">
            <Button
              type="button"
              size="xs"
              variant="ghost"
              onClick={cancelEditing}
              disabled={updateProject.isPending}
            >
              取消
            </Button>
            <Button type="submit" size="xs" disabled={updateProject.isPending}>
              {updateProject.isPending ? "保存中…" : "保存"}
            </Button>
          </div>
        </form>
      ) : description.trim() ? (
        <>
          <p
            data-testid="project-background-text"
            className={cn(
              "mt-2 max-w-[72ch] text-[12.5px] leading-[1.75] whitespace-pre-wrap break-words text-body",
              isLong && !expanded && "line-clamp-4",
            )}
          >
            {description}
          </p>
          {isLong && (
            <button
              type="button"
              onClick={() => setExpanded((value) => !value)}
              aria-expanded={expanded}
              className="mt-2 rounded-md text-xs font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              {expanded ? "收起" : "展开全文"}
            </button>
          )}
        </>
      ) : (
        <div className="mt-2.5">
          <Button
            type="button"
            size="xs"
            variant="outline"
            data-testid="project-background-add"
            title="补充项目目标、范围与约束，让新会话和 Agent 快速了解项目"
            onClick={startEditing}
          >
            <PencilIcon className="size-3" aria-hidden="true" />
            添加项目背景
          </Button>
        </div>
      )}
    </section>
  );
}
