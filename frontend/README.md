# Super Atoms — frontend

Vite 8 + React 19 + TypeScript 7 + Tailwind 4 single-page app. This is the S0-02
scaffold: Apricot Paper design tokens, three-column AppShell, placeholder routes,
and the shared API / SSE / avatar building blocks that S1-07 and W2-F* reuse.

## Run

Requires Node >= 22.12 and pnpm 10.11.0.

```bash
pnpm install --frozen-lockfile
pnpm dev            # http://localhost:5173, proxies /api and /health to :8000
pnpm build          # tsc -b && vite build
pnpm preview        # serve dist/ (preview proxy also targets :8000)
pnpm test           # vitest run
pnpm typecheck      # tsc -b --pretty false
pnpm lint           # oxlint
```

`VITE_API_PROXY_TARGET` overrides the dev/preview proxy target (default
`http://127.0.0.1:8000`).

### Bootstrap placeholder

`BootstrapGate` calls `POST /api/session/bootstrap` (see `src/lib/session.ts`)
and renders the 503 `provider_not_configured` skeleton on failure. It is **off
by default** for the static S0 scaffold/preview so the shell does not hit a
missing backend; enable with `VITE_BOOTSTRAP=1` once the API is running (S1-07).
`/provider-error` renders the same skeleton for visual review.

## Routes

| Route | Page | Notes |
|---|---|---|
| `/` | `HomePage` | Big prompt placeholder + suggestion chips |
| `/projects` | `ProjectsPage` | Project list placeholder |
| `/projects/:id` | `WorkspacePage` | Three-column workbench: nav + chat + 概要/预览/画布/文件 |
| `/schedules` | `SchedulesPage` | Milo schedules placeholder |
| `/agents` | `AgentsPage` | Milo / Nova / Pip / Scout roster placeholder |
| `/skills` | `SkillsPage` | Marketplace + library placeholder |
| `/eval` | `EvalPage` | Eval placeholder |
| `/connectors` | `ConnectorsPage` | Connector grants placeholder |
| `/provider-error` | `ProviderErrorPage` | 503 provider_not_configured skeleton |
| `*` | `NotFoundPage` | 404 |

All pages and workspace tabs are `React.lazy` chunks. Canvas (`@xyflow/react`),
files (CodeMirror), the SSE store badge and bot avatars never enter the entry
bundle. Canvas and files are placeholders (no real project data / business logic).

## Directory map (for S1-07 / W2 reuse)

```
src/
  App.tsx                      # router + providers (QueryClient, Tooltip, BootstrapGate, ErrorBoundary)
  index.css                    # Apricot Paper tokens (light only, WCAG AA)
  components/
    AppShell.tsx               # three-column shell + <1024px fallback
    GlobalNav.tsx              # 首页/项目/定时/智能体/技能 + project list placeholder
    ChatPane.tsx               # center chat window placeholder (tabs, messages, PromptInput)
    WorkspacePane.tsx          # right tabs: 概要/预览/画布/文件 (no timeline tab)
    workspace/
      OverviewTab.tsx          # team cards with BotAvatar + project summary
      PreviewTab.tsx           # iframe/device-frame placeholder
      CanvasTab.tsx            # lazy @xyflow/react placeholder (W2-F1 replaces)
      FilesTab.tsx             # lazy CodeMirror read-only placeholder
      EventsBadge.tsx          # lazy Zustand SSE status badge
    BotAvatar.tsx              # open-bot-avatar wrapper (six states, reduced-motion, destroy)
    BootstrapGate.tsx          # POST /api/session/bootstrap placeholder
    ErrorBoundary.tsx          # render/lazy-import error boundary
    states.tsx                 # LoadingState / EmptyState / ErrorState
    ai-elements/               # copied AI Elements patterns (no "use client", no AI SDK)
    ui/                        # shadcn radix-nova primitives
  lib/
    api.ts                     # fetch wrapper: credentials, JSON, error envelope -> ApiError, X-Request-Id
    session.ts                 # bootstrapSession / getSession wrappers
    sse.ts                     # SseClient: fetch stream + eventsource-parser, Last-Event-ID, resync
    sse-store.ts               # useProjectEvents Zustand store (project-isolated projection)
    avatar-state.ts            # avatarState() mapping, AVATAR_STATES, BOT_PROFILES
    use-prefers-reduced-motion.ts
    query-client.ts            # createQueryClient defaults
    utils.ts                   # re-exports cn from the cn package
  pages/                       # lazy route pages
  hooks/, lib/highlighter.tsx  # shadcn Code Block Shiki helpers (lazy via code-block)
  test/                        # Vitest setup + API/SSE/avatar/shell/bootstrap tests + mock SSE transport
```

