# Attribution (frontend)

This directory copies code from the shadcn/ui registry and adapts documented
AI Elements patterns. Notices are kept per ADR-0005 §8.

## Copied / adapted component code

| Source | License | Files |
|---|---|---|
| [shadcn/ui](https://ui.shadcn.com/) registry components (`radix-nova` style, CLI `shadcn@4.24.1`) | MIT | `src/components/ui/*.tsx`, `src/hooks/use-highlighted-code.ts`, `src/lib/highlighter.tsx`, `src/lib/utils.ts` |
| [shadcn/ui AI Elements](https://ui.shadcn.com/docs/ai-elements) patterns (Message, Chat, Prompt Input, Confirmation, Tool, File Tree) — adapted to drop `"use client"` and AI SDK hooks | MIT | `src/components/ai-elements/*.tsx` |

Registered shadcn primitives: `button`, `badge`, `bubble`, `message`,
`message-scroller`, `trace`, `code-block`, `questionnaire`, `attachment`,
`input-group`, `input`, `textarea`, `item`, `collapsible`, `dropdown-menu`,
`tooltip`, `empty`, `spinner`, `separator` (plus internal helpers
`highlighter.tsx`, `use-highlighted-code.ts`).

## Runtime packages

All runtime dependencies are MIT / ISC (see `THIRD_PARTY_NOTICES.md`). No
Next.js, AI SDK (`ai` / `@ai-sdk/*`) or other non-permitted runtime dependency is
present in `package.json` or `pnpm-lock.yaml`.

## Bot avatar glyphs

`open-bot-avatar@0.5.2` (MIT) is used with its built-in examples as placeholders
for Milo / Nova / Pip / Scout, coloured with the CONCEPT brand palette. The
package ships no generator CLI; its `generate-avatar` design prompt lives upstream
and custom brand glyph definitions remain pending.
