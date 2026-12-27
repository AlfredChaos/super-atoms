import { BotAvatar } from "@/components/BotAvatar";
import { Badge } from "@/components/ui/badge";
import {
  AVATAR_STATE_LABELS,
  BOT_IDS,
  BOT_PROFILES,
  type BotProfile,
} from "@/lib/avatar-state";

const BOT_STATES: Record<BotProfile["id"], Parameters<typeof BotAvatar>[0]["state"]> = {
  milo: "idle",
  nova: "working",
  pip: "waiting",
  scout: "idle",
};

/** 概要 tab placeholder: team, current project summary, recent activity. */
export default function OverviewTab({ projectId }: { projectId: string }) {
  return (
    <div className="flex flex-col gap-3" data-testid="overview-tab">
      <section className="rounded-xl border border-border bg-card p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-[13px] font-semibold">团队</h2>
            <p className="text-[11px] text-muted-foreground">本会话可调度 · 占位</p>
          </div>
          <Badge variant="outline">配置</Badge>
        </div>
        <ul className="flex flex-col gap-2.5">
          {BOT_IDS.map((id) => {
            const profile = BOT_PROFILES[id];
            const state = BOT_STATES[id];
            return (
              <li key={id} className="flex items-center gap-3">
                <BotAvatar
                  exampleId={profile.exampleId}
                  color={profile.color}
                  state={state}
                  size={34}
                  label={`${profile.name} avatar`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium">
                    {profile.name}
                    <span className="text-[11px] font-normal text-muted-foreground">
                      {AVATAR_STATE_LABELS[state ?? "idle"]}
                    </span>
                  </div>
                  <div className="truncate text-[11px] text-muted-foreground">{profile.role}</div>
                </div>
              </li>
            );
          })}
        </ul>
        <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
          头像为 open-bot-avatar 内置示例 + 品牌色占位；品牌 glyph 待 generate-avatar 生成后替换。
        </p>
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h2 className="text-[13px] font-semibold">当前项目</h2>
          <Badge variant="outline">占位</Badge>
        </div>
        <p className="text-sm font-medium">未命名项目</p>
        <p className="mt-1 text-xs leading-relaxed text-body">
          项目描述、分支、版本与 Issues 进度将在 S1-07 接入 GET /api/projects/{projectId}。
        </p>
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-lg bg-background p-2.5">
            <div className="text-[11px] text-muted-foreground">当前分支</div>
            <div className="mt-0.5 font-mono text-[12px] text-foreground">main</div>
          </div>
          <div className="rounded-lg bg-background p-2.5">
            <div className="text-[11px] text-muted-foreground">当前版本</div>
            <div className="mt-0.5 text-[12px] text-foreground">V1 · 自检 5/5</div>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-dashed border-border p-4">
        <h2 className="text-[13px] font-semibold">最近动态</h2>
        <p className="mt-1 text-xs text-muted-foreground">暂无动态（占位）</p>
      </section>
    </div>
  );
}
