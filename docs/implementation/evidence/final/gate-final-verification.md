# GATE-FINAL 验证证据（非 LLM 第一阶段）

> **日期**：2026-12-28（UTC 04:43–04:52Z 区间） · **issue**：#36 GATE-FINAL · **分支**：`gate-final`（base `main@805a10a`）
> **环境**：macOS arm64（Darwin 27.2.0）；Node v26.8.1 / npm 11.19.0 / pnpm 10.11.0 / uv 0.12.13 / PostgreSQL 16.16 / Playwright 1.63.0 / Chromium headless shell 159.0.8154.6
> **约束执行**：未调用真实 LLM/Composio/真实 OAuth；未改 Secret；未 push/PR；本地栈使用隔离端口（web 8125 / sandbox 8182 / PG 55435）并在结束后清理；证据脱敏（无 Cookie/token/密钥值）。
> **证据根目录**：[`gate-final/`](gate-final/)（81 文件 / 3.4 MB；日志 300K、publish-atomsdb 716K、eval-or-canvas 404K、pages 2.0M）

## 1. 命令与结果速查

| 类别 | 命令 | 结果 | 原始日志/证据 |
|---|---|---|---|
| 后端依赖 | `uv sync --frozen` | exit 0 | [`gate-final/logs/backend-sync.txt`](gate-final/logs/backend-sync.txt) |
| 后端 lint | `uv run ruff check .` | exit 0；`All checks passed!` | [`gate-final/logs/backend-ruff.txt`](gate-final/logs/backend-ruff.txt) |
| 后端测试 | `uv run pytest -q` | exit 0；**422 passed, 1 skipped** in 155.38s | [`gate-final/logs/backend-pytest.txt`](gate-final/logs/backend-pytest.txt) |
| 前端安装 | `cd frontend && pnpm install --frozen-lockfile` | exit 0（2.4s） | [`gate-final/logs/frontend-install.txt`](gate-final/logs/frontend-install.txt) |
| 前端类型 | `pnpm typecheck` | exit 0（`tsc -b --pretty false` 无输出） | [`gate-final/logs/frontend-typecheck.txt`](gate-final/logs/frontend-typecheck.txt) |
| 前端测试 | `pnpm test` | exit 0；**32 files / 207 tests passed**（11.64s） | [`gate-final/logs/frontend-test.txt`](gate-final/logs/frontend-test.txt) |
| 前端构建 | `pnpm build` | exit 0；入口 `dist/assets/index-nHXdp7Cn.js` **390.04 kB / gzip 124.56 kB**；无 >500 kB chunk 警告 | [`gate-final/logs/frontend-build.txt`](gate-final/logs/frontend-build.txt) |
| Sandbox | `cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm run warm-cache && npm test` | exit 0；**69 passed / 0 failed** | [`logs/sandbox-install.txt`](gate-final/logs/sandbox-install.txt)、[`sandbox-warm-cache.txt`](gate-final/logs/sandbox-warm-cache.txt)、[`sandbox-test.txt`](gate-final/logs/sandbox-test.txt) |
| Eval mock | `source .tmp/verify/gate-final-verify/env.sh && uv run python -m app.eval --suites triage-20,judge-12 --mock` | exit 0；`ok=true`；两 suite succeeded；3 gates pass | [`gate-final/logs/eval-mock.txt`](gate-final/logs/eval-mock.txt) |
| 本地栈 launch | `.agents/skills/verify-super-atoms/scripts/launch.sh --run-id gate-final-verify --web-port 8125 --sandbox-port 8182 --pg-port 55435 --pg-db super_atoms_gate_final` | exit 0 | [`gate-final/logs/launch.txt`](gate-final/logs/launch.txt) |
| 本地栈 doctor | `.agents/skills/verify-super-atoms/scripts/doctor.sh --run-id gate-final-verify` | exit 0；14 PASS | [`gate-final/logs/doctor.txt`](gate-final/logs/doctor.txt) |
| Journey publish | `drive.sh --feature publish-atomsdb --run-id gate-final-verify --evidence-dir .../publish-atomsdb` | exit 0；**12/12** | [`gate-final/logs/journey-publish-atomsdb.txt`](gate-final/logs/journey-publish-atomsdb.txt)、[`publish-atomsdb/`](gate-final/publish-atomsdb/) |
| Journey eval/canvas | `drive.sh --feature eval-or-canvas --run-id gate-final-verify --evidence-dir .../eval-or-canvas` | exit 0；**4/4** | [`gate-final/logs/journey-eval-or-canvas.txt`](gate-final/logs/journey-eval-or-canvas.txt)、[`eval-or-canvas/`](gate-final/eval-or-canvas/) |
| Journey pages | `drive.sh --feature pages --run-id gate-final-verify --evidence-dir .../pages` | exit 0；**6 步 / 15 路由** | [`gate-final/logs/journey-pages.txt`](gate-final/logs/journey-pages.txt)、[`pages/`](gate-final/pages/) |
| 本地栈 cleanup | `.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id gate-final-verify` | exit 0；端口/进程/临时目录归零 | [`gate-final/logs/cleanup.txt`](gate-final/logs/cleanup.txt)、[`doctor-post-cleanup.txt`](gate-final/logs/doctor-post-cleanup.txt) |
| 线上只读 | curl 命令见 [`gate-final/logs/online-check.txt`](gate-final/logs/online-check.txt) | 全部符合预期（见 §4） | [`gate-final/logs/online-check.txt`](gate-final/logs/online-check.txt) |
| 仓库/文档 | secret 扫描、`.env.example` 覆盖、链接检查、可见性、main 同步 | 见 §5 | [`gate-final/logs/repo-checks.txt`](gate-final/logs/repo-checks.txt) |
| 文档修正后复查 | 链接检查 + stale 文案 grep + secret 扫描 | 68 文件 / 292 条相对链接 / 0 缺失；secret 仅夹具/占位符 | [`gate-final/logs/repo-checks-post-doc-fix.txt`](gate-final/logs/repo-checks-post-doc-fix.txt) |
| Skill 语法 | `node --check .agents/skills/verify-super-atoms/scripts/drive.mjs && bash -n .agents/skills/verify-super-atoms/scripts/drive.sh` | `SYNTAX_OK` | 终端输出（本记录） |

