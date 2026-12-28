# S1 主链 `publish-atomsdb` 真实本地栈复跑（S1-09 合并后）

- **日期**：2026-12-28（UTC `2026-12-28T01:03Z`）
- **基线 / 分支**：`main@b588728affa40e79bc18195d6af3b852f55dfc12`（`b588728 Merge branch 's1-09-version-apis'`，含 S1-08 与 S1-09）；验证所在分支 `s1-08-verify-skill`（fast-forward 到最新 `main` 后提交本次证据）。
- **结论**：**通过**。基于最新 `main` 重跑 `verify-e2e.sh --feature publish-atomsdb` 全流程（launch → doctor → drive → evidence → cleanup）exit 0；`publish-atomsdb` 全部 12 步 PASS。S1-09 合入版本读/恢复 API 后，真实 S1-07 `PreviewTab` 成功加载版本列表（`V1 · 已验证 · main`）并生成预览 iframe（不再出现 `版本列表加载失败 / Not Found`）；发布、应用域名 Host 访问、`window.atomsdb` 写入、刷新后持久化、下线后 404 且数据保留均通过真实 UI + 真实后端完成。**未调用真实 LLM（未消耗 DeepSeek 余额）**，使用明确标注的前置 seed verified version；未修改任何业务代码。
- **证据目录**：`docs/implementation/evidence/s1/verify-skill/`（本目录；`history-pre-s1-09/` 保留 S1-08 首次跑时发现缺版本读接口的阻断证据，仅作历史记录）。

## 1. 环境与启动（`environment.txt`、`e2e-commands.txt`、`doctor-ok.txt`）

- macOS arm64（Darwin 27.2.0）、Node v26.8.1、npm 11.19.0、pnpm 10.11.0、uv 0.12.13、PostgreSQL 16.16（Homebrew）。
- Playwright module/CLI 1.63.0；Chromium headless shell 1255（`159.0.8154.6`）；1280×900；`drive.mjs` 自动发现本机 Chromium。
- 隔离端口：web `8123`、sandbox `8180`、PostgreSQL `55433`（库 `super_atoms_verify`），避开 `5432/55432/8000/8080`；临时 `DATA_DIR` 在 `.tmp/verify/s1-08-publish-s1-09/`。
- 启动顺序：`scripts/local_pg.sh start`（隔离端口/库）→ `python -m app.db setup`（Alembic head `0002_idempotency_keys` + Procrastinate schema + system Provider/agent templates seed）→ builder-sandbox `node lib/server.js` → worker `python -m app.worker` → web `python -m uvicorn app.main:app`（`FRONTEND_DIST_DIR=frontend/dist` 服务真实 SPA）→ owner bootstrap 探针。
- 就绪状态：`/health/live` 200 `alive`；`/health/ready` 200 `checks: database/migrations/system_provider/asset_store = ok`（`adapter=deepseek, default_model=deepseek-chat`，key 为本地占位符 `local-verify-placeholder-not-a-real-key`）；sandbox `/healthz` 200 `chromium:"ok"`；`GET /` 200 真实 SPA；bootstrap 200 并建立匿名 owner + 默认项目 `924370af-257c-415f-b4f6-d645ab3c5d62`。
- `doctor.sh --run-id s1-08-publish-s1-09`：13 项全 PASS，exit=0（`doctor-ok.txt`）。

## 2. 实跑命令与结果

| 命令 | 退出码 / 结果 |
|---|---|
| `.agents/skills/verify-super-atoms/scripts/verify-e2e.sh --feature publish-atomsdb --evidence-dir docs/implementation/evidence/s1/verify-skill --run-id s1-08-publish-s1-09` | **exit 0**；依次执行 launch → doctor → drive → cleanup，每段命令与 exit 记录在 `e2e-commands.txt`（17/40/59/70 行均 exit=0） |
| `scripts/doctor.sh --run-id s1-08-publish-s1-09`（由 verify-e2e 调用） | exit 0；13 PASS（Postgres/migrations/web 进程与端口/health live+ready/SPA/sandbox/worker/system Provider/owner session） |
| `scripts/drive.sh --feature publish-atomsdb`（由 verify-e2e 调用） | exit 0；12 步全 PASS（见 §3 与 `result.json`） |
| `scripts/cleanup.sh --run-id s1-08-publish-s1-09`（由 verify-e2e 调用） | exit 0；仅停止本次记录的 web/worker/sandbox PID 与本次 `local_pg` 集群，删除 `.tmp/verify/s1-08-publish-s1-09` |
| cleanup 后检查（`post-cleanup-check.txt`） | 端口 8123/8180/55433 无监听；无残留 uvicorn/worker/sandbox 进程；`.tmp/verify` 与 `.tmp/pgdata` 不存在；证据文件保留 |

