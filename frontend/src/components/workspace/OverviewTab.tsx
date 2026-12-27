import { BotAvatar } from "@/components/BotAvatar";
import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { botProfileFor } from "@/lib/agent";
import { avatarState, BOT_IDS, BOT_PROFILES, AVATAR_STATE_LABELS, type BotProfile } from "@/lib/avatar-state";
import { describeError } from "@/lib/error-text";
import { formatDateTime, PROJECT_STATUS_LABELS } from "@/lib/format";
import { useOverview, useProject } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";
import type { OverviewTeamMember } from "@/lib/types";

interface RosterEntry {
  key: string;
  name: string;
  role: string;
  profile: BotProfile;
  baseStatus: string;
  schedulable?: boolean;
}

function rosterFromOverview(
  team: OverviewTeamMember[] | undefined,
  bots: Record<string, string>,
): RosterEntry[] {
  if (team && team.length > 0) {
    return team.map((member) => {
      const profile = botProfileFor(member.key);
      const key = profile.id && member.key.toLowerCase() === profile.id ? profile.id : member.key;
      return {
        key,
        name: member.name || profile.name,
        role: member.role ?? profile.role,
        profile: { ...profile, name: member.name || profile.name },
        baseStatus: member.status ?? "idle",
        schedulable: member.schedulable,
      };
    });
  }
  return BOT_IDS.map((id) => {
    const profile = BOT_PROFILES[id];
    return {
      key: id,
      name: profile.name,
      role: profile.role,
      profile,
      baseStatus: bots[id] ?? "idle",
      schedulable: true,
    };
  });
}

