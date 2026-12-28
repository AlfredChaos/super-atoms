# ADR-0005: 开源栈与复用边界（前端 / 后端 / 沙箱）

## Status

Accepted — 2026-12-27。由 ADR-0001（Python 单服务）、ADR-0002（Agno 边界）、ADR-0003（Builder 管线）延伸；本 ADR 同时**修订 ADR-0003 的沙箱边界**：`builder-sandbox` 改为无数据库权限的 stateless HTTP 内部服务。

## Context

Super Atoms 是 24 小时墙钟（48 小时提交窗口内）由 AI coding 并行施工的全栈项目，目标是 150 分而非保守 demo。负责人的要求是：**不从 0 实现一切，尽可能使用成熟开源项目**——既可以整包引入，也可以复制成熟模式/组件二次开发。当前已确定：Python 单服务（FastAPI + Agno SDK/AgentOS 机制）、Builder 多文件工程 + 构建 + 页面验证、隔离子域预览/发布、匿名 owner token。

选型约束：

- **许可**：只用 MIT / Apache-2.0 / BSD / ISC；不接受商业授权受限或强 copyleft 的运行时依赖（如 tldraw）。
- **栈匹配**：Python 后端 + PostgreSQL；前端必须是 Vite SPA（不是 Next.js）；不自建消息队列中间件。
- **边界**：开源替“机制与通用 UI”，不替“产品真相与差异化”——领域状态机、卡片协议、Milo 决策、Eval 2.0、四文件记忆、atomsdb、发布路由必须自建。
- **可验证**：T0 spike 验证的版本才进入关键路径；锁版本，不自造框架。

> 数据口径：GitHub stars / 许可证 / 推送时间与 npm、PyPI 版本均为 **2026-12-27** 查询快照（GitHub API、registry）。stars 只代表活跃度，不代表质量；最终以 T0 spike 为准。`shadcn/ui`、AI Elements 是复制式（copy-in）MIT 组件，不是 npm 运行时依赖。

## Decision

### 1. 分层原则

- **前端**：`shadcn/ui`（Radix + Tailwind）做设计系统；`shadcn AI Elements` 的组件模式覆盖聊天/卡片；`@xyflow/react` 做无限画布（含资产节点，见 ADR-0007）；`open-bot-avatar` 做 Bot 头像；其余用成熟小库，不重造。
- **后端**：FastAPI + Pydantic + SQLAlchemy 2 / Alembic + PostgreSQL；Agno 3.3.6 作为 Agent 执行层（ADR-0002）；**Procrastinate** 作为唯一后台任务队列；croniter 做动态定时解析；Playwright 做页面验证；Eval 只用 Agno Evaluation + 我方 rubric。
- **沙箱**：`builder-sandbox` 是 **stateless HTTP 内部服务**（Node + 官方 Vite React-TS 模板 + Chromium/Playwright），不持有数据库、密钥和业务 API 权限；worker 通过内部 HTTP 提交文件树并接收 dist 与验证报告。
- **每层只选一个主框架**：不在 Agno 之上叠第二套 Agent 框架；不引 LiteLLM 模型网关；不引 Temporal/Celery/Redis。重复重叠的库一律不进 P0。

### 2. 前端选型（模块 → 开源 → 决定）

