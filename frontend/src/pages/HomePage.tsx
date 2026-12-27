import { ArrowUpIcon, PaperclipIcon } from "lucide-react";

const SUGGESTIONS = [
  { id: "coffee-site", label: "做一个咖啡品牌官网" },
  { id: "section-add", label: "给现有官网加一个区块" },
  { id: "weekly-report", label: "整理竞品周报" },
];

/** `/` home placeholder: big prompt input + suggestion chips (docs/api/01 §3). */
export default function HomePage() {
  return (
    <div
      data-testid="home-page"
      className="scrollbar-thin flex h-full min-h-0 w-full flex-col items-center justify-center overflow-y-auto bg-background px-6 py-10"
    >
      <div className="w-full max-w-[720px]">
        <p className="text-center text-[11px] font-medium tracking-[0.18em] text-muted-foreground">
          SUPER ATOMS · 下午好
        </p>
        <h1 className="mt-3 text-center text-[34px] font-semibold leading-tight tracking-tight text-foreground">
          不与 Bug 鏖战，只与创意同行
        </h1>
        <p className="mt-2 text-center text-sm text-body">
          从需求到可运行代码，Milo 帮你持续迭代，让你的想法真正落地
        </p>

        <div className="mt-7 rounded-2xl border border-border bg-card p-4 shadow-sm">
          <label htmlFor="home-prompt" className="sr-only">
            描述你想做的产品
          </label>
          <textarea
            id="home-prompt"
            rows={3}
            placeholder="描述你想做的产品，比如「做一个山野咖啡的品牌官网，安静、自然、有质感」…"
            className="w-full resize-none bg-transparent text-sm leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
          />
          <div className="mt-2 flex items-center gap-2">
            <span className="text-[11px] text-muted-foreground">
              由 Milo 接待 · 默认项目（占位）
            </span>
            <span className="ml-auto flex items-center gap-2">
              <button
                type="button"
                aria-label="添加附件（占位）"
                className="flex size-8 items-center justify-center rounded-full border border-border text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                <PaperclipIcon className="size-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                aria-label="发送（占位）"
                className="flex size-8 items-center justify-center rounded-full bg-foreground text-background transition-opacity hover:opacity-85"
              >
                <ArrowUpIcon className="size-4" aria-hidden="true" />
              </button>
            </span>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          {SUGGESTIONS.map((suggestion) => (
            <button
              key={suggestion.id}
              type="button"
              className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-body transition-colors hover:bg-muted"
            >
              {suggestion.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
