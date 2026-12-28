---
name: verify-super-atoms
description: "Launch, diagnose, drive and prove the real Super Atoms app locally: FastAPI dashboard SPA + anonymous owner bootstrap + Procrastinate worker + builder-sandbox + PostgreSQL + app subdomains/pv-* Host routing + /sdk.js and atomsdb. Use for S1/W2/FINAL gates, main-chain regression (Home -> Milo -> Nova -> Pip -> preview -> publish -> atomsdb), HITL cards, or whenever you need scripted browser/API evidence from this repo instead of mocks."
---

# verify-super-atoms

Project-local verification skill for Super Atoms (`AlfredChaos/super-atoms`). It starts the real local stack from an empty data directory, reports whether the instance is worth driving, drives user journeys through a real headless Chromium (Playwright) plus curl/DB checks, captures evidence under `docs/implementation/evidence/<milestone>/<run>/`, and tears down only what the run started.

Surfaces covered:

- **Local Web workbench** — FastAPI serving the built React SPA (`FRONTEND_DIST_DIR=frontend/dist`) at `http://localhost:<WEB_PORT>`, anonymous owner bootstrap, `/projects/:id` three-column workspace, cards, preview/publish panel, HITL cards.
- **App subdomains / atomsdb API** — `pv-<slug>.<PUBLIC_APP_DOMAIN>` and `<slug>.<PUBLIC_APP_DOMAIN>` dist hosting, `/sdk.js`, `/api/apps/{namespace}/state`.
- **Worker / sandbox** — Procrastinate worker (`python -m app.worker`) and the stateless `builder-sandbox` HTTP service (`builder_sandbox/lib/server.js`).

This skill is maintained at each gate with `/maintain-verification-skill` (update selectors, journey map and evidence when behavior changes).

## Launch

Isolated defaults (deliberately avoid `5432`, `55432`, `8000`, `8080`):

| Service | Default | Override |
|---|---|---|
| Web (uvicorn) | `8123` | `--web-port` (auto-picks next free if busy) |
| builder-sandbox | `8180` | `--sandbox-port` |
| PostgreSQL | `55433`, db `super_atoms_verify` | `--pg-port` / `--pg-db` |
| Run state | `.tmp/verify/<run-id>/` (env, logs, PIDs, cookie jar, `DATA_DIR`) | `--run-id` |

Helper: `scripts/launch.sh` (executable). It performs the exact sequence below, records PIDs in `.tmp/verify/<run-id>/pids/`, writes `.tmp/verify/<run-id>/env.sh`, points `.tmp/verify/current` at the run, and reaches a usable state (health ready + SPA + owner bootstrap).

```bash
# One-time prerequisites (auto-run by launch.sh when missing):
cd frontend && pnpm install --frozen-lockfile && pnpm build        # -> frontend/dist/index.html
cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund  # playwright-core
cd builder_sandbox && npm run warm-cache                            # optional but required for real builds: network, ~52s, ~275MB into builder_sandbox/.cache/npm-cache
uv sync --frozen                                                    # -> .venv/

# Full launch (from repo root):
.agents/skills/verify-super-atoms/scripts/launch.sh --run-id my-run
# optional: --warm-sandbox runs `npm run warm-cache` during launch.
```

What `launch.sh` starts, in order:

1. **PostgreSQL** — prefers the repo script `scripts/local_pg.sh start` with `PGPORT`/`PGDATABASE` (isolated port/db). If `.tmp/pgdata` already exists (another instance/user state), it leaves it untouched and starts an isolated `initdb`/`pg_ctl` cluster in the run dir instead. No password (local `trust`), no `.env` required.
2. **Migrations + queue schema + seed** — `python -m app.db setup` (Alembic head, Procrastinate schema, `seed_system_defaults`: system LLM Provider row + 4 agent templates). `python -m app.db seed` is the idempotent re-seed.
3. **builder-sandbox** — `cd builder_sandbox && SANDBOX_HOST=127.0.0.1 PORT=<port> node lib/server.js` (per `builder_sandbox/README.md`). `GET /healthz` must return `{"status":"ok","runtime":"node","chromium":"ok"}`.
4. **Worker** — `.venv/bin/python -m app.worker` with the run env (Procrastinate worker, `WORKER_CONCURRENCY=2`).
5. **Web** — `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port <WEB_PORT>` with `FRONTEND_DIST_DIR=<repo>/frontend/dist` so the real SPA is served by the backend (no Vite dev server/mock backend).
6. **Owner bootstrap probe** — `POST http://localhost:<WEB_PORT>/api/session/bootstrap` saves the `sa_owner` cookie jar in the run dir, then `GET /api/session` confirms it. Because the cookie is `Secure`, plain HTTP curl does not send it automatically; extract it for later curl calls:
   `TOKEN="$(awk '$6 == "sa_owner" { token = $7 } END { print token }' <run-dir>/owner.cookies)"`.

Run env written to `.tmp/verify/<run-id>/env.sh` (placeholders only — never a real secret):

```bash
DATABASE_URL=postgresql://postgres@127.0.0.1:<PG_PORT>/<PG_DB>
DATA_DIR=<run-dir>/data
ASSET_STORE=local
FRONTEND_DIST_DIR=<repo>/frontend/dist
BUILDER_SANDBOX_URL=http://127.0.0.1:<SANDBOX_PORT>
PORT=<WEB_PORT>
PUBLIC_BASE_URL=http://localhost:<WEB_PORT>
PUBLIC_APP_DOMAIN=alfred-develop.online
SYSTEM_LLM_ADAPTER=deepseek
SYSTEM_LLM_MODEL=deepseek-chat
SYSTEM_LLM_BASE_URL=
SYSTEM_LLM_API_KEY=local-verify-placeholder-not-a-real-key   # placeholder; satisfies seed/readiness only
SYSTEM_LLM_API_KEY_REF=SYSTEM_LLM_API_KEY
```

**Ready means usable** (`launch.sh` waits for all of these):

- Postgres accepts connections; `GET /health/live` → `{"status":"alive","service":"super-atoms"}`.
- `GET /health/ready` → 200 `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"}}`.
- Sandbox `GET /healthz` → 200 with `chromium:"ok"`.
- `GET /` serves the dashboard SPA (`frontend/dist/index.html`, contains `id="root"`).
- Worker/sandbox/web PIDs are alive and owner ports belong to those PIDs.
- `POST /api/session/bootstrap` returns `authenticated:true` with `default_project.id`, and `GET /api/session` with that cookie returns 200.

**Failure teardown:** if any step fails, `launch.sh` prints logs and the exact `scripts/cleanup.sh --run-id <id>` command; always run cleanup after a failed launch before retrying. Logs live in `.tmp/verify/<run-id>/logs/` (`web.log`, `worker.log`, `sandbox.log`, `db-setup.log`, `postgres.log`).

## Doctor

Read-only diagnostic (except `mktemp` scratch): `scripts/doctor.sh [--run-id ID]`. Exits `0` only when all checks pass; exits `1` with a `PASS`/`FAIL` line and an actionable `fix:` per failure.

Checks:

1. `run_state` — run dir + env exist (if not, reports no launched run and which default ports are not owned).
2. `build` info — `git rev-parse HEAD` / branch.
3. `postgres` + `migrations` — `pg_isready`, `psql SELECT 1`, `alembic_version` equals `.venv/bin/python -c 'from app.core.db import alembic_heads...'`.
4. `web_process` + `web_port` — recorded PID alive with `uvicorn app.main:app` in its command line; `lsof` port listener equals that PID (**port not up** is reported here with `start-service.sh web` fix).
5. `web_live`, `web_ready` — prints the full `/health/ready` JSON when not ready (distinguishes **health not ready** by check: database/migrations/provider/asset_store).
6. `frontend_dist` + `spa` — `FRONTEND_DIST_DIR/index.html` exists and `GET /` returns the dashboard HTML.
7. `sandbox_process`, `sandbox_port`, `sandbox_healthz` — PID/port ownership plus `/healthz`; reports Chromium unavailable (503) separately.
8. `worker` — recorded PID alive with `app.worker`.
9. `system_provider` — DB row (`provider_configs scope=system kind=llm is_default enabled`) AND `/health/ready` `system_provider:ok`; differentiates **Provider not seeded** (rows=0) from web-not-ready.
10. `owner_session` — `GET /api/session` with the saved `sa_owner` cookie; reports 401/500/bootstrapless with the bootstrap command.