| 模块 | 选型（许可证；2026-12-27 快照） | 决定 / 理由 |
|---|---|---|
| 应用壳与设计系统 | React 19 + Vite 8 + TypeScript + Tailwind CSS 4（MIT）+ **shadcn/ui**（MIT，~132k★，CLI `shadcn@4.24.1`）+ Radix（MIT，~20k★）+ Lucide（ISC） | 采用。shadcn 是复制到库存的 MIT 组件，保留许可证归属；不自己写基础控件 |
| 聊天 / 卡片 / 文件 UI | **shadcn/ui AI Elements**（MIT，随 shadcn 发布；旧 `vercel/ai-elements` 已迁移并公告弃用，不引旧仓库） | 采用其组件模式并复制进前端：Chat、Message、Message Scroller、Trace、Tool、Confirmation、Prompt Input、Queue、Plan、File Tree、Questionnaire、Suggestion、Code Block 等，直接覆盖聊天、卡片与文件 tab 的组件词汇。T0 验证在 Vite 下剥离 Next.js / AI SDK 类型依赖；不引入 Generative UI DSL，卡片 schema 仍由我方固定协议定义 |
| 聊天运行时（替代） | **assistant-ui**（MIT，~13.8k★，`@assistant-ui/react@0.16.0`） | 不首选。若 T0 发现自管会话/流式状态成本过高，再退到其 external store runtime；仅在任何方案下都不引入其 Generative UI spec 作为产品协议 |
| 无限画布 | **@xyflow/react**（MIT，~39.5k★，v13.1.x） | 采用。节点/连线/缩放平移/minimap 现成；自定义节点承载版本卡、预览、卡片、Bot 与**资产节点（图片/视频 poster）**；画布节点用 Playwright/缩略图，完整交互 iframe 放预览 tab/弹窗，避免 iframe 缩放与事件冲突（世界画布见 ADR-0007） |
| Bot 头像 | **open-bot-avatar**（MIT，~1.2k★，v0.5.2） | 采用（已定）。零依赖；六种状态；`mountAvatar/update/destroy`；封装 React wrapper；`prefers-reduced-motion` 静态、列表关闭跟随指针 |
| Markdown / 代码 | **react-markdown**（MIT，~16k★）+ remark-gfm + **rehype-sanitize**（MIT）+ **Shiki**（MIT，~14k★） | 采用。消息与卡片中的 Markdown 必须 sanitize；代码块用 Shiki；不自己解析 |
| 代码查看器 | **@uiw/react-codemirror**（MIT，~2.3k★，4.25.x） | 采用。CodeMirror 6 体积小、够只读展示与 diff；不引 Monaco |
| 文件树 | shadcn AI Elements File Tree 模式；备选 **react-arborist**（MIT，~3.7k★，维护中） | 优先复制 AI Elements；若其结构不适用再引 react-arborist |
| 表单 / 校验 / 服务端状态 / 客户端状态 | **react-hook-form**（MIT，~45k★）+ **Zod**（MIT，~44.7k★）+ **TanStack Query**（MIT，~51k★）+ **Zustand**（MIT，~59k★） | 采用。表单/校验/服务端缓存/客户端 UI 状态分开，不写全局 store |
| 图表 / 提示 / 命令面板 / 动效 | **Recharts**（MIT，~28k★，shadcn chart 用法）、Sonner（MIT，~14k★）、cmdk（MIT，~13.5k★）、Motion（MIT，~37.5k★，少量） | 按需引入；不滥用动画 |
| API 契约 / SSE | **openapi-typescript**（MIT，~8.5k★）从 FastAPI OpenAPI 生成 TS 类型；**eventsource-parser**（MIT，~529★）或 `@microsoft/fetch-event-source` 模式（MIT，~2.9k★） | 采用。Pydantic 模型是唯一契约源；不手写接口类型与 SSE 解析 |

**卡片 UI 映射（schema 自建、外观复用）**：`approval → Confirmation`、`question → Questionnaire`、`tool_result → Tool`、`eval_report → Test Results/Trace`、`system_problem → Stack Trace`、`suggestion_chips → Suggestion`、`schedule_created → Task/Plan`、`preview`（自定义缩略图 + iframe）、`connector_auth`（Confirmation + Composio 授权链接）、`decision`（自定义 + Trace 证据）。卡片注册表与前端类型在 `frontend/` 内；后端只输出有界 JSON payload。

### 3. 后端 / Agent / 队列 / 验证选型