**基线差异说明**：任务基线后端 `421 passed / 1 skipped`；本次 `main@805a10a` 实测 `422 passed / 1 skipped`，差的 1 个是 W3-02（`d5e3a1f`）新增的 N1 测试 `tests/test_w2_05_providers.py::test_mock_media_provider_allows_omitted_or_empty_api_key_ref`（`git diff 1497b5f..d5457c0 -- tests` 确认），无失败/跳过变化。前端 32 files/207、sandbox 69/69、eval mock 指标与 W3 基线一致。

## 2. verify-super-atoms 本地真实栈

### 2.1 launch / doctor

```text
$ launch.sh --run-id gate-final-verify --web-port 8125 --sandbox-port 8182 --pg-port 55435 --pg-db super_atoms_gate_final
[verify] ports: web=8125 sandbox=8182 postgres=55435 db=super_atoms_gate_final
[verify] starting PostgreSQL via scripts/local_pg.sh (isolated port 55435 / db super_atoms_gate_final)
[verify] running app.db setup (alembic upgrade head + procrastinate schema + seed)
[verify] launched run gate-final-verify
[verify]   web:       http://localhost:8125  (/health/ready: ok, SPA: served)
[verify]   sandbox:   http://127.0.0.1:8182/healthz
[verify]   worker:    pid 28316
[verify]   bootstrap: default project c3509964-e6c4-4e9e-8a44-4c765740b359
```