Recovery helpers: `scripts/start-service.sh <web|worker|sandbox> [--run-id ID]`. Note: restarting PostgreSQL can cause the Procrastinate worker to exit on DB loss; doctor detects that and `start-service.sh worker` restarts it. If `SYSTEM_LLM_API_KEY` was changed, re-run `(cd repo && source <run-dir>/env.sh && .venv/bin/python -m app.db seed)` and restart web.

Verified failure modes (real outputs in `docs/implementation/evidence/s1/verify-skill/doctor-*.txt`):

- web process stopped → `web_process`/`web_port`/`web_live`/`web_ready` FAIL with restart fix.
- PostgreSQL stopped → `postgres`/`migrations`/`web_ready` FAIL (503 `database:"error"`).
- provider disabled/unseeded → `web_ready` 503 `system_provider:"missing"` + `system_provider` FAIL rows=0; bootstrap also returns 503 `provider_not_configured`.

## Drive

Harness: **Playwright** (real headless Chromium) for user paths + **curl / node:http** for API/auxiliary checks + **psql** for DB side-effect proof. Driver entrypoint: `scripts/drive.sh --feature <name> [--evidence-dir DIR] [--run-id ID]` → `scripts/drive.mjs`.

Playwright environment on this workstation:

- Module resolution: `PLAYWRIGHT_MODULE` if set, else global `/Users/alfredchaos/.local/lib/node_modules/playwright` (1.63.0), else `builder_sandbox/node_modules/playwright-core`.
- Executable: `VERIFY_CHROMIUM_PATH`/`SANDBOX_CHROMIUM_PATH` if set, else auto-discovers `~/Library/Caches/ms-playwright/chromium_headless_shell-*` / `chromium-*` (this run used Chromium **159.0.8154.6** `chromium_headless_shell-1255`). Headless by default; `VERIFY_HEADED=1` shows the window. No `--no-sandbox` is used locally.
- If no browser exists: `npx playwright install chromium` or install Chrome for Testing and set `VERIFY_CHROMIUM_PATH`.

### Real routes and selectors (grounded in `frontend/src/**`)

