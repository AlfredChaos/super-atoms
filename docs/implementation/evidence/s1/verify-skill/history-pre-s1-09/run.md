# S1-08 verify-super-atoms — real-stack run evidence

- **日期**：2026-12-28
- **分支 / HEAD**：`s1-08-verify-skill` @ `af52e79041fb96485ea75aa574b260c76f5631b7`（base `main@af52e79`）
- **结论**：`verify-super-atoms` skill 已建立，并在真实本地栈上完成了 **launch → doctor → drive → evidence → cleanup** 全流程（`eval-or-canvas` journey 通过，cleanup 后无残留进程/端口，证据保留）。**主链 `publish-atomsdb` 的 UI journey 被一个真实产品缺陷阻断**：合并后的 S1 后端没有 `GET /api/projects/{project_id}/versions` / `GET /api/versions/{version_id}`（也没有 restore），S1-07 `PreviewTab` 因此显示 `版本列表加载失败 / Not Found`，无法进入发布面板。按任务边界未修改 `app/`/`frontend/`；复现与分诊证据见 `product-bug-missing-versions-api.md`。
- **证据目录**：`docs/implementation/evidence/s1/verify-skill/`（本目录：canonical 一键流程 `s1-08-canonical` + 手工排障/负向验证运行 `s1-08-real` 的日志与 bug 证据）。

## 1. 环境与启动

`environment.txt` 记录：

- macOS arm64 (Darwin 27.2.0)；GitHub repo worktree `/Users/alfredchaos/orca/workspaces/super-atoms/s1-08-verify-skill`。
- Node v26.8.1 / npm 11.19.0 / pnpm 10.11.0 / uv 0.12.13 / PostgreSQL 16.16 (Homebrew)。
- Playwright CLI/module 1.63.0；Chromium headless shell `chromium_headless_shell-1255`（`159.0.8154.6`）。Playwright 1.63 默认查找 `chromium_headless_shell-1243`，本机缓存只有 `1255/1228`，因此 `drive.mjs` 按缓存目录自动发现现有可执行文件（`VERIFY_CHROMIUM_PATH` 可覆盖），未下载新浏览器。
- 隔离端口：web `8123`、sandbox `8180`、PostgreSQL `55433`（db `super_atoms_verify`）；避开 `5432/55432/8000/8080`。数据目录为 `.tmp/verify/<run-id>/data`，运行环境与 cookie jar 都在 `.tmp/verify/<run-id>/`，cleanup 删除。
- 外部 LLM：**未调用**。`SYSTEM_LLM_API_KEY=local-verify-placeholder-not-a-real-key`（仅满足 seed/readiness 的本地占位符）。
- 前端构建：`cd frontend && pnpm install --frozen-lockfile && pnpm build` 成功（`frontend/dist/index.html` 601 B）；`builder_sandbox/npm ci --ignore-scripts --no-audit --no-fund` 成功。`builder_sandbox/.cache/npm-cache` 未预热（见限制）。
- Postgres 起始为仓库 `scripts/local_pg.sh`（`PGPORT=55433 PGDATABASE=super_atoms_verify`）；若 `.tmp/pgdata` 已存在则 helper 改用 run 目录内独立 `initdb` 集群，不触碰已有实例。

主要命令与结果：

| 命令 | 退出码 / 结果 |
|---|---|
| `scripts/doctor.sh`（launch 前） | 1；7 项 FAIL，明确报未启动运行、默认端口无监听、无 worker/sandbox/provider/owner session（同逻辑见 `cleanup-and-post-check.txt` 末尾） |
| `scripts/launch.sh --run-id s1-08-real` | 0；Postgres/迁移+seed/sandbox/worker/web 就绪，`/health/ready` 200、SPA 200、bootstrap 200 |
| `scripts/doctor.sh --run-id s1-08-real` | 0；全部 PASS（`doctor-ok.txt`，`environment.txt` 含 `/health/live|ready`、sandbox `/healthz` JSON） |
| `scripts/drive.sh --feature eval-or-canvas --run-id s1-08-real` | 0；4 步 PASS（`drive.txt`、`result.json`、`00-home-bootstrap.png`、`01-eval-placeholder.png`、`02-canvas-placeholder.png`、`eval-page.txt`、`canvas-tab.txt`、`db-evidence.txt`、`server-logs-tail.txt`） |
| `scripts/drive.sh --feature publish-atomsdb --run-id s1-08-real` | 1；bootstrap/workspace/seed 通过，Preview tab 因 `GET /versions` 404 失败（`blocked-publish-atomsdb-*`） |
| `scripts/verify-e2e.sh --feature eval-or-canvas --evidence-dir docs/implementation/evidence/s1/verify-skill --run-id s1-08-canonical` | 0；一键 launch→doctor→drive→cleanup，`e2e-commands.txt` 记录每条命令与 exit=0，产出 `result.json`、3 张截图、`db-evidence.txt`、`doctor-ok.txt`、`drive.txt`、`server-logs-tail.txt` |
| `scripts/cleanup.sh --run-id s1-08-real` | 0；仅停止记录的 web/worker/sandbox PID 与本次 local_pg；第二次执行输出 nothing to clean（幂等） |
| cleanup 后检查 | 端口 8123/8180/55433 无监听、无 uvicorn/worker/sandbox 进程、`.tmp/verify` 与 `.tmp/pgdata` 不存在；证据文件仍在（`cleanup-and-post-check.txt`） |

