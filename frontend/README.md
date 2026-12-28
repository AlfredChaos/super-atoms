# Super Atoms — frontend

Vite 8 + React 19 + TypeScript 7 + Tailwind 4 single-page app. S1-07 turns the
S0-02 shell into the S1 main-chain workbench: anonymous bootstrap, home prompt
entry, three-column workspace, queued chat + STOP, card registry, bot roster,
preview iframe, publish/unpublish and SSE → TanStack Query synchronization.

No Next.js / AI SDK runtime dependencies. The API layer follows the frozen
contracts in `docs/api/*`; the bundled mock backend (`mock/server.mjs`) exists
for local development and browser evidence only.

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

### Mock backend (dev / evidence)

```bash
pnpm mock                                            # http://127.0.0.1:8787
VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm dev # dashboard on :5173 (or next free port)
```

`mock/server.mjs` implements the frozen endpoints used by S1-07 (session, home,
projects, conversations/messages/STOP, cards/requests, versions/preview,
publish/unpublish, project SSE), the W2-01/W2-02 issue/agent endpoints
(`/api/projects/:id/issues`, `/api/issues/:id`, dependencies/dispatch,
`/api/projects/:id/agents`, `set-default`) with four seeded demo issues, and
deterministic W2-F4 stand-ins (`/health/ready`,
policy/memory/needs-you/inbox/tickets/decisions, eval
suites/runs/summary/disagreements/feedback; mock eval runs never call an LLM,
`mock=true` only, results labelled `mock` in limitations). It simulates the
Milo → Nova → Pip → Version → Approval pipeline with live SSE events. The mock
does not auto-dispatch on issue create; manual dispatch creates a simulated
Ticket and emits `ticket.created`/`ticket.updated` (stand-in for the Fast Path
worker). It also serves a tiny
atomsdb-compatible `/sdk.js` plus a sample app at `/preview/pv-*` (origin
`http://127.0.0.1:8787`) and `/app/<slug>/` (origin `http://localhost:8787`) so
the publish → open link → write → reload persistence flow can be demonstrated
without a backend. Preview and published URLs are path-based stand-ins for the
real `pv-*` / `<slug>` subdomains; state is in-memory and resets on restart.

### Bootstrap

`BootstrapGate` is **enabled by default** (S1-07): it calls
`POST /api/session/bootstrap` (sets the HttpOnly `sa_owner` cookie) followed by
`GET /api/session`, caches the session for limits/default project, and renders
`ProviderErrorPage` on `503 provider_not_configured`. 401/network failures show
a retryable error page with the error code and `request_id`.

For a static S0/storybook preview without any backend, set `VITE_BOOTSTRAP=0`
(or pass `enabled={false}`). Pages still render, but API-backed queries show
their loading/error states instead of real data.

## Routes

| Route | Page | Notes |
|---|---|---|
| `/` | `HomePage` | Server suggestions, prompt box (Enter submit / Shift+Enter newline), `POST /api/home/messages`, new-project form, 401 recovery, 503 page |
| `/projects` | `ProjectsPage` | `GET /api/projects`; prototype-aligned grid columns 项目/状态/优先级/负责人/时间/ISSUES (narrow: card list), Zod-validated create, set-default; row click opens project detail |
| `/projects/:id` | `ProjectIssuesPage` | Project detail: breadcrumb, title/status/priority/tags/key/default, 打开工作台 link, collapsible long background with inline `PATCH /api/projects/:id {description}`, overview meta (branch/version/issue distribution/linked conversations), 4-column kanban (`@dnd-kit`, optimistic status + rollback), dependency DAG (`@dagrejs/dagre` + `@xyflow/react`, concurrent layers), Issue drawer (edit/checklist/dependencies/tickets/dispatch), new-issue form, SSE `issue.*`/`ticket.*`; narrow view collapses to a single-column list |
| `/projects/:id/workspace` | `WorkspacePage` | Three columns: global nav + chat + 概要/预览/画布/文件; resolves `?conversation=` or default 主聊天; owns SSE stream + preview/tab sync |
| `/projects/:id/issues` | redirect | Legacy bookmark route redirects to `/projects/:id` |
| `/schedules` | `SchedulesPage` | Placeholder (W2-03) |
| `/agents` | `AgentsPage` | Bot roster placeholder (W2-05) |
| `/skills` | `SkillsPage` | Marketplace placeholder |
| `/console` | `ConsolePage` | 控制台：health/ready、Needs you（approval/question/oauth respond + 跳转会话卡片）、Inbox 筛选与决策关联、Tickets stop/retry、Decisions 反馈纠偏、Policy 编辑、Memory 四文件（≤64 KB） |
| `/eval` | `EvalPage` | Eval 2.0：产物评测 / Agent 评测 tabs、suites 与 runs、run 详情（metrics/cases/evidence/limitations、Markdown 导出/复制）、gate summary（未运行 = unknown）、disagreements resolve、feedback |
| `/connectors` | `ConnectorsPage` | Connector grants placeholder (W2-04) |
| `/provider-error` | `ProviderErrorPage` | 503 `provider_not_configured` skeleton |
| `*` | `NotFoundPage` | 404 |