/** 概要 tab: current project/version summary, bot roster with six live states, needs-you and recent activity. */
export default function OverviewTab({
  projectId,
  conversationId,
}: {
  projectId: string;
  conversationId?: string | null;
}) {
  const overviewQuery = useOverview(projectId, conversationId);
  const projectQuery = useProject(projectId);
  const bots = useProjectEvents((state) => state.bots);

  if (overviewQuery.isLoading) {
    return <LoadingState label="正在加载项目概要…" className="min-h-60" />;
  }
  if (overviewQuery.error) {
    return (
      <div data-testid="overview-tab" className="flex flex-col gap-3">
        <ErrorState
          title="概要加载失败"
          message={describeError(overviewQuery.error)}
          onRetry={() => void overviewQuery.refetch()}
        />
      </div>
    );
  }
  const overview = overviewQuery.data;
  if (!overview) {
    return (
      <div data-testid="overview-tab" className="flex flex-col gap-3">
        <ErrorState title="暂无概要数据" message="服务端未返回项目概要。" onRetry={() => void overviewQuery.refetch()} />
      </div>
    );
  }

  const project = projectQuery.data;
  const status = overview.project.status ?? project?.status;
  const priority = overview.project.priority ?? project?.priority;
  const slug = overview.project.slug ?? project?.slug;
  const head = overview.head_version;
  const published = overview.published;
  const current = overview.current;
  const needsYou = overview.needs_you ?? [];
  const recent = overview.recent_activity ?? [];
  const roster = rosterFromOverview(overview.team, bots);

  return (
    <div className="flex flex-col gap-3" data-testid="overview-tab">
      <section className="rounded-xl border border-border bg-card p-4">
        <div className="mb-2 flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 className="text-[13px] font-semibold">当前项目</h2>
            <p className="mt-0.5 break-words text-sm font-medium text-foreground">
              {overview.project.name || project?.name || "未命名项目"}
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap justify-end gap-1">
            {status && (
              <Badge variant="secondary">{PROJECT_STATUS_LABELS[status] ?? status}</Badge>
            )}
            {priority && <Badge variant="outline">{priority}</Badge>}
          </div>
        </div>
        {project?.description ? (
          <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-body">
            {project.description}
          </p>
        ) : (
          <p className="text-xs text-muted-foreground">暂无项目简介</p>
        )}
        {slug && (
          <p className="mt-2 break-all font-mono text-[11px] text-muted-foreground">slug: {slug}</p>
        )}
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className="min-w-0 rounded-lg bg-background p-2.5">
            <div className="text-[11px] text-muted-foreground">当前分支</div>
            <div className="mt-0.5 truncate font-mono text-[12px] text-foreground">
              {current?.branch ?? project?.default_branch ?? "—"}
            </div>
          </div>
          <div className="min-w-0 rounded-lg bg-background p-2.5">
            <div className="text-[11px] text-muted-foreground">当前版本</div>
            <div className="mt-0.5 truncate text-[12px] text-foreground">
              {head
                ? `V${head.number ?? "?"} · ${head.status ?? "—"}${head.eval_score ? ` · 自检 ${head.eval_score}` : ""}`
                : "尚未生成版本"}
            </div>
          </div>
        </div>
        {head?.summary && (
          <p className="mt-2 break-words text-xs leading-relaxed text-body">
            版本摘要：{head.summary}
          </p>
        )}
        <div className="mt-3 rounded-lg border border-dashed border-border p-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-muted-foreground">发布状态</span>
            {published?.version_id ? (
              <span className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success">
                已发布
              </span>
            ) : (
              <span className="rounded-full bg-secondary px-2 py-0.5 text-[11px] text-muted-foreground">
                未发布
              </span>
            )}
          </div>
          {published?.url ? (
            <a
              href={published.url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-1 block break-all text-[11px] text-primary underline-offset-2 hover:underline"
            >
              {published.url}
            </a>
          ) : (
            <p className="mt-1 text-[11px] text-muted-foreground">在「预览」tab 发布已验证版本后生成公网链接。</p>
          )}
          {published?.published_at && (
            <p className="mt-1 text-[11px] text-muted-foreground">
              最近发布：{formatDateTime(published.published_at)}
            </p>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card p-4" data-testid="bot-roster">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-[13px] font-semibold">团队</h2>
            <p className="text-[11px] text-muted-foreground">本会话可调度 · 状态随 SSE 实时更新</p>
          </div>
          <Badge variant="outline">{roster.length} 个 Bot</Badge>
        </div>
        <ul className="flex flex-col gap-2.5">
          {roster.map((entry) => {
            const state = bots[entry.key] ?? avatarState(entry.baseStatus);
            const label = AVATAR_STATE_LABELS[state] ?? state;
            return (
              <li
                key={entry.key}
                data-testid={`bot-${entry.key}`}
                data-bot-state={state}
                aria-label={`${entry.name} 状态：${label}`}
                className="flex items-center gap-3"
              >
                <BotAvatar
                  exampleId={entry.profile.exampleId}
                  color={entry.profile.color}
                  state={state}
                  size={34}
                  label={`${entry.name} avatar`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium">
                    <span className="truncate">{entry.name}</span>
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                        state === "working"
                          ? "bg-warning-soft text-warning"
                          : state === "blocked"
                            ? "bg-destructive/10 text-destructive"
                            : state === "done"
                              ? "bg-success-soft text-success"
                              : "bg-secondary text-muted-foreground"
                      }`}
                    >
                      {label}
                    </span>
                  </div>
                  <div className="truncate text-[11px] text-muted-foreground">{entry.role}</div>
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="rounded-xl border border-border bg-card p-4" data-testid="overview-needs-you">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h2 className="text-[13px] font-semibold">需要你</h2>
          <Badge variant={needsYou.length > 0 ? "secondary" : "outline"}>{needsYou.length}</Badge>
        </div>
        {needsYou.length === 0 ? (
          <p className="text-xs text-muted-foreground">暂无待处理请求；审批/提问会出现在聊天卡片中。</p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {needsYou.map((item) => (
              <li
                key={`${item.request_id}-${item.card_id ?? ""}`}
                className="flex items-start gap-2 rounded-lg bg-background px-2.5 py-2 text-xs"
              >
                <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full bg-warning-soft text-[10px] font-semibold text-warning">
                  ?
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block break-words font-medium text-foreground">
                    {item.title ?? item.kind ?? "待处理请求"}
                  </span>
                  <span className="block text-[11px] text-muted-foreground">
                    {item.kind ?? "request"} · {formatDateTime(item.created_at)}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-dashed border-border p-4">
        <h2 className="text-[13px] font-semibold">最近动态</h2>
        {recent.length === 0 ? (
          <p className="mt-1 text-xs text-muted-foreground">暂无动态</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-1.5">
            {recent.slice(0, 8).map((item, index) => (
              <li key={`${item.seq ?? index}-${item.type ?? ""}`} className="text-xs">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="min-w-0 flex-1 break-words text-body">
                    {item.summary ?? item.type ?? "更新"}
                  </span>
                  <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
                    {formatDateTime(item.created_at)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