## 2. Doctor 负向验证（真实制造）

均在一次性本地运行中真实制造并恢复（日志在证据目录）：

1. **Provider 未 seed/不可用** — `UPDATE provider_configs SET enabled=false WHERE scope='system' AND kind='llm'`：`/health/ready` 503 `system_provider:"missing"`、bootstrap 503 `provider_not_configured`；doctor 报 `FAIL web_ready` + `FAIL system_provider (db rows=0)` 并给出 `app.db seed` 修复命令。恢复：`.venv/bin/python -m app.db seed` → doctor 全 PASS。（`doctor-provider-missing.txt`）
2. **Health 不就绪** — 停止 PostgreSQL（`scripts/local_pg.sh stop`）：`/health/ready` 503 `database:"error"`；doctor 报 `postgres`/`migrations`/`web_ready` FAIL。恢复：重启 Postgres；注意 Procrastinate worker 因 DB 断开退出，doctor 立即报 `worker` FAIL，`scripts/start-service.sh worker` 重启后全 PASS。（`doctor-health-not-ready.txt`）
3. **端口未起** — 只 `kill -TERM` 记录的 web PID：doctor 报 `web_process`/`web_port`/`web_live`/`web_ready`/`spa` FAIL（端口 8123 无监听）。恢复：`scripts/start-service.sh web` → doctor 全 PASS。（`doctor-port-not-up.txt`）

## 3. 真实用户路径 vs 前置 seed / stand-in

### 3.1 已通过的 journey：`eval-or-canvas`

- **真实用户路径**：新浏览器 context 首访 `/` → 前端 `BootstrapGate` 真实调用 `POST /api/session/bootstrap` 建立匿名 owner（HttpOnly cookie）→ 首页渲染 → 导航到 `/eval` 验证占位页 → 点击左侧项目链接进入 `/projects/<id>` → 点击 workspace `画布` tab 验证 ReactFlow 占位。无 API 替代 UI 步骤。
- **DB 副作用证据**：`db-evidence.txt` 查询 `owners`、`projects`（默认 `SA` 项目）、`agent_definitions WHERE is_template`（4 个模板），证明 bootstrap 真实落库。
- **无 stand-in/mock**：此 journey 不访问外部 LLM、app 子域或 sandbox build，不需要 transport 映射。
- **截图**：`00-home-bootstrap.png`、`01-eval-placeholder.png`、`02-canvas-placeholder.png`（1280×900 真实 Chromium）。
- **说明**：这是 S1 现有占位页面的真实回归 smoke，证明 skill 机制可用；它不是 GATE-S1 主链证明（见 §4）。

### 3.2 被阻断的 journey：`publish-atomsdb`

