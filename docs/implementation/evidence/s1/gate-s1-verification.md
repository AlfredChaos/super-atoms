# GATE-S1 独立验证记录（干净环境 + 真实本地栈）

> **验证日期**：2026-12-28（本机 09:05–09:20 +0800 左右）· **对应 issue**：GitHub #19（GATE-S1）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main@b588728`（合并 S1-09 version read/restore APIs 之后）；分支 `gate-s1-verify`（base `b588728`）。
> **基线说明**：验证期间 `origin/main` 前进到 `bd2c7ab`（仅 `.agents/skills/verify-super-atoms/` 文档/脚本、`docs/implementation/deploy.md`、`docs/implementation/plan.md` 与 `docs/implementation/evidence/s1/verify-skill/` 证据；无 `app/`、`frontend/`、`builder_sandbox/`、`alembic/`、`deploy/` 代码差异）。因此本记录对 `b588728..origin/main` 的代码同样成立。
> **结论入口**：[`../../gate-s1.md`](../../gate-s1.md)；集中 review 见 [`code-review.md`](code-review.md)。
> **范围**：在干净 worktree 重新安装依赖并执行后端/前端/sandbox 静态与单元验证；启动隔离端口的真实本地栈（web `8123` / sandbox `8180` / Postgres `55433`），独立复跑 `verify-super-atoms` 的 `publish-atomsdb` 与 `eval-or-canvas`，以及自写 API/SSE/HITL/atomsdb/Host/restore 冒烟；只读检查 `main` CI。**未修改业务代码，未 push/PR/merge，未调用真实 LLM/DeepSeek/Composio/生产集群，未写入任何真实密钥。**
> **Stand-ins（明确标注）**：`seed_precondition.py` 插入的 verified V1 + dist Artifact 是 Nova/Pip 生成管线的 precondition stand-in，不是本次被验证的功能；Playwright 的 `https://*.alfred-develop.online → 本地 Host 头` 路由映射是 DNS/TLS/Ingress 的本地 stand-in；`SYSTEM_LLM_API_KEY` 为本地占位值。HTTP/SSE/HITL 冒烟在 `127.0.0.1:8123` 上执行，HITL request 由 SQL 预置（`ticket_id NULL`，只验证 API/DB/SSE 响应链路，不触发 LLM 的 `continue_run`）。

## 0. 结论摘要

- **静态/单元验证全部通过**：后端 `uv sync --frozen` + `ruff` + `pytest` **268 passed / 1 skipped**（85.08s）；空库启动迁移到 head（`0000→0002`），`alembic check` 无漂移，`app.db setup` 复跑幂等；前端 frozen install / typecheck / build / **12 files / 97 tests passed**（入口 375.30 kB / gzip 120.73 kB，预算内；`FilesTab` 518.06 kB 既有 warning）；sandbox `npm test` **69 passed / 0 failed**（40.50s，离线缓存）。
- **真实栈验证通过**：`launch.sh`（8123/8180/55433，空数据目录）→ `doctor.sh` 全 PASS；`publish-atomsdb` 12/12 PASS（真实浏览器：首页 bootstrap → 预览 iframe → 发布 `shanye-verify` → Host/CSP/no-store → 应用 UI 经 `window.atomsdb` 写入并刷新持久化 → 下线 404 且 `app_state` 保留）；`eval-or-canvas` 4/4 PASS；独立 API 冒烟全部断言通过（bootstrap/cookie/session/projects/versions/files/diff/preview-link/publish/Host/sdk/atomsdb PUT/GET/DELETE/list/batch/限额/unpublish 保留/republish/restore/SSE/HITL）。
- **S1-08 已知产品 blocker 已关闭**：`GET /api/projects/{id}/versions`、`GET /api/versions/{id}`（及 tree/files/diff/restore）在 `b588728` 已实现；Preview/Publish UI 不再 404；本次真实栈复跑证明通过。
- **未发现 blocker**；发现 **9 项 should-fix（S1-1..S1-9）** 与若干 nit / 已知风险，详见 `code-review.md` 与 `gate-s1.md`。重点：`request_dict` 把 `_runtime`（含 `owner_token_hash` 作 `user_id`、草稿根路径、session_id、工具参数）暴露在 API 响应与 `request.updated` SSE 事件；`overview.needs_you` 缺 `conversation_id` 导致前端会话 tab 待处理徽标不显示；应用子域暴露 `/health/ready`（文档称仅工作台 Host）；`SecretRedactionFilter` 置 `record.args = None` 导致 uvicorn access logger 每个请求打印 `--- Logging error ---`（本次短冒烟 web.log 4.3 MB / 51,072 行）。
- **未验证项（不伪造）**：真实 LLM/DeepSeek 生成主链（`home-generate-preview`）、真实 Composio MCP、真实暂停 Agno run 的 HITL 浏览器旅程、`iterate-versions` 的新版本迭代 UI（restore UI 尚不存在；restore API 已验证）、生产部署（归 `gate-s1-deploy`，本次不访问集群）。详见 §7。