| Area | Route / handle | Selector / text |
|---|---|---|
| Dashboard home | `/` | `[data-testid="home-page"]`, heading `不与 Bug 鏖战，只与创意同行`, prompt `#home-prompt` (label `描述你想做的产品`), send `aria-label="发送需求"`, suggestions `[data-testid="home-suggestions"]`, `新建项目` toggle, form fields `aria-label="项目名称"` / `aria-label="项目简介"`, submit `创建项目` |
| Global nav | all pages | `aside[aria-label="全局导航"]`, project links `[data-testid="nav-project-list"] a[data-project-id]` (active has `aria-current="page"`), `新建项目` link, links 首页/项目/定时/智能体/技能/控制台/评测/连接器 |
| Narrow shell (W3-02) | `<1024px` (`390×844`) | `[data-testid="narrow-shell"]`, top bar `[data-testid="narrow-nav-toggle"]` (`aria-label="打开导航"` / `"关闭导航"`, `aria-expanded`), slide-over `[data-testid="narrow-nav-drawer"]` (`role=dialog`, `aria-label="全局导航面板"`, ≥9 links, Escape closes), no "需要更宽的窗口" placeholder |
| Workspace | `/projects/:id` | `[data-testid="workspace-page"]`, right pane `[data-testid="workspace-pane"]`, tabs `role=tab` 概要/预览/画布/文件, `[data-testid="workspace-tabs"]`, events badge `[data-testid="events-badge"]`; narrow: `[data-testid="workspace-narrow-switch"]`, `narrow-tab-chat` / `narrow-tab-workspace`, `narrow-chat-panel` / `narrow-workspace-panel` (`data-state`) |
| Chat | workspace left | `[data-testid="chat-pane"]` (`aria-label="聊天窗口"`), conversation tabs `role=tablist aria-label="会话标签"`, new conversation `aria-label="新建会话"`, messages `[data-testid="message-<id>"]`, composer `#chat-composer` (label `继续和 Milo 说`, Enter sends), send `aria-label="发送消息"`, STOP `aria-label="停止当前运行"`, run steps `[data-testid="run-steps"]`, queued `[data-testid="queue-order"]` / `[data-testid="message-status"]` |
| Overview tab | workspace 概要 | `[data-testid="overview-tab"]`, team `[data-testid="bot-roster"]`, bots `[data-testid="bot-milo"]` / `[data-testid="bot-nova"]` / `[data-testid="bot-pip"]` / `[data-testid="bot-scout"]` with `aria-label="<Name> 状态：<label>"`, needs-you `[data-testid="overview-needs-you"]` |
| Preview tab | workspace 预览 | `[data-testid="preview-tab"]`, version select `[data-testid="version-selector"]` (`aria-label="选择版本"`), status badge `[data-testid="version-status-badge"]`, `[data-testid="preview-stage"]`, placeholder `[data-testid="preview-placeholder"]`, generate `[data-testid="generate-preview-link"]`, iframe `[data-testid="preview-iframe"]` (title `应用预览`, cross-origin sandbox `allow-scripts allow-forms allow-same-origin`), refresh `[data-testid="refresh-preview"]`, new tab `[data-testid="open-preview-new-tab"]`, copy `[data-testid="copy-preview-link"]` |
| Publish panel | workspace 预览 | `[data-testid="publish-panel"]`, state `[data-testid="published-state"]` (`已发布`/`未发布`), link `[data-testid="published-link"]`, publish version `[data-testid="publish-version-select"]` (`aria-label="发布版本"`), entry route `[data-testid="entry-route-select"]` (`aria-label="入口路由"`), slug `[data-testid="slug-input"]` (`aria-label="发布 slug"`), submit `[data-testid="publish-submit"]` (`发布 V1` / `更新线上（V1）`), `[data-testid="unpublish-button"]` (`下线`), alertdialog `aria-label="确认下线"`, `[data-testid="confirm-unpublish"]` (`确认下线`), `[data-testid="cancel-unpublish"]`, panel notice `role="status"`, error `[data-testid="publish-error"]` |
| Cards (chat) | workspace left | `[data-testid="card-<kind>"]` with `data-card-kind`/`data-card-state`; approval: `[data-testid="approval-blast-radius"]`, note `aria-label="审批备注"`, action buttons use payload labels (`批准`/`总是允许`/`拒绝`); question: radio/checkbox options, textarea `aria-label="<question text>"`, submit `提交回答`; version card `[data-testid="card-preview"]` with buttons `预览` / `设为当前` / `发布` / `查看 eval_report`, `[data-testid="preview-eval-score"]`; eval report `[data-testid="card-eval_report"]`, `[data-testid="eval-verdict"]`, `[data-testid="eval-check"]`; `[data-testid="preview-eval-panel"]` |
| Canvas tab (World Canvas, W2) | workspace 画布 | `[data-testid="canvas-tab"]`, heading `World Canvas`, revision `[data-testid="canvas-revision"]` (`修订 N`), asset tools `[data-testid="canvas-asset-tools"]` (`上传素材`, mock AIGC `canvas-aigc-prompt` / `canvas-aigc-submit` `生成（mock）`), `canvas-add-group` (`新建分组`), `canvas-refresh` (`刷新`), `canvas-fit-view` (`适应视图`), graph `[data-testid="canvas-flow"]` `.react-flow__node` (desktop; default project projects 4 bot nodes), list `[data-testid="canvas-list-item"]` (narrow) |
| Eval page (Eval 2.0, W2) | `/eval` | `[data-testid="eval-page"]`, heading `评测`, subtitle `Eval 2.0：产物评测 / Agent 评测套件、运行报告、门禁、裁判分歧与人工反馈。`, tabs `eval-tab-artifact` (`产物评测`) / `eval-tab-agent` (`Agent 评测`), mock toggle `[data-testid="eval-mock-toggle"]` (`使用 mock 运行`), suites `[data-testid="suite-list"]` / `suite-card[data-suite-id]` with `data-suite-status` (`ready`/`planned`, button `suite-run-<id>` disabled when planned), gate summary `[data-testid="gate-table"]` / `gate-status` (`未知` when unrun), runs `[data-testid="runs-panel"]` / `run-list` / `run-row`; empty `暂无评测运行` |
| Other pages | `/projects`, `/agents`, `/skills`, `/schedules`, `/connectors`, `/console` | root testids `projects-page`, `agents-page` (4 `[data-testid="agent-list-item-<key>"]`), `skills-page`, `schedules-page`, `connectors-page` (`toolkit-card-gmail`, `connect-toolkit-gmail`, `connector-auth-card`, `connector-auth-link`, `refresh-accounts`), `console-page` (`console-health`, tabs `console-tab-<id>`, `needs-you-panel`, `needs-you-list`, `needs-you-item[data-kind]`, OAuth `needs-you-oauth-link` / `needs-you-oauth-connectors`) |

