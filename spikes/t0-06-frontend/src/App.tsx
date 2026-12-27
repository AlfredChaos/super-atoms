import { lazy, Suspense, useState } from "react"
import { TooltipProvider } from "@/components/ui/tooltip"

// Route-level code splitting: canvas (React Flow), file diff (CodeMirror) and
// SSE stay out of the initial JS chunk until their tab is opened.
const AIElementsSection = lazy(() =>
  import("@/sections/AIElementsSection").then((module) => ({ default: module.AIElementsSection })),
)
const CanvasSection = lazy(() =>
  import("@/sections/CanvasSection").then((module) => ({ default: module.CanvasSection })),
)
const AvatarSection = lazy(() =>
  import("@/sections/AvatarSection").then((module) => ({ default: module.AvatarSection })),
)
const FilesSection = lazy(() =>
  import("@/sections/FilesSection").then((module) => ({ default: module.FilesSection })),
)
const SseSection = lazy(() =>
  import("@/sections/SseSection").then((module) => ({ default: module.SseSection })),
)

type SectionId = "ai-elements" | "canvas" | "avatar" | "files" | "sse"

const NAV: Array<{ id: SectionId; label: string; hint: string }> = [
  { id: "ai-elements", label: "AI Elements", hint: "Message / Prompt Input / Confirmation / Tool / File Tree" },
  { id: "canvas", label: "World Canvas", hint: "@xyflow/react 自定义节点 + 派生边" },
  { id: "avatar", label: "Bot 头像", hint: "open-bot-avatar 六状态 + reduced-motion" },
  { id: "files", label: "文件 Diff", hint: "CodeMirror 6 + @codemirror/merge" },
  { id: "sse", label: "SSE 状态", hint: "eventsource-parser + Zustand" },
]

export default function App() {
  const [section, setSection] = useState<SectionId>("ai-elements")

  return (
    <TooltipProvider>
      <div className="min-h-screen bg-background text-foreground">
        <header className="border-b bg-white/70 px-5 py-3 backdrop-blur">
          <div className="mx-auto flex max-w-[1280px] flex-wrap items-center gap-3">
            <span className="flex size-7 items-center justify-center rounded-full bg-[#B04619] text-xs font-semibold text-white">
              SA
            </span>
            <div>
              <h1 className="text-base font-semibold leading-tight">T0-06 前端开源栈 Spike</h1>
              <p className="text-xs text-muted-foreground">
                Vite 8.4.6 · React 19.3.1 · TS 7.1.2 · Tailwind 4.3.5 · shadcn 4.24.1（radix）· 无 Next.js / AI SDK 运行时
              </p>
            </div>
            <span className="ml-auto hidden rounded-full border bg-card px-2.5 py-1 text-[11px] text-muted-foreground md:inline">
              Apricot Paper 配色参考 · 仅 spike demo
            </span>
          </div>
        </header>

        <div className="mx-auto grid max-w-[1280px] gap-4 px-5 py-4 md:grid-cols-[220px_minmax(0,1fr)]">
          <nav className="flex flex-col gap-1 md:sticky md:top-4 md:self-start" aria-label="Spike 分区">
            {NAV.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setSection(item.id)}
                aria-current={section === item.id ? "page" : undefined}
                className={`rounded-lg px-3 py-2 text-left transition-colors ${
                  section === item.id
                    ? "bg-[#EEE9E3] text-foreground"
                    : "text-muted-foreground hover:bg-[#F2ECE5] hover:text-foreground"
                }`}
              >
                <span className="block text-sm font-medium">{item.label}</span>
                <span className="block text-[11px] leading-snug opacity-80">{item.hint}</span>
              </button>
            ))}
            <div className="mt-2 rounded-lg border border-dashed p-3 text-[11px] leading-relaxed text-muted-foreground">
              组件源码在 <code>src/components/</code>，AI Elements 模式在{" "}
              <code>src/components/ai-elements/</code>，可直接复制到 <code>frontend/</code>。
            </div>
          </nav>

          <main className="min-w-0">
            <Suspense
              fallback={
                <div className="rounded-xl border bg-card p-6 text-sm text-muted-foreground">
                  加载中…
                </div>
              }
            >
              {section === "ai-elements" && <AIElementsSection />}
              {section === "canvas" && <CanvasSection />}
              {section === "avatar" && <AvatarSection />}
              {section === "files" && <FilesSection />}
              {section === "sse" && <SseSection />}
            </Suspense>
          </main>
        </div>
      </div>
    </TooltipProvider>
  )
}
