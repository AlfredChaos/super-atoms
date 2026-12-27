# 5. 构建块视图

> **对应 ARC42 §5**；采用 C4 L2（容器）与 L3（组件）表达；上游依据：`docs/proposal.md` v0.5 §6、ADR-0001–0013。**原型 v03 新增的项目/Issues、会话级团队、技能市场、预览手机框与 CodeMirror 文件视图见 [附录 A](08-prototype-v03-review.md)；ADR-0011 为 Proposed（ADR-0012/0013 已 Accepted）；ADR-0011 批准后本节表格/图同步展开。**

## 5.1 C4 Level 2 容器视图

![Super Atoms C4 Level 2 容器视图](assets/c4-l2-container.svg)

*读图：控制面（Web）和执行面（Worker）同镜像不同进程；长时 Agent run 与工具调用在 Worker；构建/验证在无 DB 权限的 stateless 沙箱；PostgreSQL 同时承载领域表、Agno 运行表与 Procrastinate 任务队列。*

| 容器 | 技术与进程 | 主要数据 | 对外接口 | 失败域 / 备注 |
|---|---|---|---|---|
| Browser SPA | React 19 + Vite + TS；shadcn/ui + AI Elements；@xyflow/react；CodeMirror 6（`@codemirror/merge`）；静态文件由 Web 容器托管 | 本地 UI 状态；SSE 缓存；owner token（host-only）；画布位置缓存 | HTTPS REST + SSE；预览 tab/发布 iframe；文件 tab | 左侧全局导航 `首页/项目/定时/智能体/技能`；三栏工作区：左导航 / 中聊天会话 / 右项目工作区（概要/预览/画布/文件）；无独立时间线 tab；不直连 DB；`dnd-kit`/`dagre` 用于 Issues 看板/DAG（ADR-0011 Proposed） |
| FastAPI Web 容器 | Python；FastAPI；sse-starlette；Uvicorn | 读写全部领域表；写入 Procrastinate 任务 | `/api/*`、SSE、Webhook、Host 路由 | 无状态，可横向扩；不执行长时 Agent run |
| Worker 容器 | 同代码库同镜像；`python -m app.worker`；Procrastinate + Agno SDK/AgentOS 机制 | 读写领域表；Agno `agno_*` 表；`tool_calls` / `llm_calls` | 无公网入站；读 Procrastinate 任务；内部 HTTP 调沙箱 | 可按队列分队列/副本；崩溃后任务重试 + 幂等 |
| builder-sandbox | Node；Vite/React 模板离线依赖；Chromium/Playwright；Hono（或 Fastify） | **无持久化**；临时目录一次构建后清空 | 仅集群内 HTTP `POST /build-and-verify` | 无 DB / 无密钥 / 无外网 / 非 root；超时与大小限制 |
| PostgreSQL | PostgreSQL；SQLAlchemy 2 + Alembic（我方）；Agno 自有迁移（`agno_*`）；Procrastinate schema | 领域表（含 `assets` 元数据、`canvas_items`、`provider_configs`、`agent_tool_grants`；v0.5 增补 `issues`/`issue_dependencies`/`conversation_agents`/`skill_catalog`/`owner_skills`/`skill_files`/`agent_skill_bindings`）、运行表、任务队列、`app_state` | 仅 Web / Worker 内网访问 | 单点（按 proposal）；备份/PITR 由 SRE 负责（T0 确认）；不存媒体二进制；技能文本快照（skill_files）可入库（ADR-0012 Accepted） |
| 资产存储 | P0：`LocalDirAssetStore`（本地目录 / 共享 PVC）；P1：S3-compatible（MinIO / 平台 bucket） | 图片/视频等媒体文件与缩略图/首帧；按项目前缀隔离 | 仅 Web / Worker 内网访问（通过 `AssetStore` 抽象） | **对象存储降为 P1（ADR-0010）**；P0 跨 Pod 必须共享 PVC 或单副本；无公网桶；备份覆盖 DATA_DIR 与 DB |
| 外部：LLM / AIGC / Composio | HTTPS / MCP streamable HTTP | 不落地敏感原件；调用摘要入审计表 | 由 Worker 的 Agno / media adapter 访问 | LLM 走 Provider Registry；AIGC 开发期 mock；Composio mock MCP；真实配置验收阶段补 |

## 5.2 C4 Level 3 组件视图

### 5.2.1 后端组件

```mermaid
flowchart TB
  subgraph API["app/api"]
    R1["REST：projects / tickets / cards / versions"]
    R2["SSE：/api/projects/:id/events"]
    R3["Webhook / 内部接口"]
    R4["Host 路由：dashboard / pv-* / slug"]
  end

  subgraph DOM["app/domain（产品真相）"]
    D1["projects / ownership / agent_definitions"]
    D2["inbox / decisions / policies"]
    D3["tickets / assignments 状态机"]
    D4["cards / requests / versions / builds"]
    D5["memory / schedules / eval 2.0 / outbox"]
  end

  subgraph RT["app/agent_runtime（Agno 门面）"]
    A1["factory：定义→Agent"]
    A2["dispatch：run / continue_run / cancel"]
    A3["events：RunEvent→领域事件"]
    A4["hitl / mcp / models / skills"]
  end

  subgraph WK["app/worker（Procrastinate）"]
    W1["process_inbox"]
    W2["run_ticket_attempt"]
    W3["build_version / run_eval"]
    W4["outbox / watchdog / schedule scan"]
  end

  R1 --> D1
  R1 --> D2
  R1 --> D3
  R1 --> D4
  R1 --> D5
  R2 --> D4
  R3 --> D2
  R4 --> D4
  D2 --> W1
  D3 --> W2
  D4 --> W3
  D5 --> W4
  W1 --> A2
  W2 --> A2
  A2 --> A1
  A1 --> A3
  A3 --> A4
  A4 --> A2
```