## 1. 环境与基线

| 项 | 实测值 |
|---|---|
| 工作目录 | `/Users/alfredchaos/orca/workspaces/super-atoms/gate-s1-verify`（git worktree，分支 `gate-s1-verify`） |
| 基线 SHA | `b588728affa40e79bc18195d6af3b852f55dfc12`（`Merge branch 's1-09-version-apis'`） |
| 验证结束时 `origin/main` | `bd2c7ab12442edeb266706b9bd8a84f02c26f577`（无代码差异，仅 skill/docs/evidence，见上） |
| OS / 架构 | macOS 27.2.0 / arm64 |
| Python / uv | Python 3.13.7；uv 0.12.13 |
| Node / npm / pnpm | Node v26.8.1；npm 11.19.0；pnpm 10.11.0 |
| PostgreSQL | psql 16.16（本机临时集群，端口 55433，db `super_atoms_verify`） |
| Chromium / Playwright | Chromium headless shell 159.0.8154.6（`chromium-1255`）；Playwright 1.63.0 |
| Sandbox 离线缓存 | 新 worktree 无 `.cache/npm-cache`，从本机 `s0-03-sandbox` worktree 复制已有离线缓存（264 MB，未联网 `warm-cache`） |
| 未使用的真实外部服务 | 无真实 LLM/DeepSeek 调用、无真实 Composio/MCP、无生产集群访问；`SYSTEM_LLM_API_KEY=local-verify-placeholder-not-a-real-key` |

> 透明说明：API 冒烟脚本首次运行时使用 `httpx` 默认 `trust_env=True`，在带 `Host: pv-<random>.alfred-develop.online` 的本地探测中被本机系统代理转发到 Cloudflare，收到 301；该请求未携带 Cookie/数据/密钥，也未调用任何 LLM。随后所有脚本改用 `httpx.Client(..., trust_env=False)` 仅访问 `127.0.0.1:8123`，本记录证据均来自后者。

## 2. 静态 / 单元验证（命令、耗时、结果）

原始日志：`docs/implementation/evidence/s1/gate-s1/static-checks/`。