```text
$ doctor.sh --run-id gate-final-verify
INFO  build: 805a10af7291053f31e1c03596aae7bd91dd67fb (805a10a) branch=gate-final
PASS  run_state / postgres / migrations (head 0002_idempotency_keys) / web_process / web_port /
      web_live (200 alive) / web_ready (200 ready: database,migrations,system_provider,asset_store ok) /
      frontend_dist / spa / sandbox_process / sandbox_port / sandbox_healthz (chromium ok) /
      worker / system_provider (rows=1) / owner_session (200 authenticated)
doctor: all checks passed
```

完整输出：[`logs/launch.txt`](gate-final/logs/launch.txt)、[`logs/doctor.txt`](gate-final/logs/doctor.txt)、[`logs/environment.txt`](gate-final/logs/environment.txt)（`/health/ready`、`/healthz`、工具版本、PIDs 演进前快照）。

### 2.2 journeys 输出

`publish-atomsdb`（12/12，真实浏览器；V1 为标注 precondition seed）：

```text
[drive] PASS bootstrap-home: first visit bootstrapped anonymous owner and rendered home
[drive] PASS open-workspace: navigated to /projects/65e17405-7dd8-41cd-b8e9-1806946c0d2b via nav project list
[drive] PASS precondition-seed: seeded verified V1 efdbb0c8-565f-4fad-ba7b-333563d4b229 + dist artifact (stand-in)
[drive] PASS preview-tab-version: version selector lists V1 已验证 and selects efdbb0c8-...
[drive] PASS preview-iframe: preview link https://pv-7b4e6b260fefdc71.alfred-develop.online rendered iframe heading "山野咖啡 · 本地验证应用"
[drive] PASS publish-ui: published efdbb0c8-... as shanye-verify -> https://shanye-verify.alfred-develop.online
[drive] PASS host-routing-check: app Host serves dist/sdk.js with CSP+no-store; dashboard Host rejects /api/apps with 404
[drive] PASS atomsdb-write-ui: published app UI wrote booking: key via window.atomsdb.set and rendered 林小满 · 19:30
[drive] PASS atomsdb-reload-persist: reloaded published app; booking record persisted via real atomsdb API + localStorage client_id
[drive] PASS db-app-state: DB app_state row contains the booking written through the browser
[drive] PASS unpublish-ui: clicked 下线 + 确认下线; panel shows 未发布 and published link removed
[drive] PASS unpublish-404-and-data-retained: published host returns 404 app_not_found; app_state row retained in DB
```

`eval-or-canvas`（4/4，更新后的 W2/W3 UI）：

```text
[drive] PASS bootstrap-home: first visit bootstrapped anonymous owner and rendered home
[drive] PASS eval-page: Eval 2.0 rendered: ready suites triage-20/judge-12, planned build-5 disabled, 5 gates 未知, empty runs
[drive] PASS world-canvas: workspace 画布 tab renders World Canvas (修订 2) with 4 projected nodes
[drive] PASS db-side-effect: DB shows 4 owner(s), default project SA, 4 seeded agent templates, 4 canvas bot nodes
```

`pages`（6 步 / 15 路由 / 18 张截图）：

```text
[drive] PASS agents-page: /agents lists 4 configured agents (milo, nova, pip, scout)
[drive] PASS connectors-oauth: connect-toolkit-gmail created a pending mock OAuth request with auth link via real API
[drive] PASS console-needs-you-oauth: Console 待你处理 renders OAuth item with 打开授权链接 + 去连接器页面 (W2-N2)
[drive] PASS narrow-workspace: 390×844 workspace switches between 聊天 and 工作区 without horizontal overflow
[drive] PASS narrow-nav-drawer: 390×844 slide-over nav opens with 11 links and closes with Escape
[drive] PASS db-side-effect: DB shows 1 pending OAuth request and 4 canvas bot nodes
```

