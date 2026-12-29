import { useState } from "react";
import { ChevronRightIcon, PlusIcon } from "lucide-react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { cn } from "cn";

import { Skeleton } from "@/components/states";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { pickDefaultConversation } from "@/lib/conversation";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { useConversations, useCreateConversation } from "@/lib/queries";
import type { Project } from "@/lib/types";

export interface NavProjectItemProps {
  project: Project;
  collapsed: boolean;
  expanded: boolean;
  setExpanded: (expanded: boolean) => void;
}

/**
 * One project group in the left nav: chevron toggles the conversation tree
 * independently of the project link, plus per-project 新建会话 action.
 */
export function NavProjectItem({ project, collapsed, expanded, setExpanded }: NavProjectItemProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const conversationsQuery = useConversations(project.id);
  const conversations = conversationsQuery.data ?? [];
  const createConversation = useCreateConversation(project.id);
  const [createError, setCreateError] = useState<string | null>(null);

  const label = project.name || "未命名项目";
  const projectPath = `/projects/${project.id}`;
  const workspacePath = `${projectPath}/workspace`;
  const onProjectDetail = location.pathname === projectPath;
  const activeProject =
    location.pathname === projectPath || location.pathname.startsWith(`${projectPath}/`);
  const activeWorkspace = location.pathname === workspacePath;
  const activeConversationId = activeWorkspace
    ? (searchParams.get("conversation") ?? pickDefaultConversation(conversations))
    : null;

  const countLabel = conversationsQuery.isLoading
    ? "加载中…"
    : conversationsQuery.error
      ? "对话加载失败"
      : `${conversations.length} 个对话`;

  function handleCreateConversation() {
    if (createConversation.isPending) return;
    setCreateError(null);
    createConversation.mutate(
      { idempotencyKey: newIdempotencyKey() },
      {
        onSuccess: (conversation) => {
          setExpanded(true);
          navigate(`${workspacePath}?conversation=${encodeURIComponent(conversation.id)}`);
        },
        onError: (error) => setCreateError(describeError(error)),
      },
    );
  }

  if (collapsed) {
    return (
      <div data-project-id={project.id} data-testid={`nav-project-${project.id}`}>
        <TooltipProvider delayDuration={0}>
          <Tooltip>
            <TooltipTrigger asChild>
              <Link
                to={projectPath}
                aria-label={label}
                title={`${label} · ${countLabel}`}
                aria-current={activeProject ? "page" : undefined}
                className={cn(
                  "ux-press mx-auto flex size-8 items-center justify-center rounded-lg text-xs font-semibold outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  activeProject
                    ? "bg-secondary text-foreground"
                    : "text-body hover:bg-muted hover:text-foreground",
                )}
              >
                {label.trim().charAt(0) || "项"}
              </Link>
            </TooltipTrigger>
            <TooltipContent side="right" sideOffset={8} className="max-w-[240px]">
              <span className="font-medium">{label}</span>
              <span className="text-background/70">· {countLabel}</span>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      </div>
    );
  }

  return (
    <div
      className="flex flex-col"
      data-project-id={project.id}
      data-testid={`nav-project-${project.id}`}
    >
      <div
        className={cn(
          "group flex items-center gap-0.5 rounded-[10px] pr-1 transition-colors",
          activeProject ? "bg-secondary" : "hover:bg-muted",
        )}
      >
        <button
          type="button"
          aria-expanded={expanded}
          aria-label={expanded ? `收起 ${label} 的对话` : `展开 ${label} 的对话`}
          title={expanded ? "收起对话" : "展开对话"}
          data-testid={`project-toggle-${project.id}`}
          onClick={() => setExpanded(!expanded)}
          className="ux-press flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-background/70 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ChevronRightIcon
            className={cn(
              "size-3.5 transition-transform",
              expanded && "rotate-90 text-foreground",
            )}
            aria-hidden="true"
          />
        </button>
        <Link
          to={projectPath}
          aria-current={onProjectDetail ? "page" : undefined}
          className="ux-press min-w-0 flex-1 rounded-md py-1.5 outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="block truncate text-[12.5px] font-semibold leading-tight text-foreground">
            {label}
          </span>
          <span
            className="mt-0.5 block truncate text-[10.5px] leading-tight text-muted-foreground"
            data-testid={`project-conversation-count-${project.id}`}
          >
            {countLabel}
          </span>
        </Link>
        <button
          type="button"
          aria-label="新建会话"
          title="新建会话"
          disabled={createConversation.isPending}
          data-testid={`new-conversation-${project.id}`}
          onClick={handleCreateConversation}
          className="ux-press flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground opacity-0 outline-none transition-all hover:bg-background/70 hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100 disabled:opacity-50"
        >
          <PlusIcon className="size-3.5" aria-hidden="true" />
        </button>
      </div>

      {createError && (
        <p
          role="status"
          className="mt-1 rounded-md bg-destructive/5 px-2 py-1 text-[10.5px] leading-snug text-destructive"
        >
          {createError}
        </p>
      )}

      {expanded && (
        <div
          role="group"
          aria-label={`${label} 的对话`}
          className="ux-collapse-enter ml-3 mt-0.5 flex flex-col gap-px border-l border-border/70 pl-3"
        >
          {conversationsQuery.isLoading && (
            <div role="status" aria-busy="true" className="flex flex-col gap-1.5 px-2 py-1.5">
              <span className="sr-only">正在加载对话…</span>
              <Skeleton className="h-3 w-[72%] rounded-full" />
              <Skeleton className="h-3 w-[54%] rounded-full" />
            </div>
          )}
          {conversationsQuery.error && (
            <div className="flex items-center justify-between gap-1 px-2 py-1.5 text-[11px] text-muted-foreground">
              <span>无法加载对话</span>
              <button
                type="button"
                onClick={() => void conversationsQuery.refetch()}
                className="ux-press rounded-full border border-border px-2 py-0.5 text-[10.5px] text-body outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
              >
                重试
              </button>
            </div>
          )}
          {!conversationsQuery.isLoading &&
            !conversationsQuery.error &&
            conversations.length === 0 && (
              <span className="px-2 py-1.5 text-[11px] text-muted-foreground">还没有对话</span>
            )}
          {conversations.map((conversation) => {
            const active = activeWorkspace && conversation.id === activeConversationId;
            return (
              <Link
                key={conversation.id}
                to={`${workspacePath}?conversation=${encodeURIComponent(conversation.id)}`}
                aria-current={active ? "page" : undefined}
                data-conversation-id={conversation.id}
                data-active={active ? "true" : undefined}
                className={cn(
                  "ux-press block truncate rounded-lg px-2 py-1.5 text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "bg-secondary font-semibold text-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                {conversation.title || "未命名对话"}
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