*读图：API 只写领域表与任务表；worker 任务按领域状态驱动 Agent 门面；`agent_runtime` 封装 Agno，不直接写产品表；SSE 由 API 从领域事件/卡片状态投影给浏览器。*

| 模块 | 拥有的组件 / 文件 | 允许依赖 | 禁止 / 边界 |
|---|---|---|---|
| `app/api/` | 路由、SSE 重放、匿名 token 校验、Host 分流、Webhook 接收、OpenAPI | `app/domain/` 服务；`agent_runtime` 仅调试门面 | 不执行长时 Agent run；不直接 import Agno；不绕过 domain 写表 |
| `app/domain/` | 数据模型/迁移、repo、状态机、卡片/请求、策略、版本/构建/发布、Eval 配置、记忆、调度、outbox | 标准库、SQLAlchemy、Pydantic | **不 import Agno**；不发起外部 HTTP（模型/沙箱/MCP 由 worker 或 runtime 执行） |
| `app/agent_runtime/` | `factory.py`、`dispatch.py`、`events.py`、`hitl.py`、`mcp.py`、`models.py`、`skills/` | Agno SDK/AgentOS、模型适配器、MCP 客户端 | 不写领域状态；不拥有卡片/版本语义；所有 Agno 调用收口于此 |
| `app/worker/` | Procrastinate app、任务注册、`process_inbox` / `run_ticket_attempt` / `build_version` / `run_eval` / `dispatch_outbox` / `watchdog_tick` | `app/domain/`、`app/agent_runtime/`、`builder_sandbox` HTTP client | 不暴露业务 HTTP；不执行任意 shell；任务必须幂等 |
| `app/eval/` | 套件定义、运行器、指标计算、报告写入 | Agno Evaluation、`app/domain/` | 不在请求路径同步跑长评测；结果写 `eval_runs`/`feedback` |
| `builder_sandbox/` | HTTP 入口、文件树处理、离线 npm build、Playwright 验证 | Node、Vite starter、Playwright | **无 DB / 无密钥 / 无外网 / 无业务 API** |

### 5.2.2 Agent Runtime 组件

```mermaid
flowchart LR
  DEF["agent_definitions<br/>模板 / 项目 Agent / model_config"] --> FACT["factory.py"]
  TASK["worker task"] --> DISP["dispatch.py"]
  PROV["provider_configs<br/>adapter / base_url / capabilities"] --> FACT
  GRANT["agent_tool_grants<br/>owner 账号 × 工具 × 写策略"] --> FACT
  FACT --> AG["Agno Agent 实例缓存<br/>(agent_id, revision, model_config)"]
  DISP --> AG
  AG --> LOOP["Agno loop：Agent / Workflow<br/>tools · Skills · MCPTools · hooks"]
  LOOP --> LLM["models.py → Provider Registry<br/>Agno 原生 / OpenAILike"]
  LOOP --> MCP["mcp.py → 按 grant 构造 MCPTools<br/>Composio Session MCP / mock"]
  LOOP --> EVT["events.py → 领域事件 / SSE"]
  LOOP --> REQ["active_requirements"]
  REQ --> HITL["hitl.py：requests/cards 映射"]
  HITL --> DISP
```

| 门面接口 | 输入 | 输出 / 行为 | 失败与幂等 |
|---|---|---|---|
| `dispatch.run` | agent 定义快照、run spec、policy 快照、session_id、幂等键 | 执行 Agno run；产出领域事件（工具调用、审批请求、最终结果） | 重复键返回同一 run/任务上下文；worker 重试不得重复建业务实体 |
| `dispatch.continue_run` | `run_id`、`session_id`、用户回答、`requirement_id` | 调用 Agno `continue_run` 恢复暂停的 run | 回答按 `requests.id` 幂等；已回答/已过期拒绝二次执行 |
| `dispatch.cancel` | `run_id` / 工单 id | 取消或标记 run 终止；写审计 | watchdog 巡检兜底 |
| `events.subscribe/emit` | RunEvent、tool hook 事件 | 映射为 `tool_calls`、`llm_calls`、卡片/请求更新与 SSE 事件 | 事件带 `event_id`/递增 seq；重复事件可去重 |
| `mcp.build` | 项目 Agent 的 `agent_tool_grants` + owner `connector_accounts` | 按 grant 返回 Agno `MCPTools`（含对应账号 `header_provider` / `include_tools`）；无 grant 返回空 | 真实连接失败时由 mock 通道兜底（开发期）；不自动扩大工具集 |
| `skills.load` | 目录 / SKILL.md 路径 | 通过 Agno `Skills + LocalSkills` 渐进披露技能 | 按 run 注入，不污染其他租户 |