`pages-audit.json` 汇总：`errors=[]`、`overflowCount=0`、`unnamed=0`、`unlabeled=0`、`missingAlt=0`（15 条路由记录：1280×900 `/`、`/projects`、`/projects/:id`、`/projects/:id/issues`、`/agents`、`/skills`、`/schedules`、`/connectors`、`/console`、`/eval` + 390×844 `narrow-home`、`narrow-workspace`、`narrow-agents`、`narrow-console`、`narrow-eval`）。

### 2.3 无 LLM / 无外部调用证明

- 本地 DB 最终计数（[`logs/db-post-run.txt`](gate-final/logs/db-post-run.txt)）：`owners=5`、`projects=4`、`versions=1`（seed）、`app_state=1`、`llm_calls=0`、`tool_calls=0`、`eval_runs=2`（mock）。
- 服务日志（`logs/web.log`、`logs/worker.log`、`logs/sandbox.log`）：`ERROR|Traceback` 计数 **0 / 0 / 0**；worker 中出现 `schedule_scan_periodic[1] ended with status: Success`、`schedule_scan completed ... created_count:0`、`watchdog_tick_periodic`/`dispatch_outbox_periodic` Success（W2-S1 修复的本地复验）。
- 日志与证据中无 Cookie/token/密钥值（`cookie-meta.json` 只记录属性与 value 长度）。

### 2.4 Eval mock 详细结果

```text
triage-20: succeeded, id f99a23e1-0318-4a9c-a198-81802b1edbdb, n=20, f1=1.0, explicit_request_compliance=1.0
judge-12:  succeeded, id 22e9e0a3-602b-412c-85f5-71a0c1b86839, n=12, agreement_rate=1.0, misreleased=0, misrelease_rate=0.0
gates: triage-20 f1>=0.9 pass; triage-20 explicit_request_compliance>=1.0 pass; judge-12 misrelease<=1/12 pass
failed_gates=[] unknown_gates=[] exit_code=0
```

完整 JSON：[`logs/eval-mock.txt`](gate-final/logs/eval-mock.txt)。

### 2.5 cleanup 复核

```text
$ cleanup.sh --run-id gate-final-verify
[verify] stopping web (pid=28317) / worker (pid=28316) / sandbox (pid=28315)
[verify] stopping local_pg cluster started by this run (port 55435)
[verify] cleanup complete for run gate-final-verify
```

- 复核：`lsof -nP -iTCP:8125/8182/55435 -sTCP:LISTEN` 无输出；`ps aux | grep -E "uvicorn app.main|app.worker|lib/server.js"` 无残留；`.tmp/verify/gate-final-verify` 与 `.tmp/pgdata` 均已移除。
- `doctor.sh`（无 run）按预期 exit 1（报告实例未启动、Provider/owner session 无 run 可查），[`logs/doctor-post-cleanup.txt`](gate-final/logs/doctor-post-cleanup.txt)。

## 3. 截图清单

### 3.1 `publish-atomsdb/`（真实浏览器，8 张）

| 文件 | 内容 |
|---|---|
| `01-home-bootstrap.png` | 首次访问首页、匿名 bootstrap（HttpOnly `sa_owner`）与默认项目行 |
| `02-preview-iframe.png` | 预览 tab：`V1 · 已验证`、`pv-7b4e6b260fefdc71` iframe 加载“山野咖啡 · 本地验证应用” |
| `03-published-panel.png` | 发布面板：`已发布`、`https://shanye-verify.alfred-develop.online`、成功提示 |
| `04-published-app-empty.png` | 已发布应用首页（`window.atomsdb` 存在、初始空） |
| `05-published-app-written.png` | 填写姓名/时段并提交后：`预约已保存` + `林小满 · 19:30` |
| `06-published-app-after-reload.png` | 刷新后记录仍在（localStorage client_id 稳定、atomsdb 持久化） |
| `07-unpublished-panel.png` | 下线确认后的面板：`未发布`、链接消失、`已下线` 提示 |
| `08-published-app-404.png` | 下线后访问 `https://shanye-verify…` 的浏览器 404 页 |

