# Super Atoms

**Always-on Super-agent App Studio** —— 一个不关机的 Atoms 式应用团队：用一句话做出可运行的应用，离线时也会按计划或外部事件醒来，每一步有记录、可审计、可评测。

Super Atoms 把「一句话生成应用 → 预览 → 迭代 → 发布」做成产品闭环，底层用常驻运行时的五个原语（Inbox / Timers / Memory / Permissions / Outbox）和 Router/Worker 分工来组织 Agent 协作，并用 Eval 2.0 同时评测生成产物和平台内部 Agent。

## 演示截图

> 截图取自共享演示 Owner 的真实数据（「山野咖啡」项目与真实 Composio 连接器目录），已脱敏：不含账号、密钥、Cookie 或生产域名。

| 首页 | Issues 依赖图 |
| --- | --- |
| ![首页](docs/images/home.png)<br>一句话描述想做的产品，由 Milo 接待、拆解并路由到项目与团队。 | ![Issues 依赖图](docs/images/issues-dag.png)<br>依赖 DAG 展示分层、并行与阻塞关系，可在看板与依赖图之间切换。 |
| **工作台 · 概览**<br>![工作台概览](docs/images/workspace-overview.png)<br>对话、团队分工、当前版本与 Git 历史同屏。 | **工作台 · 内嵌预览**<br>![工作台预览](docs/images/workspace-preview.png)<br>在独立子域内嵌预览真实应用，支持桌面/移动视口切换与版本发布。 |
| **工作台 · World Canvas**<br>![World Canvas](docs/images/workspace-canvas.png)<br>把 Agent、版本与需求节点铺在无限画布上，可拖拽、缩放与查看。 | **工作台 · 文件**<br>![工作台文件](docs/images/workspace-files.png)<br>内置类 VSCode 编辑器：文件树、代码/Diff 切换与构建自检状态。 |
| **智能体 · Soul 人设**<br>![Agent Soul 人设](docs/images/agent-soul.png)<br>编辑 Agent 的 Soul、系统提示词、模型来源与技能绑定。 | **连接器 · Composio**<br>![连接器](docs/images/connectors.png)<br>Gmail / Google Calendar / Slack 真实连接器，读写工具分权且写操作需审批。 |

## 核心能力

| 能力 | 说明 |
|---|---|
| **Build** | 一句话生成多文件静态应用（React/Vue 3、纯静态 HTML/CSS/JS、可安装 PWA）；在隔离沙箱中离线构建、用无头浏览器做页面验证（PWA 额外校验 manifest/图标/SW/离线壳）；版本化预览并发布到独立子域，应用数据通过 `atomsdb` SDK 持久化。 |
| **Alive** | 浏览器关闭后仍可由定时任务、Webhook 或 Inbox 事件唤醒；策略（observe/auto）、四文件记忆、Outbox 通知与 Ticket 全程可审计。 |
| **Team** | Milo（接待/路由）、Nova（构建）、Pip（验证）、Scout（调研）四个 Agent 模板 + 动态头像；按项目为 Agent 授予连接器权限。 |
| **Trust** | Eval 2.0：产物评测与 Agent 评测，带门禁、报告、分歧记录和人工反馈；未运行的检查显示 `unknown`，不伪造通过。 |
| **Connect** | owner 级连接器账号 + 每 Agent 工具授权；写操作默认审批；支持 Composio Session MCP（线上真实连接器，本地/测试可用 mock provider）。 |

## 架构概览

```text
Browser SPA (React 19 + Vite + TS + Tailwind + shadcn/ui + @xyflow/react + CodeMirror 6)
        │  HTTPS / SSE
        ▼
FastAPI Web ──► PostgreSQL（领域表 + Agno 运行表 + Procrastinate 队列 + app_state）
        │             ▲
        └─ 入队 ──────┘
                      │
Worker（同镜像，Procrastinate + Agno 3.3.6 SDK/AgentOS 机制）
        │ 内部 HTTP（无 DB / 无密钥 / 无外网）
        ▼
builder-sandbox（Node 无状态 HTTP：离线 Vite 构建 + Playwright Chromium 页面验证）
```