**Agent 定义（P0 系统模板，P1 用户自定义）**

| Bot | 角色 | 默认模型（配置可覆盖） | 工具 / 能力边界 | 主要输入 → 输出 |
|---|---|---|---|---|
| Milo | 管家 / Router / 准入与调度 | 默认 DeepSeek 快速模型（以 `provider_configs` 为准） | 结构化输出、记忆读取、决策审计；**默认无工具**，可按 `agent_tool_grants` 获得连接器只读/审批工具 | 事件批次 → `decisions`（accept/ignore/stop/would_accept） |
| Nova | 编码者 / Builder | 默认 DeepSeek 较强模型（以 `provider_configs` 为准） | 文件工具 list/read/write/delete；Skills（`react-vite-starter`、`tailwind-ui`、`atomsdb`）；不执行 shell；可选 AIGC 工具（需 grant）；**构建由 builder-sandbox 执行，不在 Nova 职责字幕内** | Ticket + 版本文件树 + 失败清单 + 资产引用 → 文件变更草稿 |
| Pip | 质检与部署 / Verifier & Deployer | 评审模型（按配置） | 硬规则（代码）；页面验证报告；LLM 清单逐项 judge（带证据，可 `uncertain`）；**验收与部署/上线前检查**（发布动作由 owner 触发） | 版本 + 账单 + 验证报告 → `eval_report` / 修复清单 |
| Scout | 调研 / Research | 按配置（默认研究/检索友好模型） | 资料检索、事实核对、参考整理、来源引用；**默认无连接器 grant**；需要外部数据时由 owner grant 或经领域事件转交 | 调研任务 → `research_note` / 参考卡片 / 证据链接 |
| 用户自定义 Agent（P1） | 用户克隆模板或自建 | 用户选择 provider_config + model | instructions、模型、工具/连接器 grants、触发器；owner 隔离；**不含任意代码/自定义工具** | 仅 owner 定义的触发器 → run |

> 系统模板为 **Milo / Nova / Pip / Scout**（Scout 是调研 Bot，非 Connector Bot；不拥有连接器特权，见 ADR-0008）。创建项目时克隆为项目级 Agent 实例（`agent_definitions.project_id`），以支持每项目模型覆盖、记忆与连接器授权；模板只读。
>
> **Agent 间通信边界**：内部 Milo/Nova/Pip/Scout 不走 A2A，协作通过领域事件与工单（`inbox_events / tickets / assignments / requests / cards`）；Agno 的 A2A 能力保留为后续跨边界可选接口（ADR-0009 Proposed），P0 不启用 `a2a_interface`。

### 5.2.3 前端模块

```mermaid
flowchart TB
  APP["AppShell：三栏工作区"] --> NAV["左：全局导航<br/>首页 / 项目 / 定时 / 智能体 / 技能"]
  APP --> MID["中：聊天会话窗口<br/>多会话 tab"]
  APP --> RIGHT["右：项目工作区<br/>概要 / 预览 / 画布 / 文件"]
  MID --> CHAT["消息流 + 内联动态卡片<br/>shadcn AI Elements"]
  MID --> CARDS["CardRegistry<br/>10 种卡片"]
  MID --> SSE["SSE 事件 store（Zustand）"]
  SSE --> PARSER["eventsource-parser / fetch 流"]
  RIGHT --> HOME["项目概要<br/>团队 / 摘要 / Needs you / 最近动态"]
  RIGHT --> PREVIEW["预览 tab<br/>pv-* iframe + 版本选择"]
  RIGHT --> CANVAS["画布 tab：World Canvas<br/>@xyflow/react + 资产节点"]
  RIGHT --> FILES["文件 tab<br/>文件树 + CodeMirror + diff"]
  CANVAS --> THUMB["Playwright 缩略图 / 媒体 poster"]
  CANVAS --> MODAL["点击预览弹窗 iframe<br/>pv-* 子域"]
  APP --> CLIENT["API client + OpenAPI 类型"]
  CLIENT --> TQ["TanStack Query"]
  CLIENT --> PARSER
```