文本/DB/HTTP 附件：`home-page.txt`、`preview-tab.txt`、`publish-panel.txt`、`http-app-host.txt`、`app-before-write.txt`、`app-after-write.txt`、`app-after-reload.txt`、`db-after-publish.txt`、`unpublish-panel.txt`、`http-after-unpublish.txt`、`db-after-unpublish.txt`、`cookie-meta.json`、`precondition-seed.txt`、`result.json`、`server-logs-tail.txt`。

### 3.2 `eval-or-canvas/`（3 张）

| 文件 | 内容 |
|---|---|
| `00-home-bootstrap.png` | 首访首页 bootstrap |
| `01-eval-page.png` | `/eval` Eval 2.0 页面（Agent tab / triage-20 ready、门禁 `未知`、空运行） |
| `02-canvas.png` | 工作区画布 tab：World Canvas、`修订 2`、4 个投影节点、素材工具（含 mock AIGC） |

文本/DB 附件：`eval-page.txt`、`canvas-tab.txt`、`db-evidence.txt`、`result.json`、`server-logs-tail.txt`。

### 3.3 `pages/`（18 张，1280×900 + 390×844）

- 1280×900：`01-home.png`、`02-projects.png`、`03-workspace.png`、`04-issues.png`、`05-agents.png`、`06-skills.png`、`07-schedules.png`、`08-connectors.png`、`09-connectors-oauth.png`（Gmail 连接 → OAuth 待授权卡片）、`10-console.png`、`11-console-oauth.png`（待你处理 OAuth 项 + 打开授权链接/去连接器页面）、`12-eval.png`。
- 390×844：`13-narrow-home.png`、`14-narrow-workspace.png`（工作区 tab 切换）、`15-narrow-agents.png`、`16-narrow-console.png`、`17-narrow-nav-drawer.png`（抽屉 11 链接）、`18-narrow-eval.png`。
- 附件：`pages-audit.json`（15 路由的 a11y/溢出/错误审计）、`connectors-oauth.txt`、`console-needs-you.txt`、`db-evidence.txt`、`result.json`、`server-logs-tail.txt`。

## 4. 线上只读终检原文摘要

完整输出：[`logs/online-check.txt`](gate-final/logs/online-check.txt)（2026-12-28T04:48:13Z）。

```text
GET /health/ready -> HTTP 200 application/json 230B
{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"…","adapter":"deepseek","default_model":"deepseek-chat"}}
GET /health/live  -> HTTP 200 application/json 42B {"status":"alive","service":"super-atoms"}
GET /             -> HTTP 200 text/html 601B (title Super Atoms, id="root", entry /assets/index-nHXdp7Cn.js); HSTS present
GET /assets/index-nHXdp7Cn.js -> HTTP 200 text/javascript 390049B
GET /skills/foo   -> HTTP 404 application/json {"error":{"code":"not_found",...}}
GET /api/nope     -> HTTP 404 application/json {"error":{"code":"not_found",...}}
GET /api/projects (no cookie) -> HTTP 401 application/json {"error":{"code":"unauthenticated",...}}
GET /api/apps/foo/state (dashboard host) -> HTTP 404 application/json {"error":{"code":"namespace_host_mismatch",...}}
GET https://pv-nonexistent-gatefinal.alfred-develop.online/ -> HTTP 404 application/json {"error":{"code":"app_not_found",...}}
GET https://nonexistent-gatefinal.alfred-develop.online/    -> HTTP 404 application/json {"error":{"code":"app_not_found",...}}
ghcr.io/alfredchaos/super-atoms-web:d5457c058c262441e1d2917d4a4bb718b91ef20b     -> HTTP/2 200; digest=sha256:16d3edb581567f9fcc621c9049d9dd320c4c2d44b549c834ba43e75369f87bcc
ghcr.io/alfredchaos/super-atoms-sandbox:d5457c058c262441e1d2917d4a4bb718b91ef20b -> HTTP/2 200; digest=sha256:26776f9a18d51d9d6bcea5cb80911c7aeec6933327d7e758f53e8756f7217cda
```