Route pages are `React.lazy` chunks. Canvas (React Flow), files (CodeMirror),
the SSE badge, the workspace chat/cards and `BotAvatar` (open-bot-avatar) stay
out of the entry bundle.

## S1-07 behavior map

- **Chat (`ChatPane`)**: REST snapshot (`GET /api/conversations/{cid}/messages`)
  + SSE `message.*`; user/bot/system styles; statuses
  `queued/processing/completed/failed/cancelled`; queued messages show
  `queue_order` and can be edited (`PATCH /api/messages/{id}`) or cancelled
  (`DELETE /api/messages/{id}`); failed user messages can be retried by
  re-sending their content; STOP calls `POST /api/conversations/{cid}/stop`
  with `{cancel_queued:true}` and applies `cancelled_message_ids`; sending while
  running posts another queued message; empty state and errors show the API
  error envelope.
- **Cards (`components/cards`)**: `CardRegistry` maps kind → renderer
  (`decision`, `run.step`, `preview`, `eval_report`, `system_problem`,
  `suggestion_chips`, `approval`, `question`, `connector_auth`, `tool_result`,
  `schedule_created`; unknown kinds fall back to `UnknownCard`). Every card is
  collapsible, and `card.updated` payload deltas (`started → delta → completed`)
  are merged in the Query cache. Request cards respond via
  `POST /api/requests/{rid}/respond` with idempotency/answered/expired states;
  `system_problem` retry/dismiss and other non-request cards use
  `POST /api/cards/{id}/actions`. Approval cards show `blast_radius` on the
  first body line. Live `run.step` SSE events render a 执行进度 panel from the
  Zustand store. Extension API: `src/components/cards/README.md`.
- **Overview (`OverviewTab`)**: project name/description/status, current
  branch/version/eval score, publish status, needs-you list, recent activity,
  and the Milo/Nova/Pip/Scout roster driven by `overview.team` + SSE
  `bot.status` / `run.step` / `ticket.updated` / `request.*` mapping
  (`idle/thinking/working/waiting/blocked/done`).
- **Preview & publish (`PreviewTab`)**: version selector from
  `GET /api/projects/{pid}/versions`, sandboxed iframe on `preview_url`,
  preview-link generation/refresh/new-tab/share, 12s load timeout + retry,
  draft/failed versions blocked with a reason. Publish panel selects verified
  version + `entry_route` + optional slug, calls
  `POST /api/projects/{pid}/publish` / `unpublish`, surfaces
  `version_not_verified` / `slug_locked` / `slug_taken` / `invalid_slug` /
  `slug_reserved` / `entry_route_not_found`, shows clickable/copyable
  `published_url`, slug, published version and `update_available`; unpublish
  requires confirmation and never optimistically drifts on failure.
- **Version card ↔ preview tab**: the chat `preview` card can open preview
  (switches right tab + selects version), set conversation current version
  (`PATCH /api/conversations/{cid}`), publish the version, and expand the
  version's `eval_detail` (`GET /api/versions/{vid}`).
