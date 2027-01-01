# 1. 引言与目标

> **依据**：`docs/proposal.md` v1.0（收敛版）；ADR-0001–0021；API 契约见 [`docs/api/`](../api/README.md)；本页对应 ARC42 第 1 章。

## 1.1 系统是什么

**Super Atoms 是一个“Always-on Super-agent App Studio”**：用户用一句话描述想法，Agent 团队生成可预览的多文件前端应用、构建并验证、发布到公网子域；用户离开后，系统仍可按定时、Webhook 或连接器事件主动唤醒并处理工作。

- **产品支柱**：Build（生成应用）/ Alive（常驻事件运行时）/ Team（Bot 名册与动态头像）/ Trust（Eval 2.0）/ Connect（Composio MCP 连接器）。
- **工作台**：左侧全局导航（`首页 / 项目 / 定时 / 智能体 / 技能` + 底部设置入口，设置页内含 `控制台 / Eval / 连接器` 分区）+ 中间聊天会话窗口（多会话 tab）+ 右侧项目工作区（`概要 / 预览 / 画布 / 文件`）；项目详情/Issue 看板在 `/projects/:id`，工作区在 `/projects/:id/workspace`；**World Canvas** 是唯一无限画布，资产节点并入其中；原型 v03/v04 对齐与缺口关闭见 [附录 A](08-prototype-v03-review.md)。
- **不是**：不是“用 Atoms 做 Atoms”，也不是单次聊天生成器；核心是将事件、Agent、工单、卡片、版本、资产、评测串成一条可审计的交付链。

## 1.2 业务与评分目标

| 目标 | 要求 | 架构响应 |
|---|---|---|
| 可运行 Web 应用 | 真实交互与数据持久化；无注册功能 | 匿名 owner Cookie（bootstrap 下发）；`app_state` + `atomsdb`；单域工作台 + 隔离子域应用 |
| 核心主流程 | 生成 → 预览 → 迭代 → 发布 | Nova 文件工具 + stateless 沙箱构建 + Pip 页面验证 + Version/发布路由 |
| 延展能力 | 常驻、审批、连接器、AIGC 素材、评测 | Inbox + Procrastinate + Agno HITL + Composio MCP + 资产/画布 + Eval 2.0 |
| 工程思维 | 24 小时墙钟内有取舍、可解释 | 单一 Python 服务、共享运行池、开源优先、ADR 记录 |
| 用户体验 | 可感知进度、可操作错误、随时停止、资产可复用 | 卡片协议 + SSE 事件 + Bot 状态 + Watchdog 卡 + World Canvas |

## 1.3 关键质量目标（优先级从高到低）

| 优先级 | 质量目标 | 可验证方式 | 取舍 |
|---|---|---|---|
| 1 | **端到端交付完整** | 浏览器手测：发送需求 → 应用可交互 → 生成版本 → 发布 URL 可访问 | 为保证主线，配额/限流仅占位；演示视频后置 |
| 2 | **安全隔离** | 越权测试：A token 读不到 B 项目 / run / memory / asset；应用 iframe 读不到 owner cookie；沙箱无 DB/密钥/外网 | 暂不做用户自定义 Agent 任意代码（P1/P2）；匿名访问限额不执行（见 §11 风险） |
| 3 | **可审计、可评测** | `decisions`、`cards/requests`、`tool_calls`、`agent_tool_grants`、`llm_calls`、`eval_runs` 可追溯；Eval 页显示指标 | P0 只引 Agno Evaluation，promptfoo/deepeval 后置 |
| 4 | **可并行交付与可演进** | T0 冻结契约后，前后端/沙箱可并行；ADR 可追溯 | `builder-sandbox` 用 stateless HTTP；Agno 版本锁 3.3.x；不引 CompanyOS |
| 5 | **性能与高可用** | 本地构建/验证可完成；p50/p95 上线后再测 | 24 小时内不做多地域/多集群；单 DB；worker 副本按 T0 结果决定 |

## 1.4 利益相关者与关注点

| 角色 | 关注点 |
|---|---|
| Owner（匿名主理人） | 说清楚需求就能得到可运行应用；关键操作可审批；结果可回滚/发布；素材可上传并复用 |
| 应用访客 | 打开 `<slug>.example.com` 即可使用；数据按匿名 client 持久化 |
| 笔试卷面 / 评审 | 完成度、工程思维、用户体验、创新性、可交付性与可解释的取舍 |
| 后端实现者 | 领域表与状态机、Agno 集成边界、Provider Registry、连接器授权、幂等、SSE 与卡片协议 |
| 前端实现者 | 三栏工作区、聊天会话、World Canvas（含资产节点）、卡片、文件/代码、头像、SSE 重放与审批交互 |
| SRE / 上线负责人 | 域名与通配证书、Ingress、K8s Deployment、对象存储、密钥、备份、回滚 |
| Reviewer / 安全 | 提示注入、沙箱隔离、多租户越权、未批准写入、子域隔离、资产上传与对象存储权限 |