- **真实 UI 部分**：新 context bootstrap → 首页 → 点击 nav 项目链接进入 `/projects/<id>` → 打开 `预览` tab → 因 `GET /api/projects/<id>/versions?limit=200` 返回 404，PreviewTab 渲染 `版本列表加载失败 / Not Found`（截图 `blocked-publish-atomsdb-preview-tab.png`、文本 `blocked-publish-atomsdb-preview-tab.txt`、`blocked-publish-atomsdb-drive.txt`）。
- **前置 seed（stand-in，非被测功能）**：`scripts/seed_precondition.py` 直接按 S1-05 落库形状插入 verified V1 + dist artifact（静态山野咖啡预约应用，使用 `/sdk.js` + `/assets/app.js` + `window.atomsdb`）+ `builds` 行 + `projects.head_version_id`。仅作为无 LLM 时准备初始状态，不调用测试专用端点；记录在 `blocked-publish-atomsdb-precondition-seed.txt`。
- **辅助 API 检查（不冒充 UI 证据）**：`blocked-publish-atomsdb-api-check.txt` 用 curl 验证了后端其余路径可用：preview-link 200 → publish `<slug>` 200 → app Host `/` 与 `/sdk.js` 200（CSP `connect-src 'self'`、`no-store`、无 cookie）→ atomsdb `PUT/GET /api/apps/<slug>/state` 200 → unpublish 200、app Host 404 `app_not_found`、DB `app_state` 保留；同时确认 `GET /api/projects/{id}/versions?limit=200` 与 `GET /api/versions/{vid}` 均 404，OpenAPI 仅注册了 publish/unpublish/preview-link 路由，无 restore 路由。
- **结论**：根因是后端缺少 `docs/api/05 §2` 的版本只读接口，而非 Host 路由、发布、atomsdb 或前端构建；未修改业务代码，已写入 `product-bug-missing-versions-api.md` 供 GATE-S1 分诊。修复后运行 `scripts/drive.sh --feature publish-atomsdb` 即可补全 UI 主链证明。

### 3.3 其他说明

- **local transport stand-in（仅 drive.mjs 用于 app 子域）**：Playwright `context.route` 把 `https://*.alfred-develop.online/**` 转发到本地 uvicorn 并保留 `Host` 头（等价 Ingress/DNS/TLS）；HTML、`/sdk.js`、`/api/apps/*` 均来自真实后端。本次通过的 `eval-or-canvas` 未触发该映射；`publish-atomsdb` 未走到 app 子域。已在 `SKILL.md` 与 feature 文件中标注。
- **凭据**：运行目录 cookie jar 只保存在临时 run dir，cleanup 已删除；证据只记录 cookie 元数据（`cookie-meta.json`，`valueLength` 不含值）与占位 LLM key，不含真实密钥。

## 4. 给 GATE-S1 的注意事项

1. **Blocker：Version read APIs 缺失**（`product-bug-missing-versions-api.md`）。无 `GET /api/projects/{id}/versions`、`GET /api/versions/{id}`、restore，导致 Preview tab 报错、发布 UI 不可达、版本历史/恢复不可测；需补后端或调整 S1 范围后重跑 `drive.sh --feature publish-atomsdb`。
2. **Restore 未实现**（后端无路由、前端无控件）：`iterate-versions` 的恢复子项必须按未实现报告，不能算通过。
3. **LLM 成本约束**：本地 placeholder key 不能生成。GATE-S1 若要证明 `home-generate-preview`（Milo→Nova→Pip 真实 LLM 流程），需要决定使用真实 Provider（会消耗额度）或在真实 `SYSTEM_LLM_BASE_URL` 边界前挂本地 loopback mock 并在证据中标注。
4. **Sandbox**：`builder_sandbox/.cache/npm-cache` 未预热，本次未调用 `/internal/build-and-verify`；真实构建前需 `cd builder_sandbox && npm run warm-cache`（联网，约 52s/275MB）。`/healthz` 已证明 Chromium 可用。
5. **HITL**：卡片 UI + `/api/requests/{id}/respond` 代码已在 S1-07/S1-04 落地，但真实 paused Ticket/Request 需要 tool 审批或 mock runtime；跨 worker 重启的 pause/resume 仍以 `tests/test_pipeline_s1_04.py` / `tests/agent_runtime/test_hitl.py` 集成测试为准，本次未在本地栈制造真实 Agno pause。
6. **环境**：Playwright 1.63 与本机 Chromium 1255 revision 不匹配，driver 已自动发现本机浏览器；Linux/CI 需安装对应 Chromium 或设置 `VERIFY_CHROMIUM_PATH`。

## 5. 本次改动文件

- `.agents/skills/verify-super-atoms/SKILL.md`
- `.agents/skills/verify-super-atoms/features/{README.md,home-generate-preview.md,iterate-versions.md,publish-atomsdb.md,hitl-approval-question.md,eval-or-canvas.md}`
- `.agents/skills/verify-super-atoms/scripts/{lib.sh,launch.sh,doctor.sh,start-service.sh,cleanup.sh,seed_precondition.py,drive.sh,drive.mjs,verify-e2e.sh}`（均 `chmod +x`）
- `docs/implementation/evidence/s1/verify-skill/**`
- `docs/implementation/plan.md`（仅 §7.1 现状/证据路径索引）