- **SSE & Query sync (`useProjectEventStream`)**: `/api/projects/{pid}/events`
  via `SseClient` (fetch stream + eventsource-parser). Reconnect carries
  `Last-Event-ID`; `hello` sets the baseline; a fresh connect with
  `latest_seq > 0` refetches snapshots once to close the mount race; `resync`
  and seq gaps reload snapshots; `: ping` comments are ignored. Events update
  or invalidate TanStack Query caches (messages, cards, request map,
  versions/preview, publish, project, conversations, overview). The stream is
  torn down and the store reset on project switch. No tokens or user data are
  written to `localStorage`.
- **Security**: fetch always uses same-origin `credentials: "include"`;
  card/message content is rendered as text (never `innerHTML`); preview iframe
  sandbox is `allow-scripts allow-forms` for same-origin fallback URLs and adds
  `allow-same-origin` only for cross-origin `pv-*` / `<slug>` origins
  (`src/lib/preview.ts`).

## Directory map

```
src/
  App.tsx                      # router + providers (QueryClient, Tooltip, BootstrapGate, ErrorBoundary)
  index.css                    # Apricot Paper tokens (light only, WCAG AA)
  components/
    AppShell.tsx               # three-column shell + <1024px fallback
    GlobalNav.tsx              # 首页/项目/定时/智能体/技能 + GET /api/projects list + selected state
    BootstrapGate.tsx          # bootstrap → session, 503/401/network states, VITE_BOOTSTRAP=0 escape hatch
    ChatPane.tsx               # conversation tabs, message timeline, composer, STOP, card actions
    WorkspacePane.tsx          # right tabs: 概要/预览/画布/文件 (no timeline tab)
    cards/                     # CardRegistry, CardView, CardShell, renderers, README extension guide
    workspace/
      OverviewTab.tsx          # project/version summary, bot roster (SSE states), needs-you, activity
      PreviewTab.tsx           # version selector, sandboxed iframe, publish/unpublish
      CanvasTab.tsx / FilesTab.tsx # lazy placeholders (W2-F1)
      EventsBadge.tsx          # lazy SSE connection pill (实时/重连中/同步中/已断开)
    BotAvatar.tsx              # open-bot-avatar wrapper (six states, reduced-motion, destroy)
    ErrorBoundary.tsx, states.tsx, ai-elements/, ui/
  lib/
    api.ts                     # fetch wrapper: credentials, JSON, error envelope → ApiError
    contract.ts                # typed docs/api client functions (frozen paths/bodies)
    types.ts                   # domain types mirroring docs/api
    session.ts                 # bootstrapSession / getSession wrappers
    query-keys.ts              # TanStack Query key factory
    queries.ts                 # query hooks + mutations (messages, cards, requests, versions, publish…)
    cache-updates.ts           # pure cache merge/upsert/invalidate helpers
    event-bridge.ts            # SSE event → Query cache update/invalidation mapping
    sse.ts                     # SseClient: fetch stream, Last-Event-ID, resync, retries
    sse-store.ts               # project-scoped Zustand store (messages/cards/bots/run steps/tickets/requests)
    use-project-events.ts      # SSE lifecycle hook (mount/resync/gap/project switch)
    bot-status.ts              # ticket/run-step → six avatar states
    avatar-state.ts            # avatarState() mapping, AVATAR_STATES, BOT_PROFILES
    conversation.ts, preview.ts, error-text.ts, format.ts, agent.ts
    query-client.ts, use-prefers-reduced-motion.ts, utils.ts
  pages/                       # lazy route pages
  test/                        # Vitest setup, fixtures, mock-api helpers, tests
mock/server.mjs                # local mock API + SSE pipeline + atomsdb-shaped app demo
```

## Testing

`pnpm test` runs 12 files / 97 tests:

- `api.test.ts`, `sse.test.ts` (incl. browser `fetch` receiver binding), `sse-store.test.ts`, `avatar.test.tsx` — S0 foundations.
- `bootstrap.test.tsx` — default-enabled bootstrap → session flow, `VITE_BOOTSTRAP=0`/`enabled=false`, 503 page, 401 state, network retry.
- `app-shell.test.tsx` — real workbench routing, nav projects, four tabs, real overview/chat/preview with mock API.
- `home.test.tsx` — suggestions, Enter/Shift+Enter, pending state, error envelope, 401 recovery, 503 page, create project + navigation.
- `chat.test.tsx` — role/status/queue_order rendering, STOP (202/false), send-while-running, edit/delete queued, failed retry, conversation creation, card respond + set-current, run-step panel.
- `cards.test.tsx` — registry extension/fallback, collapse, every S1 card kind, appeal/question/oauth respond paths, idempotent/answered/expired/error states.
- `events-cache.test.tsx` — SSE → Query cache mappings, store avatar mapping (run.step/ticket/request), `useProjectEventStream` reconnect/Last-Event-ID/resync and seq-gap recovery.
- `preview-publish.test.tsx` — version selection, sandbox policy, preview-link generation/refresh/copy, publish/update/unpublish, errors/rollback.
- `workspace.test.tsx` — default 主聊天 resolution, live SSE into store/overview/chat, card → preview tab sync, `?conversation=`, project switch resets SSE/store/query context.
- `issue-dag.test.ts`, `issue-board.test.ts`, `issue-forms.test.ts` — dagre layer/node/edge layout, drag target mapping + grouping, Zod project/issue form validation; `issues-page.test.tsx`/`projects-page.test.tsx`/`issue-move.test.tsx`/`issues-sse.test.tsx` — page flows, optimistic rollback, SSE cache bridge.

## Bundle baseline (S1-07)

`pnpm build` entry: `index-*.js` **375.30 kB raw / 120.73 kB gzip** (budget
≤ 500 / 150). Lazy chunks: `WorkspacePage` 81.24 / 24.42 kB, `BotAvatar`
86.80 / 35.77 kB, `PreviewTab` 15.63 / 5.13 kB, `HomePage` 8.36 / 3.31 kB,
`OverviewTab` 7.53 / 2.49 kB, `CanvasTab` 246.56 / 84.41 kB, `FilesTab`
518.06 / 173.89 kB. `FilesTab` stays above Vite's 500 kB warning (pre-existing
CodeMirror + JS language package; split when real file data lands).

## Known limitations / handoff notes

- **Backend not integrated here**: S1-01..06 were not available at base
  `b1541f6`; all tests and browser evidence use the mock backend matching
  `docs/api`. Contract points to confirm at GATE-S1 are listed in
  `docs/implementation/evidence/s1/s1-07-ui.md`.
- **Attachments**: the paperclip button is disabled; `attachment_ids` is
  accepted by the client types but asset upload (`POST /assets`) is out of
  S1-07 scope (docs/api/06).
- **Canvas / Files**: still placeholders (W2-F1). **Phone preview frame**
  (ADR-0013 390×844 CSS phone) is not built yet; S1 preview is a desktop
  iframe.
- **Mock app**: `/sdk.js` + `/api/apps/{namespace}/state` simulate atomsdb on
  path-based namespaces for demo/evidence; real host routing, CSP, cookie
  isolation and the generated app come from S1-05/S1-06.
- **Reconnect exhaustion**: after 5 failed SSE attempts the client stops and
  the badge shows 已断开; the user reloads to reconnect (no manual retry
  button yet).
- **Cards streaming**: `card.state` has no `streaming` value in docs/api/03;
  `started → delta → completed` is implemented as ordered partial
  `card.updated` payload merges (see `event-bridge`/`cache-updates`).
- **Known lint warnings**: `pnpm lint` only reports the pre-existing
  `react(only-export-components)` warnings in generated `ui/` files (button,
  badge, message-scroller). Rolldown reports the upstream `react-compiler-runtime`
  `"use no memo"` notice from `@xyflow/react`.
- **Bot glyphs**: open-bot-avatar built-in examples + CONCEPT brand colors
  remain placeholders for generated brand glyphs.
