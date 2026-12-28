# Super Atoms

**Always-on Super-agent App Studio** — 一个不关机的 Atoms 式应用团队：用一句话做出可运行的应用，离线时也会按计划或外部事件醒来，每一步有据可查、可评测、可演示。

> 项目定位：DeepWisdom AI Coding 笔试的独立实现（2026-12-28）。本文如实区分 **已实现/已验证**、**仅 mock 或部分验证**、**未实现/P1/P2**；详细证据见 [`docs/implementation/`](docs/implementation/README.md)。

- **线上工作台**：<https://super-atoms.alfred-develop.online>
- **线上状态**：生产运行 `main@741543e`（[`docs/implementation/deploy.md`](docs/implementation/deploy.md) §17；前置 `4580a4c` 见 §16），`GET /health/ready` 返回 `200`（database/migrations/system_provider/asset_store 全 `ok`，系统 Provider 为 `openai_like` / `deepseek-v4.1-flash`）。LLM Provider 由 owner item 137 决策为 `opencode-go-gmail` 自定义 OpenAI 兼容 provider（`base_url https://opencode.ai/inference/go/v1`，模型 `deepseek-v4.1-flash`，必需头 `x-opencode-session` 经 `SYSTEM_LLM_EXTRA_HEADERS` 注入 ConfigMap/Secret，见 #43 / merge `03b0701`）。**真实 LLM 线上主链 E2E 已于 2026-12-28 在生产 `4580a4c` 通过一次**（#52：`你好` 闲聊 + Nova→Pip 生成 276.6s → V1 `已验证` 10/10 → 预览 → 发布 `w4-retest-oky4` → atomsdb 跨刷新持久；D2/D3 通过；证据 [`docs/implementation/evidence/w4/e2e-retest/README.md`](docs/implementation/evidence/w4/e2e-retest/README.md)）。修复 #50/#51 随 `4580a4c`、#53 活动卡文案随 `741543e` 上线，#47 将 watchdog 提到 1800s；真实调用仅 1 次生成 + 1 次闲聊，额度有限。本地仓库 HEAD `d000458` 仅合并部署记录，代码与 `741543e` 相同。
- **源码**：<https://github.com/AlfredChaos/super-atoms>（public）
- **演示脚本**：[`docs/demo-script.md`](docs/demo-script.md) · **评测报告**：[`docs/eval-report.md`](docs/eval-report.md) · **提交清单**：[`docs/submission-checklist.md`](docs/submission-checklist.md)

---

## 1. 一句话定位与五支柱

**Super Atoms = Super-agent 架构 × Atoms 式体验**：用常驻运行时的五原语（Inbox / Timers / Memory / Permissions / Outbox）和 Router/Worker 分工，重新组织“一句话生成应用 → 预览 → 迭代 → 发布”的产品闭环，再用 Eval 2.0 同时评测生成产物和平台内部 Agent。

| 支柱 | 含义 | 当前实现口径（详见 §5） |
|---|---|---|
| **Build** | 一句话生成多文件 Vite + React + TS 应用，在隔离沙箱构建、页面验证、预览、发布到子域 | 管线、沙箱、版本、预览、发布、atomsdb 已实现；本地真实栈验证（seed/非 LLM），**线上真实 LLM 主链已通过一次 E2E**（2026-12-28，生产 `4580a4c`：276.6s → V1 已验证 10/10 → 预览/发布/atomsdb 持久，#52）；真实调用次数有限，详见 §5 |
| **Alive** | 浏览器关闭后仍可由定时、Webhook、Inbox 唤醒；策略、记忆、Outbox、Ticket 可审计 | 后端已实现并经测试/API 验证；always-on 周期任务真实栈复验有限（见 §5） |
| **Team** | Milo（接待/路由）、Nova（构建）、Pip（验证）、Scout（调研）名册 + 动态头像；按项目 Agent 授权连接器 | 四个模板、状态头像、卡片/会话、连接器 grants 已实现；真实 Composio 未接通 |
| **Trust** | Eval 2.0：产物评测 + Agent 评测，带门禁、报告、分歧与人工反馈 | `triage-20`、`judge-12` 可运行（mock 已验证）；`build-5`/`concierge-8`/`connector-6` 为 `planned` |
| **Connect** | owner 级连接器账号 + 每 Agent 工具授权；写操作默认审批；Composio Session MCP | mock OAuth/mock MCP 与 grants/审批边界已实现并测试；**真实 Composio 未验证**，默认 `mock` |