Waiting rules: prefer element/state waits over sleeps (`waitForSelector`, Playwright role locators, `waitForURL`). For SSE-driven content wait for the card testid/`data-card-state` or message status; for the preview iframe wait for `[data-testid="preview-iframe"]` then `frameLocator('[data-testid="preview-iframe"]').locator("h1")` (the UI has a 12s iframe load timeout with retry).

### Local app-subdomain transport (labeled stand-in)

In deployment, `pv-*` and `<slug>` are real HTTPS subdomains. Locally the backend listens on `http://127.0.0.1:<WEB_PORT>` and `app_url()` returns `https://<label>.<PUBLIC_APP_DOMAIN>`. `drive.mjs` installs a Playwright `context.route("**/*")` that forwards only `*.alfred-develop.online` requests to the local backend with the original `Host` header (same role as DNS/TLS/Ingress). All responses — app HTML, `/sdk.js`, `/api/apps/{namespace}/state` — come from the real backend; nothing about app state is mocked. This transport mapping is a **local stand-in** and must be named in evidence. Without it, use `curl -H 'Host: <slug>.alfred-develop.online' http://127.0.0.1:<WEB_PORT>/...`.

### API curl auxiliaries

```bash
source <run-dir>/env.sh
TOKEN="$(awk '$6 == "sa_owner" { token = $7 } END { print token }' "$OWNER_COOKIE_FILE")"
PROJECT="$(jq -r '.default_project.id' <run-dir>/bootstrap.json)"
BASE="http://localhost:$WEB_PORT"

# bootstrap / session / home (write requests need Origin for dashboard domain)
curl -sS -c "$OWNER_COOKIE_FILE" -X POST "$BASE/api/session/bootstrap"
curl -sS -H "Cookie: sa_owner=$TOKEN" "$BASE/api/session"
curl -sS -H "Cookie: sa_owner=$TOKEN" "$BASE/api/home"
curl -sS -H "Cookie: sa_owner=$TOKEN" -H "Origin: $BASE" -H 'Content-Type: application/json' \
  -d '{"content":"做一个山野咖啡预约页"}' "$BASE/api/home/messages"
curl -sS -H "Cookie: sa_owner=$TOKEN" "$BASE/api/projects/$PROJECT/overview"

# publish / unpublish (only verified versions; preview-link also exists)
curl -sS -H "Cookie: sa_owner=$TOKEN" "$BASE/api/projects/$PROJECT/publish"
curl -sS -X POST -H "Cookie: sa_owner=$TOKEN" -H "Origin: $BASE" -H 'Content-Type: application/json' \
  -d '{"version_id":"<vid>","entry_route":"/","slug":"my-app"}' "$BASE/api/projects/$PROJECT/publish"
curl -sS -X POST -H "Cookie: sa_owner=$TOKEN" -H "Origin: $BASE" -H 'Content-Type: application/json' \
  -d '{}' "$BASE/api/projects/$PROJECT/unpublish"

# app Host + atomsdb (use Host header instead of real DNS)
curl -sS -H 'Host: my-app.alfred-develop.online' "http://127.0.0.1:$WEB_PORT/"
curl -sS -H 'Host: my-app.alfred-develop.online' "http://127.0.0.1:$WEB_PORT/sdk.js"
curl -sS -X PUT -H 'Host: my-app.alfred-develop.online' -H 'Content-Type: application/json' \
  -d '{"client_id":"curl-client","value":{"name":"林小满"}}' \
  "http://127.0.0.1:$WEB_PORT/api/apps/my-app/state/booking%3A1"
curl -sS -H 'Host: my-app.alfred-develop.online' \
  "http://127.0.0.1:$WEB_PORT/api/apps/my-app/state?client_id=curl-client"

# read-only DB proof
psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d "$PG_DB" -X -A -F '|' -c \
  "SELECT namespace, key, value FROM app_state WHERE namespace='my-app';"
```