## 3. Journey 结果（`result.json`、截图 01–08、文本/DB/HTTP 证据）

### 3.1 真实用户路径（Playwright 无头 Chromium 驱动真实 SPA + 真实后端）

| # | 步骤（step id） | 真实用户动作 / 断言 | 结果与证据 |
|---|---|---|---|
| 1 | `bootstrap-home` | 新浏览器 context 首访 `/`；前端 `BootstrapGate` 调用 `POST /api/session/bootstrap`，设置 HttpOnly `sa_owner`；首页渲染 | PASS；`01-home-bootstrap.png`、`home-page.txt`、`cookie-meta.json`（仅长度，不含 cookie 值） |
| 2 | `open-workspace` | 点击 `[data-testid="nav-project-list"] a[data-project-id]` 进入 `/projects/<pid>` | PASS；`projectId=94bec1fe-8542-408d-bcf6-76c0f66a7444` |
| 3 | `preview-tab-version` | 点击 workspace `role=tab name=预览`；等待 `[data-testid="version-selector"]`；断言列表含 `V1 · 已验证` 并选中该版本 | **PASS（S1-09 修复点）**；`preview-tab.txt` 显示 `V1 · 已验证 · main · 预约表单与 atomsdb 持久化（前置 seed，非被测功能）`、`自检 4/4`，不再出现 `版本列表加载失败 / Not Found` |
| 4 | `preview-iframe` | 生成预览链接，等待 `[data-testid="preview-iframe"]`（sandbox `allow-scripts allow-forms allow-same-origin`），等待 iframe 内标题 | PASS；`preview_url=https://pv-3a34566cfea35e7a.alfred-develop.online`；iframe heading `山野咖啡 · 本地验证应用`；`02-preview-iframe.png` |
| 5 | `publish-ui` | 在 `[data-testid="publish-panel"]` 填写 `slug=shanye-verify`，选择 `V1`，点击 `发布 V1`；等待 `[data-testid="published-link"]` 与 `已发布` 状态 | PASS；`https://shanye-verify.alfred-develop.online`；面板提示 `发布成功：…`；`03-published-panel.png`、`publish-panel.txt` |
| 6 | `host-routing-check` | 本地 Host-header 请求已发布应用 `/`、`/sdk.js`，以及 dashboard Host 访问 `/api/apps/shanye-verify/state` | PASS；`/` 200（`cache-control: no-store`、CSP `connect-src 'self'`、无 `Set-Cookie`），`/sdk.js` 200 `application/javascript` 且含 `window.atomsdb`，dashboard Host 返回 404 `namespace_host_mismatch`（符合安全边界）；`http-app-host.txt` |
| 7 | `atomsdb-write-ui` | 打开已发布应用（`<slug>` 子域），在真实表单填 `你的名字=林小满`、`预约时段=19:30`，点击 `提交预约`；等待 `#status` 与记录列表 | PASS；页面显示 `预约已保存` 与 `林小满 · 19:30`，数据经 `window.atomsdb.set` 走真实 `PUT /api/apps/shanye-verify/state/booking:…`；`04-published-app-empty.png`、`05-published-app-written.png`、`app-after-write.txt` |
| 8 | `atomsdb-reload-persist` | 刷新已发布应用页面；断言记录仍在、`window.atomsdb.clientId`（localStorage）不变 | PASS；`atomsdb items after reload=[{"key":"booking:1798419810092","value":{"name":"林小满","time":"19:30"}}]`；`06-published-app-after-reload.png`、`app-after-reload.txt` |
| 9 | `db-app-state` | `psql` 查询 `app_state`、`projects`、`versions`、`artifacts`、`project_events` | PASS；`app_state` 行 `shanye-verify | booking:1798419810092 | {"name": "林小满", "time": "19:30"}`；事件序列 `version.created → version.updated → preview.updated → version.updated → publish.updated → project.updated`；`db-after-publish.txt` |
| 10 | `unpublish-ui` | 点击 `下线`，在 `确认下线` alertdialog 点击 `确认下线`；等待面板 `未发布` | PASS；`07-unpublished-panel.png`、`unpublish-panel.txt` |
| 11 | `unpublish-404-and-data-retained` | 重新访问 `<slug>` 应用域；查询 DB | PASS；`GET https://shanye-verify.alfred-develop.online/ → 404 {"error":{"code":"app_not_found",…}}`；`projects.published_version_id=NULL`，`app_state` 行仍保留；`08-published-app-404.png`、`http-after-unpublish.txt`、`db-after-unpublish.txt` |

