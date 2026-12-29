# GATE-FINAL 最终门禁结论（issue #36）

> **日期**：2026-12-28 · **对应 issue**：[GitHub #36](https://github.com/AlfredChaos/super-atoms/issues/36)（GATE-FINAL）
> **最终验证对象**：生产 `https://super-atoms.alfred-develop.online` 部署于 **`main@741543e`**（[`deploy-log.md`](deploy-log.md) §17；前置 `main@4580a4c` §16）；仓库当前 `main == origin/main == d000458`（`741543e` 的部署记录合并，代码与 `741543e` 相同）。
> **最终结论**：**GO（带残余风险）** — 见 **§9**（2026-12-28 终态复核）。真实 LLM 主链 E2E 已在生产 `4580a4c` 通过一次（#52，[`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)）；线上只读检查通过；残余风险与 owner 待办见 §9.4/§9.6。**§1–§8 为首轮（非 LLM）终检历史记录，保留当时的验证对象与证据；状态以上述最终结论与 §9 为准。**
> **首轮验证对象（历史）**：`AlfredChaos/super-atoms` 的 `main@805a10a`；当时线上部署 `d5457c0`（[`deploy-log.md`](deploy-log.md) §14）。首轮分支 `gate-final`（base `main@805a10a`）；本次终态复核分支 `gate-final-2`（base `origin/main@d000458`，只改文档，不改业务代码）。
> **基线同步**：`main == origin/main == d000458`（本次未 push / 未开 PR）。
> **任务约束（最终复核）**：不改 `app/`、`frontend/`、`builder_sandbox/`、`tests/`、`alembic/`、`deploy/`，不调用真实 LLM/Composio，不改 Secret，不 push/PR，不改飞书；只做文档更新、只读线上检查与仓库静态扫描。
> **证据**：真实 LLM 线上 E2E [`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)（#52，20 张截图 + `checks.json` 等）；部署 [`deploy-log.md`](deploy-log.md) §16（`4580a4c`）与 §17（`741543e`）及 [`evidence/w4/followup-deploy/smoke.txt`](evidence/w4/followup-deploy/smoke.txt)；首轮本地终检 [`evidence/final/gate-final-verification.md`](evidence/final/gate-final-verification.md) 与 [`evidence/final/gate-final/`](evidence/final/gate-final/)。

## 0. 门禁摘要

| 维度 | 结果 | 依据 |
|---|---|---|
| verify-super-atoms 全量（非 LLM） | **PASS** | `launch.sh` exit 0（web 8125 / sandbox 8182 / PG 55435 隔离端口）→ `doctor.sh` 14 项全 PASS → `publish-atomsdb` **12/12**、`eval-or-canvas` **4/4**、`pages` **6 步/15 路由** → `cleanup.sh` exit 0（端口/进程/临时目录归零） |
| 本地真实栈无 LLM 调用 | **PASS** | DB 最终状态 `llm_calls=0`、`tool_calls=0`；worker/web/sandbox 日志 `ERROR|Traceback` 计数均为 0；`schedule_scan_periodic` Success（W2-S1 修复复验） |
| 全量回归复验 | **PASS** | backend：`uv sync --frozen`、`ruff check .` All checks passed、`pytest -q` **422 passed / 1 skipped**（155.38s；基线 421/1 + W3-02 新增 1 个 N1 测试）；frontend：install/typecheck/test **32 files / 207 tests** /build 全 exit 0（入口 390.04 kB / gzip 124.56 kB）；sandbox：`npm test` **69 passed / 0 failed**；eval mock：`triage-20`（n=20, f1=1.0, explicit=1.0）、`judge-12`（n=12, agreement=1.0, misrelease=0.0），3 gates pass，exit 0 |
| 线上只读终检 | **PASS** | `/health/ready` **200**（database/migrations/system_provider/asset_store 全 `ok`）；`/` 200 + 静态入口 `/assets/index-nHXdp7Cn.js` 200（390,049 B）；`/skills/foo`、`/api/nope` 404；无 Cookie `/api/projects` 401；未知 `pv-*` 与 `<slug>` 子域 404 `app_not_found`；GHCR d5457c0 两镜像匿名 manifest **200** 且 digest 与 §14 一致 |
| 安全/QA | **PASS（0 blocker）** | W3-01 security-matrix：15 新增安全测试 / 聚焦 85 passed / 全量 421 passed·1 skipped / **0 blocker / 5 accepted risks**；GATE-W2 5 should-fix（S1–S5）与 3 nit（N1–N3）全部修复并有证据（§5.1/§5.2）；无 P0 blocker |
| 仓库与提交材料 | **PASS（原 3 处过时文档行已修正）** | 仓库 PUBLIC；`main == origin/main`；无真实密钥/Cookie/个人数据（仅测试夹具/占位符）；相对链接 68 文件 292 条 0 缺失（修文档后复跑）；`.env.example` 覆盖 Settings 29/29 字段（+3 个代码直接读取的 env）；LICENSE MIT / THIRD_PARTY_NOTICES / README / plan / eval-report / demo-script / submission-checklist 齐全 |
| 真实 LLM 主链 / 真实暂停 run HITL / 真实 Composio | **真实 LLM 主链 PASS（生产 `4580a4c`，#52）；其余未验证** | 首轮约束禁止调用真实 LLM/Composio；后续 owner item 137 选定 `opencode-go-gmail`，生产真实 LLM 生成 E2E 通过一次（§9.2）；浏览器内真实 HITL 暂停/恢复、真实 Composio、真实 AIGC、真实 GitHub 技能安装仍未验证 |
| 飞书副本提交 | **待 owner** | 未打开/未修改飞书文档；填写清单见 §7 |

## 1. 范围与约束执行

- **只做非 LLM 终检**：所有本地/线上操作均未触发真实 LLM、Composio、真实 OAuth 或 GitHub 安装；本地 run env 使用 `SYSTEM_LLM_API_KEY=local-verify-placeholder-not-a-real-key`，仅满足 Provider seed 与 `/health/ready`。
- **未改业务代码**：`app/`、`frontend/src/`、`builder_sandbox/`、`deploy/`、`alembic/`、`tests/` 均未改动；更新 `.agents/skills/verify-super-atoms/`（`scripts/drive.mjs`、`scripts/drive.sh`、`SKILL.md`、`features/README.md`、`features/eval-or-canvas.md`、新增 `features/pages.md`），新增 `docs/implementation/gate-final.md`、`docs/implementation/evidence/final/gate-final-verification.md`、`docs/implementation/evidence/final/gate-final/**`；后续提交按本门禁发现修正 `README.md`、`docs/demo-script.md`、`docs/submission-checklist.md` 的过时行并同步本文件与证据说明。
- **未改 Secret / 未 push / 未开 PR / 未改飞书**；本地服务已清理（端口 8125/8182/55435 无监听、无 uvicorn/app.worker/lib/server.js 残留、run 目录与 `.tmp/pgdata` 已移除）。

## 2. verify-super-atoms 最终验证（issue #36 步骤 2）

### 2.1 真实本地栈（隔离端口）

| 阶段 | 命令 | 结果 |
|---|---|---|
| Launch | `.agents/skills/verify-super-atoms/scripts/launch.sh --run-id gate-final-verify --web-port 8125 --sandbox-port 8182 --pg-port 55435 --pg-db super_atoms_gate_final` | exit 0；Postgres 55435、sandbox 8182（chromium ok）、worker、web 8125（`/health/ready` ok、SPA served）、bootstrap 默认项目 |
| Doctor | `scripts/doctor.sh --run-id gate-final-verify` | exit 0；**14 项全 PASS**（run_state/postgres/migrations head `0002_idempotency_keys`/web_process/web_port/web_live/web_ready/frontend_dist/spa/sandbox_process/sandbox_port/sandbox_healthz/worker/system_provider/owner_session） |
| Cleanup | `scripts/cleanup.sh --run-id gate-final-verify` | exit 0；停止 web/worker/sandbox/local_pg；端口/进程/run 目录归零（`doctor.sh` 无 run 报未启动，符合预期） |

### 2.2 可运行 journeys

| Feature | 命令 | 结果 | 关键断言/证据 |
|---|---|---|---|
| `publish-atomsdb` | `scripts/drive.sh --feature publish-atomsdb --run-id gate-final-verify --evidence-dir docs/implementation/evidence/final/gate-final/publish-atomsdb` | **PASS 12/12**（5.18s） | 首访 bootstrap（HttpOnly `sa_owner`）→ 默认项目 → 明确标注的 `seed_precondition.py` 前置 V1（stand-in）→ 预览 tab 列出 `V1 · 已验证` → `pv-7b4e6b260fefdc71` iframe（`山野咖啡 · 本地验证应用`）→ 发布 `shanye-verify` → 应用 Host 200/CSP/no-store、`/sdk.js` 含 `window.atomsdb`、dashboard Host `/api/apps` 404 → 应用 UI 通过 `window.atomsdb.set` 写入并刷新持久化 → DB `app_state` 有 `林小满/19:30` → UI 下线确认 → 应用 Host 404 `app_not_found` 且 `app_state` 保留 |
| `eval-or-canvas`（已按 W2/W3 UI 更新） | 同上 `--feature eval-or-canvas` | **PASS 4/4**（4.12s） | `/eval` 为 Eval 2.0：标题/副标题、`产物评测`/`Agent 评测` tabs、`judge-12` ready、`build-5` planned 且按钮禁用、`triage-20` ready、5 个门禁全 `未知`、`暂无评测运行`；工作区 `画布` 为 World Canvas：`修订 2`、4 个投影节点（`.react-flow__node`）、素材工具含 `生成（mock）`；DB：默认项目 4 个 bot 节点（W2-S4 修复）、4 个模板、默认项目 `SA` |
| `pages`（本次新增 driver） | 同上 `--feature pages` | **PASS 6 步 / 15 路由**（22.36s） | 1280×900 扫 `/`、`/projects`、`/projects/:id`、`/projects/:id/issues`、`/agents`、`/skills`、`/schedules`、`/connectors`、`/console`、`/eval`：0 console/page error、0 HTTP≥400、0 横向溢出、0 未命名控件、0 无标签输入、0 缺 alt；`/agents` 4 个 Agent 卡片（milo/nova/pip/scout）；`/connectors` 点 `连接 Gmail` 真实 API 创建 pending OAuth（`/api/connectors/oauth/mock-authorize?state=…`）；`/console` 待你处理出现 `needs-you-item[data-kind="oauth"]`，含 `打开授权链接` 与 `去连接器页面`（W2-N2）；390×844 窄屏：`narrow-shell`、导航抽屉 11 链接 + Escape 关闭、工作区 `聊天/工作区` 切换、Agents/Console/Eval 可用且无旧“需要更宽的窗口”占位（W3-02）；DB：1 条 pending OAuth、4 个画布 bot 节点 |

### 2.3 不可运行 journeys（不伪造、记录阻塞原因）

| Feature | 状态 | 原因 | 已有覆盖 |
|---|---|---|---|
| `home-generate-preview` | **首轮 BLOCKED；最终 PASS（生产真实 LLM E2E）** | 首轮约束禁止调用真实 LLM；后续 owner item 137 选定 `opencode-go-gmail`，2026-12-28 在生产 `4580a4c` 通过一次（#52） | 生产 E2E：首页 prompt（待办应用）→ Nova→Pip 276.6s → V1 `verified` 10/10 → 预览 → 发布 `w4-retest-oky4` → atomsdb 跨刷新持久（[`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)）。本地 `verify-super-atoms` 的 `publish-atomsdb` 仍用标注 seed（stand-in）；本地 `home-generate-preview` journey 不调用真实 LLM |
| `hitl-approval-question` | **未验证（首轮与最终均未验证）** | 真实暂停 Agno run 需工具审批/提问分支；本次真实 E2E 未走到该分支，不能伪造 resume | `tests/agent_runtime/test_hitl.py`、`tests/test_pipeline_s1_04.py` 覆盖 pause/resume 跨重启与幂等；`pages` 用真实 mock OAuth pending 请求验证 Console NeedsYou（Card/respond 路径由测试覆盖）；未声称已恢复真实 paused run |
| `iterate-versions` | **未验证（真实 LLM 下）** | 真实 E2E 只生成 V1，未跑真实 V2/迭代；S1-07 前端仍无 restore 控件（后端 restore API 存在） | 版本选择/预览/发布/下线由 `publish-atomsdb` 与生产 E2E 覆盖；restore/版本树由后端测试覆盖 |

### 2.4 W3 改动后的 selector/文案检查与 skill 更新

- **确认过期的旧文案/选择器**：`eval-or-canvas` 原断言 S1 占位文案（`画布占位`、`W2-F1 接入`、`裁判审计占位`）已失效（W2-02/W2-F1、W2-06/W2-F4 替换为真实 Eval 2.0 与 World Canvas）；`SKILL.md` 的 Canvas/Eval selector 表与“Eval and Canvas are placeholders in S1”说明过期；W3-02 移除了“需要更宽的窗口”占位并新增窄屏壳层/抽屉/工作区切换；W2-N2 新增 Console NeedsYou OAuth 链接 `needs-you-oauth-link` / `needs-you-oauth-connectors`。
- **只更新 skill（不改业务代码）**：
  - `scripts/drive.mjs`：重写 `eval-or-canvas` 断言（Eval 2.0 suites/gates/runs + World Canvas 修订/节点/mock AIGC + DB bot 投影）；新增 `pages` driver（10 路由 × 1280×900 审计 + 真实 connector OAuth → Console NeedsYou + 390×844 窄屏壳层/抽屉/工作区切换；a11y/溢出/console/HTTP 错误断言；写 `pages-audit.json`）。
  - `scripts/drive.sh`：帮助注释列出 `publish-atomsdb | eval-or-canvas | pages`。
  - `features/eval-or-canvas.md`：更新为当前 Eval 2.0 + World Canvas 行为、步骤与 Gotchas。
  - `features/pages.md`（新增）：页面扫描、Agents、连接器 OAuth、Console NeedsYou OAuth、窄屏壳层/抽屉/工作区的四段 feature 文档。
  - `features/README.md`、`SKILL.md`：更新 selector 表（narrow shell、workspace narrow、Canvas、Eval、其他页面）、drive 功能列表、阻塞/占位说明与 GATE-FINAL 维护记录。
- **语法检查**：`node --check scripts/drive.mjs`、`bash -n scripts/drive.sh` 均通过；实际跑通见 §2.2（证据在 `evidence/final/gate-final/{eval-or-canvas,pages}/`）。

## 3. 全量回归复验（issue #36 步骤 3）

| 类别 | 命令 | 结果 | 日志 |
|---|---|---|---|
| 后端依赖 | `uv sync --frozen` | exit 0 | `logs/backend-sync.txt` |
| 后端静态 | `uv run ruff check .` | exit 0；`All checks passed!` | `logs/backend-ruff.txt` |
| 后端测试 | `uv run pytest -q` | exit 0；**422 passed, 1 skipped**（155.38s） | `logs/backend-pytest.txt` |
| 前端安装 | `cd frontend && pnpm install --frozen-lockfile` | exit 0 | `logs/frontend-install.txt` |
| 前端类型 | `pnpm typecheck` | exit 0 | `logs/frontend-typecheck.txt` |
| 前端测试 | `pnpm test` | exit 0；**32 files / 207 tests passed**（11.64s） | `logs/frontend-test.txt` |
| 前端构建 | `pnpm build` | exit 0；入口 `index-nHXdp7Cn.js` **390.04 kB / gzip 124.56 kB**，无 >500 kB chunk 警告 | `logs/frontend-build.txt` |
| Sandbox | `cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm run warm-cache && npm test` | exit 0；**69 passed / 0 failed**（内部真实构建 + Chromium 验证通过） | `logs/sandbox-*.txt` |
| Eval mock | `source <run>/env.sh && uv run python -m app.eval --suites triage-20,judge-12 --mock` | exit 0；`ok=true`；`triage-20` succeeded（n=20, f1=1.0, explicit_request_compliance=1.0）run `f99a23e1-0318-4a9c-a198-81802b1edbdb`；`judge-12` succeeded（n=12, agreement_rate=1.0, misrelease_rate=0.0）run `22e9e0a3-602b-412c-85f5-71a0c1b86839`；3 项 gate 全 pass，`failed_gates=[]`、`unknown_gates=[]` | `logs/eval-mock.txt` |

- **与基线差异说明**：后端 `422 passed / 1 skipped` 与任务给的基线 `421 passed / 1 skipped` 相差 1 个测试，来自 `main@d5457c0`（W3-02，`d5e3a1f`）新增的 N1 回归测试 `tests/test_w2_05_providers.py::test_mock_media_provider_allows_omitted_or_empty_api_key_ref`，不是失败或跳过变化（skip 仍为 1）。前端 32 files / 207 tests、sandbox 69/69、eval mock 指标与 W3 基线一致。

## 4. 线上只读终检（issue #36 步骤 4）

> 首轮（`d5457c0`）全程只读，未创建/修改线上数据、未改 Secret、未触发真实 LLM。原始输出：[`logs/online-check.txt`](evidence/final/gate-final/logs/online-check.txt)。**最终生产为 `741543e`（§17）；本次终态复核见 §9.3。**

| 检查 | 结果 |
|---|---|
| `GET https://super-atoms.alfred-develop.online/health/ready` | **200** `application/json` 230 B：`{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},...}`；`system_default` 为 `adapter=deepseek, default_model=deepseek-chat`（未调用） |
| `GET /health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `GET /` + 静态资源 | **200** `text/html` 601 B（`<title>Super Atoms</title>`、`<div id="root">`、入口 `/assets/index-nHXdp7Cn.js`、`HSTS` 头）；入口 JS **200** `text/javascript` **390,049 B**（与 W3-02 构建产物一致） |
| 404 / 401 基线 | `/skills/foo` **404** `not_found`；`/api/nope` **404** `not_found`；无 Cookie `GET /api/projects` **401** `unauthenticated`；dashboard Host `GET /api/apps/foo/state` **404** `namespace_host_mismatch` |
| `pv-*` / `<slug>` 子域路由 | **复用 [`deploy-log.md`](deploy-log.md) §14.3 的复测记录**（d5457c0 部署 smoke，seed 前置版本，非 LLM）：`preview_url=https://pv-f87c4a3f39241627.alfred-develop.online` `/` 200（CSP/nosniff/no-store、无 `Set-Cookie`）、`/sdk.js` 200、atomsdb PUT/GET 200（错误 namespace 404 `namespace_host_mismatch`）；发布 `w304-smoke-53015f` 后 `https://w304-smoke-53015f.alfred-develop.online` `/` 200、`/sdk.js`/`/assets/app.js` 200、atomsdb PUT/GET/LIST 200 并持久化。**本次线上复测**：未知 `pv-nonexistent-gatefinal.alfred-develop.online` 与 `nonexistent-gatefinal.alfred-develop.online` 均 **404 `app_not_found`**（JSON） |
| GHCR 匿名拉取（d5457c0） | 无凭据 token 拉 manifest：`super-atoms-web:d5457c0…` **HTTP 200** digest `sha256:16d3edb581567f9fcc621c9049d9dd320c4c2d44b549c834ba43e75369f87bcc`；`super-atoms-sandbox:d5457c0…` **HTTP 200** digest `sha256:26776f9a18d51d9d6bcea5cb80911c7aeec6933327d7e758f53e8756f7217cda`（均与 §14.1 一致） |
| 线上 SHA 与 repo 一致性（首轮） | 首轮时线上部署 `d5457c0` = `main` 在 W3-02 合并后的代码 SHA；当时 `main`/`origin/main` 为 `805a10a`，`git diff --name-only d5457c0..805a10a` 仅部署记录文档（无代码差异）。**最终**：线上 `741543e`，仓库 `d000458` 仅合并 `741543e` 部署记录（§9.1） |
| 线上负向（Provider 缺失 503） | **未在线上执行**（需改线上配置/Secret，禁止）；由离线测试与 doctor 负向用例覆盖，线上状态 `[未验证]`（与 §14.4 一致） |

## 5. 安全 / QA 汇总与遗留风险（issue #36 步骤 6）

### 5.1 W3-01 安全矩阵

- [`evidence/w3/security-matrix.md`](evidence/w3/security-matrix.md)：新增 4 个文件 / 15 个安全测试，聚焦安全回归 **85 passed / 0 failed**（38.39s），全量 `ruff` 通过、`pytest` 421 passed / 1 skipped（当时基线 406/1 + 15 新增）；**0 blocker**。
- 覆盖：跨 owner 75 个请求全 404 且错误码精确（含跨项目引用/SSE 隔离）、Cookie 属性与仅存 SHA-256、应用子域无 Cookie/CORS 且带 CSP/nosniff、namespace Host 校验、沙箱无 DB/密钥/外网与 NetworkPolicy/镜像静态校验、上传 MIME 白名单/26MB/路径穿越/EXIF 去除、Webhook 签名/时间戳/轮换/去重/未信任 payload、未批准写入=0（grant 可见性/审批/拒绝/审计）、`DEMO_TOOLS_ENABLED=false`。
- **W2-S2/S3/N3 复核**：webhook 管理写无 Origin/恶意 Origin 403、入站免 Origin；>64KB 早拒/流式 413；资产与应用子域 `nosniff`；均通过。
- 本轮终检再次确认：`llm_calls=0`/`tool_calls=0`，本地 stack 无 ERROR/Traceback，cleanup 后无残留进程/端口。

### 5.2 GATE-W2 findings 处置状态

| ID | 问题 | 状态 | 证据 |
|---|---|---|---|
| W2-S1 | always-on 周期任务日志 `created` 冲突（任务必失败） | **已修**（`a41ba41`，merge `d5b160f`） | 线上 §13.5/§14 worker 日志无 Traceback、`schedule_scan_periodic` Success；**本次本地栈** `worker.log` 同样 `schedule_scan_periodic[1] ended with status: Success`（`created_count=0`），`watchdog_tick_periodic`/`dispatch_outbox_periodic` Success |
| W2-S2 | Webhook 管理写绕过 Origin 校验 | **已修**（`a5696f7`，merge `7054d59`） | security-matrix §5.1：无 Origin/恶意 Origin 的 PATCH/rotate/DELETE 全 403 |
| W2-S3 | 入站 webhook 先全量读 body 再限 64KB | **已修**（`a5696f7`） | security-matrix §5.3：Content-Length >64KB 早拒、chunked 流式 413，且不落库/不入队 |
| W2-S4 | 默认项目画布缺 4 个 Bot 节点 | **已修**（`3be1973`，merge `431c53d`） | 本次 `eval-or-canvas` 与 `pages`：默认项目 `canvas_items bot=4`；线上 §14.3 canvas 4 节点 4 bot |
| W2-S5 | 内置技能为空 + 市场种子多数 404 | **已修（真实 GitHub 安装仍未复验）**（`d2b9e3e`，merge `78d3fb4`） | 内置 `atomsdb-client` 随仓库交付、种子固定提交；线上 §14.3 `/api/skills/catalog` 8 个含 `atomsdb-client`；真实 GitHub 安装受网络/限流影响未在真实栈复验（已知限制） |
| W2-N1 | Mock 媒体 Provider 仍强制 `api_key_ref` | **已修**（`d5e3a1f`，W3-02） | 新增回归测试 `test_mock_media_provider_allows_omitted_or_empty_api_key_ref`；本次全量 pytest 通过 |
| W2-N2 | Connectors OAuth request 在 Console NeedsYou 无直达链接 | **已修**（`d5e3a1f`） | 本次 `pages`：Console 待你处理 OAuth 项显示 `打开授权链接`（mock-authorize URL）与 `去连接器页面`（`/connectors`） |
| W2-N3 | 资产响应缺少 `nosniff` | **已修**（`a5696f7`） | security-matrix §5.4：资产 content/thumbnail/download 与应用子域均带 `X-Content-Type-Options: nosniff` |

### 5.3 提交材料一致性检查（原过时表述已修正）

- **通过项（首轮）**：公开仓库 `AlfredChaos/super-atoms` 为 PUBLIC；`main == origin/main == 805a10a`；LICENSE 为 MIT © 2026 Alfred Chaos；`THIRD_PARTY_NOTICES.md` 含 shadcn/ui、AI Elements、open-bot-avatar、@xyflow/react、CodeMirror、Python 依赖版本/许可证声明（传递依赖与二进制分发前生成完整 NOTICE 的说明已写明）；`README.md`、`docs/implementation/plan.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md` 均存在；交付文档与 skill 文档 68 文件 **292 条相对链接全部解析，0 缺失**（修文档后复跑）；`.env.example` 覆盖 `app/core/config.py` Settings **29/29** 字段，另含 `ASSET_MAX_BYTES`、`BUILDER_SANDBOX_TIMEOUT_SECONDS`、`GITHUB_TOKEN`（三者在代码中通过 `os.environ` 读取，已核对）；`.env` 未跟踪（仅 `.env.example` 与 `spikes/t0-02-procrastinate/.env.example`）；仓库无真实密钥/token/Cookie/个人邮箱/手机号（仅测试夹具 `sk-abcdef1234567890` 等假值与占位符，与 `submission-checklist` 记录一致）；本次新增证据目录无 Cookie/token 值。
- **首轮原过时表述已修正（当时状态：部署 `d5457c0`、真实 LLM E2E 未验证、item 137 待 owner 决策）**；**最终状态（2026-12-28 `gate-final-2`）再次更新为：生产 `741543e`、真实 LLM 主链 E2E 在生产 `4580a4c` 通过一次（#52）、item 137 已解决（`opencode-go-gmail`），其余未验证项按 §9.4 保留**；本次 `gate-final-2` 文档链接与 secret 复扫结果见 §9.3：

| 文件:行 | 原过时内容（首轮前） | 首轮修正后（时点状态；最终以 §9 为准） |
|---|---|---|
| `README.md:8` | 最后部署 SHA `3d9324b`（§13.5） | 首轮时点：最后部署 `d5457c0`（§14）、真实 LLM E2E 未验证；最终已更新为生产 `741543e` + 真实 LLM E2E 通过一次（§9） |
| `README.md:160` | pytest `395 passed / 1 skipped`（W2 基线） | GATE-FINAL `422 passed / 1 skipped`（W2 基线 395/1；W3-01 新增安全测试 + W3-02 新增 1 个 N1 测试） |
| `README.md:161` | 前端 `32 files / 204 tests` | `32 files / 207 tests` + 入口 390.04 kB/124.56 kB gzip + `pages` 6 步/15 路由 |
| `README.md:180` | 窄屏仅 Projects/Issues 重排，其余显示“需要更宽的窗口” | W3-02 全路由窄屏壳层/抽屉/工作区切换（390×844 15 路由验证），移除旧占位 |
| `docs/demo-script.md:8,68` | 小于 1024px 显示“需要更宽的窗口”占位 | W3-02 已移除该占位；390×844 可用（导航抽屉、聊天/工作区切换），桌面视图更完整 |
| `docs/submission-checklist.md:11,72` | 最后部署记录 `main@3d9324b`（§13.5） | 首轮时点：最后部署记录 `main@d5457c0`（§14）、真实 LLM E2E 待 item 137；最终已更新为 `741543e` + 真实 E2E 通过（§9） |

> 修后复查：[`logs/repo-checks-post-doc-fix.txt`](evidence/final/gate-final/logs/repo-checks-post-doc-fix.txt)（链接 68 文件/292 条/0 缺失；secret 扫描仅测试夹具与占位符；stale-grep 仅剩“已移除旧占位”的否定性说明）。`docs/eval-report.md` 的 mock 指标与本次复跑一致（同为 f1=1.0 / explicit=1.0 / agreement=1.0 / misrelease=0.0，真实 LLM 未运行已标注）；其运行 ID/日期为 W3-03 历史记录，不需要重写；`README.md` 文档索引已补 `gate-final.md` 与 FINAL 证据说明，`docs/implementation/README.md` 未列 gate 文件不构成阻塞。

### 5.4 Owner 风险接受表（已知限制 / 延期项）

| 风险/未验证项 | 现状 | 影响 | Owner 处置 |
|---|---|---|---|
| 真实 LLM 生成主链（`home-generate-preview`、线上无痕 E2E） | **已验证一次**（2026-12-28，生产 `4580a4c`，#52）：`opencode-go-gmail` + `deepseek-v4.1-flash`；`你好` 闲聊 + 待办生成 276.6s → V1 `verified` 10/10 → 预览/发布/atomsdb 持久，D2/D3 通过 | 只测过 1 次生成 + 1 次闲聊，样本/额度有限；D1 降级分支线上未触发（仅离线测试）；演示前仍需准备 V1 避免现场等待/额度耗尽 | owner 确认接受单次验证的残余风险；后续补多次稳定性/费用预算与 D1 降级线上验证 |
| 真实暂停 Agno run HITL 浏览器恢复 + worker 重启 | 集成测试覆盖；真实 E2E 未走到工具审批/提问分支，浏览器内真实暂停/恢复未验证 | 演示只能展示卡片/respond 或标注 stand-in；不能声称真实 resume | 后续补验或接受风险并如实说明 |
| 真实 Composio / 真实 AIGC / 真实 GitHub 技能安装 | 默认 mock；未验证外部副作用；GitHub 安装受限流/网络影响 | 连接器、媒体、技能市场演示必须以 mock/`is_mock=true` 口径呈现 | 接受为 P0 范围外；后续按 README §6 优先级推进 |
| 安全矩阵 5 项 accepted risk（A1 未知非应用 Host 回退 dashboard；A2 全局 Eval run 跨 owner 可见；A3 真实 LLM 提示注入鲁棒性未实测；A4 沙箱 NetworkPolicy 未在真实集群实测；A5 匿名 `client_id` 非认证 / dashboard SPA HTML 无额外 nosniff） | 记录于 [`evidence/w3/security-matrix.md`](evidence/w3/security-matrix.md) §6 | 低-中；均有代码/部署边界兜底与文档说明 | 已在 W3-01 记录；请 owner 在提交前确认接受 |
| SRE 待办（deploy §7 #6 PG 定时备份、#7 DATA_DIR 备份/清理、#8 ResourceQuota/LimitRange、#10 NodePort 31522 防火墙） | 未做；一次性备份在 bangkok `~/backups/` | 生产运维风险，不影响功能验收 | 建议提交后纳入轮转/加固 |
| 线上 Provider 缺失 503 负向检查 | 未在线上执行（禁止改线上配置/Secret） | 线上负向行为未直接观测；离线测试覆盖 | 可接受或由 owner 在维护窗口验证 |

**P0 blocker 检查**：首轮非 LLM 终检 **0 个 P0 blocker**；item 137 后续已解决并完成一次真实 LLM 线上 E2E（#52）。最终残余风险见 §9.4。

## 6. 提交材料核对（issue #36 步骤 5 / 7）

| # | 交付物/检查 | 状态 | 证据/说明 |
|---|---|---|---|
| 1 | 线上可测试链接 | **PASS** | <https://super-atoms.alfred-develop.online>；生产 `main@741543e`（[`deploy-log.md`](deploy-log.md) §17）；`/health/ready` 200 四 ok，系统 Provider `openai_like` / `deepseek-v4.1-flash`；真实 LLM 主链 E2E 已在生产 `4580a4c` 通过一次（#52） |
| 2 | GitHub public 源码 | **PASS** | <https://github.com/AlfredChaos/super-atoms>；visibility PUBLIC；`main == origin/main == d000458`（`741543e` 部署记录合并，代码相同；本次未 push） |
| 3 | README/DESIGN | **PASS（终态已按 §9 更新过时行）** | `README.md` + `docs/proposal.md` + `docs/architecture/README.md` + `docs/adr/README.md` + `docs/api/README.md`；链接检查见 §9.3 |
| 4 | 评测报告 | **PASS** | `docs/eval-report.md`（mock 指标不变且明确标注；§8 单独记录生产真实 LLM E2E 通过，不编造真实 LLM 套件数字）；原始输出 `evidence/w3/eval-mock.json` + `logs/eval-mock.txt` |
| 5 | 演示脚本 + 可选录屏 | **PASS（脚本）/ 未制作（录屏可选）** | `docs/demo-script.md` 已更新真实路径/额度/耗时与未验证项；录屏未制作（可选，由 owner 决定） |
| 6 | LICENSE / THIRD_PARTY_NOTICES | **PASS** | MIT © 2026 Alfred Chaos；第三方依赖/复制组件许可登记完整（分发二进制前补齐完整 NOTICE 的说明已在文首） |
| 7 | 全仓库 secret/敏感扫描 | **PASS** | 见 [`logs/repo-checks.txt`](evidence/final/gate-final/logs/repo-checks.txt)：无真实密钥/token/Cookie/个人邮箱/手机号；命中仅为测试夹具/占位符；新增证据扫描无敏感值 |
| 8 | `.env.example` 覆盖 | **PASS** | Settings 29/29 字段全部覆盖；额外 3 个 env（`ASSET_MAX_BYTES`、`BUILDER_SANDBOX_TIMEOUT_SECONDS`、`GITHUB_TOKEN`）在代码中读取；全部占位/空值 |
| 9 | 文档链接检查 | **PASS** | 首轮 67 文件 277 条相对链接 0 缺失；本次 `gate-final-2` 更新文档的复扫见 §9.3（同一脚本） |
| 10 | 飞书副本第 4 节字段 | **待 owner** | 未打开/未修改飞书；终态字段清单见 §7 与 §9.6（已按 `741543e`/#52 更新） |

## 7. 飞书副本 / 待 owner 填写与提交清单（issue #36 步骤 7）

> 飞书原文：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>（**本次未打开/未修改**）。以下按 `docs/submission-checklist.md` §4 字段整理，时点值为 2026-12-28 GATE-FINAL 终检结果；需 owner 复制文档、标题标注姓名后逐项填写。

| 字段 | 建议填写值（当前口径） |
|---|---|
| 标题/姓名 | `Super Atoms — <你的姓名>`（飞书副本标题标注姓名） |
| 项目名称 | Super Atoms — Always-on Super-agent App Studio |
| 一句话定位 | 用 Super-agent 的常驻运行时架构（Inbox/Timers/Memory/Permissions/Outbox）重新组织 Atoms 式“一句话生成应用 → 预览 → 迭代 → 发布”闭环，并用 Eval 2.0 同时评测产物与平台 Agent。 |
| 线上可测试链接 | <https://super-atoms.alfred-develop.online>（生产 `main@741543e`，`/health/ready` 200 四 ok，Provider `openai_like` / `deepseek-v4.1-flash`；2026-12-28 真实 LLM 主链 E2E 在生产 `4580a4c` 通过一次：#52，`你好` 闲聊 + 276.6s 生成 V1 已验证 10/10 → 预览/发布/atomsdb 持久） |
| GitHub public 源码链接 | <https://github.com/AlfredChaos/super-atoms>（PUBLIC；`main@d000458`，为 `741543e` 部署记录合并，代码与 `741543e` 相同） |
| 简明说明文档（README / DESIGN） | <https://github.com/AlfredChaos/super-atoms/blob/main/README.md>（DESIGN 索引：`docs/proposal.md`、`docs/architecture/README.md`、`docs/adr/README.md`、`docs/api/README.md`） |
| 评测报告 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/eval-report.md>（mock：`triage-20` f1=1.0 / explicit=1.0，`judge-12` agreement=1.0 / misrelease=0.0，均标注 mock；§8 另记录真实 LLM 线上生成 E2E 通过一次，非 Eval 套件指标） |
| 演示脚本 / 录屏 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/demo-script.md>；录屏可选，当前未制作（若录制后补链接） |
| 完成度说明 | 主链、匿名首访、三栏工作区、sandbox 构建/页面验证、版本/预览/发布/atomsdb、Console、Eval mock、Canvas/Issues、连接器 mock/grants 已实现并验证；**生产已通过一次真实 LLM 主链 E2E**（2026-12-28，生产 `4580a4c`，#52：`你好` 闲聊 + Nova→Pip 276.6s → V1 `verified` 10/10 → 预览 → 发布 `w4-retest-oky4` → atomsdb 跨刷新持久；D2/D3 通过）；#50/#51 随 `4580a4c`、#53 随 `741543e` 部署，#47 watchdog 1800s。**仍未验证**：真实 Composio OAuth/连接器、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级分支线上（仅离线测试）、真实 LLM Eval 套件、`planned` 套件与 P1/P2。真实调用仅 1 次生成 + 1 次闲聊。 |
| 工程取舍与未实现项 | 单 Python 服务 + React SPA + stateless Node sandbox；匿名 owner 无登录；P0 本地资产存储；限额/限流/预算仅占位不执行；mock/loopback 与真实边界严格区分（见 README §5/§7）；安全 5 项 accepted risk 见 `evidence/w3/security-matrix.md`。 |
| 后续扩展优先级 | ① 真实 LLM 多次稳定性/费用预算、真实暂停 HITL 浏览器恢复、D1 降级线上验证；② 真实 Composio 连接器与审批；③ `build-5`/`concierge-8`/`connector-6` Eval 与 CI 回归；④ 真实 AIGC/对象存储；⑤ 自定义 Agent 最小形态；⑥ 体验/性能；⑦ Always-on 深化（详见 README §6）。 |
| 安全与限额说明 | 匿名 owner Cookie（HttpOnly/Secure/SameSite=Lax/无 Domain）、Origin+CSRF、跨 owner 404、应用子域隔离/CSP、沙箱无 DB/密钥/外网、连接器默认拒绝+写审批、Webhook HMAC+64KB、上传白名单/大小限制；产品级限流/预算拦截未实现（README §7）。 |
| 许可 / 第三方声明 | MIT（`LICENSE`）；第三方依赖与 shadcn/ui、AI Elements 复制组件许可见 `THIRD_PARTY_NOTICES.md`；独立项目，非 DeepWisdom/Atoms 官方，未使用其品牌资产。 |
| AI 工具账单截图（可选加分） | 由 owner 按实际使用情况补充；仓库不含账单/账户信息。 |
| 已知限制/备注 | 线上部署 `main@741543e`（`deploy-log.md` §17；前置 `4580a4c` §16）；仓库头 `d000458` 仅合并部署记录。真实 LLM 主链 E2E 已在生产 `4580a4c` 通过一次（#52，仅 1 次生成 + 1 次闲聊，额度有限）；仍未验证：真实 Composio、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级分支线上（仅离线测试）、真实 LLM Eval 套件与 `planned` 套件；未配置的服务显式失败，不伪造成功；SRE 待办（§5.4）待 owner 处理。 |

**Owner 待办（提交前；终态）**：
1. ✅ **item 137 已解决**（首轮待办）：owner 选定 `opencode-go-gmail`（`openai_like` / `deepseek-v4.1-flash`，#43 / `03b0701`），真实 LLM 线上主链 E2E 已在生产 `4580a4c` 通过（#52）；#50/#51、#53、#47 已修复部署。
2. ✅ 已完成：首轮 §5.3 过时行已修正；本次 `gate-final-2` 再次更新六个交付文档为终态口径（见 §9）。
3. 确认接受剩余未验证项与残余风险（真实 Composio/真实 GitHub 技能安装/真实 AIGC/浏览器真实 HITL 暂停恢复/D1 降级线上/真实 LLM Eval 套件与 `planned` 套件/SRE 待办/5 项安全 accepted risk；详见 §9.4）。
4. 填写并提交飞书副本第 4 节（§7/§9.6）；可选补录屏与 AI 工具账单截图。
5. 由 owner 执行最终 push/PR（`gate-final-2` 未 push、未开 PR）；确认线上是否需要随 docs 再次部署（仅文档变更，无需）。
6. 确认演示前准备：模型额度充足并提前生成示例 V1（真实生成实测约 276.6s，仅 1 次）；使用 seed 时明确标注，不声称未验证项已接通。

## 8. 本分支提交说明

- **分支**：`gate-final`（base `main@805a10a`）。
- **提交信息**：`5a9cd4a` — `docs(gate): record GATE-FINAL non-LLM verification and evidence`（`Co-authored-by: omp <ctx_1aa63ca5e312>`）；后续提交 — `docs(delivery): refresh stale status lines for GATE-FINAL`（修正 README/demo-script/submission-checklist 过时行并同步本文件/证据，`Co-authored-by: omp <ctx_07e6c457674a>`）。
- **包含**：
  - `docs/implementation/gate-final.md`（本文件）
  - `docs/implementation/evidence/final/gate-final-verification.md`
  - `docs/implementation/evidence/final/gate-final/`（`publish-atomsdb/`、`eval-or-canvas/`、`pages/`、`logs/`）
  - `.agents/skills/verify-super-atoms/` 更新：`scripts/drive.mjs`、`scripts/drive.sh`、`SKILL.md`、`features/README.md`、`features/eval-or-canvas.md`、新增 `features/pages.md`
- **未改**：业务代码（`app/`、`frontend/`、`builder_sandbox/`、`deploy/`、`alembic/`、`tests/`）、Secret、飞书、`main`；未 push / 未开 PR。
- **验证方式**：见 §2–§4 与证据文档；所有命令在最后一次 skill 脚本编辑之后执行（journeys/pages/eval 均通过）。

## 9. 最终门禁复核与最终结论（2026-12-28，`gate-final-2`）

### 9.1 验证对象与证据

| 项 | 值 |
|---|---|
| 线上站点 | `https://super-atoms.alfred-develop.online`，生产部署 **`main@741543e`**（[`deploy-log.md`](deploy-log.md) §17；`/health/ready` 200，`database/migrations/system_provider/asset_store` 全 `ok`，`system_default` = `adapter=openai_like, default_model=deepseek-v4.1-flash`） |
| 仓库 | `main == origin/main == d000458`（合并 `gate-final-2` 的基线；`d000458` 仅合并 `741543e` 的部署记录，代码与 `741543e` 相同）；本次分支 `gate-final-2` 只改文档，未 push / 未开 PR |
| 前置生产 | `main@4580a4c`（[`deploy-log.md`](deploy-log.md) §16）：真实 LLM E2E 执行时所在版本 |
| LLM Provider | owner item 137 选定 `opencode-go-gmail` 自定义 OpenAI 兼容 provider（`base_url https://opencode.ai/inference/go/v1`，模型 `deepseek-v4.1-flash`，必需头 `x-opencode-session` 经 `SYSTEM_LLM_EXTRA_HEADERS` 注入 ConfigMap/Secret；#43 / merge `03b0701`） |
| 真实 LLM E2E 证据 | [`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)（issue #52，已关闭）：`checks.json`、`final-state.json`、`d2-before/after-reload.json`、`ui-timeline.json` 与 20 张截图 |
| 部署与冒烟证据 | [`deploy-log.md`](deploy-log.md) §16（`4580a4c`）与 §17（`741543e`）；[`evidence/w4/followup-deploy/smoke.txt`](evidence/w4/followup-deploy/smoke.txt)、[`evidence/w4/fix-deploy/smoke.txt`](evidence/w4/fix-deploy/smoke.txt) |

### 9.2 最终验收结果（issue #36 验收标准对照）

| 验收项 | 结果 | 依据 |
|---|---|---|
| 线上 demo URL 可用、E2E 主链通过 | **PASS** | `/health/ready` 200 四 ok（本次只读复测 `/health/ready`=200、`/`=200）；真实 LLM 主链 E2E 于 2026-12-28 在生产 `4580a4c` 通过一次（#52）：UI 回归 A **8/8**；`你好` 闲聊 6.1s 正常、无策略错误文案/无决策卡；一次真实生成 Nova→Pip **276.6s** → V1 `verified`、自检 **10/10**、Pip judge 第 1 次 `status=ok`（未触发 D1 降级）；D2 中途刷新 13→13 步、0 丢失，终态 41 步/4 轮可见；D3 终态无运行中/STOP；预览渲染、发布 `w4-retest-oky4`、atomsdb 添加/勾选/删除在全新无 Cookie 浏览器上下文跨刷新持久 |
| 缺陷修复回归 | **PASS** | #50/#51（D1 Pip judge 重试/降级、D2 `run_steps` 身份、D3 终态步骤/UI）随 `4580a4c` 部署（§16）；#53 活动卡状态改为以 run 终态为准随 `741543e` 部署（§17，前端改动，worker/web 日志无 Error）；#47 watchdog 1800s（`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`）与 Nova 提示预算收紧（§15/§17 配置与容器 env 确认） |
| 安全矩阵无未解决 blocker；W3 验收完成或明确延期 | **PASS（0 P0 blocker）** | 首轮安全矩阵 0 blocker / 5 accepted risks（§5.1、§5.4）；真实 LLM E2E 未发现安全阻塞；未验证项已逐项列于 §9.4，不声称已完成 |
| 仓库公开内容完整、无密钥 | **PASS** | 仓库 PUBLIC；本次 secret 扫描（见 §9.3）无真实密钥/token/Cookie/个人邮箱/手机号；命中仅为文档中记载的扫描模式/历史记录与测试夹具；`.env` 未跟踪 |
| 文档与事实一致（六个文档更新） | **PASS** | `README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`docs/implementation/gate-final.md`、`docs/implementation/plan.md` 已按 `741543e` / #52 终态更新；`eval-report.md` 保留 mock 口径与指标并新增 §8（真实 E2E 与套件指标分开）；`demo-script.md` 保留真实/mock 区分警告并标注额度/耗时限制；Submission checklist §4 已填入当前可复制字段 |
| 最终门禁结论、遗留风险、owner 待办 | **PASS** | 本文件 §9.4/§9.5/§9.6；`docs/submission-checklist.md` §4/§5 |
| 飞书副本第 4 节 | **待 owner** | 本任务未打开/未修改飞书文档；填写清单见 §7 与 `docs/submission-checklist.md` §4 |

### 9.3 本次终态复核（在最终工作树上执行）

| 检查 | 命令/方式 | 结果 |
|---|---|---|
| Markdown 相对链接 | 对本次更新的 6 个文档提取相对链接并按文档目录解析 | **files=6, checked=104, bad=0**（全部解析） |
| Secret 模式扫描（tracked 文件，排除 lockfile） | `git grep -nE "sk-[A-Za-z0-9]{16,}\|ghp_...\|github_pat_\|AIza...\|xox[baprs]-\|-----BEGIN ... PRIVATE KEY-----\|AKIA[0-9A-Z]{16}"` | 原始模式命中 **13 行**，分布在 7 个文件（`docs/implementation/gate-final.md`、`docs/submission-checklist.md`、`docs/implementation/evidence/final/gate-final-verification.md`、`docs/implementation/evidence/s1/gate-s1-verification.md`、`docs/implementation/evidence/final/gate-final/logs/repo-checks*.txt`、`tests/test_logging_redaction.py`）；均为**文档记载的扫描命令/历史结果**或测试夹具 `sk-abcdef1234567890`，**无真实密钥** |
| Secret 模式扫描（Cookie/Bearer） | `git grep -nE "sa_owner=[A-Za-z0-9_.-]{10,}\|Bearer [A-Za-z0-9_.-]{15,}"` | 仅测试夹具与首轮证据文本（`not-a-real-token`、`Bearer secret-token-...`、`header-secret-value-999` 等），无真实 Cookie/token |
| 个人邮箱/手机号 | `git grep` 个人邮箱域模式；`git ls-files \| grep -E '(^\|/)\.env'` | 个人邮箱 0 命中；tracked env 仅 `.env.example` 与 `spikes/t0-02-procrastinate/.env.example` |
| 改动范围 | `git diff --name-only`（截至验证时） | 仅 6 个文档：`README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`docs/implementation/gate-final.md`、`docs/implementation/plan.md`；未触碰 `app/`、`frontend/`、`builder_sandbox/`、`tests/`、`alembic/`、`deploy/` |
| 线上只读检查 | `curl -sS -o /dev/null -w '%{http_code}' https://super-atoms.alfred-develop.online/health/ready` 与 `/` | `/health/ready` **200**；首页 `/` **200** |

### 9.4 残余风险与未验证项（保留诚实口径）

| 项 | 现状 | 影响/说明 |
|---|---|---|
| 真实 LLM 只验证过 1 次生成 + 1 次闲聊 | 2026-12-28 生产 `4580a4c`，#52；未重试、未多次采样 | 已证明浏览器真实主链可跑通，但不能证明稳定性/延迟分布/费用；模型额度有限且产品级限流/预算拦截未实现 |
| D1 降级分支（Pip LLM judge 返回非法输出时重试/降级） | 仅离线测试覆盖；生产 E2E judge 第 1 次即 `status=ok`，未走到降级 | 线上降级文案/行为未直接观测 |
| 真实 HITL 暂停/恢复 | 浏览器内真实暂停 run + worker 重启恢复未验证（真实 E2E 未走工具审批/提问分支） | 演示只能用预置卡/mock OAuth 并明确标注 stand-in，不能声称真实 resume |
| 真实 Composio OAuth/连接器、真实 AIGC、真实 GitHub 技能安装 | 未验证；默认 mock（`is_mock=true`）；GitHub 安装受限流/网络影响 | 演示按 mock 口径呈现；真实凭据未验收 |
| 真实 LLM Eval 套件与 `planned` 套件 | `triage-20`/`judge-12` 只有 mock 指标；`build-5`/`concierge-8`/`connector-6` 为 `planned` | eval-report 已明确区分，不编造真实 LLM 套件数字 |
| P1/P2 | 自定义 Agent 最小形态、真实 AIGC provider、页面交互冒烟、版本在线编辑等仍未实现（README §5.3） | 范围外，文档明确列出 |
| 安全矩阵 5 项 accepted risk | 见 [`evidence/w3/security-matrix.md`](evidence/w3/security-matrix.md) §6 | 需 owner 确认接受 |
| SRE 待办 | deploy §7 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理、#8 ResourceQuota/LimitRange、#10 NodePort 31522 防火墙 | 一次性备份在 bangkok `~/backups/`，建议纳入轮转/加固 |
| 线上 Provider 缺失 503 负向 | 未在线上执行（禁止改线上配置/Secret） | 离线测试覆盖，线上 `[未验证]` |

### 9.5 Go / No-Go 结论

**GO（带残余风险）**。理由：生产 `main@741543e` 健康就绪（`/health/ready` 200 四 ok、首页 200）；真实 LLM 线上主链 E2E 已在生产 `4580a4c` 通过一次且缺陷 #50/#51/#53/#47 已修复部署；首轮非 LLM 终检（本地真实栈 3 journeys + 全量回归 + 安全矩阵）0 P0 blocker；仓库无真实密钥、公开可用、交付文档已按终态更新；剩余缺口均为明确记录、可披露的验证范围外/样本限制，不阻断提交。**前提**：owner 在飞书副本与演示中如实披露 §9.4 的未验证项与额度/样本限制，不将 mock 指标或单次真实 E2E 表述为全面验证。

### 9.6 Owner 待办（提交前）

1. 填写并提交飞书副本第 4 节（字段见 §7 与 `docs/submission-checklist.md` §4，已按生产 `741543e` 与 #52 更新；标题标注姓名）。
2. 可选：录制 2–3 分钟演示视频；按实际使用补充 AI 工具账单截图。
3. 最终 review 本批文档变更；确认后由 owner 执行 commit/push/开 PR（`gate-final-2` 未 push、未开 PR）。
4. 确认接受 §9.4 残余风险（含 5 项安全 accepted risk、SRE 待办、单次真实 LLM 验证样本限制）。
5. 演示前确认模型额度并提前准备已生成的 V1（真实生成实测约 276.6s）；若使用 seed 或 mock 路径，按 `demo-script.md` 明确标注。
