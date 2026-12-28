# GATE-W2 门禁结论：W2 并行阶段集成 + 集中 Code Review / QA

> **日期**：2026-12-28 · **对应 issue**：[GitHub #31](https://github.com/AlfredChaos/super-atoms/issues/31)（GATE-W2）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main@1f1dbff`（`1f1dbffdc36ff65fccd8d0dd8b12223947cfd230`，Merge W2-F3；含 W2-01..06 与 W2-F1..F5）。**分支**：`gate-w2-verify`（base `1f1dbff`；本次只写门禁/证据文档）。
> **基线同步**：验证前已 `git fetch origin main`，`HEAD...origin/main = 0 0`，`origin/main` 同为 `1f1dbff`，无额外文档或代码提交。
> **证据**：[`evidence/w2/gate-w2-verification.md`](evidence/w2/gate-w2-verification.md) · [`evidence/w2/publish-atomsdb/`](evidence/w2/publish-atomsdb/) · [`evidence/w2/pages/`](evidence/w2/pages/) · [`evidence/w2/logs/`](evidence/w2/logs/)
> **结论**：**PASS WITH RISK（放行 W3，附带 5 项 should-fix；无 blocker）**。静态/单元/构建、空库迁移、eval mock、真实本地栈 `publish-atomsdb`（12/12）、W2 页面真实会话（14/14）与关键 API 抽查（80 项）均通过；跨 owner 全 404、无真实 LLM/Composio 调用、`llm_calls=0`/`tool_calls=0`。发现 5 项 should-fix + 3 项 nit；其中 **W2-S1（always-on 周期任务日志 KeyError）与 W2-S2（webhook 管理路由 Origin 豁免过宽）建议 W3 第一批立即修**。真实 LLM 生成主链、真实暂停 run 的 HITL 浏览器旅程、真实 Composio/MCP 与生产部署不在本次实测范围（生产部署归并行 `gate-w2-deploy`）。

## 0. 门禁摘要

| 维度 | 结果 | 说明 |
|---|---|---|
| 后端静态/单元 | **PASS** | `uv sync --frozen` exit 0；`uv run ruff check .` → `All checks passed!`；`uv run pytest -q` → **395 passed / 1 skipped**（145.50s；基线 ≥395/1） |
| 迁移/schema 漂移 | **PASS** | 干净库 `alembic upgrade head` exit 0（head `0002_idempotency_keys`）；干净库与 launch DB `alembic check` 均 `No new upgrade operations detected.` |
| 前端 | **PASS** | `pnpm install --frozen-lockfile`、`pnpm typecheck`、`pnpm test`（**32 files / 204 tests passed**，基线 ≥204）、`pnpm build` 全 exit 0；入口 `index-Cs-LCsIV.js` **387.82 kB / gzip 124.12 kB**（预算 ≤500/≤150）；懒加载 `FilesTab` 668.39 kB / 229.31 kB warning（非入口，见 §4/§5） |
| Sandbox | **PASS** | 先 `npm ci --ignore-scripts --no-audit --no-fund` 与 `npm run warm-cache`（一次性网络准备，cache 275,118,594 B），`npm test` → **69 passed / 0 failed**；内部真实构建+Chromium 验证 2.1s |
| Eval CLI（mock） | **PASS** | `uv run python -m app.eval --suites triage-20,judge-12 --mock` exit 0；`triage-20` succeeded (n=20, f1=1.0, explicit=1.0)，`judge-12` succeeded (n=12, misrelease_rate=0.0)；3 项 gate 全 pass |
| 真实本地栈（隔离端口） | **PASS** | `launch.sh`（web `8123`/sandbox `8180`/Postgres `55433`，空数据目录）→ `doctor.sh` 全 PASS；发布 journey 12/12；W2 页面 14/14、0 console/page error、0 failed response；清理后端口/进程/临时目录归零，证据保留 |
| `publish-atomsdb` journey | **PASS（带标注 seed/transport）** | 真实浏览器 12/12：预览 iframe → 发布 `shanye-verify` → 应用 Host → atomsdb 写入/刷新持久化 → 下线 404 且数据保留；`seed_precondition.py` 为 precondition stand-in，本地 `*.alfred-develop.online` 路由为 Ingress 映射 stand-in，均明确标注 |
| W2 页面真实会话 | **PASS** | 使用 `launch.sh` owner Cookie（真实匿名会话）访问 Projects / Issues 看板+DAG+抽屉 / Agents / Skills / Schedules / Connectors / Console / Eval / Workspace Canvas；14/14 步骤通过；a11y 基础检查 8 页 0 未命名按钮/0 无标签输入/0 无 alt 图片；Projects/Issues 窄屏 390px 无横向溢出 |
| 关键 API 抽查 | **PASS（80 项断言；2 findings）** | Issues CRUD/并发编号/环检测/blocked/dispatch 幂等、资产上传安全（SVG/HTML/JS/26MB/路径归一化）、图片/AIGC mock 状态机、Canvas 409/分组/删节点保资产、Schedule preview/cron/run-now、Webhook HMAC/时间戳/去重/轮换/64KB、Connector mock OAuth/deny/重放/grants/级联、Provider 权限、Eval unknown→pass/报告/feedback、Console policy/memory/outbox/look-around、跨 owner 全 404；`llm_calls=0`/`tool_calls=0` |
| 集中 Review / QA | **PASS WITH RISK** | 0 blocker；**5 should-fix**（always-on 周期任务日志 KeyError、webhook 管理 Origin 豁免、webhook 入站先全量读 body、默认项目缺 bot 节点、内置技能为空且多数种子路径 404）；**3 nit**；Q1–Q14 适用项见表 §3 |
| 密钥/边界扫描 | **PASS（无 secret 入库；1 项 Origin 绕过）** | 无真实密钥；secret-refs 不回值；system provider 403；跨 owner 全 404；webhook 列表不回 secret；`/api/webhooks/` 管理写无 Origin 被接受（W2-S2） |

## 1. 范围与验收 Checklist（issue #31）

| 验收项 | 结果 | 证据 |
|---|---|---|
| 评论含 verify 证据/测试结果/reviewer/QA 结论/blocker 列表 | **PASS** | 本文件 + `gate-w2-verification.md`；blocker 0；should-fix 5 |
| 扩展 verify 通过（主链 + W2 页面 + 关键 API） | **PASS（等价驱动）** | `publish-atomsdb` 12/12；W2 页面 14/14（真实会话 Playwright）；API 冒烟 80 检查；因任务范围未改 `.agents/skills/verify-super-atoms`，W2 页面/API 检查用等价脚本留证（见 §5 未验证/建议） |
| 跨 owner / Cookie 隔离 / 未批准写入=0 基线 | **PASS** | 跨 owner：project/issue/asset/schedule/connector/eval 均 404；Cookie 真实会话鉴权；未批准写入由 `tests/agent_runtime/test_w2_04_connectors_runtime.py`（817 行）等集成测试覆盖；真实栈无 LLM/MCP 调用（`llm_calls=0`/`tool_calls=0`） |
| blocker 全关或有明确延期决策 | **PASS（0 blocker）** | 无 blocker；should-fix 分流见 §4 |
| W3 清单确认；证据在 `evidence/w2/` | **PASS** | §5 放行建议；证据目录 79 个文件 / 3.4 MB（含 18 张页面截图、publish journey 截图与 DB/HTTP dump、命令日志） |

## 2. 执行命令与结果速查

| 类别 | 命令 | 结果 |
|---|---|---|
| 后端 | `uv sync --frozen && uv run ruff check . && uv run pytest -q` | exit 0；ruff All checks passed；**395 passed, 1 skipped**（145.50s） |
| 迁移 | 干净库 `uv run alembic upgrade head` / `alembic check`；launch DB `alembic check` | exit 0；`0002_idempotency_keys (head)`；`No new upgrade operations detected.`（两份库） |
| 前端 | `cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build` | exit 0；**32 files / 204 tests**；入口 387.82/124.12 kB；`FilesTab` 668.39/229.31 kB warning |
| Sandbox | `cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm run warm-cache && npm test` | exit 0；warm-cache 275,118,594 B；**69 passed / 0 failed**（内部 build+verify 2.1s） |
| Eval | `source <run>/env.sh && uv run python -m app.eval --suites triage-20,judge-12 --mock` | exit 0；`ok=true`；两 suite succeeded；3 gates pass |
| 本地栈 | `scripts/launch.sh --run-id gate-w2-verify --web-port 8123 --sandbox-port 8180 --pg-port 55433 --pg-db super_atoms_verify`；`scripts/doctor.sh` | launch exit 0；doctor 全 PASS exit 0 |
| Journey | `scripts/drive.sh --feature publish-atomsdb --evidence-dir docs/implementation/evidence/w2/publish-atomsdb --run-id gate-w2-verify` | exit 0；**12/12** |
| W2 页面 | 真实会话 Playwright（owner Cookie）+ `evidence/w2/pages/result.json` | **14/14**；0 console/page error；0 HTTP≥400；18 张截图；a11y 8 页通过 |
| API 冒烟 | `uv run python .tmp/gate-w2-verify/w2_api_smoke.py`（脚本临时，结果在证据） | exit 0；**80 checks passed**；1 安全 finding（W2-S2）+ 1 功能 finding（W2-S4）；`llm_calls=0`/`tool_calls=0` |
| 清理 | `scripts/cleanup.sh --run-id gate-w2-verify`；`lsof`/`ps`/目录复核 | exit 0；8123/8180/55433 free；无 uvicorn/app.worker/lib/server.js 残留；run dir 已移除；证据保留 |

## 3. QA 质量场景（Q1–Q14 适用项）

| 场景 | 结论 | 已证明（本次/既有） | 未证明 / 风险 |
|---|---|---|---|
| **Q1 完整交付** | **PASS（组件级，带 seed）** | `publish-atomsdb` 12/12（真实浏览器预览→发布→Host→atomsdb→下线）；sandbox 69 项真实构建/验证；S1/S2 后端管线测试通过 | 真实 LLM 生成主链 `home-generate-preview` 未跑（约束禁止真实 LLM；本地占位 key） |
| **Q2 安全隔离** | **PASS WITH RISK** | 跨 owner project/issue/asset/schedule/connector/eval 全 404；Host/Cookie 隔离（publish journey host-routing-check + S1 测试）；应用 Host `/health/*` 404（S1-3 已修） | Webhook 管理写绕过 Origin（W2-S2）；入站 body 先全量缓冲（W2-S3）；`/api/webhooks/` 前缀过宽 |
| **Q3 可恢复性** | **PASS（集成测试）** | `test_hitl.py` 跨重启 resume/并发 one-shot；pipeline S1-04/05 pause/resume/stop；`_runtime` 已从 `request_dict`/`card_dict` 剥离（S1-1 已修） | 真实栈暂停 run 的浏览器旅程未重跑（与 GATE-S1 同限制） |
| **Q4 故障处理** | **PASS** | Sandbox 69 项（坏路径/超时/verify_failed/外部网络阻断/limits/dist 超限）；本栈未触发真实构建 | 本地栈未调用 sandbox build 端点（`warm-cache` 已就绪，但 journey 用 seed） |
| **Q5 安全写入** | **PASS（集成测试 + API）** | W2-04 `test_w2_04_connectors_runtime.py` 817 行覆盖 granted read / unapproved write / approved / denied / tool_not_granted / multi-account；真实栈 mock OAuth + grants + cascade + provider 引用保护；connector-6 负样本为 planned（未实现运行） | 真实栈未运行 mock MCP + 循环 LLM 的审批流；真实 Composio 不在此版（显式 503） |
| **Q6 可审计** | **PASS** | DB 事件（issue/canvas/asset/eval/feedback/request/card）与计数留证；`db-state.txt`；`llm_calls=0`/`tool_calls=0` 证明无模型/工具调用 | 真实 run 级 LLM 审计未产生（无 LLM） |
| **Q7 定义/门禁** | **PASS** | Eval CLI mock 两套件成功；API 项目级未运行 gates 全 `unknown`（不伪造 pass）；mock run 后 triage pass、其余 unknown；报告含 n/model/limitations；`--compare` 回归测试通过 | 真实 provider 阈值与 Q7 自动阻断流水线未在部署环境演练；阈值仍为暂定目标 |
| **Q8 可用性** | **PASS WITH RISK** | SSE 页面流可建立（Console/Workspace `/events` 200）；S1 STOP/队列/重连测试保留；schedule run-now 202 | **W2-S1：`schedule_scan_periodic` 每次执行日志 KeyError → 任务失败**；真实 SSE 重放/重连未在本轮重新走全流程 |
| **Q9 资产一致性** | **PASS** | 真实栈删画布节点后资产仍可访问；被引用资产 archived 由 `test_w2_02_assets.py`/`use_asset` 测试覆盖；上传不写 DB 大字段 | 真实栈未跑 `use_asset` 烘焙/发布版本资源引用（需 agent run）；由后端 294 行测试覆盖 |
| **Q10 授权正确性** | **PASS** | 真实栈 toolkits mock、OAuth approve/deny/state 重放 400、grants 4 条、provider 被 grant 引用 409、删除账号级联返回受影响 Agent、跨 owner 404 | 真实 Composio/MCP 未接；`connector-6` 套件仍 planned |
| **Q11 会话可靠性** | **PASS（回归测试）** | S1 会话/队列/STOP 测试保留；W2 新增 ChatPane/card 测试；本栈未重新走聊天发送（无 LLM） | 真实栈无 LLM 不驱动会话队列；由测试覆盖 |
| **Q12 首访可用性** | **PASS** | `publish-atomsdb` 新 browser profile 首访 bootstrap→首页→工作区→发布；`launch.sh` owner bootstrap/session；无 Cookie 访问 401 | 无真实 key 时不能生成（预期；本地占位 key 不调用） |
| **Q13 版本边界** | **PASS** | `publish-atomsdb` 预览/发布/下线/atomsdb 持久化；S1 版本 restore/preview rotate 测试保留 | 本轮未重跑 iterate-versions UI（无 LLM/无 restore UI，S1 已知限制） |
| **Q14 画布一致性** | **PASS WITH RISK** | 真实栈 viewport 乐观锁 +1、陈旧 revision 409、缩放 422、分组创建/解组、删节点保资产、重新放置 201/陈旧 409；CanvasTab 4 asset 节点渲染 | **W2-S4：默认项目缺 4 个 bot 节点**（真实截图 botNodes=0）；真实双标签并发拖动由 store/组件测试覆盖 |

## 4. Findings（分级与分流）

> 本次不改业务代码；以下均需 W3 或后续提交处理。文件:行基于 `main@1f1dbff`。

### 4.1 Blockers（0）

无。

### 4.2 Should-fix（5 项）

| ID | 摘要 | 位置 | 风险/影响 | 建议与阻塞判断 |
|---|---|---|---|---|
| **W2-S1** | **always-on 周期任务日志 `extra` 冲突导致任务必失败**：`schedule_scan_once`/`look_around_all` 返回 `{"created": N, ...}`，任务包装器把它展开进 `logging.extra`；`created` 是 `LogRecord` 保留属性，`logger.info` 抛 `KeyError: "Attempt to overwrite 'created' in LogRecord"`。真实栈启动后首个 `schedule_scan_periodic` 即失败（`procrastinate_jobs.status=failed`，worker ERROR traceback）；`look_around_scan_periodic` 同一写法。副作用在日志前已提交/入队，故不是数据丢失，但核心 always-on 任务每分钟失败、告警噪声、无可观测成功记录。 | `app/worker/always_on.py:120`、`app/worker/always_on.py:183`（返回值定义 `:35`、`:107`）；回归证据 `logs/worker-schedule-error.txt` | **不阻塞 W3 启动；建议 W3 第一批修**（高优） | 不要把结果 dict 直接 `**outcome` 展开进 `extra`；改嵌套 `"outcome": outcome` 或改名 `created_count`/`event_ids`；补 task wrapper 级日志回归测试（不只 `*_once`）。修复后重跑 `schedule_scan_periodic`/`look_around_scan_periodic`。 |
| **W2-S2** | **Webhook 管理写路由绕过 Origin 校验**：`ORIGIN_EXEMPT_PREFIXES` 使用 `/api/webhooks/` 前缀，连 `PATCH /api/webhooks/{id}`、`DELETE /api/webhooks/{id}`、`POST /api/webhooks/{id}/rotate-secret` 一并豁免。实测无 `Origin` 的 PATCH/rotate 均返回 200；普通 owner 写（PATCH issue）无 Origin/恶意 Origin 均正确 403。同站子域（未受信发布应用/预览 iframe）可发起简单 POST 触发 `rotate-secret`（若获知 endpoint id），使 webhook secret 失效；违反 docs/api/01 写请求 Cookie+Origin 契约。 | `app/api/middleware.py:38`；API 冒烟证据 `logs/api-smoke.txt`（`SECURITY_PROBE ... PATCH=200, rotate-secret=200`） | 中高安全/CSRF；非直接数据泄露，**不阻塞 W3，但建议 W3-01 前修** | 仅豁免入站 webhook（例如精确匹配 `POST /api/webhooks/{uuid}` 且非 `/rotate-secret`），或把入站移到独立前缀 `/api/webhooks/inbound/{id}`；新增测试：管理写无 Origin/跨 Origin 必须 403，入站仍免 Origin。 |
| **W2-S3** | **入站 webhook 先全量读取 body 再检查 64KB 上限**：公开路由 `raw_body = await request.body()` 后才判断长度/Content-Type；`Content-Length`/分块流式上限未设，超大请求会被完整缓冲进内存后才 413，61KB 限制不提供内存保护。 | `app/api/webhooks.py:169-170` | 公开端点 DoS/内存放大（需要有效 endpoint id；URL 可能出现在 CI/日志）；**不阻塞 W3，建议 W2-S2 同批修** | 先检查 `Content-Length > 64KB` 拒绝，再按块读取并累计，超过上限立即 413；加超限/分块/缺 Content-Length 测试。 |
| **W2-S4** | **默认项目画布缺少 Milo/Nova/Pip/Scout bot 节点**：`ensure_default_project` 创建默认项目不克隆 agents/不建 canvas bot；`project_agents` 首次访问懒补 4 个 Agent，但未调用 `ensure_bot_nodes`；仅 `create_project` 调用了它。真实栈默认项目 `GET /canvas` 只有 asset 节点，Workspace 画布截图 `botNodes=0`；docs/api/06 约定项目创建时创建 4 个 bot 节点。 | `app/domain/workspace.py:121-155`、`:254-258`；`app/domain/conversations.py:59-70`；`app/domain/canvas.py:893`；截图 `pages/16-workspace-canvas.png`、`logs/db-state.txt`（canvas_items=2） | 中功能/UX（默认项目——每个新 owner 的主工作区——缺 bot 节点；新建项目正常）；**不阻塞 W3** | 在 `project_agents` 懒克隆后调用 `ensure_bot_nodes`（或 bootstrap 时克隆 agents+bot 节点）；补默认项目修复回归测试；已存在默认项目在下一次懒修复时补投影。 |
| **W2-S5** | **内置技能为空 + 技能市场种子多数路径 404**：`skills/builtin/` 只有 `.gitkeep`，bootstrap `install_builtin_skills` 安装 0 个，与 docs/api/01 “内置技能安装到 owner_skills”不符；`OFFICIAL_CATALOG_SEEDS`/`COMMUNITY_SKILL_SEEDS` 5 条中 4 条（atomsdb-client、react-vite-starter、research-digest、sql-analytics）在 `anthropics/skills@main` raw 路径为 HTTP 404（仅 frontend-design 存在，本机真实 install 因 GitHub 未认证 API 限流 502）。结果：默认“我的技能库”为空，市场多数条目真实安装不可用（W2-F3 证据使用 mock 后端）。 | `skills/builtin/.gitkeep`；`app/domain/workspace.py:214`；`app/domain/skills.py:266-335`；证据 `logs/skill-catalog-probe.txt`、`pages/07-skills-library.png` | 中高功能/交付可信度（P0 Skills 市场真实可用性；可解释“演示只在 mock 下”）；**不阻塞 W3** | 至少随仓库交付 1 个真实内置技能（同时满足 docs/api/01 与默认库非空）；把种子改为真实存在的上游路径/固定 commit；GitHub 限流给出可配置 token 或更明确错误（当前统一 502）；补真实 CLI/手工安装验收或明确标注 market 仅 demo。 |

### 4.3 Nits（3 项）

| ID | 摘要 | 位置 | 建议 |
|---|---|---|---|
| **W2-N1** | Mock 媒体 Provider 仍强制 `api_key_ref` → 冒烟必须借 `SYSTEM_LLM_API_KEY` 才能创建 `adapter=mock` 媒体 provider。 | `app/api/schemas_providers.py:45-55`、`app/domain/providers.py:259-271` | 对 `kind=media` 且 `adapter=mock` 允许空/省略 ref，或把 ref 设为可选并只在真实 adapter 校验；同步 docs/api/07。 |
| **W2-N2** | 从 Connectors 发起的 OAuth request/card `conversation_id=null`；Console NeedsYou 只显示“无关联会话”与说明文字，无授权链接/按钮（卡片实际在 Workspace 主聊天出现）。 | `app/domain/connectors.py:280-380`、`frontend/src/components/console/NeedsYouPanel.tsx:165-217` | 创建时绑定默认主会话，或在 NeedsYou 对 oauth 项展示 auth_url/跳转；避免用户离开 Connectors 页面后无法直达处理。 |
| **W2-N3** | 资产下载响应带 `Content-Type`/ETag/Cache-Control，但无 `X-Content-Type-Options: nosniff`；当前 MIME 白名单+内容嗅探+SVG/HTML/JS 拒绝使风险很低。 | `app/api/assets.py:222-276` | 在资产/内容响应或全局响应中间件添加 `X-Content-Type-Options: nosniff`，作为纵深防御。 |

### 4.4 已知限制 / 未验证项（不阻塞 W2）

| 项 | 状态 / 原因 | 后续 |
|---|---|---|
| 真实 LLM 生成主链（`home-generate-preview`：Milo→Nova→sandbox→Pip→版本→预览→发布） | **未验证**（约束禁止真实 LLM；本地仅占位 key，本栈 `llm_calls=0`；publish journey 使用 `seed_precondition.py` stand-in） | W3 前用获批准的 loopback OpenAI-compatible stand-in 经 `SYSTEM_LLM_*` 真实边界补验并留审计 |
| 真实暂停 Agno run 的 HITL 浏览器旅程 + worker 重启恢复 | **未在真实栈重跑**（集成测试覆盖；本栈无真实 LLM 暂停源） | 与真实/loopback provider 一起补；保留现有 API/DB/SSE 测试证据 |
| 真实 Composio / OAuth / mock MCP 实际工具调用与写审批 | **部分验证**：真实栈验证 mock OAuth 链接/approve/deny/state 重放/grants/级联/跨 owner；MCP 工具调用与写审批由 `tests/agent_runtime/test_w2_04_connectors_runtime.py`（817 行）覆盖；真实栈未启 8765 mock MCP server/LLM run | W3-01 接上 mock MCP server + loopback LLM 做端到端审批流（connector-6 planned） |
| 真实 GitHub 技能安装 | **未完整验证**：`frontend-design` 路径存在但本机 GitHub API 被限流 502；其余 4 条路径 raw 404（W2-S5） | 按 W2-S5 修种子/内置技能后复验 |
| 真实栈 SSE 重放/重连/心跳全流程 | **未重跑全流程**；Console/Workspace 真实页面 `/api/projects/{id}/events` 流建立 200；S1 重放/重连测试保留 | W3-01/W3-02 回归；观察 15s 心跳与连接池 |
| 真实栈 schedule 到期 tick 触发 Inbox | **未等实际时钟**；run-now 202 + inbox event 已验证；`scan_due_schedules` 由 W2-03 测试覆盖；周期任务包装器日志 bug（W2-S1）实测失败 | 修 W2-S1 后用 DB 置到期时间验证一次 tick 端到端（无 LLM 需 paused 或 loopback） |
| 390px 其他 W2 页面响应式 | **已知降级**：AppShell 仅对 `/projects` 与 `/projects/:id/issues` 提供窄屏重排；Agents/Skills/Schedules/Connectors/Console/Eval 在 <1024px 显示“需要更宽的窗口”占位（计划 W3-02 负责 390×844） | W3-02 补窄屏；非 W2-F2 验收项 |
| 生产部署 / 线上 URL | **不在本次范围**（并行 `gate-w2-deploy` 负责） | 由该 worker 报告；W3-04 最终重部署 |
| `verify-super-atoms` skill W2 扩展 | **未改 skill 文档/脚本**（任务要求只写 gate/evidence，不改业务/验证脚本）；W2 页面与 API 用等价临时脚本留证（脚本已清理，日志/结果保留） | W3 或 `maintain-verification-skill` 更新 W2 页面 selector/feature map（eval/canvas placeholder 文案已过期） |
| 真实栈 `use_asset` 烘焙/发布版本引用归档 | **未在真实栈跑 agent run**；`test_w2_02_use_asset.py` 294 行覆盖 | 与真实/loopback agent 运行一起补 |
| 1 次真实 webhook 事件处理（非 paused） | 最终干净运行未触发 LLM；早前探索运行曾在 worker 运行时投递一次未 paused webhook，使用占位 key 的 Provider 调用失败（`llm_calls=0`），未消费真实余额；最终证据运行已改为 policy paused，webhook 事件均 `ignored` | 无需动作；保留本说明避免误读“零外部尝试”口径 |

## 5. 放行 W3 的建议与退出门禁

1. **结论：放行 W3（PASS WITH RISK）**。W2 出口“P0 功能完整 + 集中 Review/QA + 无开放 blocker”在独立干净环境口径下成立；W2 页面真实数据、发布主链、关键 API 与隔离基线均通过。
2. **W3 第一批修复（建议 W3-01/W3-02 开工即做）**：
   - **W2-S1**：修 always-on 日志 `extra` 冲突并补 wrapper 回归测试；修后重跑 `schedule_scan_periodic`（真实 worker）确认 `procrastinate_jobs.status=succeeded`。
   - **W2-S2 + W2-S3**：收紧 webhook Origin 豁免为仅入站；入站流式/Content-Length 64KB 限制；补测试（无 Origin rotate/patch/delete 403、超大 body 早拒 413）。
   - **W2-S4**：默认项目懒修复时补 bot 节点；验证默认项目 Canvas 4 bots。
   - **W2-S5**：交付真实内置技能并修正 5 条市场种子路径；处理 GitHub 限流/错误文案；真实安装至少 1 条并留证。
3. **W3 安全/回归重点**：`gate-w2-deploy` 线上 URL 冒烟；W3-01 跨 owner/Cookie/Host 全矩阵 + 未批准写入=0（接 mock MCP + loopback provider）；真实栈 SSE 重放/重连；`home-generate-preview` loopback 主链；真实暂停 run HITL；W3-02 窄屏/错误态/性能（`FilesTab` 668 kB 懒加载块可评估拆分）。
4. **功能冻结范围**：W2-01..06 与 W2-F1..F5 均已合入；W2-F3 证据为 mock 后端，真实栈功能已由本次独立验证补足；`connector-6`/`build-5`/`concierge-8` 仍为 `planned`，按计划保留为明确未实现（非静默缺失）；P1/P2 项（真实 Composio 自动接通、自定义 Agent、真实 AIGC、真费用限额执行）不纳入 W3 功能新增。
5. **未关闭 blocker**：无。

## 6. 提交信息

- 分支：`gate-w2-verify`（base `1f1dbff`）
- 本次提交仅新增：
  - `docs/implementation/gate-w2.md`
  - `docs/implementation/evidence/w2/gate-w2-verification.md`
  - `docs/implementation/evidence/w2/publish-atomsdb/`（journey 结果、截图、HTTP/DB dump）
  - `docs/implementation/evidence/w2/pages/`（W2 页面 18 张截图、text dump、result.json、a11y.json）
  - `docs/implementation/evidence/w2/logs/`（命令/测试/迁移/eval/API/DB/worker error 证据）
- 未修改 `app/`、`frontend/src/`、`builder_sandbox/`、`deploy/`、`alembic/`；未 push、未开 PR、未改 main。