Rules: journey main paths MUST go through the real UI. API/curl is allowed for setup/cleanup or read-only side-effect checks (and for the auxiliary API probe above), never to impersonate a UI step. Do not call internal setters or test-only endpoints. Do not replace a failing UI step with a direct API call; report the failure and cause.

## Evidence

Default location: `docs/implementation/evidence/<milestone>/<run>/` for gate runs (this S1-08 run: `docs/implementation/evidence/s1/verify-skill/`). The driver accepts `--evidence-dir`; keep directories small and commit text + a few PNGs, never temp DBs/node_modules/cache.

Capture for every proof:

- **Actions + resulting state**: full-viewport screenshots (1280×900, PNG) of the feature before/after, plus `innerText`/DOM snapshots (`*.txt`).
- **Machine result**: `result.json` (feature, passed, steps, browser version/executable, transport stand-in note, URLs, timings).
- **Commands + exit codes**: `e2e-commands.txt` from `scripts/verify-e2e.sh`, or saved outputs for manual runs.
- **API responses**: raw status + body excerpts (`http-*.txt`), app Host headers/CSP/no-store checks.
- **Logs**: excerpts of `web.log`, `worker.log`, `sandbox.log`, `db-setup.log`, `postgres.log` (`server-logs-tail.txt`).
- **DB side effects**: `psql` queries (`db-*.txt`) — versions, projects, artifacts, `app_state` rows, `project_events`, owners/projects/agent templates.
- **Doctor**: passing output (`doctor-ok.txt`) and negative demos where relevant (`doctor-port-not-up.txt`, `doctor-health-not-ready.txt`, `doctor-provider-missing.txt`); `verify-e2e.sh` also snapshots `environment.txt` (git HEAD/branch, versions, ports, health JSON, PIDs) before cleanup.

Proof standards: exercise the real user path; verify side effects (DB rows / events / artifact / app_state), not only the final screen; wait on observable states; report unreached paths with the attempted command and unmet precondition instead of weakening assertions; a skipped entry point is not verified via another path. Mocks/stand-ins are allowed **only** at an existing production boundary (external LLM, local transport for wildcard subdomains) and must be labeled; `scripts/seed_precondition.py` is an explicit precondition seed (verified version + artifact), not a tested feature. Cleanup must never delete evidence.

## Cleanup

`scripts/cleanup.sh [--run-id ID]` (idempotent):