| 模块 | 选型（许可证；快照） | 决定 / 理由 |
|---|---|---|
| Web / API | **FastAPI**（MIT，~106k★）+ Uvicorn（BSD-3，~11.2k★）+ Pydantic v2（MIT，~30.5k★）+ pydantic-settings + **sse-starlette**（BSD-3，~864★） | 采用。SSE 用 sse-starlette 减少心跳/断开处理代码 |
| ORM / 迁移 | **SQLAlchemy 2**（MIT，~12.4k★）+ **Alembic**（MIT，~4.5k★）+ psycopg 3 | 采用。与 Agno 的 PostgresDb 使用相同驱动栈（T0 核对），避免双 ORM/双连接 |
| Agent 运行时 | **Agno 3.3.6**（Apache-2.0，~43.6k★） | 采用 SDK + AgentOS 机制（ADR-0002）。其自带 job queue/scheduler 仅供了解，不作为产品调度；不引 CompanyOS / Super Agent |
| 后台任务队列 | **Procrastinate**（MIT，~1.5k★，v3.12.0，维护活跃——README 正在寻找额外维护者） | **采用（2026-12-27 负责人确认）**。仅依赖 PostgreSQL；At-least-once 重试、锁、周期任务、异步任务；承担 `process_inbox`、`run_ticket_attempt`、`build_version`、`run_eval`、`dispatch_outbox`、`watchdog_tick` 等任务；迁移走 Alembic（`procrastinate --app=... schema --apply` 或等价 SQL）。降级：若 T0 阻塞，退回“Agno durable queue + `FOR UPDATE SKIP LOCKED` worker”（契约不变） |
| 动态定时 | **croniter**（MIT，~571★，v8.0.1） | 采用。`schedules` 表存 cron+timezone+instruction；周期任务每分钟扫描到期行写 Inbox；不启用 Agno scheduler 作产品调度，不引 APScheduler |
| MCP / mock MCP | 官方 **MCP Python SDK**（MIT，~25.3k★）或 **FastMCP**（Apache-2.0，~29.1k★）；Agno `MCPTools` 作客户端 | 采用。mock MCP 用官方 SDK/FastMCP 实现，不手写 JSON-RPC；Composio 真实配置验收阶段补 |
| 页面验证 / 截图 | **Playwright Python**（Apache-2.0，~15.2k★） | 采用。沙箱内无头 Chromium 跑构建产物：console/pageerror/失败请求、DOM 快照、截图；截图可作为画布缩略图来源 |
| Eval | **Agno Evaluation**（已随 Agno）+ pytest；**promptfoo**（MIT，~28.9k★）/ **deepeval**（Apache-2.0，~20.5k★）仅备选 | P0 只用 Agno + 我方 rubric/证据/裁判审计；不叠第二套 Eval 引擎；promptfoo/deepeval 列 P1 再评估 |
| 构建沙箱内部服务 | 官方 **Vite React-TS 模板**（MIT，~85k★）+ **Hono**（MIT，~33.7k★）或 Fastify（MIT，~37.6k★）+ Playwright + Chromium | 采用。Node + 离线依赖缓存；无数据库权限、无密钥；worker 通过内部 HTTP 调用（详见第 4 节）；不引 E2B（Apache-2.0，~15.4k★）本轮范围内 |
| 外部 HTTP / 重试 | **httpx**（BSD-3，~16.2k★）+ **tenacity**（Apache-2.0，~8.8k★） | 采用。Composio、sandbox、模型渠道重试统一 |
| 开发 / 测试 / CI | **uv**（Apache-2.0，~94k★）、**Ruff**（MIT，~52k★）、**pytest**（MIT，~15k★）+ pytest-asyncio、**Vitest** + Testing Library、pnpm；可选 **testcontainers-python**（Apache-2.0，~2.4k★） | 采用。前端只做单测/组件测试；Playwright 是产品功能（页面验证），不写成 E2E 测试套件 |

### 4. 构建沙箱边界修订（取代 ADR-0003 的“沙箱直接领任务”描述）

- **形态**：`builder-sandbox` 是独立 Deployment 的 **stateless HTTP 内部服务**，只接受来自 worker 的集群内请求（NetworkPolicy + 服务间鉴权）；**无业务数据库连接、无业务密钥、无外网**（依赖镜像与离线缓存预置）。
- **接口（概念契约，细节在 T0 冻结）**：`POST /build-and-verify` 接收 `{files, entry_file, allowed_deps, limits}`；返回 `{build: {status, log, errors}, dist: {files, total_bytes}, verify: {console, page_errors, failed_requests, dom_snapshot, screenshot_png?}}`。沙箱不写库；worker 收到结果后写 `builds` / `artifacts` / `verifications`。
- **为什么改**：worker 是唯一写业务库的进程，避免沙箱与领域层的隐式 schema 耦合；沙箱扩缩容/重启无状态；安全边界更窄（用户代码只在一个无 DB 的 pod 里跑）。
- **T0 验证**：Vite + React + TS 模板离线 `npm install --offline --ignore-scripts` → `npm run build` → `dist` 回传；Playwright Chromium 打开本地静态服务返回 console/pageerror/DOM 快照；超时与大小限制触发。
- 该修订与 ADR-0003 其他约定（依赖白名单、文件树模型、修复轮次、隔离子域预览/发布）一致。

### 5. 只借鉴模式 / 不引入依赖