| 前端模块 | 职责 | 使用的开源件 | 关键约束 |
|---|---|---|---|
| AppShell / 三栏布局 | 左全局导航（首页/项目/定时/智能体/技能）；中聊天会话；右项目工作区；owner token 存储 | React Router / Vite 路由；shadcn/ui | token 仅存工作台域；不写入子域；窄屏降级为单栏/tab |
| 项目 / Issues 页面（v0.5） | 项目列表（状态/优先级/负责人/标签/Issue 进度）；项目详情看板+DAG+Issue 抽屉；默认项目 | `@dnd-kit`、`@dagrejs/dagre` + `@xyflow/react`、shadcn/ui | Issue 是产品对象，看板/DAG 只投影；逻辑分支/版本谱系（ADR-0011 Proposed） |
| 智能体 / 技能页面（v0.5） | 智能体列表与配置（提示词/技能勾选/连接器 grants）；技能市场 + 我的技能库 | shadcn/ui、TanStack Query | 技能从 GitHub 链接安装为 owner 快照；运行期由 Agno `Skills + LocalSkills` 渐进加载（ADR-0012 Accepted） |
| 聊天会话窗口 | 项目级多会话 tab；消息流、内联卡片、Nova 步骤、输入/附件/停止、重连 | shadcn AI Elements Chat/Message/Tool/Trace/Prompt Input/Queue | **唯一聊天入口**；没有独立“时间线”tab；事件按 seq 重放 |
| 卡片注册表 | 10 类卡片有界 schema；流式 delta；回答幂等 | shadcn/ui + Zod + React | `CardRegistry` 是唯一 `kind → component` 映射；未知 kind 降级为系统卡 |
| World Canvas | 版本/预览/卡片/Bot/信号/**资产节点**；素材分组；视口/节点持久化 | **@xyflow/react**、Playwright 缩略图、图片/视频 poster | 节点内不放活 iframe；与文件/预览 tab 平级；画布内不聊天、不放代码；降级列表 |
| 项目概要 tab | 团队卡片/配置（本会话可调度团队，Milo 固定）、当前项目摘要、当前分支/版本/自检、Git 逻辑树、Needs you、最近动态 | shadcn/ui、TanStack Query | 只显示当前项目；会话级团队不复制 Agent 定义；左侧全局首页名称为 `首页`，右侧 tab 名为 `概要` |
| 文件 tab | 文件树、只读代码（CodeMirror 6）、`v1→v2` diff（`@codemirror/merge`）、构建/验收状态 | CodeMirror、AI Elements File Tree | 与画布同级；不嵌入画布；版本文件不可变；不引 Monaco/Shiki；不做 minimap（ADR-0013 Accepted） |
| Bot 名册 / 头像 | 四 Bot（Milo/Nova/Pip/Scout）状态、Needs you 角标、Home 入口 | **open-bot-avatar** | 状态映射集中在 `avatarState(status)`；reduced motion 静态 |
| 控制台 / Eval | Needs you 聚合、Inbox、Tickets、Schedules、Policy、Memory、Eval 页 | shadcn/ui、TanStack Query、Recharts | 只显示 owner 项目；所有查询带 token |
| SSE store | 订阅 `/api/projects/:id/events`；断线重放；合并卡片/头像状态 | Zustand + eventsource-parser 或 fetch-event-source | 服务端事件为唯一真相；不跨项目复用 |
| Preview / 发布 | 预览 tab iframe（`pv-*`）、桌面/手机切换（手机 390×844 + 纯 CSS 手机框）、发布链接（`<slug>`）、atomsdb 客户端 | iframe + CSP + localStorage `client_id` | 不在工作台 `srcdoc` 渲染；子域隔离见 §7.3；手机框不进入发布产物（ADR-0013 Accepted） |

### 5.2.4 Builder 沙箱组件

```mermaid
flowchart LR
  IN["POST /build-and-verify<br/>files + limits"] --> VAL["白名单 / 文件数 / 大小<br/>manifest 校验"]
  VAL --> WS["临时目录（每次清空）"]
  WS --> INST["npm install --offline<br/>--ignore-scripts"]
  INST --> BLD["npm run build<br/>120s 超时"]
  BLD --> DIST["dist files + build log"]
  DIST --> SRV["本地静态服务"]
  SRV --> PW["Playwright Chromium<br/>console / pageerror / 失败请求 / DOM / 截图"]
  PW --> OUT["返回：build + dist + verify"]
  VAL -. 不合法 .-> ERR["结构化 error"]
  BLD -. 失败 .-> ERR
```

| 项 | 约定 |
|---|---|
| 产物 starter | 官方 Vite `react-ts` 模板派生；React + TypeScript + Tailwind；依赖白名单（见 §6.9 proposal） |
| 请求（概念） | `files`（path→content）、`entry_file`、`allowed_deps`、`limits`（源文件/dist 大小与数量、超时） |
| 响应（概念） | `build`（status/log/errors/duration）、`dist`（files/total_bytes）、`verify`（console/pageerror/failed_requests/DOM/可选截图） |
| 安全边界 | stateless；无 DB 连接；无业务密钥；无外网；非 root；临时目录隔离；只挂内部 Service |
| 失败处理 | 返回结构化错误给 worker；构建失败回喂 Nova ≤ 2 轮；仍失败交付 warning 卡并记 Eval |
| 部署 | 独立 Deployment；NetworkPolicy 只允许 worker → sandbox:HTTP；不挂 Secret |

### 5.2.5 运行时状态归属与 SSE 投影

| 数据/状态 | 真相来源 | 缓存/投影 | 备注 |
|---|---|---|---|
| 项目、Agent 定义、Ticket、Card、Request、Version、Conversation、Message | 领域表（PostgreSQL） | 前端 TanStack Query + SSE 增量 | 所有写操作经 domain service；带 owner 校验 |
| Agent 执行中的 run / session / trace | Agno `agno_*` 表 + worker 内存对象 | `assignments.run_id/session_id` 引用；领域事件 | 重启后由 worker 用 DB 恢复 `continue_run`；T0 验证 |
| 构建结果与产物 | `builds` / `artifacts`（worker 写入） | 沙箱不落地持久化 | dist 存 DB（有大小上限）；超限拒绝 |
| 资产元数据与文件 | `assets`（PostgreSQL）+ P0 本地/PVC（P1 对象存储） | 画布节点通过 SSE/API 更新状态；缩略图/媒体 URL 由服务端生成 | 元数据与二进制分离；`version_assets` 钉住版本引用；删除节点不等于删除资产；P0 跨 Pod 需共享 PVC（ADR-0010） |
| 资产生成任务 | `asset_jobs`（PostgreSQL） | Worker/SSE 投影状态 | queued/running/succeeded/failed/cancelled；异步、可重试/取消 |
| 模型供应商配置 | `provider_configs`（PostgreSQL） | 设置页/Agent 配置 | `api_key_ref` 引用 Secret，不存明文；能力声明与测试连接 |
| 连接器授权 | `connector_accounts` + `agent_tool_grants` | Bot 配置页/连接器页 | 账号 owner 级；授权项目 Agent 级；默认拒绝 |
| 事件流 | 领域状态变化产生事件，SSE 按项目重放 | 浏览器 SSE store | 事件带 `event_id` / `seq`，幂等处理 |
| Eval 报告 | `eval_runs` + 报告文件/页面 | 前端 Eval 页 | 报告标明样本量、模型、日期、限制 |

## 5.3 外部集成接口

| 集成 | 适配位置 | 协议 | 认证/密钥 | 降级 / 说明 |
|---|---|---|---|---|
| 模型供应商（任意 Agno 原生 / OpenAI 兼容） | `agent_runtime/models.py` | HTTPS（Agno 原生类 / `OpenAILike`） | `provider_configs.api_key_ref` 引用 Secret；每 Agent 选 provider_config + model；能力校验 | 开发期默认 DeepSeek；新增 OpenAI-compatible 通常只配一行；**不引 Pi / LiteLLM**（ADR-0006） |
| Composio Session MCP | `agent_runtime/mcp.py` | MCP over streamable HTTP | owner 级 `connector_accounts` + 项目 Agent `agent_tool_grants`；工具白名单；写前审批 | 无 grant 不构造工具；开发期 mock MCP（同协议）；真实 key/OAuth 验收阶段补（ADR-0008） |
| 外部事件源 | `app/api` Webhook + `inbox_events` | HTTPS POST | 来源校验 + `dedupe_key`；T0 细化签名方案 | 不可信输入只作数据；无入站通道（飞书/Slack/邮件）为 P2 |
| PostgreSQL | `app/domain` + Agno PostgresDb + Procrastinate | TCP/SQL | 服务内网账号；迁移分账 | 单库；领域/Agno 表禁止互相手写；媒体二进制不存库 |
| 资产存储 / AssetStore | `app/domain/assets`（或 `app/assets`）适配层 | P0 本地文件/PVC；P1 S3-compatible | 仅 Web/Worker 内网；目录/桶私有；项目前缀 | 媒体文件与缩略图/首帧；P0 默认本地，P1 再接 S3（ADR-0010）；不暴露公网桶 |
| AIGC Provider | `asset_jobs` worker + media adapter | HTTPS（开发期 mock） | API key 在 Secret；异步任务；审批策略 | 真实厂商验收/后续接入；不阻塞画布/上传/版本链路 |
| Ingress / TLS | K8s Ingress | HTTPS | 通配证书 `*.alfred-develop.online`（单级） | T0 实测；不通回退主域 path |

## 5.4 数据模型

> **原型 v03 增补（ADR-0011 Proposed；ADR-0012 Accepted）**：新增项目工作项 `issues`/`issue_dependencies`、会话级团队 `conversation_agents`、技能目录/快照/绑定表；**`tickets` 保留为通用执行订单**（`issue_id` 可空），两者关系见 [附录 A.2/A.3](08-prototype-v03-review.md)。

### 5.4.1 事件—工单—交付 ER

```mermaid
erDiagram
  INBOX_EVENTS ||--o| DECISIONS : "evaluated_by"
  DECISIONS ||--o{ TICKETS : "accepts_into"
  TICKETS ||--o{ ASSIGNMENTS : "attempts"
  TICKETS ||--o{ REQUESTS : "asks"
  REQUESTS ||--o| CARDS : "renders_as"
  TICKETS ||--o{ VERSIONS : "produces"
  VERSIONS ||--o{ BUILDS : "builds"
  VERSIONS ||--o| ARTIFACTS : "artifact"
  ASSIGNMENTS ||--o{ TOOL_CALLS : "audits"
  ASSIGNMENTS ||--o{ LLM_CALLS : "costs"

  INBOX_EVENTS {
    uuid id PK
    uuid project_id FK
    string source
    string dedupe_key
    string status
    jsonb payload
  }
  DECISIONS {
    uuid id PK
    uuid event_id FK
    string mode
    string outcome
    string matched_rule
    float confidence
  }
  TICKETS {
    uuid id PK
    uuid project_id FK
    uuid decision_id FK
    string stage
    string outcome
    jsonb mandate
  }
  ASSIGNMENTS {
    uuid id PK
    uuid ticket_id FK
    string worker
    string status
    int attempt
    string run_id
    string session_id
  }
  REQUESTS {
    uuid id PK
    uuid ticket_id FK
    string kind
    string status
    string run_id
    string requirement_id
  }
  CARDS {
    uuid id PK
    uuid project_id FK
    string kind
    string state
    uuid request_id FK
  }
  VERSIONS {
    uuid id PK
    uuid project_id FK
    uuid ticket_id FK
    int number
    jsonb files
    uuid build_id
    uuid artifact_id
  }
  BUILDS {
    uuid id PK
    uuid version_id FK
    string status
    jsonb error
  }
  ARTIFACTS {
    uuid id PK
    uuid version_id FK
    jsonb files
    int total_bytes
  }
  TOOL_CALLS {
    uuid id PK
    uuid project_id FK
    uuid ticket_id FK
    string run_id
    string tool
    bool ok
  }
  LLM_CALLS {
    uuid id PK
    uuid project_id FK
    string run_id
    string provider
    string model
    int tokens_in
    int tokens_out
  }
```

### 5.4.2 项目—配置—应用数据 ER

```mermaid
erDiagram
  PROJECTS ||--o{ SCHEDULES : "schedules"
  PROJECTS ||--o{ MEMORY_FILES : "remembers"
  PROJECTS ||--o| POLICIES : "governs"
  PROJECTS ||--o{ CONVERSATIONS : "threads"
  PROJECTS ||--o{ AGENT_DEFINITIONS : "clones project agents"
  AGENT_DEFINITIONS ||--o{ AGENT_TOOL_GRANTS : "grants"
  CONNECTOR_ACCOUNTS ||--o{ AGENT_TOOL_GRANTS : "authorizes"
  PROVIDER_CONFIGS ||--o{ AGENT_DEFINITIONS : "serves model_config"
  PROJECTS ||--o{ APP_STATE : "stores"
  PROJECTS ||--o{ FEEDBACK : "receives"

  PROJECTS {
    uuid id PK
    string name
    string slug UK
    string owner_token_hash
    uuid published_version_id
  }
  AGENT_DEFINITIONS {
    uuid id PK
    string owner_token_hash
    uuid project_id FK
    bool is_template
    string template_key
    string name
    string role
    jsonb model_config
    jsonb tools_whitelist
    jsonb triggers
    int revision
  }
  PROVIDER_CONFIGS {
    uuid id PK
    string owner_token_hash
    string adapter
    string label
    string base_url
    string api_key_ref
    jsonb capabilities
    bool enabled
  }
  AGENT_TOOL_GRANTS {
    uuid id PK
    uuid agent_definition_id FK
    uuid connector_account_id FK
    string toolkit
    jsonb tools
    string write_policy
    bool enabled
  }
  CONVERSATIONS {
    uuid id PK
    uuid project_id FK
    string title
    string thread_key
    string status
    timestamptz last_message_at
  }
  SCHEDULES {
    uuid id PK
    uuid project_id FK
    string cron
    string timezone
    bool enabled
    timestamptz next_run_at
  }
  MEMORY_FILES {
    uuid project_id FK
    string bot
    string name
    text content
    timestamptz updated_at
  }
  POLICIES {
    uuid id PK
    uuid project_id FK
    string accept_mode
    jsonb allowed_sources
    jsonb rules
    bool paused
  }
  CONNECTOR_ACCOUNTS {
    uuid id PK
    string owner_token_hash
    string toolkit
    string external_account_id
    string status
    string display_name
    jsonb scopes
    jsonb metadata
  }
  APP_STATE {
    uuid id PK
    string app_slug FK
    string client_id
    string key
    jsonb value
  }
  FEEDBACK {
    uuid id PK
    uuid project_id FK
    string target_type
    uuid target_id
    string verdict
    text note
  }
```

> 注：`agent_definitions` 有两层：`is_template=true` 的系统模板（Milo/Nova/Pip/Scout，只读共享）与创建项目时克隆的 `project_id` 非空项目级 Agent（可覆盖模型、记忆、连接器授权）；用户自定义 Agent（P1）使用同一张表。`provider_configs` 与 `connector_accounts` 都按 `owner_token_hash` 归属，不挂项目；`agent_tool_grants` 指向项目级 Agent 与 owner 账号。`eval_runs` 是全局评测运行记录，不为每个项目复制一份。

### 5.4.3 资产与画布 ER

```mermaid
erDiagram
  PROJECTS ||--o{ ASSETS : "owns"
  PROJECTS ||--o{ CANVAS_ITEMS : "lays out"
  PROJECTS ||--o{ ASSET_JOBS : "queues"
  ASSETS ||--o{ ASSET_JOBS : "generated_by"
  ASSETS ||--o{ CANVAS_ITEMS : "rendered_as"
  VERSIONS ||--o{ VERSION_ASSETS : "pins"
  ASSETS ||--o{ VERSION_ASSETS : "referenced"

  ASSETS {
    uuid id PK
    uuid project_id FK
    string kind
    string source
    string status
    string storage_key
    string mime
    int bytes
    string sha256
    int width
    int height
    int duration_ms
    jsonb meta
    string created_by
    uuid created_by_agent_id
    uuid ticket_id
    string run_id
    timestamptz archived_at
  }
  ASSET_JOBS {
    uuid id PK
    uuid project_id FK
    uuid asset_id FK
    uuid provider_config_id
    string kind
    text prompt
    jsonb params
    string status
    text error
    int attempts
  }
  CANVAS_ITEMS {
    uuid id PK
    uuid project_id FK
    string item_type
    uuid ref_id
    float x
    float y
    float width
    float height
    int z_index
    uuid group_id
    jsonb data
  }
  VERSION_ASSETS {
    uuid version_id FK
    uuid asset_id FK
    string path
    string sha256
  }
```

*读图：`assets` 是资产本体元数据（二进制 P0 在本地/PVC、P1 在对象存储），`canvas_items` 只保存画布摆放；`asset_jobs` 记录上传处理/AIGC 生成；`version_assets` 把版本钉到资产内容，发布后删除画布节点不影响已发布版本。*

### 5.4.4 表清单

| 表 | 归属 | 用途 / 关键点 |
|---|---|---|
| `projects` | 领域 | 项目、slug、owner token hash、当前发布版本 |
| `agent_definitions` | 领域 | 系统模板（Milo/Nova/Pip/Scout）+ 项目级 Agent（克隆）+ 用户自定义定义（P1）、模型/工具/触发器、revision、ACL |
| `versions` | 领域 | 文件树快照（`files` path→content）、入口、build/artifact 引用、自检分 |
| `builds` | 领域 | 构建状态 pending/running/passed/failed、错误、日志、起止时间 |
| `artifacts` | 领域 | dist 文件/总字节；预览/发布由 Web 按 Host 读取 |
| `inbox_events` | 领域 | 统一收件箱；`dedupe_key` 去重；来源 chat/schedule/webhook/gmail |
| `decisions` | 领域 | Milo 决策审计：mode、outcome、reason、matched_rule、confidence、tokens |
| `tickets` | 领域 | 工单：mandate、stage、outcome、时间 |
| `assignments` | 领域 | 一次 Worker 尝试：worker、attempt、run_id/session_id/status |
| `cards` | 领域 | 持久化卡片：kind/state/payload/request_id；可重放 |
| `requests` | 领域 | 服务端请求：approval/question/oauth；`requirement_id` 对应 Agno 暂停态 |
| `messages` | 领域 | 会话消息（用户/Bot/系统、card_id 引用、conversation_id） |
| `outbox_messages` | 领域 | 通知/发件箱状态（UI、Composio/邮件占位） |
| `schedules` | 领域 | Routine：cron/timezone/instruction/next_run_at；由 worker 扫描写 Inbox |
| `memory_files` | 领域 | `instructions` / `notes` / `progress` / `reported` 四文件（项目级；Bot 级 P1） |
| `policies` | 领域 | accept_mode observe/auto、allowed_sources、规则、暂停；预算字段占位不执行 |
| `connector_accounts` | 领域 | **owner 级**连接器账号（toolkit/status/display_name/owner_token_hash/scopes/metadata）；不挂项目；不存明文 token |
| `agent_tool_grants` | 领域 | 项目 Agent × owner 连接器账号 × 工具 × `write_policy`；默认拒绝；写工具默认 `approval` |
| `provider_configs` | 领域 | **owner 级**模型供应商配置（adapter/base_url/api_key_ref/capabilities/enabled）；不存明文 key |
| `conversations` | 领域 | 项目级会话（标题、thread_key、状态、最后消息时间）；对应中间聊天多个 tab |
| `assets` | 领域 | 资产元数据（kind/source/status/storage_key/mime/bytes/sha256/宽高/时长/meta/来源 Agent/ticket/run） |
| `asset_jobs` | 领域 | AIGC/媒体处理任务（asset_id/provider_config_id/prompt/status/error/attempts） |
| `canvas_items` | 领域 | World Canvas 节点摆放（item_type/ref_id/x/y/width/height/z_index/group_id/data）；不存资产本体 |
| `version_assets` | 领域 | 版本与资产路径/哈希的钉住关系；发布后不因画布删除而失效 |
| `tool_calls` | 领域 + Agno hook | 工具调用审计：tool、args/result 摘要、approved_by、ok、run_id、ticket_id、agent_definition_id、connector_account_id、decision |
| `llm_calls` | 领域 | 模型调用记账：provider/adapter/model/tokens/latency/run_id/capability |
| `eval_runs` | 领域/评测 | 套件、状态、指标、provider/model、起止时间 |
| `feedback` | 领域 | 用户反馈：version/decision/message 的 up/down/override/note |
| `app_state` | 领域 | `atomsdb` 存储：`(app_slug, client_id, key, value)` |
| `agno_sessions` / `agno_runs` / `agno_traces` / `agno_approvals` 等 | **Agno** | 执行真相；只通过 `agent_runtime` 与 `run_id/session_id/requirement_id` 关联；领域层不手写 |
| Procrastinate 任务表 | **Procrastinate** | `jobs`、周期任务、锁与重试；通过任务装饰器与 worker 访问；不手写业务状态 |

### 5.4.5 `run_id` / `session_id` / `requirement_id` 映射

| 领域对象 | 字段 | 对应的 Agno 概念 | 用途 |
|---|---|---|---|
| `assignments` | `run_id` / `session_id` | 一次 run / 会话 | 追踪一次 attempt 的执行与成本 |
| `requests` | `run_id` / `requirement_id` | 暂停的 run / active requirement | HITL 回答后继续同一个 run |
| `tickets` | 可查最近 assignment | 同线程订阅 / 多次 attempt | 同线程后续消息可直送 Nova（受权限/预算策略约束） |
| `tool_calls` / `llm_calls` | `run_id` | tool hook / model call 上下文 | 审计、成本、评测指标 |
| `decisions` | 不直接存 session | Milo 的一次结构化决策 | 进入审计与 `triage-20` / 线上指标 |

## 5.5 状态模型

### 5.5.1 工单（Ticket）

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> working: worker 开始 attempt
  working --> awaiting_answer: 工具需要用户输入/确认
  awaiting_answer --> working: 回答到达（幂等）
  working --> awaiting_review: 需要 owner 审批/交付确认
  awaiting_review --> working: 批准并继续
  awaiting_review --> done: 批准且交付完成
  working --> done: 自检通过、无需审批交付
  working --> blocked: 外部依赖阻塞
  blocked --> working: 阻塞解除/重试
  working --> failed: 重试耗尽或不可恢复
  awaiting_answer --> failed: 取消/不可恢复
  done --> [*]
  failed --> [*]
```

- 阶段枚举以 proposal §6.3 为准；**用户停止/取消**通过 `tickets.outcome` 与请求状态记录，不新增阶段名（T0 冻结）；Issue 另有看板状态，由领域服务按关联 Ticket 汇总（ADR-0011 Proposed）。
- 同一 `thread_key` 有活跃 Ticket 时可短路 Milo，但必须校验触发者权限；bot/CI 事件与超范围请求仍走 Milo/策略（见 §6.1）。

### 5.5.2 卡片 / 请求（Card / Request）

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> answered: 用户提交（answer idempotent）
  pending --> expired: TTL 到期 / 工单关闭
  pending --> cancelled: 工单终止 / 撤回请求
  answered --> [*]
  expired --> [*]
  cancelled --> [*]
```

- `cards.state` 与 `requests.status` 联动：卡片以 `request_id` 关联请求；回答只接受一次，重复 POST 返回同一结果（不重复 `continue_run`）。
- HITL 业务语义：`requests.requirement_id` ↔ Agno 暂停态；批准 / 拒绝 / 输入分别映射到不同的 Agno requirements 解决方案（细节在 T0 spike 冻结）。

### 5.5.3 构建（Build）

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> running: worker 调用沙箱
  running --> passed: 构建成功 + 验证报告
  running --> failed: 构建/验证失败或超时
  pending --> failed: 取消/超时
  passed --> [*]
  failed --> [*]
```

### 5.5.4 资产任务（Asset Job）

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running: worker 领取（Provider / mock adapter）
  running --> succeeded: 写入 assets + 状态 ready
  running --> failed: 超时 / 供应商错误 / 内容拒绝
  failed --> queued: 可重试（有上限）
  queued --> cancelled: owner 取消 / 项目关闭
  running --> cancelled: 取消信号
  succeeded --> [*]
  cancelled --> [*]
```

- 上传的处理任务与 AIGC 生成共用 `asset_jobs`；上传通常很快（校验/缩略图），AIGC 视频可能长时运行。
- 任务幂等键 `(asset_id, job_kind, attempt)`；重复投递不得创建两个 `assets`；失败写 `error` 并可给出重试次数。
- 失败/取消的占位节点留在画布，可由 owner 重试或删除；不把失败伪装成 ready。

## 5.6 模块依赖与所有权规则

| 规则 | 内容 | 违例示例 |
|---|---|---|
| 单向依赖 | `api → domain`；`worker → domain + agent_runtime`；`agent_runtime → Agno/外部适配`；`domain` 不依赖 `api/worker/agent_runtime` | `domain` import Agno；`api` 直接写 `agno_*` 表 |
| 供应商与授权 | 模型解析只经 `agent_runtime/models.py`（Provider Registry）；连接器工具只按 `agent_tool_grants` 构造；无 grant 返回空 | 在业务代码按供应商写分支；Agent 自授权/读 Secret；未授权调用连接器 |
| 资产与画布 | 画布节点只引用 `assets`；删除节点只删 `canvas_items`；资产二进制只经 `AssetStore`；版本引用走 `version_assets` | 画布 JSONB 存图片二进制；删除节点级联删资产；发布页引用画布内存对象 |
| 项目 Agent | 项目创建时克隆 Milo/Nova/Pip/Scout；模板只读；项目 Agent 可覆盖模型/记忆/连接器 grants | 直接修改系统模板影响所有项目；跨项目复用同一 Agent 行 |
| 单一真相 | 业务状态只写领域表；Agno 状态只写 `agno_*`；用 id 关联 | 两个进程各自保存 ticket 阶段副本 |
| 单写领域表 | Worker 任务写领域表；Web 只通过 domain service 写 | 沙箱写 `builds` / `artifacts` |
| 视图不可越权 | 前端卡片/画布只消费服务端事件；不能根据本地状态推进工单 | 用客户端本地状态判定审批通过 |
| 任务幂等 | 所有 Procrastinate 任务可重放；唯一约束/幂等键 | 重复任务创建两张相同卡片/订单式副作用 |
| 契约生成 | 前端类型来自 FastAPI OpenAPI；卡片/SSE schema 共享 | 手写重复 TS 类型、差异字段名 |
