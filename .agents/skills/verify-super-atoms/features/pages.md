# Dashboard pages and responsive shell

Every top-level dashboard route renders real backend data on the local stack, the narrow (390×844) shell uses a compact top bar + slide-over navigation instead of the old "需要更宽的窗口" placeholder, Agents lists the four project agents, and Console 待你处理 surfaces pending OAuth requests with direct authorize and connectors links (W3-02 / W2-N2).

## Sub-features

- `page-sweep` visits `/`, `/projects`, `/projects/:id`, `/projects/:id/issues`, `/agents`, `/skills`, `/schedules`, `/connectors`, `/console`, `/eval` at 1280×900; each route renders its root `data-testid` with 0 console errors, 0 page errors, 0 HTTP responses ≥400, no document-level horizontal overflow, 0 unnamed controls, 0 unlabeled form fields and 0 missing-alt images.
- `agents-page` lists Milo / Nova / Pip / Scout as `[data-testid="agent-list-item-milo|nova|pip|scout"]` (4 cards) with the `智能体` heading.
- `connectors-oauth` clicks `[data-testid="connect-toolkit-gmail"]` on `/connectors`, which creates a real pending OAuth request through `POST /api/connectors/connect` and renders `[data-testid="connector-auth-card"]` with `[data-testid="connector-auth-link"]` → `/api/connectors/oauth/mock-authorize?state=…`.
- `console-needs-you-oauth` opens `/console` 待你处理 and shows `[data-testid="needs-you-item"][data-kind="oauth"]` with `[data-testid="needs-you-oauth-link"]` (`打开授权链接`) and `[data-testid="needs-you-oauth-connectors"]` (`/connectors`) — the W2-N2 fix.
- `narrow-shell` at 390×844 renders `[data-testid="narrow-shell"]`, a `[data-testid="narrow-nav-toggle"]` top bar and `[data-testid="narrow-nav-drawer"]` slide-over (≥9 links, `aria-expanded` toggles, Escape closes); `/agents` and `/console` stay usable with no overflow.
- `narrow-workspace` switches the workspace between `聊天` and `工作区` via `[data-testid="narrow-tab-chat"]` / `[data-testid="narrow-tab-workspace"]` (`[data-testid="narrow-workspace-panel"][data-state="active"]`).

## How to get to it (user POV)

- Open the dashboard at `http://localhost:<WEB_PORT>/`; use the sidebar (`aside[aria-label="全局导航"]`) links 首页 / 项目 / 定时 / 智能体 / 技能 / 控制台 / 评测 / 连接器.
- On `/agents` pick an agent card on the left to see its detail panel.
- On `/connectors` click `连接 Gmail` to start the OAuth request, then open `/console` → `待你处理`.
- Resize the window below 1024px (or use a 390×844 viewport): the nav moves into the top-left menu button; in a project workspace the 聊天 / 工作区 tab switch replaces the two-column layout.

## Driving it with verify-super-atoms

Preconditions:

- `doctor.sh --run-id <id>` exits 0; no LLM Provider is required (no generation, no sandbox build).
- Local defaults: `CONNECTOR_PROVIDER=mock`, `DEMO_TOOLS_ENABLED=false`, so connecting a toolkit creates a pending OAuth request (202) rather than a connected mock account.

Automated driver (updated 2026-12-28 for W3/main; evidence from GATE-FINAL lives in `docs/implementation/evidence/final/gate-final/pages/`):

```bash
.agents/skills/verify-super-atoms/scripts/drive.sh --feature pages --run-id <id> --evidence-dir <dir>
```

- **Desktop sweep (1280×900).** Home bootstrap (`home-page` + `home-suggestions`), read default project id from `[data-testid="nav-project-list"] a[data-project-id]`, then visit `/projects`, `/projects/<pid>`, `/projects/<pid>/issues`, `/agents` (assert 4 `agent-list-item-*` keys milo/nova/pip/scout), `/skills`, `/schedules`, `/connectors`, `/console`, `/eval`. Each visit runs the in-page audit (`unnamedControls`, `unlabeledFields`, `imagesMissingAlt`, `overflow.documentOverflow`) and asserts no browser errors and no stale `需要更宽的窗口` text; screenshots `01`–`12` and `pages-audit.json` are written.
- **Connector OAuth → Console NeedsYou.** On `/connectors` click `[data-testid="connect-toolkit-gmail"]`; wait `[data-testid="connector-auth-card"]` and read `[data-testid="connector-auth-link"]` href (must contain `/api/connectors/oauth/mock-authorize?state=`); save `connectors-oauth.txt`. On `/console` wait `[data-testid="needs-you-item"][data-kind="oauth"]`, assert `[data-testid="needs-you-oauth-link"]` points at the mock authorize URL and `[data-testid="needs-you-oauth-connectors"]` href is `/connectors`; save `console-needs-you.txt` and screenshot `11-console-oauth.png`.
- **Narrow sweep (390×844).** `page.setViewportSize({ width: 390, height: 844 })`; visit `/` and assert `[data-testid="narrow-shell"]`; open `/projects/<pid>`, click `narrow-tab-workspace`, wait `narrow-workspace-panel[data-state="active"]`; visit `/agents`, `/console`, `/eval` with the same audit; on `/console` open `narrow-nav-toggle` → `narrow-nav-drawer` (≥9 links, `aria-expanded=true`), press Escape and assert the drawer closes (`aria-expanded=false`); screenshots `13`–`18`.
- **DB side effect.** `SELECT count(*) FROM requests WHERE project_id='<pid>' AND kind='oauth' AND status='pending'` ≥1 and `SELECT count(*) FROM canvas_items WHERE project_id='<pid>' AND item_type='bot'` ≥4; save `db-evidence.txt`.

## Gotchas

- **Mock OAuth, not a real account.** The authorize URL is `/api/connectors/oauth/mock-authorize` because `CONNECTOR_PROVIDER=mock`; do not open it expecting a real Gmail consent screen. The request/card/NeedsYou behavior is real backend code (`is_mock=true`).
- **Order matters.** `needs-you-item[data-kind="oauth"]` only exists after the connector connect step (or another pending OAuth request); a fresh owner starts with `暂无待你处理事项`.
- **Narrow shell replaces old placeholders.** W3-02 removed the S1/W2 "需要更宽的窗口" placeholder and made every route usable at 390×844; do not assert the old placeholder. Use `narrow-shell` / `narrow-nav-toggle` / `narrow-tab-workspace` selectors.
- **Agents page depends on the default project.** `useProjectAgents(session.default_project_id)`; if `default_project_id` is missing, the page shows `无法确定默认项目`. The default project lazily clones Milo/Nova/Pip/Scout.
- **A11y audit is a basic static check** (accessible names on visible controls, labels on visible fields, non-empty `img alt`), not a full WCAG/axe audit; it excludes disabled hidden controls like the rest of the skill's evidence.
- **Avoid triggering real LLM/Composio.** This journey only clicks connect (OAuth pending) and never sends home prompts, runs non-mock evals, or opens the mock authorize callback.