- **单服务后端**：FastAPI + Agno SDK/AgentOS 机制（runs / sessions / HITL / tracing / evals）+ 同代码库 Procrastinate worker（`python -m app.worker`）。
- **领域自建**：projects / issues / conversations / messages / cards / requests / tickets / inbox_events / policies / memory / versions / builds / assets / canvas_items / connector_accounts / agent_tool_grants / schedules / webhooks / outbox / eval_runs / feedback 等；domain 层不直接依赖 Agno（见 ADR-0002）。
- **Host 路由与隔离**：工作台与预览（`pv-<random>.<app-domain>`）、已发布应用（`<slug>.<app-domain>`）各为独立 origin；应用子域不携带 owner Cookie，不能访问工作台 API。
- **身份边界**：首访 `POST /api/session/bootstrap` 创建匿名 owner 并下发 host-only `HttpOnly; Secure; SameSite=Lax` Cookie；连接器、定时器与设置按 owner 隔离。
- **生成主链**：`bootstrap → 首页消息 → Inbox → Milo 准入 → Ticket/Assignment → Nova 文件工具 → builder-sandbox 构建 + Playwright 验证 → Pip 检查 → Version → 预览 → 发布 → atomsdb 持久化`。

架构图与详细说明见 [`docs/architecture/`](docs/architecture/README.md)（含 [C4 L1](docs/architecture/assets/c4-l1-system-context.svg)、[C4 L2](docs/architecture/assets/c4-l2-container.svg)、[K8s 部署图](docs/architecture/assets/deployment-kubernetes.svg)），API 契约见 [`docs/api/`](docs/api/README.md)，关键取舍见 [`docs/adr/`](docs/adr/README.md)。应用能力档位（L0–L4，当前已实现 L0 纯静态、L1 React、L1 Vue 3 与 L2 PWA）见 [ADR-0021](docs/adr/0021-capability-profiles.md)，PWA 安装与缓存策略见 [pwa.md](docs/engineering/pwa.md)，配额与资源生命周期见 [capability-lifecycle.md](docs/engineering/capability-lifecycle.md)。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.13、FastAPI、Agno 3.3.6（SDK + AgentOS 机制）、Procrastinate、SQLAlchemy（async）+ Alembic、PostgreSQL 16、SSE |
| 前端 | React 19、TypeScript、Vite、Tailwind CSS、shadcn/ui、@xyflow/react、CodeMirror 6、TanStack Query、open-bot-avatar |
| 构建沙箱 | Node.js ≥ 22.12、playwright-core + headless Chromium、离线 npm 缓存 |
| 部署与 CI | Docker、Kubernetes + Ingress（通配子域）、GitHub Actions、GHCR |

## 快速开始

### 前置条件

