import { useState } from "react"
import type { AvatarState } from "open-bot-avatar"

import { BotAvatar } from "@/components/BotAvatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  AVATAR_STATE_LABELS,
  AVATAR_STATES,
  BOT_IDS,
  BOT_PROFILES,
  BOT_STATUS_TO_AVATAR,
  type BotId,
} from "@/lib/avatar-state"

const INITIAL_STATES: Record<BotId, AvatarState> = {
  milo: "working",
  nova: "thinking",
  pip: "waiting",
  scout: "done",
}

export function AvatarSection() {
  const [activeBot, setActiveBot] = useState<BotId>("milo")
  const [states, setStates] = useState<Record<BotId, AvatarState>>(INITIAL_STATES)
  const [forceReduced, setForceReduced] = useState(false)
  const [mounted, setMounted] = useState(true)

  const profile = BOT_PROFILES[activeBot]

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {BOT_IDS.map((botId) => {
          const bot = BOT_PROFILES[botId]
          const active = botId === activeBot
          return (
            <button
              key={botId}
              type="button"
              onClick={() => setActiveBot(botId)}
              className={`flex items-center gap-3 rounded-xl border p-3 text-left transition-colors ${
                active ? "border-[#B04619] bg-white ring-2 ring-[#B04619]/20" : "bg-card hover:bg-white"
              }`}
              aria-pressed={active}
            >
              {mounted ? (
                <BotAvatar
                  exampleId={bot.exampleId}
                  color={bot.color}
                  state={states[botId]}
                  size={72}
                  reducedMotion={forceReduced ? true : "system"}
                  label={`${bot.name} avatar`}
                />
              ) : (
                <div
                  className="flex size-[72px] shrink-0 items-center justify-center rounded-lg border border-dashed text-[10px] text-muted-foreground"
                  data-testid={`unmounted-avatar-${botId}`}
                >
                  已卸载
                </div>
              )}
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="font-medium">{bot.name}</span>
                  <span
                    className="size-2 rounded-full"
                    style={{ backgroundColor: bot.color }}
                    aria-hidden="true"
                  />
                </div>
                <div className="truncate text-xs text-muted-foreground">{bot.role}</div>
                <div className="mt-1 text-xs">
                  当前状态：
                  <span className="font-medium">{AVATAR_STATE_LABELS[states[botId]]}</span>
                </div>
              </div>
            </button>
          )
        })}
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section className="flex flex-col gap-3 rounded-xl border bg-card p-4">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold">切换到 {profile.name} 的状态</h2>
            <Badge variant="outline">open-bot-avatar@0.5.2</Badge>
          </div>
          <div className="flex flex-wrap gap-2">
            {AVATAR_STATES.map((avatarStateValue) => (
              <Button
                key={avatarStateValue}
                size="sm"
                variant={states[activeBot] === avatarStateValue ? "default" : "outline"}
                onClick={() =>
                  setStates((current) => ({ ...current, [activeBot]: avatarStateValue }))
                }
              >
                {AVATAR_STATE_LABELS[avatarStateValue]}
                <span className="font-mono text-[10px] opacity-70">{avatarStateValue}</span>
              </Button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 border-t pt-3 text-xs">
            <label className="flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={forceReduced}
                onChange={(event) => setForceReduced(event.target.checked)}
              />
              静态回退（reduced-motion → still SVG）
            </label>
            <Button size="sm" variant="outline" onClick={() => setMounted((value) => !value)}>
              {mounted ? "卸载头像（destroy）" : "重新挂载"}
            </Button>
            {forceReduced && <Badge variant="secondary">data-still=true</Badge>}
          </div>

          <p className="text-xs leading-relaxed text-muted-foreground">
            React wrapper 在 mount 时调用 <code>mountAvatar(host, options)</code>，状态/颜色/主题变化走{" "}
            <code>update(options)</code>；卸载时调用 <code>destroy()</code>{" "}
            断开 ResizeObserver / IntersectionObserver、停止帧订阅、释放指针监听并清空 host DOM。
            prefers-reduced-motion 命中（或勾选上方开关）时切到{" "}
            <code>still: true</code> + <code>reducedMotion: true</code>，输出静态 SVG 而不是逐帧 canvas。
          </p>
        </section>

        <section className="flex flex-col gap-3 rounded-xl border bg-card p-4">
          <h2 className="text-sm font-semibold">状态映射：业务状态 → 六状态</h2>
          <div className="overflow-hidden rounded-lg border">
            <table className="w-full text-left text-xs">
              <thead className="bg-muted/60 text-muted-foreground">
                <tr>
                  <th className="px-2.5 py-1.5 font-medium">领域 / 协议状态</th>
                  <th className="px-2.5 py-1.5 font-medium">Avatar 状态</th>
                  <th className="px-2.5 py-1.5 font-medium">说明</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(BOT_STATUS_TO_AVATAR).map(([status, avatarStateValue]) => (
                  <tr key={status} className="border-t">
                    <td className="px-2.5 py-1.5 font-mono">{status}</td>
                    <td className="px-2.5 py-1.5">
                      {AVATAR_STATE_LABELS[avatarStateValue]}{" "}
                      <span className="font-mono text-muted-foreground">{avatarStateValue}</span>
                    </td>
                    <td className="px-2.5 py-1.5 text-muted-foreground">
                      {status === avatarStateValue ? "SSE bot.status 原生状态" : "业务状态折叠"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-muted-foreground">
            统一入口：<code>avatarState(status)</code>（
            <code>src/lib/avatar-state.ts</code>）；未知状态回退 <code>idle</code>。头像 glyph
            目前用库内置示例 + 品牌色（Milo #f8a01c / Nova #1f7cf2 / Pip #1fbf68 / Scout #8b5cf6），交付前再换自定义
            definition。
          </p>
        </section>
      </div>
    </div>
  )
}