- **DeepSeek `dsh-superagent-prototype`**（MIT）：Mandate / Subscription / 工单阶段 / observe+auto 的领域语义来源。
- **Anthropic — Building always-on agents**：Inbox / Timers / Memory 四文件 / Permissions / Outbox 五原语。
- **OpenAI Codex App Server 与 Intelligent UI**：item 事件、服务端发起请求并暂停 turn、幂等回复；有界组件 + 默认值 + 沙箱运行时。
- **Orca Bots**：Needs you / Look around / 谁可以提问 / Home Chat；不引代码。
- **assistant-ui Generative UI / A2UI**：仅作卡片注册表与 spec 化 UI 的参考，不作为产品协议（我们的 10 种卡片有界、可审计）。
- **Open WebUI / LibreChat / LobeChat**：仅作聊天产品 UX 参考；不引（栈/体量不匹配）。
- **shadcn/ui 与 AI Elements 组件**：复制入 `frontend/` 后可按需修改，需保留 MIT 许可证归属；不视为“代码原创”对外误导。

### 6. 明确不引入（本轮）

| 候选 | 原因 |
|---|---|
| LangGraph / OpenAI Agents SDK / Pydantic-AI / Mastra | 与 Agno 的 loop / tools / HITL 重叠；不允许两套 agent 运行态 |
| LiteLLM | 模型供应商用 Agno 原生适配 + `OpenAILike` 即可（Provider Registry，见 ADR-0006）；核心 MIT 但含 enterprise 目录，再引一层网关不划算 |
| tldraw | 自定义许可，生产使用可能需要授权；由 @xyflow/react 覆盖 |
| Temporal / Celery / Redis / RabbitMQ | 引入新中间件与运维成本；Procrastinate + Postgres 足够 |
| promptfoo / deepeval（P0） | 与 Agno Evaluation 重叠；P1 评估是否补充 prompt 回归 |
| Langfuse 自托管 | MIT+EE，自建观测栈过重；Agno tracing + `llm_calls` 已够当前阶段 |
| ~~MinIO / SeaweedFS~~ | **由 ADR-0007 修订**：媒体资产（图片/视频）需要对象存储，采用 S3-compatible 对象存储或 T0 可用的共享 PVC 兜底；HTML 构建产物 `artifacts` 仍可存 Postgres |
| 旧 `vercel/ai-elements` | 已迁移并公告弃用；用 shadcn/ui AI Elements |
| Monaco Editor | 体积过大；CodeMirror 6 足够 |
| E2B（本轮） | 开源但自托管复杂，留 P2“每 build 独立 microVM”评估 |
| CompanyOS / Super Agent | 见 ADR-0002 |

### 7. 自建（产品差异化）清单

领域数据与产品契约全部自建：`projects` / 匿名 owner token、`agent_definitions` 与 ACL、`provider_configs`（模型供应商注册表）、Inbox / `decisions`、`tickets` 状态机、`cards` / `requests`、versions / builds / artifacts / publish、`assets` / `asset_jobs` / `canvas_items` / `version_assets`、`connector_accounts` / `agent_tool_grants`、`policies`（observe/auto、审批规则）、四文件记忆与 reported、`schedules` / `outbox`、Eval 2.0 套件/证据/裁判审计/门禁、`atomsdb`、画布交互编排、名册 Needs you 聚合、公开演示边界（仅 owner 可用连接器/定时器）。这些不替换。

### 8. 版本与许可见证

- 依赖以 lockfile 锁定；`agno>=3.3.6,<3.4`、`open-bot-avatar@0.5.2`、`@xyflow/react@13.1.x`、`@assistant-ui/react@0.16.0`（仅备选）等；升级走 T0/PR 评审。
- 复制式 MIT 组件（shadcn/ui、AI Elements）保留 LICENSE 与出处；运行时依赖尽量选 MIT/Apache-2.0/BSD/ISC。
- 需在仓库根 `LICENSE`（MIT）与 `THIRD_PARTY_NOTICES`（若引入需署名代码时）登记第三方归属（实现时补）。

## Consequences

**更容易**

- 省去自研聊天组件、画布引擎、头像动画、块级/代码渲染、表单、队列、浏览器验证与 MCP 协议，前端与后台能并行施工。
- 选型彼此兼容：Vite SPA + shadcn/AI Elements 不需要 Next.js；Agno + Procrastinate 都落在 PostgreSQL 与 Python 栈；沙箱无 DB 让安全边界与部署更简单。
- 供应链风险可控：优先 MIT/Apache/BSD，无自定义商业许可；T0 用 spike 验证后锁版本。