- Python 3.13 + [`uv`](https://docs.astral.sh/uv/)
- Node.js ≥ 22.12 + `pnpm`（前端）与 `npm`（构建沙箱）
- PostgreSQL 16；本机可用 `./scripts/local_pg.sh start` 启动一次性本地集群（依赖 `initdb`/`pg_ctl`）
- 运行 `builder-sandbox` 真实构建需要 Chromium（本机 Playwright 缓存或系统 Chrome，也可用 `SANDBOX_CHROMIUM_PATH` 指定）

### 1. 环境变量

```bash
cp .env.example .env
# 编辑 .env：DATABASE_URL 必填；本地演示可先保留 SYSTEM_LLM_API_KEY 为空，
# 运行 mock Eval 不需要真实 key；真实生成需要在 Provider 设置中配置可用模型/额度。
```

`.env` 已被 `.gitignore` 忽略。`.env.example` 全是占位符，覆盖数据库、资产目录、Host/子域（`PUBLIC_APP_DOMAIN` 填自己的应用域名，例如 `example.com`）、系统默认 LLM、连接器（mock/composio）、Webhook 密钥、GitHub token 与 worker 参数。

### 2. 安装依赖并构建 SPA

```bash
uv sync --frozen
(cd frontend && pnpm install --frozen-lockfile && pnpm build)

# 构建沙箱：安装 playwright-core；`npm test` 首次运行会自动预热离线 npm 缓存（约 52s / 275 MB）
(cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund)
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

打开 <http://localhost:8000>。本地子域（`pv-*`、`<slug>`）需要把对应 Host 解析到本机，或使用验证脚本的 Playwright Host 路由映射；部署环境由 Ingress + 通配 DNS/TLS 提供。

**方式 B：一条命令启动完整本地栈（验证脚本）**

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

需要已迁移的 `DATABASE_URL`。输出 JSON 包含运行 ID、指标、门禁与 limitations；实测结果见 [`docs/eval-report.md`](docs/eval-report.md)。

## 项目结构

```text
app/                      FastAPI 后端：领域模型、Agent 运行、worker、Eval、数据库入口
frontend/                 React SPA（聊天 / 画布 / 预览 / 发布 / 设置 / Console）
builder_sandbox/          无状态构建与页面验证服务（离线 Vite 构建 + Chromium）
deploy/                   Docker 与 K8s 部署资源
docs/                     提案、架构、API、ADR、实施计划与演示文档
scripts/                  本地 PostgreSQL、OpenAPI 导出、安全回归脚本
skills/                   内置技能（atomsdb-client、project-brief 等）
.agents/skills/           项目验证 skill（verify-super-atoms：启动 / 诊断 / 驱动 / 清理）
tests/                    pytest 测试套件
alembic/                  数据库迁移脚本
```

更细的模块与契约说明见 [`docs/architecture/`](docs/architecture/README.md) 与 [`docs/api/`](docs/api/README.md)。

## 测试

```bash
# 后端（ruff + pytest；集成测试需要本地 PostgreSQL / initdb / pg_ctl，或设置 TEST_DATABASE_URL）
uv run ruff check .
uv run pytest -q

# 前端
(cd frontend && pnpm typecheck && pnpm test && pnpm build)

# 构建沙箱（离线验收，缺缓存时自动预热；需要 Chromium）
(cd builder_sandbox && npm test)

# 安全回归聚焦套件
./scripts/security-check.sh
```

真实本地栈的端到端验证（启动 → doctor → 浏览器 journey → 清理）：

```bash
.agents/skills/verify-super-atoms/scripts/launch.sh --run-id demo
.agents/skills/verify-super-atoms/scripts/doctor.sh --run-id demo
.agents/skills/verify-super-atoms/scripts/verify-e2e.sh --feature publish-atomsdb
.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id demo
```

CI 见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)：后端（ruff + pytest + 迁移 smoke）、前端（build + vitest）、沙箱（npm test + 镜像构建）。

## 文档

> 先看 [`docs/README.md`](docs/README.md)：文档地图、权威来源与阅读路径。

| 文档 | 内容 |
|---|---|
| [`docs/README.md`](docs/README.md) | **文档地图**：哪份文档回答什么问题、阅读路径、维护约定 |
| [`docs/architecture/README.md`](docs/architecture/README.md) | ARC42 + C4 架构基线（上下文 / 容器 / 组件 / 数据模型 / 运行时 / 部署 / 安全 / 质量） |
| [`docs/api/README.md`](docs/api/README.md) | API 契约 v1.0 总览与分册索引 |
| [`docs/adr/README.md`](docs/adr/README.md) | 架构决策记录 ADR-0001–0021 |
| [`docs/engineering/README.md`](docs/engineering/README.md) | 工程深潜：上下文与记忆、生命周期状态机、幂等、提示词/Skills/连接器、World Canvas 与 AIGC、Super-agent 架构 |
| [`docs/retrospective.md`](docs/retrospective.md) | 项目复盘：五维自评、时间线、工程取舍、后续优先级与风险 |
| [`docs/video-proposal.md`](docs/video-proposal.md) | 演示视频提案：方案对比、分镜脚本、录制清单与关键画面 |
| [`docs/implementation/README.md`](docs/implementation/README.md) | 实施计划、切片清单、spike 报告与门禁证据索引 |
| [`docs/demo-script.md`](docs/demo-script.md) | 5 分钟演示脚本与录屏大纲 |
| [`docs/eval-report.md`](docs/eval-report.md) | Eval 2.0 运行报告（命令、指标、失败案例与局限） |
| [`docs/proposal.md`](docs/proposal.md) | 产品提案与范围决策 |
| [`builder_sandbox/README.md`](builder_sandbox/README.md) | 构建沙箱的接口、限制与本地运行方式 |
| [`.agents/skills/verify-super-atoms/SKILL.md`](.agents/skills/verify-super-atoms/SKILL.md) | 本地真实验证 skill（启动 / 诊断 / 浏览器 journey / 证据采集） |
| [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) | 第三方依赖与复制组件许可登记 |

## 已知限制与路线图

当前版本的主要限制：

- **无登录与账号体系**：首次访问即创建匿名 owner；访问控制依赖匿名 owner Cookie、Host 隔离与 owner 维度校验，尚未实现登录、团队、组织与计费。
- **真实 LLM 生成依赖外部 Provider**：仓库不内置 API Key；未配置或额度不足时会显式报错，不会伪造成功。mock Eval 不调用真实模型。
- **连接器依赖 Composio 配置**：线上已接入真实 Composio（`CONNECTOR_PROVIDER=composio`，OAuth + Session MCP）；未配置 `COMPOSIO_API_KEY` 时返回 `connector_unavailable`，本地开发与测试可使用 mock provider。
- **AIGC 媒体为 mock adapter**：图片/视频占位并标记 `is_mock=true`，真实厂商适配与内容安全未接入。
- **已有进程内限流与每日 token 预算**：HTTP / 发消息 / Webhook 入站 / SSE 并发 / Agent run 并发限流与 owner/全站每日 token 预算已实现（代码默认 owner 5,000,000、全站 50,000,000；生产 ConfigMap 40,000,000 / 60,000,000）；**无账号级配额与网关/边缘限流**，限流状态为进程内实现，多副本需共享存储；详见 [`docs/engineering/limits.md`](docs/engineering/limits.md)。
- **部分外部副作用未验证**：真实 GitHub 技能安装、外部消息发送等受网络与 API 限制，未在真实环境完整验证。
- **PWA 仅支持纯静态 HTML/CSS/JS**：可安装到主屏并具备离线应用壳；不支持框架 + PWA、原生打包/商店上架、推送或 API 数据离线缓存；真实 Android/iOS 设备安装为人工验收（见 [docs/engineering/pwa.md](docs/engineering/pwa.md)）。

后续方向：真实连接器与 OAuth 端到端、更多 Eval 套件（build / concierge / connector）、自定义 Agent 最小形态、记忆编辑与 Watchdog 恢复、AIGC 媒体接入与对象存储、SSE 全流程回归与性能优化。

## 许可与致谢

- 本项目采用 [MIT License](LICENSE) © 2026 Alfred Chaos；第三方依赖与复制式组件保留各自许可证，详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- 产品方向致敬 Atoms 式「一句话生成应用 → 预览 → 迭代 → 发布」的体验；本项目为独立实现，不使用其 Logo、图片素材或品牌视觉资产，也不复制其代码。
- 设计与实现参考了公开文章与开源项目（Anthropic always-on agents 五原语、DeepSeek Harness super-agent、OpenAI Codex App Server、Composio MCP、open-bot-avatar、shadcn/ui、AI Elements 等），归属与许可见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