- `pv-*`/`<slug>` 正向路由（预览 200 + `/sdk.js` + atomsdb PUT/GET；发布 200 + `/sdk.js`/`/assets/app.js` + atomsdb PUT/GET/LIST 持久化；CSP/nosniff/no-store/无 `Set-Cookie`）引用 [`docs/implementation/deploy-log.md`](../../deploy-log.md) §14.3 的 d5457c0 复测记录；本次只读复测了未知 `pv-*`/`<slug>` 的 404 `app_not_found`。未在线上创建新 owner、未写线上数据。
- `git diff --name-only d5457c0..main` → `docs/implementation/deploy.md`、`docs/implementation/evidence/final/w3-04-deploy-smoke.txt`、`docs/implementation/evidence/final/w3-04-unmet.md`（仅部署记录，无代码/配置差异）。

## 5. 仓库 / 提交材料 / 安全扫描

完整输出：[`logs/repo-checks.txt`](gate-final/logs/repo-checks.txt)。

- **跟踪的 env 文件**：仅 `.env.example`、`spikes/t0-02-procrastinate/.env.example`；`.env` 未跟踪。
- **secret 模式扫描**（排除 lockfile）：无真实密钥；命中仅为 `tests/test_logging_redaction.py`（`sk-abcdef1234567890`、`Bearer secret-token-987654` 等脱敏测试夹具）、`tests/test_errors_and_middleware.py` 夹具、`tests/test_w3_security_host_cookie.py` 的 `sa_owner=not-a-real-token`；均为测试假值。
- **连接串/密钥赋值**：仅本地占位符/临时库/文档示例（`local-verify-placeholder-not-a-real-key`、`docs-eval-placeholder-not-real`、`127.0.0.1` 临时库）；无真实凭据。
- **个人邮箱/手机号**：无命中（仓库内邮箱均为 `example.com` 合成 mock 数据）。
- **`.env.example` 覆盖**：`settings_fields=29 env_keys=32 missing_in_env=[] env_not_settings=['ASSET_MAX_BYTES','BUILDER_SANDBOX_TIMEOUT_SECONDS','GITHUB_TOKEN']`；三者均在代码中经 `os.environ` 读取（`app/domain/assets.py`、`app/worker/sandbox.py`、`app/domain/skills.py`）。
- **文档相对链接**：`files=67 relative_links=277 bad=0`（README、THIRD_PARTY_NOTICES、docs 非证据 md、verify skill 文档）。
- **仓库可见性/同步**：`{"isPrivate":false,"visibility":"PUBLIC"}`；`main == origin/main == 805a10af7291053f31e1c03596aae7bd91dd67fb`（只 fetch，未 push）。
- **新增证据脱敏**：对 `docs/implementation/evidence/final/gate-final` 的 `sk-…/ghp_…/sa_owner=…/Bearer …/PRIVATE KEY` 扫描只命中 `logs/repo-checks.txt` 中引用的测试夹具行，无真实 Cookie/token/密钥值。
- **交付文档一致性修正（后续提交）**：原发现（README:8/160/161/180、demo-script:8/68、submission-checklist:11/72 的旧 SHA/旧测试数/旧窄屏占位表述）已按当前实际状态修正（部署 `d5457c0`、pytest 422/1、前端 32/207、窄屏 W3-02、真实 LLM E2E 未验证 / item 137 待决策）；修后复跑链接检查 68 文件/292 条 0 缺失，stale-grep 仅剩“已移除旧占位”的否定性说明，secret 扫描仅测试夹具/占位符（[`logs/repo-checks-post-doc-fix.txt`](gate-final/logs/repo-checks-post-doc-fix.txt)）。详见 [`docs/implementation/gate-final.md`](../../gate-final.md) §5.3。