- Reads recorded PIDs from `.tmp/verify/<id>/pids/{web,worker,sandbox}.pid`, verifies the live process command still matches (`uvicorn app.main:app`, `app.worker`, `lib/server.js`), sends `TERM` then `KILL` only to those PIDs. Never kills by name (`pkill`/`killall` forbidden).
- Stops PostgreSQL: isolated mode via `pg_ctl -D <run-dir>/pgdata stop -m fast`; `local_pg` mode via `PGPORT=<port> ./scripts/local_pg.sh stop` only when this run created the cluster (marker `local_pg_owned`), then removes `repo/.tmp/pgdata` + `repo/.tmp/postgres.log`.
- Removes the run directory (env, cookie jar, `DATA_DIR`, isolated pgdata, logs) and `.tmp/verify/current` pointer; reports any unexpected listener on the run's ports without killing it.
- Leaves `docs/implementation/evidence/**` and repo files untouched. After cleanup, `doctor.sh` (no run) reports the instance as not launched and ports as free; confirm with `lsof -nP -iTCP:<port> -sTCP:LISTEN`.

## Helpers

All scripts are executable under `.agents/skills/verify-super-atoms/scripts/`:

| Script | Usage | Purpose |
|---|---|---|
| `launch.sh` | `scripts/launch.sh [--run-id ID] [--web-port N] [--sandbox-port N] [--pg-port N] [--pg-db NAME] [--warm-sandbox]` | Start Postgres + migrate/seed + sandbox + worker + web + bootstrap; wait until ready. |
| `doctor.sh` | `scripts/doctor.sh [--run-id ID]` | Read-only PASS/FAIL health diagnosis with fixes; exit 0/1. |
| `start-service.sh` | `scripts/start-service.sh <web\|worker\|sandbox> [--run-id ID]` | Restart one service of an existing run. |
| `drive.sh` | `scripts/drive.sh --feature <publish-atomsdb\|eval-or-canvas\|pages> [--evidence-dir DIR] [--run-id ID]` | Run a mapped journey with Playwright and write evidence. Other mapped features fail with explicit precondition/blocker reasons. |
| `seed_precondition.py` | `(source <run-dir>/env.sh && .venv/bin/python scripts/seed_precondition.py --project-id <id>)` | Explicit precondition seed: verified version + static atomsdb app artifact + head pointer (stand-in for Nova/Pip). Never calls test endpoints. |
| `cleanup.sh` | `scripts/cleanup.sh [--run-id ID]` | Idempotent teardown of only this run's PIDs/ports/temp data. |
| `verify-e2e.sh` | `scripts/verify-e2e.sh [--feature eval-or-canvas] [--evidence-dir DIR] [--run-id ID]` | Orchestrates launch → doctor → drive → cleanup and logs each command/exit code (`e2e-commands.txt`). |
| `drive.mjs` | invoked by `drive.sh` | Node/Playwright driver with local Host transport mapping and DB/HTTP evidence capture. |

Syntax checks (run after editing scripts): `bash -n scripts/*.sh`, `python -m py_compile scripts/seed_precondition.py`, `node --check scripts/drive.mjs`.

## Stand-ins, limits and known gaps

