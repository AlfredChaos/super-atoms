# W7-FE-UX (#75) frontend evidence

Stack: `frontend/mock/server.mjs` (`MOCK_SEED_DEMO=1 MOCK_DEMO_SHARED_OWNER=1`) + Vite dev on
`http://127.0.0.1:5180`, Playwright Chromium headless, viewport 1440×900, deviceScaleFactor 1.

## Screenshots

| File | What it shows |
| --- | --- |
| `01-workbench-overview.png` | Workspace overview: team, current project + Git tree, humanized recent activity (cards translated), single-line owner block |
| `02-preview-tab.png` | Preview tab: compact version/self-check/share/publish toolbar, device/page/host toolbar, large inline iframe (auto preview-link), publish settings collapsed behind 发布 |
| `03-canvas-tab.png` | Canvas tab: single toolbar (`WORLD CANVAS`, zoom − / % / +, 适配, 生成, 上传, group/refresh icons), full-panel canvas, bottom hint, no upload/mock/debug card |
| `04-files-tab.png` | Files tab: toolbar (version, 代码/Diff, file count, compact build/self-check toggle), VSCode tabs + breadcrumb + CodeMirror + minimap + status bar, explorer tree on the right |
| `05-chat-markdown.png` | Chat Markdown spacing fix: compact heading/paragraph/nested list/code block spacing, no giant pre-wrap gaps; right-edge message rail visible |
| `06-chat-rail-hover.png` | Chat rail hover: tick widens/highlights and shows summary tooltip (`你` + first 40 chars) |
| `07-projects-list.png` | `/projects` list without explanatory subtitle |
| `08-project-detail.png` | `/projects/:id` detail: compact one-row stats strip, linked conversations, long-form background, entry button to Issues board |
| `09-project-issues-board.png` | `/projects/:id/issues` standalone board: 4 columns in one row on desktop, empty column collapsed to a small count line |
| `10-settings.png` | `/settings` hub: left secondary nav (控制台 / 评测 / 连接器) and `演示模式 · 共享身份` badge (`demo_shared_owner=true`) |

`console-errors.json`: `{ "count": 0, "errors": [] }` (console errors + page errors collected across all pages).

## Screenshot notes / limits

- Mock data names the default project `未命名项目` and seeds one conversation. The Markdown message in
  `05`/`06` is injected through Playwright route interception (`/api/conversations/*/messages`) because the
  in-memory mock server only seeds short single-line bot messages; rendering path (ReactMarkdown +
  ChatPane/ChatRail) is the real app.
- ConsolePage / EvalPage / ConnectorsPage internals remain owned by worker #76; `10-settings.png` only
  verifies the settings shell (left nav + badge + no subtitle) around the embedded console page.
- Reduced-motion behavior is enforced in `frontend/src/styles/ux.css` (`prefers-reduced-motion` removes
  tooltip displacement, panel/step/toast animations, and transform transitions).

## Checks run (HEAD worktree)

- `pnpm install --frozen-lockfile` — ok
- `pnpm typecheck` — ok
- `pnpm test -- --reporter=dot` — **40 files / 291 tests passed**
- `pnpm build` — ok (Vite production build)
