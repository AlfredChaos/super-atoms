import { BotAvatar } from "@/components/BotAvatar";
import { Badge } from "@/components/ui/badge";
import { BOT_IDS, BOT_PROFILES, type BotId } from "@/lib/avatar-state";

const STATES: Record<BotId, "idle" | "thinking" | "working" | "waiting"> = {
  milo: "idle",
  nova: "thinking",
  pip: "waiting",
  scout: "idle",
};

/** `/agents` placeholder: four bot roster (config API in S1-04). */
export default function AgentsPage() {
  return (
    <div data-testid="agents-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[900px] px-6 py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">智能体</h1>
          <p className="mt-1 text-sm text-body">
            系统提示词 / 技能 / 连接器配置占位 · Scout 是调研 Bot，不是 Connector Bot
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {BOT_IDS.map((id) => {
            const profile = BOT_PROFILES[id];
            return (
              <section key={id} className="flex items-start gap-3 rounded-xl border border-border bg-card p-4">
                <BotAvatar
                  exampleId={profile.exampleId}
                  color={profile.color}
                  state={STATES[id]}
                  size={48}
                  label={`${profile.name} avatar`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-semibold">{profile.name}</h2>
                    <Badge variant="outline">占位</Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-body">{profile.role}</p>
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    系统提示词、技能绑定与工具授权在 S1-04 / W2-04 / W2-05 接入。
                  </p>
                </div>
              </section>
            );
          })}
        </div>
        <p className="mt-4 text-xs text-muted-foreground">
          头像使用 open-bot-avatar 内置示例 + CONCEPT 品牌色占位，品牌 glyph 待生成。
        </p>
      </div>
    </div>
  );
}