- **No paid external LLM calls.** `SYSTEM_LLM_API_KEY` is a local placeholder so the provider seed and `/health/ready` work; it must not be used for real generation. Journeys that need generation (`home-generate-preview`, `iterate-versions`) require either a real Provider or a loopback OpenAI-compatible stand-in configured through the real `SYSTEM_LLM_*` boundary (document it). Verified journeys without an LLM: `eval-or-canvas` (W3/GATE-FINAL: Eval 2.0 + World Canvas), `pages` (W3/GATE-FINAL: page sweep + narrow shell + connector OAuth → Console NeedsYou) and `publish-atomsdb` (S1-09, re-run at GATE-FINAL); no external LLM was called.
- **Precondition seed.** `seed_precondition.py` inserts the verified version + artifact the Nova/Pip pipeline would have produced (stand-in). It is not the tested feature; evidence labels it.
- **Local app-subdomain transport.** Playwright context routing maps `https://*.alfred-develop.online` to the local backend with the original `Host` header (local stand-in for Ingress/DNS/TLS). Not a mock of app logic. Deployed targets use real DNS/TLS and need no route handler.
- **Version APIs (resolved in S1-09).** Pre-S1-09 (`af52e79`) lacked the version read APIs, so PreviewTab failed with `版本列表加载失败 / Not Found`; S1-09 (`b588728`) added `GET /api/projects/{id}/versions`, `/versions/tree`, `GET /api/versions/{id}` (`/files`, `/diff`) and `POST .../restore`. Re-run on `b588728` passed the full `publish-atomsdb` journey through the real UI. Historical blocker evidence is kept in `docs/implementation/evidence/s1/verify-skill/history-pre-s1-09/`; never weaken a journey or patch product code from this skill.
- **Restore UI:** `POST /api/projects/{pid}/versions/{vid}/restore` exists in the S1-09 backend, but the S1-07 frontend still has no restore control (only listens for `version.restored` SSE). Version list/selection works; see `features/iterate-versions.md`.
- **Evidence layout:** canonical runs (`e2e-commands.txt`, `result.json`, `environment.txt`, screenshots, DB/HTTP dumps) live at the root of `docs/implementation/evidence/s1/verify-skill/`; superseded pre-S1-09 blocker evidence is under `history-pre-s1-09/`.
- **Eval and Canvas are real W2 features (GATE-FINAL skill update, 2026-12-28):** `/eval` is Eval 2.0 (suites/gates/runs/disagreements/feedback, W2-06/W2-F4); workspace `画布` is World Canvas (projected bot/version/card/asset nodes, upload, mock AIGC, optimistic revision, W2-02/W2-F1). The old S1 placeholder text (`画布占位`, `W2-F1`, `裁判审计占位`) is gone; `eval-or-canvas` now drives the current pages. `pages` drives the 1280×900 page sweep + 390×844 narrow shell + connector OAuth → Console `待你处理` OAuth links. W3-02 removed the "需要更宽的窗口" placeholder in favor of the narrow shell/slide-over nav; W2-N2 added direct OAuth authorize/connectors links in Console NeedsYou.
- **HITL UI exists; paused-run resume needs the agent runtime.** Approval/question cards render from persisted cards and call the real `/api/requests/{id}/respond`; a real UI journey needs a paused Ticket/Request (tool approval or seeded request) and the worker's `resume_requirement` path requires an Agno paused run. Unit/integration tests cover pause/resume (`tests/test_pipeline_s1_04.py`, `tests/agent_runtime/test_hitl.py`).
- **builder-sandbox npm cache** is absent in a fresh checkout (`builder_sandbox/.cache` is gitignored); `/healthz` works without it, but actual build requests require `cd builder_sandbox && npm run warm-cache` (network). This run did not call the sandbox build endpoint.
- **Environment assumptions:** macOS arm64 (Darwin 27.2.0), Node v26.8.1 (>=22.12 required), pnpm 10.11.0, uv 0.12.13, PostgreSQL 16.16 (`initdb`/`pg_ctl`/`psql`), Playwright module 1.63.0, Chromium headless shell 1255 (159.0.8154.6). Linux CI/dev needs the same tools and a Chromium path (`VERIFY_CHROMIUM_PATH`).
- **GATE-FINAL skill maintenance (2026-12-28, base `main@805a10a`):** updated `scripts/drive.mjs` + `features/eval-or-canvas.md` + new `features/pages.md` + this file for W2/W3 UI (Eval 2.0, World Canvas, narrow shell, Agents, Console OAuth NeedsYou). No business code changed. Evidence: `docs/implementation/evidence/final/gate-final/`.
- **Maintenance:** run `/maintain-verification-skill` at each gate; update `features/*.md` selectors/preconditions, re-run `scripts/verify-e2e.sh --feature <...>`, and keep `docs/implementation/evidence/<milestone>/<run>/` updated. This skill is referenced by `docs/implementation/plan.md` §7.1/§7.2 for GATE-S1/W2/FINAL.
