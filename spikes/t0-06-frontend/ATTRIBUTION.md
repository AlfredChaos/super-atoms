# Attribution / Third-party notices (T0-06 spike)

This spike copies code from the shadcn/ui registry and documents AI Elements
patterns. Keep these notices when copying into `frontend/` (ADR-0005 §8).

## Copied component code

| Source | License | Files |
|---|---|---|
| [shadcn/ui](https://ui.shadcn.com/) registry components (radix-nova style, CLI 4.24.1) | MIT | `src/components/ui/*.tsx`, `src/lib/utils.ts`, `src/hooks/use-highlighted-code.ts`, `src/lib/highlighter.tsx` |
| [shadcn/ui AI Elements](https://ui.shadcn.com/docs/ai-elements) patterns (Message, Prompt Input, Confirmation, Tool, File Tree, Chat) — adapted to drop `"use client"` and AI SDK hooks | MIT | `src/components/ai-elements/*.tsx` |

Registered shadcn components used in this spike: `button`, `badge`, `bubble`,
`message`, `message-scroller`, `trace`, `code-block`, `questionnaire`,
`attachment`, `input-group`, `input`, `textarea`, `item`, `collapsible`,
`dropdown-menu`, `tooltip`, `empty`, `spinner`, `separator` (plus internal helpers
`highlighter.tsx`, `use-highlighted-code.ts`).

## Runtime packages (all MIT unless noted)

- `react` / `react-dom` — MIT
- `@xyflow/react` — MIT
- `open-bot-avatar` — MIT
- `@uiw/react-codemirror`, `codemirror`, `@codemirror/*` — MIT
- `eventsource-parser` — MIT
- `zustand` — MIT
- `radix-ui` — MIT
- `lucide-react` — ISC
- `shiki` — MIT (used by AI Elements Code Block)
- `class-variance-authority`, `cn`, `tw-animate-css`, `@fontsource-variable/geist`, `@shadcn/react`, `shadcn` — MIT

No Next.js, AI SDK (`ai` / `@ai-sdk/*`), or other non-permitted runtime
dependency is present in `package.json` or `pnpm-lock.yaml` (verified by grep).