---

## 2. Quickstart（本地）

### 前置条件

- Python 3.13 + [`uv`](https://docs.astral.sh/uv/)
- Node.js ≥ 22.12 + `pnpm` 10.11（前端）与 `npm`（构建沙箱）
- PostgreSQL 16；本机可用仓库脚本 `./scripts/local_pg.sh start` 启动一次性本地集群（依赖 `initdb`/`pg_ctl`）
- 运行 `builder-sandbox` 真实构建需要 Chromium（本机 Playwright 缓存或系统 Chrome；也可 `SANDBOX_CHROMIUM_PATH` 指定）

### 1. 准备环境变量（只放占位符，不提交 `.env`）

```bash
cp .env.example .env
# 编辑 .env：DATABASE_URL 必填；本地演示可先保留 SYSTEM_LLM_API_KEY 为空，
# 运行 mock Eval 不需要真实 key；真实生成需要在 Provider 设置中配置可用模型/额度。
```

`.env` 已被 `.gitignore` 忽略。`.env.example` 覆盖数据库、资产目录、Host/子域、系统默认 LLM、连接器（mock/composio）、Webhook 密钥、GitHub token 与 worker 参数；全部是占位符。

### 2. 安装依赖并构建 SPA

```bash
uv sync --frozen
(cd frontend && pnpm install --frozen-lockfile && pnpm build)

# 构建沙箱：安装 playwright-core，并一次性联网预热离线 npm 缓存（约 52s / 275 MB）
(cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm run warm-cache)
```

### 3. 迁移与启动

**方式 A：手动启动各进程（本地开发）**

```bash
./scripts/local_pg.sh start            # 输出 export DATABASE_URL=...；或使用已有 PostgreSQL
# 将 DATABASE_URL 写入 .env 后：
set -a; . ./.env; set +a
uv run python -m app.db setup          # Alembic upgrade head + Procrastinate schema + 系统默认 Provider/Agent 模板

# 终端 1：构建沙箱
(cd builder_sandbox && SANDBOX_HOST=127.0.0.1 PORT=8080 node lib/server.js)
# 终端 2：worker
uv run python -m app.worker
# 终端 3：Web（同时托管已构建的 SPA）
FRONTEND_DIST_DIR=frontend/dist uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://localhost:8000>。本地子域（`pv-*`、`<slug>`）需要把对应 Host 解析到本机或使用验证脚本的 Playwright Host 路由映射；生产环境由 Ingress + 通配 DNS/TLS 提供。

**方式 B：一条命令启动完整本地栈（验证脚本，W2 门禁使用）**

```bash
.agents/skills/verify-super-atoms/scripts/launch.sh --run-id demo
# 默认 web 8123 / sandbox 8180 / PostgreSQL 55433；状态在 .tmp/verify/demo/
# 结束后清理：
.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id demo
```

该脚本会从空数据目录启动 PostgreSQL、迁移/种子、builder-sandbox、worker、Web 并做 `bootstrap` 探针；如缺少离线缓存，加 `--warm-sandbox`。

### 4. 运行 Eval（mock，无需真实 LLM）

```bash
uv run python -m app.eval --suites triage-20,judge-12 --mock
```

需要已迁移的 `DATABASE_URL`。输出 JSON 包含两次运行 ID、指标、门禁与 limitations；本仓库实测结果见 [`docs/eval-report.md`](docs/eval-report.md)。

### 5. 生产部署（参考，不自动执行）

镜像按需发布到 GHCR，K8s 资源在 `deploy/k8s/`，Ingress 使用主域 + `*.alfred-develop.online` 单级通配子域。完整步骤、Secret 清单、回滚与部署记录见 [`docs/implementation/deploy.md`](docs/implementation/deploy.md)。

---

## 3. 架构速览

```text
Browser SPA (React 19 + Vite + TS + Tailwind + shadcn/ui + AI Elements 适配 + @xyflow/react + CodeMirror 6 + open-bot-avatar)
        │  HTTPS / SSE
        ▼
FastAPI Web ──► PostgreSQL（领域表 + Agno 运行表 + Procrastinate 队列 + app_state）
        │             ▲
        └─ 入队 ──────┘
                      │
Worker（同镜像，Procrastinate + Agno 3.3.6 SDK/AgentOS 机制）
        │ 内部 HTTP（无 DB / 无密钥 / 无外网）
        ▼
builder-sandbox（Node stateless HTTP：离线 Vite 构建 + Playwright Chromium 页面验证）
```

- **单服务后端**：FastAPI + Agno SDK/AgentOS 机制（runs/sessions/HITL/tracing/evals）+ 同代码库 Procrastinate worker（`python -m app.worker`）。
- **领域自建**：`projects / issues / conversations / messages / cards / requests / tickets / inbox_events / policies / memory / versions / builds / artifacts / assets / canvas_items / connector_accounts / agent_tool_grants / schedules / webhooks / outbox / eval_runs / feedback` 等；domain 层不 import Agno（ADR-0002）。
- **Host 路由与隔离**：工作台 `super-atoms.alfred-develop.online`（`sa_owner` Cookie 仅在此域）；预览 `pv-<random>.<app-domain>`；发布 `<slug>.<app-domain>`；应用 Host 不携带 owner Cookie，不能访问工作台 API。
- **身份与公开边界**：无登录；首访 `POST /api/session/bootstrap` 创建匿名 owner + 空默认项目并下发 `HttpOnly; Secure; SameSite=Lax; Path=/`（无 Domain）Cookie；连接器/定时器/设置只对 owner 生效。
- **生成主链**：`bootstrap → 首页消息 → Inbox → Milo 准入 → Ticket/Assignment → Nova 文件工具 → builder-sandbox 构建 + Playwright 验证 → Pip 硬规则/清单 → Version → 预览 `pv-*` → 发布 `<slug>` → atomsdb 持久化`。
- **Always-on**：定时扫描写 Inbox；Webhook HMAC 验签写入 Inbox；策略 `observe/auto`（可暂停）；四文件记忆（`instructions/notes/progress/reported`）；Outbox 通知；Console 聚合 Needs you/Inbox/Tickets/Decisions/Policy/Memory。
- **Eval 2.0**：产物侧（校验/版本评测）与 Agent 侧（Milo 准入、Pip 裁判、连接器）套件；门禁未运行显示 `unknown`，不伪造成 `pass`。

---

## 4. 文档索引

| 文档 | 内容 |
|---|---|
| [`docs/proposal.md`](docs/proposal.md) | **DESIGN 之一**：产品提案 v0.5（背景/JD/决策/调研/范围 §9/排期/风险/后置配置 §12） |
| [`docs/architecture/README.md`](docs/architecture/README.md) | **DESIGN 之一**：ARC42 + C4 架构基线（上下文/容器/组件/数据模型/运行时/部署/安全/质量） |
| [`docs/adr/README.md`](docs/adr/README.md) | ADR-0001–0016（全部 Accepted）索引 |
| [`docs/api/README.md`](docs/api/README.md) | API 契约 v1.0 总览与 12 个分册索引 |
| [`docs/implementation/plan.md`](docs/implementation/plan.md) | 实施计划（T0→S0→S1→W2→W3、门禁与回退矩阵） |
| [`docs/implementation/issues.md`](docs/implementation/issues.md) | 38 个实施切片与验收标准 |
| [`docs/implementation/spike-report.md`](docs/implementation/spike-report.md) | T0 六项 spike 实测与契约冻结 |
| [`docs/implementation/gate-s0.md`](docs/implementation/gate-s0.md) · [`gate-s1.md`](docs/implementation/gate-s1.md) · [`gate-w2.md`](docs/implementation/gate-w2.md) · [`gate-final.md`](docs/implementation/gate-final.md) | S0 / S1 / W2 / FINAL 门禁结论、证据与未验证项 |
| [`docs/implementation/deploy.md`](docs/implementation/deploy.md) | Bangkok k3s 部署手册、Secret 清单、部署与回滚记录 |
| [`docs/eval-report.md`](docs/eval-report.md) | Eval 2.0 实际运行报告（运行 ID、命令、指标、失败案例与局限） |
| [`docs/demo-script.md`](docs/demo-script.md) | 5 分钟演示脚本与可选 2–3 分钟录屏大纲 |
| [`docs/submission-checklist.md`](docs/submission-checklist.md) | 交付物、secret 扫描记录与飞书第 4 节填写清单 |
| [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) | 第三方依赖/复制组件许可登记 |
| [`LICENSE`](LICENSE) | 项目 MIT 许可 |
| [`prototype/`](prototype/) | 静态高保真原型与设计说明（非运行时实现） |
| [`.agents/skills/verify-super-atoms/SKILL.md`](.agents/skills/verify-super-atoms/SKILL.md) | 项目验证 skill（启动/诊断/真实浏览器 journey/清理） |
| [`docs/implementation/evidence/`](docs/implementation/evidence/) | S0/S1/W2/W3/FINAL 门禁与运行证据（截图、日志、JSON、DB dump） |

---

## 5. 已实现 vs 简化/未实现（截至 2026-12-28）

### 5.1 已实现并通过门禁/本地验证

历史基线数字以 GATE-FINAL 第一阶段本地终检（2026-12-28，`main@805a10a`）与 W2 门禁（`main@1f1dbff`）为准（证据见 [`docs/implementation/gate-final.md`](docs/implementation/gate-final.md)、[`docs/implementation/evidence/final/gate-final-verification.md`](docs/implementation/evidence/final/gate-final-verification.md) 与 [`docs/implementation/evidence/w2/gate-w2-verification.md`](docs/implementation/evidence/w2/gate-w2-verification.md)）；生产部署与真实 LLM 线上 E2E 证据见 [`deploy.md`](docs/implementation/deploy.md) §16–§17 与 [`evidence/w4/e2e-retest/README.md`](docs/implementation/evidence/w4/e2e-retest/README.md)：

| 领域 | 已验证事实 |
|---|---|
| 后端/迁移 | `uv run ruff check .` 通过；`pytest -q` **422 passed / 1 skipped**（W2 基线 395/1；W3-01 新增安全测试 + W3-02 新增 1 个 N1 测试）；干净库 `alembic upgrade head` 到 `0002_idempotency_keys` 无 schema 漂移（W2 复验；GATE-FINAL 本地栈迁移 head 一致） |
| 前端 | `pnpm install --frozen-lockfile`、`pnpm typecheck`、`pnpm test`、`pnpm build` 通过；**32 files / 207 tests passed**；入口 `index-nHXdp7Cn.js` 390.04 kB / gzip 124.56 kB；页面真实会话：W2 14/14 + GATE-FINAL `pages` 6 步/15 路由（1280×900 与 390×844，0 console/HTTP 错误、0 横向溢出、a11y 基础检查 0 问题） |
| 构建沙箱 | `builder_sandbox` 验收 **69 passed / 0 failed**；真实离线 Vite 构建 + Chromium 页面验证（约 2s）；无 DB/密钥/外网 egress |
| 本地真实栈 | `launch.sh` 从空数据启动 Postgres/web/worker/sandbox；`doctor.sh` 14 项全 PASS；GATE-FINAL 真实浏览器 `publish-atomsdb` **12/12**、`eval-or-canvas` **4/4**（Eval 2.0 + World Canvas）、`pages` 6 步/15 路由；`llm_calls=0`/`tool_calls=0`；清理后端口/进程/临时目录归零 |
| 安全/边界 | 跨 owner 项目/Issue/资产/定时/连接器/Eval 全 404；Cookie `HttpOnly/Secure/SameSite=Lax/Path=/`；写请求 Cookie + Origin 校验；应用 Host 不带 owner Cookie、CSP `connect-src 'self'`；上传 MIME/大小/路径校验；Webhook HMAC/64KB 限额；首轮本地终检 `llm_calls=0` / `tool_calls=0`（未调用真实 LLM；后续真实 E2E 见下） |
| API 抽查 | 80 项检查通过（Issues/资产/Canvas/Schedules/Webhook/Connector mock OAuth/Provider 权限/Eval/Console/跨 owner） |
| W2 后修复 | #39 always-on 日志 `created` 冲突修复；webhook Origin 豁免收紧 + 入站流式 64KB + `nosniff`；默认项目 Canvas 自动投影 4 个 bot 节点；内置技能 `atomsdb-client` 与市场种子固定提交并修正（均带回归测试；已随 `d5457c0` 部署，[`deploy.md`](docs/implementation/deploy.md) §14 记录线上复验；GATE-FINAL 本地栈再次复验 `schedule_scan_periodic` Success、默认项目 4 bot 节点与 Console OAuth 链接） |
| 真实 LLM 线上 E2E（#52，2026-12-28，生产 `4580a4c`） | `你好` 闲聊回复正常（6.1s，无策略错误文案、无决策卡，UI 回归 A 8/8）；一次真实生成 Nova→Pip **276.6s** → V1 `verified` **自检 10/10**，Pip judge 第 1 次即 `status=ok`（未触发 D1 降级）；D2 中途刷新 13→13 步 0 丢失、终态 41 步/4 轮全部可见；D3 终态无运行中/STOP；预览渲染、发布 `w4-retest-oky4`、全新无 Cookie 浏览器上下文 atomsdb 添加/勾选/删除跨刷新持久。证据 [`evidence/w4/e2e-retest/README.md`](docs/implementation/evidence/w4/e2e-retest/README.md)。仅 1 次生成 + 1 次闲聊 |
| W4 修复与后续部署 | #50/#51（D1 Pip judge 重试/降级、D2 `run_steps` 身份、D3 终态步骤/UI）随 `4580a4c` 部署（[`deploy.md`](docs/implementation/deploy.md) §16）；#53 活动卡状态以 run 终态为准随 `741543e` 部署（§17，worker/web 日志无 Error）；#47 watchdog 1800s（`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`）与 Nova 提示预算收紧 |
| Eval | `triage-20`（n=20, f1=1.0, explicit=1.0）与 `judge-12`（n=12, agreement=1.0, misrelease=0.0）在 mock 模式通过门禁，GATE-FINAL 复跑结果一致；报告见 [`docs/eval-report.md`](docs/eval-report.md)；真实 LLM Eval 套件未运行（真实 LLM 线上生成 E2E 另见上） |

### 5.2 已实现但仅 mock / 部分验证（不要读成“已真实接通”）

| 项 | 当前口径 |
|---|---|
| **真实 LLM 生成主链** | **已在生产跑通一次**（2026-12-28，生产 `4580a4c`，issue #52，证据 [`evidence/w4/e2e-retest/README.md`](docs/implementation/evidence/w4/e2e-retest/README.md)）：Milo→Nova→Pip 生成 **276.6s** → V1 `verified` 10/10 → 预览 → 发布 → atomsdb 持久，D2/D3 通过；Provider 为 owner item 137 选定的 `opencode-go-gmail`（`openai_like` / `deepseek-v4.1-flash`，#43）。**边界**：真实调用只测过 1 次生成 + 1 次闲聊，未做多次稳定性采样；D1 降级分支线上未触发（仅离线测试）；`publish-atomsdb` 本地 journey 仍用标注的 `seed_precondition.py` 前置 V1（stand-in），生产 E2E 的 V1 是真实 Nova/Pip 产物；模型额度/限流未做产品级控制。 |
| **loopback OpenAI-compatible 验证** | 未使用 loopback；item 137 决定直接接入真实 `opencode-go-gmail` provider 并在生产跑通一次。不要把 mock 指标外推为真实模型表现；真实 LLM Eval 套件（`triage-20`/`judge-12` 用真实模型跑）未运行。 |
| **真实 HITL 暂停 run / 跨重启恢复** | 后端集成测试覆盖 `continue_run`、跨重启与并发一次性响应；**真实 LLM 线上 E2E 未走到需要暂停/审批的工具分支，浏览器内真实 HITL 暂停/恢复仍未验证**。UI 审批/提问卡片可用预置 request/card 或 mock OAuth 请求演示，但预置卡不能证明真实 resume。 |
| **Composio / 真实 MCP** | 默认 `CONNECTOR_PROVIDER=mock`；真实 Composio 需要 `COMPOSIO_API_KEY` + `COMPOSIO_MCP_URL_TEMPLATE` + `COMPOSIO_OAUTH_URL_TEMPLATE`，配置不完整会显式返回 `connector_unavailable`（不伪造已连接）。**真实 Composio 未接通/未验证**；mock MCP 工具调用与写审批由 `test_w2_04_connectors_runtime.py` 覆盖，真实栈未跑 mock MCP server + 循环 LLM 的端到端审批流。 |
| **AIGC 媒体** | 仅 `mock` adapter（图片/视频占位，标记 `is_mock=true`）；真实厂商 adapter/额度/内容安全未实现。 |
| **技能市场** | 内置技能与种子路径修复有测试；真实 GitHub 安装受 API 限流/网络影响，**未在真实栈复验**。 |
| **SSE** | 真实栈页面 `/events` 流可建立；完整重放/重连/15s 心跳未在真实栈全流程重跑（单测覆盖）。 |
| **窄屏** | W3-02 已实现全路由 <1024px 紧凑顶栏 + 滑出式导航抽屉（Esc 关闭）与工作区「聊天/工作区」切换，移除旧“需要更宽的窗口”占位；GATE-FINAL `pages` journey 在 390×844 验证 15 路由 0 横向溢出（桌面视图仍更适合画布/表格演示）。 |
| **技能/定时/Webhook/连接器/Provider 页面** | 页面与 API 已实现并验证；真实 OAuth/Composio/Slack 发送等外部副作用未验证。 |

### 5.3 未实现 / P1 / P2（明确范围）

- **P1（未做或仅部分）**：用户自定义 Agent 最小形态；真实 AIGC provider；页面交互冒烟（点击/输入脚本）与截图对比；版本在线编辑；`build-5` / `concierge-8` / `connector-6` Eval 套件（当前 `planned`，运行返回 409 `suite_not_ready`）；真实 Composio 自动接通；Notion/GitHub 写入；Bot 群聊；建议 chips；画布小地图/跟随活跃 Bot/粒子动画；记忆编辑 UI；Chain of Recall；Watchdog 卡与自动恢复。
- **P2（只写文档不做）**：白名单之外的任意 npm 依赖或 shell；自定义 Agent 任意代码；每 build 独立 microVM；飞书/Slack/邮件入站；投机执行/Router 分片/独立 LLM Watchdog；登录/团队/计费；访客自带 Composio；自定义域名；真实第三方 AIGC 高级编辑；Stripe/Supabase 等第三方集成。
- **未实现的产品级能力**：登录与用户体系、组织/团队、计费、限流/并发/每日 token 配额强制执行（仅保留字段与设置入口）；对象存储（P0 使用本地目录/PVC）；自定义域名；预览链接 rotate/disable 的前端按钮（API 可用）。

---

## 6. 后续扩展优先级

按“先补信任缺口，再扩体验”的顺序（不承诺工期）：

1. **真实 Provider 稳定性与 HITL 验收**：已完成一次真实 LLM 线上 E2E（#52，276.6s，V1 10/10，`opencode-go-gmail`）；后续补多次生成样本/延迟分布/费用与额度控制、真实暂停 run 的浏览器 HITL 旅程与 worker 重启恢复、D1 降级分支线上验证。
2. **连接器从 mock 到真实**：Composio Session MCP（Gmail/Calendar/Slack）凭据与 OAuth、写审批端到端、mock MCP server + 写审批回归；`connector-6` 评测转 `ready`。
3. **Eval 补全与 CI 门禁**：`build-5`、`concierge-8` 落地；CI 运行 mock 基线 + `--compare latest` 回归；阈值由“暂定目标”改为实测校准值。
4. **真实 AIGC 与资产管线**：接入真实媒体 provider、配额与内容安全；对象存储（S3-compatible）与本地 PVC 迁移路径。
5. **自定义 Agent 最小形态（P1）**：定义/克隆、Instructions/模型/工具 grants/触发器，严格 owner 隔离，不含任意代码。
6. **体验与可靠性**：窄屏完整布局、文件 diff/在线编辑、预览链接轮换/关闭前端入口、Pages 交互验证、SSE 全流程回归、性能拆包（`FilesTab` 懒加载块）。
7. **Always-on 深化（P1）**：记忆编辑 UI、Chain of Recall、Watchdog 卡与自动恢复、Always-allow 规则管理、Bot 群聊与建议 chips。

---

## 7. 安全与限额

### 安全基线（已实现/已验证）

- **匿名 owner**：首访 `POST /api/session/bootstrap` 幂等创建 owner；`sa_owner` Cookie 为 `HttpOnly; Secure; SameSite=Lax; Path=/`，不设 `Domain`，仅工作台域可见；服务端只存 SHA-256 hash；应用子域不接收该 Cookie。
- **跨租户隔离**：项目/Issue/会话/版本/画布/资产/定时/Webhook/连接器/Provider/Eval 等资源按 owner 过滤，跨 owner 返回 404（避免枚举）。
- **CSRF/来源校验**：修改类 Owner 请求校验 `Origin`/`Referer`；入站 Webhook 仅豁免单条 `POST /api/webhooks/{id}` 并校验 HMAC 签名（时间戳 + 签名；64KB 流式上限；管理写操作仍需 Origin）。
- **应用域隔离**：`pv-*` 与 `<slug>` 命名空间由 Host 决定，`/api/apps/{namespace}/state*` 校验 Host 与 namespace 匹配；应用 Host 不提供工作台 API、不返回 owner Cookie；CSP 默认 `script-src 'self'`，`index.html` `Cache-Control: no-store`。
- **构建沙箱**：无数据库权限、无业务 Secret、无外网 egress、无公网 Ingress；K8s NetworkPolicy 仅允许 worker 访问 `8080/tcp`；依赖白名单 + 离线 npm 缓存；路径穿越/符号链接/大小/MIME/扩展名校验；非 root 运行（镜像内 `uid 10001`）。
- **连接器与工具权限**：默认拒绝；`connector_accounts` 归 owner；项目 Agent 需显式 `agent_tool_grants`；写/付费工具默认 `approval`；mock 账号标记 `is_mock=true`；`DEMO_TOOLS_ENABLED` 生产默认关闭。
- **上传与资产**：仅允许 PNG/JPEG/WebP/GIF/MP4/WebM/MP3/WAV/文本/Markdown 等白名单，拒绝 SVG/HTML/JS；单文件默认 25 MB（可由 `ASSET_MAX_BYTES` 调整）；资产存储路径按项目隔离；被版本引用的资产只能归档。
- **密钥处理**：仓库不含真实密钥；`.env` 不入库；`SYSTEM_LLM_API_KEY`、`COMPOSIO_API_KEY`、`WEBHOOK_SECRET_KEY` 等为 Secret，日志有脱敏过滤器；`provider_configs.api_key_ref` 只引用运维 Secret 名称，不存明文。
- **部署边界**：builder-sandbox 不挂 Secret；Secret 仅挂载到 web/worker/migrate；生产 ConfigMap 关闭遥测与 mock 工具开关；健康检查 `/health/live` 与 `/health/ready` 区分进程存活与数据库/迁移/Provider/资产存储就绪。

### 已定义的工程限制（非产品配额）

| 项 | 默认/上限 | 说明 |
|---|---|---|
| JSON 请求体 | 1 MB | 上传与应用数据另有上限 |
| 用户消息 | 16,000 字符 | 超限 422 `message_too_long` |
| 单会话队列 | 20 条 | 超限 409 `message_queue_full` |
| 单消息附件 | 4 个 | 仅同项目 ready 资产 |
| 上传单文件 | 25 MB | 默认值，可配 |
| 构建/验证 | ≤200 文件 / ≤2 MB 源码；dist ≤10 MB / ≤500 文件；120s + 30s 页面验证 | 见 `docs/api/11-internal-sandbox.md` |
| 应用数据 | 单 key ≤64 KB；单 app/client 256 keys；batch ≤50 ops | 见 `docs/api/09-apps-runtime.md`；超限 413 |
| SSE 保留 | 每项目至少 1,000 条 / 7 天 | 超期重连返回 `resync` |
| 技能/Webhook | 技能大小上限；入站 Webhook ≤64 KB | 超限 413 |

### 明确未实现（风险已接受，仅占位）

- **登录/账号体系、团队/组织隔离**：没有；任何人获得匿名 owner（无痕窗口即新 owner）。
- **产品级限流、并发限制、每日 token/费用预算强制拦截**：**未实现**；仅保留策略字段、设置入口与文档说明，不能对外声称已做配额防护。
- **真实第三方服务凭据与 OAuth 验收**：真实模型供应商已由 owner 配置并跑通一次线上生成（`opencode-go-gmail`，2026-12-28）；Composio、真实 AIGC 与真实 GitHub 技能安装仍未验证；未配置时显式失败（503/错误卡片），不静默伪造成功。
- **公开演示的滥用/DoS 防护**：仅有工程性请求上限与 HMAC/Origin 校验，无 WAF/全局限流。

---

## 8. 独立声明、致敬与许可

- **独立项目**：Super Atoms 是 DeepWisdom AI Coding 笔试的个人作答实现，**与 DeepWisdom、Atoms 官方没有任何隶属、赞助或背书关系**。
- **致敬说明**：名称与产品方向致敬 Atoms 式“一句话生成应用 → 预览 → 迭代 → 发布”的体验；本项目为独立实现，**不使用 Atoms 的 Logo、图片素材或品牌视觉资产**，也不复制其代码。另注：与印度公司 “Superatom AI（superatom.ai）” 无任何关联。
- **设计参考**：仅借鉴公开文章/开源协议的架构思路（Anthropic always-on agents 五原语、DeepSeek Harness super-agent 设计、OpenAI Codex App Server 交互模式、xAI Grok Bot 设计、Composio MCP 文档、open-bot-avatar、shadcn/ui 与 AI Elements 等）；归属与许可见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- **许可**：本项目采用 [MIT License](LICENSE) © 2026 Alfred Chaos。第三方依赖与复制式组件保留各自许可证；分发前请核对 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