## Key libraries

- `react-router-dom` for routes (BrowserRouter, no Next.js).
- `@tanstack/react-query` provider + `createQueryClient` defaults.
- `zod`, `react-hook-form`, `@hookform/resolvers` available for S1-07 forms.
- `zustand` for the project-scoped SSE store; TanStack Query for server state.
- `eventsource-parser` + fetch stream for SSE (not native EventSource by default).
- `cn` (`cn@0.5.2`) replaces clsx/tailwind-merge; all UI imports `cn` from the package.
- `open-bot-avatar` for avatars; `@xyflow/react` for canvas; CodeMirror 6 for files (read-only, no Monaco).

## Design tokens (Apricot Paper)

Light theme only, from `prototype/CONCEPT.md`:

| Role | Value |
|---|---|
| Paper (app / sidebar / right pane) | `#FAF6F1` |
| Chat / cards | `#FFFFFF` |
| Selected / secondary | `#EEE9E3` |
| Accent (brand / focus / active step) | `#B04619` (5.62:1 on white, 4.66:1 on selected) |
| Text / body / secondary | `#2A2320` / `#5D534D` / `#70665D` |
| Success / soft | `#2A6E52` / `#E7F3EC` |
| Warning / soft | `#855800` / `#FBF1DD` |
| Border / input | `#E3DAD0` / `#DED4C8` |

Mapped onto shadcn CSS variables in `src/index.css`; extra Tailwind colors:
`success`, `success-soft`, `warning`, `warning-soft`, `paper`, `body`.

## Testing

`src/test/setup.ts` registers `afterEach(cleanup)` and mocks `matchMedia`,
`ResizeObserver`, `IntersectionObserver`, `navigator.clipboard` and
`scrollIntoView` for jsdom.

- `api.test.ts` — error envelope parsing, `ApiError`, request headers/credentials, network errors.
- `sse.test.ts` — `Last-Event-ID` reconnect, seq dedupe, resync snapshot reload, `ResyncLoopError`, retry exhaustion.
- `sse-store.test.ts` — event merge, duplicates/gaps, project isolation, hello baseline, resync snapshot.
- `avatar.test.tsx` — six-state mapping, four bot profiles, reduced-motion static fallback, destroy on unmount.
- `app-shell.test.tsx` — /projects/:id three columns + four tabs (no timeline), all placeholder routes.
- `bootstrap.test.tsx` — disabled default, 503 provider error skeleton, success path.

## Known limitations / handoff notes

- **Bot glyphs**: open-bot-avatar@0.5.2 has no generator CLI; Milo/Nova/Pip/Scout
  use built-in examples (`chat`/`lightbulb`/`barbell`/`sprout`) with CONCEPT
  brand colors. Replace `exampleId` in `src/lib/avatar-state.ts` with generated
  `AvatarDefinition`s when available.
- **Placeholder data**: project list, schedules, agent roster and the home
  suggestions are static placeholder UI; no business API calls yet.
- **Canvas / Files / Preview tabs**: placeholders only. Canvas imports React Flow
  in a lazy chunk; Files imports CodeMirror in a lazy chunk (read-only sample).
- **Bootstrap**: disabled by default for static preview (`VITE_BOOTSTRAP=1` to
  enable). Auto bootstrap + cookie handling will be wired in S1-07.
- **Bundle**: entry ~402 kB raw / 132 kB gzip (budget ≤500 kB / ≤150 kB). The
  lazy `FilesTab` chunk is ~521 kB raw / 175 kB gzip (CodeMirror + JS language
  package) and triggers Vite's >500 kB warning; split language/diff imports when
  real file data lands (T0-06 §7 recommendation).
- **Warnings**: `oxlint` Fast Refresh `only-export-components` warnings in
  generated `ui/` files are non-blocking; Rolldown's `"use no memo"` notice from
  `react-compiler-runtime` (via `@xyflow/react`) is an upstream observation.
- `@assistant-ui/react`, `react-markdown`, `rehype-sanitize` are not installed;
  the AI Elements patterns copied here are prop-driven and need no runtime.