### 3.2 前置 seed / stand-in（明确标注，非被测功能）

- **前置 seed（stand-in）**：`scripts/seed_precondition.py --project-id 94bec1fe-…` 直接按 S1-05 落库形状插入 verified V1（`versions.status=verified`、`builds.status=passed`、`artifacts` 含 `index.html` + `assets/app.js`、`projects.head_version_id`）并写 `version.created/updated` 事件；页面与脚本明确标注 `PRECONDITION SEED ARTIFACT · V1` 与 `预约表单与 atomsdb 持久化（前置 seed，非被测功能）`。仅替代 Nova/Pip LLM 生成的前置状态，不调用测试专用端点，不冒充被测功能；`precondition-seed.txt` 记录完整命令与输出。
- **本地 app 子域 transport（stand-in）**：`drive.mjs` 用 Playwright `context.route` 把 `https://*.alfred-develop.online/**` 转发到本地 uvicorn 并保留 `Host` 头（等价 Ingress/DNS/TLS）。HTML、`/sdk.js`、`/api/apps/*` 均来自真实后端，无逻辑 mock；已在 `result.json.transport_stand_in` 标注。
- **无外部 LLM**：未调用 DeepSeek 或任何外部模型；`SYSTEM_LLM_API_KEY` 为本地占位符。
- **未验证 / 限制**：`builder_sandbox/.cache/npm-cache` 仍未预热（本 journey 不触发 sandbox build）；`home-generate-preview`（Milo→Nova→Pip 真实生成）与 `iterate-versions` 的界面内恢复仍需要真实/loopback LLM Provider 与前端恢复控件，未在本次范围。
- **404 说明**：预览版本列表 / 发布链路不再有 404。证据中的 404 仅为两处预期行为：下线后访问 `<slug>` 返回 404 `app_not_found`；dashboard Host 访问 `/api/apps/<slug>/state` 返回 404 `namespace_host_mismatch`（安全边界，见 `http-app-host.txt`）。

## 4. 历史记录：S1-08 首次跑的阻断证据

`history-pre-s1-09/` 保存 2026-12-28 在 `main@af52e79` 上首次运行 `publish-atomsdb` 的失败证据：真实 UI 在 PreviewTab 收到 `GET /api/projects/<id>/versions?limit=200 → 404`，页面显示 `版本列表加载失败 / Not Found`，发布面板不可达（`product-bug-missing-versions-api.md`、`blocked-publish-atomsdb-*`）；同目录还保存 `eval-or-canvas` 首跑与 doctor 三个负向演示（端口未起 / health 不就绪 / Provider 未 seed）。S1-09（`15e8954`，merge `b588728`）合入 `GET /api/projects/{id}/versions`、`/versions/tree`、`GET /api/versions/{id}`（`/files`、`/diff`）、`POST /api/projects/{project_id}/versions/{version_id}/restore` 后，本目录根部的本次复跑全部通过。

## 5. 本次改动

- 证据：`docs/implementation/evidence/s1/verify-skill/`（根部为 S1-09 复跑证据；`history-pre-s1-09/` 为历史阻断记录）
- skill 文档更新为 S1-09 现状：`.agents/skills/verify-super-atoms/SKILL.md`、`features/{README.md,home-generate-preview.md,iterate-versions.md,publish-atomsdb.md,eval-or-canvas.md}`
- helper：`.agents/skills/verify-super-atoms/scripts/verify-e2e.sh` 增加 cleanup 前 `environment.txt` 快照
- 索引：`docs/implementation/plan.md` §7.1 更新 S1-09 复核结果