# 2. 约束

## 2.1 时间与交付约束

| 约束 | 内容 | 架构影响 |
|---|---|---|
| 24 小时墙钟 | 48 小时提交窗口内完成，T0 = 施工开始 | **T0 2 小时 spike 必须先过**；先冻结 OpenAPI / SSE 卡片协议 / DB 表 / run↔ticket seam，再并行施工 |
| 目标 150 分 | 不满足 demo 级，要有真实 Agent 机制与工程深度 | 引入 Agno SDK + AgentOS、Procrastinate、多文件构建、页面验证、Provider Registry、Eval 2.0 |
| AI coding 并行 | 研发 bots 可并行工作 | 契约优先；模块边界清晰；所有模块可独立测试 |
| 砍单线 | 见 [implementation/plan.md](../implementation/plan.md) §8 | 每项关键能力有降级路径（SDK-only、静态多文件、主域 path、列表视图） |

## 2.2 技术约束

| 分类 | 决定 | 依据 |
|---|---|---|
| 后端 | **Python 单服务**：FastAPI + Agno SDK/AgentOS 机制；同代码库 `worker` 进程；不拆 Go/Python 双服务 | ADR-0001 / ADR-0002 |
| Agent 框架 | Agno 3.3.6；**不引 CompanyOS / Super Agent**；不引入第二套 Agent 框架 | ADR-0002 |
| 模型供应商 | **Provider Registry**：Agno 原生适配优先 + `OpenAILike` 兜底；不按供应商写 `Literal` 分支；不引 Pi / LiteLLM | ADR-0006 |
| 普通任务队列 | **Procrastinate**（仅 Postgres，at-least-once）；用户 Routine 用 `schedules` + croniter | ADR-0005 |
| 数据 | PostgreSQL 单库：领域表 + `agno_*` 运行表 + Procrastinate 任务表；SQLAlchemy 2 + Alembic | ADR-0001 / ADR-0005 |
| 前端 | React 19 + Vite + TypeScript SPA；shadcn/ui + shadcn AI Elements；@xyflow/react；open-bot-avatar；CodeMirror 6 + `@codemirror/merge`；`@dnd-kit` + `@dagrejs/dagre`；TanStack Query + Zustand + Zod；react-markdown + Shiki（代码块高亮） | ADR-0005 / ADR-0007 / ADR-0011 / ADR-0013 |
| 工作区 | 三栏：左导航 + 中间聊天会话 + 右侧 `概要 / 预览 / 画布 / 文件`；没有独立时间线 tab，画布内不放聊天/代码 | ADR-0007 |
| Builder 产物 | **Vite + React + TS + Tailwind** 多文件工程；依赖白名单；官方 Vite 模板 | ADR-0003 |
| 构建 / 验证 | **builder-sandbox**：独立 Deployment 的 **stateless HTTP** 服务，无 DB 权限、无密钥、无外网；Node + Playwright/Chromium | ADR-0003 / ADR-0005 |
| 资产 / AIGC | 资产节点并入 World Canvas；`assets` / `asset_jobs` / `version_assets` / `canvas_groups`；媒体文件 P0 本地/PVC、P1 对象存储；画布连线为派生边 | ADR-0007 / ADR-0010 |
| 会话运行时 | 消息队列（`messages.status/queue_order`）、会话级串行锁、停止保留 draft、附件复用 `assets`/`message_attachments` | ADR-0014 |
| 版本与发布 | `versions.status/branch/parent_version_id`、会话当前版本与项目 head；恢复新建版本；Share=复制预览链接，Publish=稳定短域 | ADR-0015 |
| 首访与默认 Provider | `POST /api/session/bootstrap` 创建匿名 owner、默认项目、内置技能；`provider_configs.scope=system` 提供默认模型；无自动示例项目 | ADR-0016 |
| Issues | `issues`/`issue_dependencies`/`conversation_agents`；Issue 是工作项，Ticket 是任意事件执行单 | ADR-0011（Accepted） |
| 连接器 | owner 级 `connector_accounts` + 项目 Agent 级 `agent_tool_grants`；默认拒绝；Scout 保留为调研 Bot，按同一 grant 规则，无连接器特权 | ADR-0008 |
| 协议边界 | 内部 Agent 协作走领域事件/工单，不经过 A2A；Agno A2A 仅作为跨边界可选接口，P0 不启用 | ADR-0009（Accepted） |
| 域名与 TLS | 主域名 `super-atoms.example.com`；通配证书 `*.example.com` **只覆盖一级子域**；发布 `https://<slug>.example.com`，预览 `https://pv-<shortid>.example.com` | ADR-0004 |
| 部署 | Bangkok K8s + Ingress；T0 验证 namespace / IngressClass / TLS | proposal §6.9、§12 |
| 许可 | 仓库 MIT；开源依赖优先 MIT / Apache-2.0 / BSD / ISC | ADR-0005 |

## 2.3 业务与合规约束