**更难 / 需承担**

- 新增依赖面（Procrastinate、sse-starlette、Playwright/Chromium、shadcn 复制组件、栈内库）带来升级与学习成本；Procrastinate 维护者偏少，需要 T0 验证 + 降级方案。
- shadcn/ui AI Elements 与我们的卡片协议需要适配（不能直接吃其 Generative UI 运行时）；T0 必须验证 Vite 下可用。
- Procrastinate 是至少一次投递（at-least-once）：任务必须幂等（`inbox_events.dedupe_key`、`tickets` 唯一约束、`builds` 幂等键）；沙箱调用要超时与重试边界明确。
- 沙箱改为 stateless HTTP 后，worker 与沙箱间多一个大文件 JSON/流传输接口，需在 T0 定义大小上限、压缩与超时；worker 仍须写入 artifacts 并保持一致。
- 版本兼容风险：Agno 3.x 内部 API 仍在变化；shadcn AI Elements 组件可能随上游演进，复制后成为我方代码（需要自行维护）。
- 开源许可证需要登记（shadcn 复制代码、图标、字体等）；任何“看起来开源”的候选（如 tldraw）不得误引。

**T0 额外验证项**

1. Procrastinate：异步任务、重试、锁、周期任务、独立 schema 迁移与 Alembic 共存；与 Agno/worker 进程同镜像启动。
2. shadcn/ui AI Elements 在 Vite + React 19 下复制安装、无 Next.js/AI SDK 运行时依赖；EventSource/SSE 状态与 TanStack Query/Zustand 集成。
3. `builder-sandbox` stateless HTTP 契约：离线 Vite 构建返回 dist、Playwright 报告；worker 写 artifacts；无数据库连接/无密钥/无外网确认。
4. `@xyflow/react` 画布自定义节点（含资产节点）+ 截图/缩略图 + 预览弹窗（弹窗内可运行预览）。
5. SQLAlchemy/Alembic 与 Agno PostgresDb 共用连接参数（同一数据库、不同表空间/schema）；版本锁定。

**参考**：ADR-0001（Python 单服务）、ADR-0002（Agno 边界）、ADR-0003（Builder 管线，沙箱边界由本 ADR 修订）、ADR-0004（发布 URL）。上游文档入口：shadcn/ui <https://ui.shadcn.com/>、AI Elements <https://ui.shadcn.com/docs/ai-elements>、@xyflow/react <https://reactflow.dev/>、open-bot-avatar <https://github.com/DominikScholz/open-bot-avatar>、Agno <https://docs.agno.com/>、Procrastinate <https://procrastinate.readthedocs.io/>、Playwright <https://playwright.dev/python/>、MCP Python SDK <https://github.com/modelcontextprotocol/python-sdk>。

## 实现状态补充（2026-12-28 W7 核对）

- **前端实际依赖**（`frontend/package.json`）：React 19 + React Router + Vite + Tailwind 4 + shadcn/Radix + `@xyflow/react` + `open-bot-avatar` + CodeMirror 6（`@uiw/react-codemirror`、`@codemirror/merge`）+ `@dnd-kit/core` + `@dagrejs/dagre` + TanStack Query + Zustand + Zod + react-hook-form + `react-markdown` + `remark-gfm` + `shiki` + `eventsource-parser` + `lucide-react` + Recharts；未引 Monaco/tldraw/assistant-ui。
- **builder-sandbox 实际栈**：Node 内置 `http` 服务（`lib/server.js`）+ `playwright-core`（非 Hono/Fastify，未引额外 Web 框架）；离线 npm 缓存由 `scripts/warm-cache.mjs` 预热；测试脚本 `npm test` 覆盖 API 契约、白名单、路径校验、真实 Vite 构建与 Chromium 验证。
- 沙箱实际端点 `POST /internal/build-and-verify`、`GET /healthz`（早期概念的 `/build-and-verify` 未使用）；响应含 build/dist/verify，worker 写 `builds`/`artifacts`，`eval_detail` 记在 `versions` 上（无独立 `verifications` 表）。
- **Eval 2.0 运行器为自建实现**（`app/eval/`：mock 确定性规则 / 真实模式用 Agno `Agent`，指标与 CLI 自建），不是 Agno Evaluation 套件；报告写入 `eval_runs`。
- 仓库根已创建 `LICENSE`（MIT）与 `THIRD_PARTY_NOTICES`；CI 位于 `.github/workflows/ci.yml`。