## 6. verify-super-atoms 更新记录（仅 skill 文档/脚本）

| 文件 | 改动 |
|---|---|
| `scripts/drive.mjs` | 重写 `runEvalOrCanvas` 为当前 Eval 2.0（tabs/suites/gates/runs/mock toggle）+ World Canvas（World Canvas 标题、`修订 N`、`.react-flow__node` ≥4、mock AIGC、DB bot 投影）；新增 `auditPage` + `runPages`（10 个 1280×900 路由审计 + 真实 connector OAuth → Console NeedsYou OAuth 链接/W2-N2 + 390×844 窄屏壳层/抽屉/工作区切换/Agents/Console/Eval + DB OAuth/bot 断言）；`main` 分发新增 `feature === "pages"` |
| `scripts/drive.sh` | 帮助注释新增 `pages` 与更新 `eval-or-canvas` 描述 |
| `SKILL.md` | selector 表更新：Global nav、Narrow shell、Workspace narrow、Canvas（World Canvas）、Eval（Eval 2.0）、其他页面（Projects/Agents/Skills/Schedules/Connectors/Console NeedsYou）；`drive.sh` 功能列表加 `pages`；替换 “Eval and Canvas are placeholders in S1” 为 W2/W3 现状；补充 W3-02/W2-N2/GATE-FINAL 维护说明 |
| `features/eval-or-canvas.md` | 全量更新为 Eval 2.0 + World Canvas 的当前行为、驱动步骤、证据与 Gotchas（移除旧占位断言） |
| `features/pages.md`（新增） | 页面扫描、Agents、Connector OAuth、Console NeedsYou OAuth、窄屏壳层/抽屉/工作区切换的四段 feature 文档与 Gotchas |
| `features/README.md` | 更新基线为 `main@805a10a`（W3/GATE-FINAL）；补充窄屏壳层说明；更新 eval-or-canvas 描述；新增 pages 条目；drive 列表加 `pages` |

语法与实跑验证：`node --check scripts/drive.mjs`、`bash -n scripts/drive.sh` 通过；更新后的 `eval-or-canvas`（4/4）与 `pages`（6 步/15 路由）在真实本地栈通过（§2.2）。未改业务代码。

## 7. 复现注意事项 / 偏差

- **真实 LLM/Composio 一律未调用**：`home-generate-preview`、`hitl-approval-question`、`iterate-versions` 仍按 skill 报 blocked 原因（需真实/loopback Provider 与暂停 run），本次未运行、未伪造通过。
- **后端 422 vs 基线 421**：W3-02 N1 新增 1 个测试（见 §1 说明）。
- **publish-atomsdb 的 seed**：V1 由 `seed_precondition.py` 写入（明确标注 stand-in）；预览/发布/atomsdb/下线均为真实 UI + 真实后端 + PostgreSQL。
- **本地子域传输**：`*.alfred-develop.online` 由 Playwright `context.route` 映射到本地端口的原始 Host 头（本地替代 DNS/TLS/Ingress，非业务 mock），证据 `result.json` 均带 `transport_stand_in` 说明。
- **`eval-or-canvas` 的 `/eval` 空运行状态**：在 `pages` 与 `eval-or-canvas` 各自的全新匿名 owner 下均为空运行（全局运行仍为空）；`eval mock` CLI 在 journeys 之后运行，写入了 2 条 `project_id=null` 的全局运行，不影响已完成的页面断言。
- **cleanup 后 `doctor.sh` exit 1**：无 run 状态下的预期行为（实例未启动），非失败。
- **线上负向 503**：未在线上执行（禁止改 Secret/配置），由离线测试与 doctor 负向用例覆盖；`/health/ready` 正向 200 四 ok 已实测。
- **未实际修改飞书**：字段清单见 `gate-final.md` §7。