| 约束 | 内容 | 架构含义 |
|---|---|---|
| 无注册 | 用户没有账号；浏览器通过 `sa_owner` Cookie（HttpOnly/Secure/SameSite=Lax/host-only）认领项目 | 首次 `POST /api/session/bootstrap` 创建 owner、默认项目与内置技能；服务端只存 token hash；Cookie 不下发应用子域、页面 JS 不可读 |
| 公开演示边界 | **连接器 / Composio、定时器、owner 设置只对 owner 生效**；已发布应用 / 匿名访客不可使用 | 连接器接口与定时器入口校验 owner；应用域无 owner API 权限 |
| 应用数据隔离 | 发布页每个浏览器独立持久化；默认不共享 | `app_state` 按 `(slug, client_id, key)`；`client_id` 存 localStorage |
| 预算与限额 | **仅保留字段/设置入口/文档占位**；不实施限流、每日 token 拦截、并发/调用次数硬限制 | 架构保留 `policies.daily_token_budget` 等字段但不执行；残余风险写入风险表 |
| 配置后置 | Composio / 模型供应商 / AIGC 先按接口与文档实现；真实 key、OAuth、账号、base URL、模型 ID 验收阶段再补 | 开发期 mock MCP + 系统默认 Provider（环境变量/Secret seed）+ mock AIGC；适配器接口预留；owner 不能在 P0 写入任意明文 key |
| 演示视频 | 暂不拍，验收阶段再定 | 不影响架构 |

## 2.4 外部依赖与能力约束

| 外部依赖 | 用途 | 当前状态 | 不可用时的降级 |
|---|---|---|---|
| LLM 供应商（Agno 原生 / OpenAI 兼容） | 模型推理（Provider Registry） | 开发期默认 DeepSeek；由 `provider_configs(scope=system,is_default=true)` 在启动/迁移时从环境变量 seed；其他供应商按配置接入，真实配置后置 | 系统默认 Provider 缺失 → `/health/ready` 503、run 出 `system_problem` 卡，不静默切模型；首访 owner 不依赖自带 key |
| AIGC Provider | 图片/视频生成素材 | 开发期 mock adapter；真实厂商验收/后续接入 | mock 生成/上传占位；不阻塞画布与版本链路 |
| Composio Session MCP | Gmail / Calendar / Slack 等工具代理 | 先按文档实现；真实 key/OAuth 验收阶段补；开发期 mock MCP | mock MCP 同协议；Scout 保留为调研 Bot，不拥有连接器 |
| 本地资产存储（P0）/ S3（P1） | 图片/视频等媒体资产 | P0 本地目录/共享 PVC；对象存储已降为 P1（ADR-0010） | 跨 Pod 共享 PVC；否则单副本并记录限制；P1 再接 S3 |
| 单级通配子域 + TLS | 预览/发布隔离 | 已部署并验证：通配 DNS/证书 + Ingress 按 Host 路由（见 `docs/implementation/deploy.md`） | 回退主域 `/s/<slug>`（安全降级并文档说明） |
| Bangkok K8s + Ingress | 线上部署 | 已部署：`deploy/k8s`（web/worker/sandbox 各 1 副本、migrate Job、PVC、NetworkPolicy、Ingress）；发布记录见 `docs/implementation/deploy.md` | 本地 `docker compose` / 本地进程先联调（文档写明） |
| Chromium + Node 离线依赖 | 构建与页面验证 | 已实现：`builder_sandbox` 离线 npm build + Chromium/Playwright 页面验证，CI 每个 PR 运行其测试 | 回退静态多文件无构建（`index.html` + `styles.css` + `app.js`） |

## 2.5 约束对架构的驱动

```mermaid
flowchart LR
  C1["24h 墙钟 + AI 并行"] --> A1["契约先冻结<br/>模块化 + 独立测试"]
  C2["Agent loop 是核心<br/>目标 150 分"] --> A2["Agno SDK + AgentOS<br/>HITL / Skills / MCPTools"]
  C3["单级通配子域"] --> A3["应用与工作台<br/>不同 origin"]
  C4["匿名用户 + 多租户"] --> A4["共享运行池<br/>按 token/project 隔离"]
  C5["生成代码不可信"] --> A5["stateless 沙箱<br/>无 DB / 无密钥 / 无外网"]
  C6["单库 + 有限时间"] --> A6["Python 单服务<br/>Procrastinate + PostgreSQL"]
  C7["素材要复用 / AIGC 扩展"] --> A8["World Canvas + assets<br/>P0 本地/PVC + version_assets"]
  C8["连接器是资源不是 Bot"] --> A9["owner 账号 + Agent grants<br/>默认拒绝 + 写前审批"]
  A1 --> A7["T0 spike 与 ADR 门禁"]
  A2 --> A7
  A3 --> A7
  A4 --> A7
  A5 --> A7
  A6 --> A7
  A8 --> A7
  A9 --> A7
```

*读图：约束分别落到具体架构决定；这些决定的序列化记录见 ADR-0001–0021，T0 验证失败时按 §6.8 / §7.3 的回退路径切换。*