| 检查 | 命令 | 结果 | 判定 |
|---|---|---|---|
| 后端安装+lint+测试 | `uv sync --frozen && uv run ruff check . && uv run pytest -q` | exit 0；`All checks passed!`；**268 passed, 1 skipped in 85.08s**（wall 87.69s） | PASS |
| 前端安装+类型+构建+测试 | `cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm test -- --run` | exit 0；typecheck 无输出；build ✓ 426ms；**12 files / 97 tests passed**（tests 5.72s，wall 9.64s）；入口 `index-EO83Z-ne.js` 375.30 kB / gzip 120.73 kB；`FilesTab-*.js` 518.06 kB / gzip 173.89 kB（>500 kB 既有 warning，S-9） | PASS |
| 前端 lint（补充） | `cd frontend && pnpm lint` | exit 0；仅 5 条既有 `src/components/ui/*` Fast Refresh warning | PASS（带既有 warning） |
| Sandbox 契约测试 | `cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm test`（使用既有离线缓存，无网络） | exit 0；**69 passed / 0 failed**（wall 40.50s；node v26.8.1 / npm 11.19.0 / playwright-core 1.63.0；browser 159.0.8154.6；一次真实构建+页面验证：install 523ms / build 366ms / verify 936ms / e2e 1828ms） | PASS |
| 迁移与 schema 漂移 | `source .tmp/verify/gate-s1-verify/env.sh && uv run alembic check`；空库由 `launch.sh` 执行 `app.db setup`（`0000→0002` + queue schema + seed）；重复 `.venv/bin/python -m app.db setup` | `alembic check`: `No new upgrade operations detected.` exit 0；`app.db setup` 复跑输出 `alembic: head; procrastinate: already-present` exit 0 | PASS |
| CI | `gh run list --branch main --limit 6` | 基线 `b588728` push run [`52199079834`](https://github.com/AlfredChaos/super-atoms/actions/runs/52199079834) **success**（4m15s）；`52199645836`（workflow_dispatch）success；验证期间 `main@bd2c7ab` 的 push run `52201041406` 触发时仍 in_progress（非本次触发）；此前 S1-05/06/08 合并 runs 均 success | PASS（基线 CI 绿） |
| 密钥/边界扫描 | `git grep` secret 模式；`git ls-files \| rg '(^\|/)\.env'`；检查本地栈 Respond/Host/SSE 行为 | 无真实密钥入库；`.env` 未跟踪（仅 `.env.example` 与 spike 示例）；唯一命中为 `tests/test_logging_redaction.py` 的测试夹具 `sk-abcdef1234567890`；`.env` 在 `.gitignore`；对新增证据扫描无 Cookie/token | PASS |

## 3. 真实本地栈（隔离端口 8123 / 8180 / 55433）

命令与结果：

```
.agents/skills/verify-super-atoms/scripts/launch.sh --run-id gate-s1-verify \
  --web-port 8123 --sandbox-port 8180 --pg-port 55433 --pg-db super_atoms_verify
# exit 0（3.29s）
# [verify] web: http://localhost:8123 (/health/ready: ok, SPA: served)
# [verify] sandbox: http://127.0.0.1:8180/healthz
# [verify] postgres: postgresql://postgres@127.0.0.1:55433/super_atoms_verify (local_pg)
# [verify] bootstrap: default project baf84efc-c21b-4b96-ad8b-f26e9b022286

.agents/skills/verify-super-atoms/scripts/doctor.sh --run-id gate-s1-verify
# exit 0：run_state / postgres / migrations(head 0002) / web_process / web_port / web_live /
# web_ready / frontend_dist / spa / sandbox_process / sandbox_port / sandbox_healthz /
# worker / system_provider(rows=1) / owner_session 全部 PASS
```

栈日志与诊断证据：
- `gate-s1/stack-evidence/launch.txt`
- `gate-s1/stack-evidence/doctor.txt`
- `gate-s1/stack-evidence/alembic-check.txt`
- `gate-s1/stack-evidence/db-setup-repeat.txt`
- `gate-s1/stack-evidence/web-log-excerpt.txt`（完整 `web.log` 4.3 MB / 51,072 行，因 access logger 错误在每请求打印 traceback；只保留摘要，不入库大日志）
- `gate-s1/stack-evidence/worker.log.txt`、`sandbox.log.txt`、`db-summary.txt`；静态检查日志 `static-checks/{backend,frontend,sandbox}.log.txt`、`frontend-lint.txt`

### 3.1 verify-super-atoms journey 结果

| Journey | 命令 / 方式 | 结果 | 证据 |
|---|---|---|---|
| **publish-atomsdb** | `scripts/drive.sh --feature publish-atomsdb --run-id gate-s1-verify --evidence-dir docs/implementation/evidence/s1/gate-s1/publish-atomsdb` | **PASS（12/12 步，5.32s）**：真实浏览器 bootstrap → 项目工作区 → `seed_precondition.py`（标注 stand-in，V1 verified + dist Artifact）→ Preview tab 版本列表选择 V1 → 生成 `https://pv-87ef7750371e4a2a.alfred-develop.online` 并加载 iframe（标题 `山野咖啡 · 本地验证应用`）→ UI 发布 `shanye-verify` → Host 响应校验（CSP `connect-src 'self'`、index `no-store`、无 Set-Cookie、dashboard Host `/api/apps` 404）→ 打开发布页、UI 提交预约（`window.atomsdb.set` → 真实 `PUT /api/apps/shanye-verify/state/...`）→ reload 后记录仍在（client_id 稳定）→ DB `app_state` 命中 `林小满` → UI 下线确认 → 发布 Host 404 `app_not_found` 且 `app_state` 行保留 | `gate-s1/publish-atomsdb/`（result.json、8 张截图、precondition-seed.txt、http-app-host.txt、db-after-publish.txt、db-after-unpublish.txt、server-logs-tail.txt 等） |
| **eval-or-canvas** | `scripts/drive.sh --feature eval-or-canvas --run-id gate-s1-verify --evidence-dir docs/implementation/evidence/s1/gate-s1/eval-or-canvas` | **PASS（4/4 步，3.33s）**：首页 bootstrap；`/eval` 显示 `评测` + `暂无评测运行`；工作区 `画布` tab 显示 W2-F1 占位 + 2 个 ReactFlow 节点；DB owners≥1 / 默认项目 `SA` / 4 个模板 | `gate-s1/eval-or-canvas/`（result.json、3 张截图、文本快照、db-evidence.txt） |
| **iterate-versions** | `scripts/drive.sh --feature iterate-versions ...` + 独立 API 冒烟 | **部分验证 / 驱动显式阻断（exit 1）**：驱动拒绝原因仍是旧文案“S1 backend does not implement the restore endpoint/UI”，但 S1-09 已实现后端 restore；本次通过真实 API 验证 restore 行为（见 §4）、版本列表/详情/文件/diff、设为当前、preview-link 生命周期。**缺失/未验证**：`POST restore` 的前端入口不存在；通过聊天生成 V2 需要真实 LLM；完整 iterate-versions UI 旅程未跑通 | `gate-s1/blocked-journeys.txt`；API 证据 `gate-s1/api-smoke.txt` |
| **hitl-approval-question** | `scripts/drive.sh --feature hitl-approval-question ...` + 独立 API/DB/SSE 冒烟 | **部分验证 / 驱动显式阻断（exit 1）**：真实 LLM 暂停运行不可用，drive 拒绝；本次用 SQL 预置 pending approval/question request+card（`ticket_id NULL`，标注 precondition）验证 `GET /api/requests/{id}`、cards 列表、并发双 respond 只生效一次（一 200 non-idempotent + 一 200 idempotent）、重复同答案 idempotent、不同答案 409、错误 action 422、过期 410 且 DB/card 置 expired、respond 响应/DB/SSE 状态；worker `resume_requirement` 日志 `no_ticket`（未调用 LLM）。**未验证**：真实 Agno paused run 的浏览器卡片/恢复流程；该路径由 pytest `tests/agent_runtime/test_hitl.py::test_hitl_pause_create_request_card_restart_resume_and_idempotency`、`test_concurrent_resume_claims_exactly_once`、`tests/test_pipeline_s1_04.py::test_hitl_pause_resume_new_pause_and_idempotent_resume`、`tests/test_pipeline_s1_05.py::test_hitl_pause_resume_same_version_and_duplicate_resume` 覆盖并通过 | `gate-s1/blocked-journeys.txt`；`gate-s1/api-smoke.txt`；`gate-s1/stack-evidence/worker.log` |
| **home-generate-preview** | `scripts/drive.sh --feature home-generate-preview ...` | **未跑（显式阻断 exit 1）**：需要真实或 loopback LLM Provider；本次仅用占位 key，禁止调用真实 LLM/DeepSeek。Nova→builder-sandbox→Pip 真实 LLM 主链未验证（由单元/集成测试 + sandbox 69 项测试覆盖组件层） | `gate-s1/blocked-journeys.txt` |

## 4. 独立 API / SSE / HITL 冒烟（本地真实栈）

脚本：临时 `api_smoke.py`（运行后删除；输出保留在 `gate-s1/api-smoke.txt`），`httpx.Client(trust_env=False)` 访问 `127.0.0.1:8123`，并在 DB 侧用 psycopg 验证。**全程未 POST 消息/未触发 Milo/Nova/Pip LLM 调用**；HITL request 的 `ticket_id` 为空，worker `resume_requirement` 以 `no_ticket` 结束（worker.log 可见两条 job 结果）。关键结果（全部断言通过，exit 0，10.83s）：

| 分组 | 实际观察 |
|---|---|
| 认证/首访 | `POST /api/session/bootstrap` 200，`owner_created=true`；`Set-Cookie`（脱敏）`sa_owner=<redacted>; HttpOnly; Secure; SameSite=Lax; Path=/`，无 `Domain`；重复 bootstrap 200 `owner_created=false` 且不再发 Set-Cookie；`GET /api/session` 200 / 无 Cookie 401 `unauthenticated`；`GET /api/projects` 200 |
| Origin/CSRF | 写请求缺 Origin、`Origin: http://evil.example`、应用域 Origin → 均 403 `invalid_origin`；带合法 Origin 的创建项目 201，自动克隆 Milo/Nova/Pip/Scout 4 个 Agent |
| 版本 API（S1-09） | `GET /api/projects/{id}/versions?limit=200` 200；`/versions/tree` 200；`GET /api/versions/{vid}` 200（status verified、build passed、eval_score）；`/files` 2 项；`/files/src%2FApp.tsx` 200（language tsx）；不存在的文件 404 `file_not_found`；`/diff` 200（新增 2 文件） |
| 跨 owner 隔离 | owner1 访问 owner2 的 project/overview/versions/version/files/conversation/publish/cards/preview-link/publish/unpublish/restore → 全部 404；卡片/请求/respond 跨 owner 404/404/404；SSE 跨 owner 404 `project_not_found` |
| preview-link | 首次 200 slug 16 hex、`https://pv-<slug>.alfred-develop.online`；重复 200 同 slug；pv Host `/` 200（`no-store`、CSP 含 `connect-src 'self'`、无 Set-Cookie/CORS）；`/assets/app.js` 200 `public, max-age=31536000, immutable`；DELETE 200 后旧 pv Host 404；re-enable 200 复用同 slug；rotate=true 200 新 slug，旧 Host 404、新 Host 200 |
| publish | 预留词 `pv-foo` 422 `slug_reserved`；非法 `-bad-` 422 `invalid_slug`；entry_route `/nope` 409 `entry_route_not_found`；正常发布 200（`published_url=https://<slug>.<domain>`）；首次发布后改 slug 409 `slug_locked`；`GET publish` 未发布时 `update_available=true` |
| 应用 Host / 安全 | 发布 Host `/` 200（即使请求携带 owner Cookie：无 Set-Cookie、无 CORS、`no-store`、CSP 含 `connect-src 'self'`）；`/assets/app.js` immutable；`/sdk.js` 200 `application/javascript; charset=utf-8` 含 `window.atomsdb`、`no-store`；未知路径 SPA fallback 200 `no-store`；应用 Host `/api/projects`（带 owner Cookie）401 `unauthorized` 且无 Set-Cookie；未知子域 `/` 与 `/api/projects` 404 `app_not_found`；dashboard `/api/apps/...` 404 `namespace_host_mismatch`；dashboard `/sdk.js` 404 `not_found`；**应用 Host `/health/ready` 200 并返回 `system_default`（与 docs/api/01 不符，已记 finding）** |
| atomsdb | 单 key PUT/GET 200；缺失 404 `state_not_found`；list 200；其他 `client_id` 隔离为空；batch put/delete 200 `applied=3`；batch 含非法 key 400 `invalid_key` 且未部分写入；51 ops 413 `payload_too_large`；>64KB 413；非法 client_id/key 400；pv Host 访问 slug 命名空间与 slug Host 访问 pv 命名空间均 404 `namespace_host_mismatch`；pv/slug 命名空间各自隔离；DELETE 幂等（首次 deleted=true，重复 false） |
| restore（S1-09） | `POST /api/projects/{pid}/versions/{v1}/restore`（带 `Idempotency-Key`）201 → V2 verified，`restored_from=V1`、`parent=V1`，`file_count=2`，files/artifact 复制；相同 Idempotency-Key 重放返回同一 V2；`conversation.current_version_id=V2`、`project.head_version_id=V2`、**`published_version_id` 保持 V1**；`v2 diff v1` 空文件列表；版本列表 `[V2, V1]`；发布未知版本 404 `version_not_found` |
| unpublish / 重发布 | unpublish 200（`published_url=null`、slug 保留）；发布 Host 404 `app_not_found`；DB `app_state` 行保留；unpublish 后改 slug 仍 409 `slug_locked`；以 V2 重发布同 slug 200；旧 `client_id` 读 `meta` 200（数据保留） |
| SSE | 响应头 `text/event-stream; charset=utf-8`、`cache-control: no-cache`、`x-accel-buffering: no`；首帧 `event: hello`（无 `id:`，`latest_seq/retained_from_seq/replayed:false`）；流中触发 `PATCH project` 收到 `id: 80` / `event: project.updated` 完整信封；`after_seq=77` 重放 78/79/80；`Last-Event-ID: 77` + `after_seq=79` 时按 `Last-Event-ID` 优先重放 78/79/80；`after_seq=0`（早于 retained_from_seq=57）收到 `hello` + `resync{reason:"cursor_expired"}` 后关闭；非法游标 422 |
| HITL / 泄漏观察 | 预置 pending approval：`GET /api/requests/{id}` 200，但 `payload` 含 `_runtime`（键：`agent_definition_id/agent_key/pause_type/root/session_id/tool_args/tool_call_id/tool_name/user_id`）；card 列表 `kind=approval` 状态 pending/request_id 正确；`overview.needs_you` 项**无 `conversation_id`**；并发同答案双 respond → 200 `idempotent:false` + 200 `idempotent:true`，DB request `answered/approve/ok-note`、card `answered`；重复同答案 200 idempotent；不同动作 409 `request_already_answered`；respond 响应与 `project_events`/SSE `request.updated` payload **也含 `_runtime`**；question 错误 action 422 `invalid_action`、正确 answer 200 且 card answered；过期 request respond 410 `request_expired`，DB request/card 均 `expired` |
| conversation / stop | `PATCH /api/conversations/{cid}` 切换 `current_version_id` V1→V2 200；无活跃 Ticket 时 `POST /stop` 200 `stopped:false,ticket_id:null` |
| health | `/health/live` 200 `{"status":"alive","service":"super-atoms"}`；`/health/ready` 200 `ready`（database/migrations/system_provider/asset_store 均 ok） |

完整脱敏输出：`docs/implementation/evidence/s1/gate-s1/api-smoke.txt`。

## 5. 清理与残留检查

```
.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id gate-s1-verify
# exit 0：停止 web(62227) / worker(62226) / sandbox(62225) 与本次启动的 local_pg(55433)；
# 删除 .tmp/verify/gate-s1-verify; 证据保留
```

清理后复核（`gate-s1/cleanup-post-check.txt`）：
- 端口 `8123` / `8180` / `55433` 全部 free（`lsof` 无监听）。
- 无残留 `uvicorn app.main:app` / `python -m app.worker` / `builder_sandbox/lib/server.js` 进程（按本 worktree 路径 grep）。
- `.tmp/verify/gate-s1-verify` 与 `.tmp/pgdata` 已移除；`.tmp/verify` 已无 run。
- 证据目录 `docs/implementation/evidence/s1/gate-s1/` 保留（1.1 MB）；扫描无 Cookie/token/真实 secret。临时驱动脚本 `api_smoke.py` 已删除。

## 6. 结论与放行

- **静态/单元/CI、真实本地栈、verify-super-atoms 主链（带标注 seed）、API/SSE/HITL/restore/atomsdb 冒烟均通过；无 open blocker。**
- 门禁结论 **PASS WITH RISK**：主链“生成”环节依赖真实 LLM，本次按约束未验证；另有 9 项 should-fix（见 [`code-review.md`](code-review.md)），不阻塞进入 W2，但建议在 W2 早期优先处理 S1-1/S1-2/S1-3/S1-4/S1-5。
- 放行条件与建议见 [`../../gate-s1.md`](../../gate-s1.md) §6。
