# 5. 构建块视图

> **对应 ARC42 §5**；采用 C4 L2（容器）与 L3（组件）表达；上游依据：`docs/proposal.md` v1.0 §6、ADR-0001–0021、API [`docs/api/`](../api/README.md)。数据模型见 [03-data-model.md](03-data-model.md)。**原型 v03/v04 对齐与缺口关闭见 [附录 A](08-prototype-v03-review.md)；ADR-0001–0021 均已 Accepted。**

## 5.1 C4 Level 2 容器视图

![Super Atoms C4 Level 2 容器视图](assets/c4-l2-container.svg)

*读图：控制面（Web）和执行面（Worker）同镜像不同进程；长时 Agent run 与工具调用在 Worker；构建/验证在无 DB 权限的 stateless 沙箱；PostgreSQL 同时承载领域表、Agno 运行表与 Procrastinate 任务队列。*

| 容器 | 技术与进程 | 主要数据 | 对外接口 | 失败域 / 备注 |
|---|---|---|---|---|
| Browser SPA | React 19 + Vite + TS；shadcn/ui + AI Elements；@xyflow/react；CodeMirror 6（`@codemirror/merge`）；静态文件由 Web 容器托管 | 本地 UI 状态；SSE 缓存；`sa_owner` Cookie（HttpOnly/host-only，JS 不可读）；画布位置缓存 | HTTPS REST + SSE；预览 tab/发布 iframe；文件 tab | 左侧全局导航 `首页/项目/定时/智能体/技能` + 底部设置入口（`/settings`、`/settings/console|eval|connectors`）；项目详情/Issues 在 `/projects/:id`，工作区在 `/projects/:id/workspace`；三栏工作区：左导航 / 中聊天会话（多会话 tab）/ 右项目工作区（概要/预览/画布/文件）；无独立时间线 tab；不直连 DB；`dnd-kit`/`dagre` 用于 Issues 看板/DAG（ADR-0011） |
| FastAPI Web 容器 | Python；FastAPI；sse-starlette；Uvicorn | 读写全部领域表；写入 Procrastinate 任务 | `/api/*`、SSE、Webhook、Host 路由 | 无状态，可横向扩；不执行长时 Agent run |
| Worker 容器 | 同代码库同镜像；`python -m app.worker`；Procrastinate + Agno SDK/AgentOS 机制 | 读写领域表；Agno `agno_*` 表；`tool_calls` / `llm_calls` | 无公网入站；读 Procrastinate 任务；内部 HTTP 调沙箱 | 可按队列分队列/副本；崩溃后任务重试 + 幂等 |
| builder-sandbox | Node（内置 `http` 服务，`lib/server.js`）；Vite/React 模板离线依赖；Chromium/`playwright-core` | **无持久化**；临时目录一次构建后清空 | 仅集群内 HTTP `POST /internal/build-and-verify`（`GET /healthz`） | 无 DB / 无密钥 / 无外网 / 非 root；超时与大小限制 |
| PostgreSQL | PostgreSQL；SQLAlchemy 2 + Alembic（我方）；Agno 自有迁移（`agno_*`）；Procrastinate schema | 领域表（含 `assets` 元数据、`canvas_items`/`canvas_groups`、`provider_configs`、`agent_tool_grants`、`issues`/`issue_dependencies`/`conversation_agents`、`message_attachments`、`project_events`、`webhook_endpoints`、`skill_catalog`/`owner_skills`/`skill_files`/`agent_skill_bindings`）、运行表、任务队列、`app_state` | 仅 Web / Worker 内网访问 | 单点（按 proposal）；备份/PITR 由 SRE 负责（T0 确认）；不存媒体二进制；技能文本快照入库（ADR-0012）；SSE 事件日志存 `project_events` |
| 资产存储 | P0：`LocalDirAssetStore`（本地目录 / 共享 PVC）；P1：S3-compatible（MinIO / 平台 bucket） | 图片/视频等媒体文件与缩略图/首帧；按项目前缀隔离 | 仅 Web / Worker 内网访问（通过 `AssetStore` 抽象） | **对象存储降为 P1（ADR-0010）**；P0 跨 Pod 必须共享 PVC 或单副本；无公网桶；备份覆盖 DATA_DIR 与 DB |
| 外部：LLM / AIGC / Composio | HTTPS / MCP streamable HTTP | 不落地敏感原件；调用摘要入审计表 | 由 Worker 的 Agno / media adapter 访问 | LLM 走 Provider Registry（system default 从 env seed；owner 可覆盖）；AIGC 开发期 mock；Composio mock MCP；真实配置验收阶段补 |

## 5.2 C4 Level 3 组件视图

### 5.2.1 后端组件

```mermaid
flowchart TB
  subgraph API["app/api"]
    R1["REST：home / projects / issues / conversations / agents / skills / assets / versions / publish / eval"]
    R2["SSE：/api/projects/:id/events<br/>project_events 重放"]
    R3["Webhook / 内部接口 / 健康检查"]
    R4["Host 路由：dashboard / pv-* / slug / /api/apps/state"]
    R5["bootstrap：匿名 owner Cookie / 默认项目 / 系统 Provider 检查"]
  end

  subgraph DOM["app/domain（产品真相）"]
    D1["projects / ownership / agent_definitions / skills"]
    D2["inbox / decisions / policies / issue triggers"]
    D3["tickets / assignments 状态机"]
    D4["cards / requests / messages 队列 / attachments"]
    D5["versions / branches / restore / publish / preview"]
    D6["memory / schedules / eval 2.0 / outbox / project_events"]
    D7["issues / issue_dependencies / conversation_agents"]
    D8["assets / asset_jobs / canvas_items / canvas_groups"]
  end

  subgraph RT["app/agent_runtime（Agno 门面）"]
    A1["factory：定义→Agent"]
    A2["dispatch：run / continue_run / cancel"]
    A3["events：RunEvent→领域事件"]
    A4["hitl / mcp / models / skills"]
  end

  subgraph WK["app/worker（Procrastinate）"]
    W1["process_inbox / issue event fan-in"]
    W2["run_ticket_attempt / queue follow-ups"]
    W3["build_version / run_eval / publish pointers"]
    W4["outbox / watchdog / schedule scan"]
    W5["asset_job / message dispatch"]
  end

  R1 --> D1
  R1 --> D2
  R1 --> D3
  R1 --> D4
  R1 --> D5
  R1 --> D7
  R1 --> D8
  R2 --> D6
  R3 --> D2
  R4 --> D5
  R5 --> D1
  D2 --> W1
  D3 --> W2
  D4 --> W5
  D5 --> W3
  D6 --> W4
  W1 --> A2
  W2 --> A2
  A2 --> A1
  A1 --> A3
  A3 --> A4
  A4 --> A2
```

*读图：API 只写领域表与任务表；worker 任务按领域状态驱动 Agent 门面；`agent_runtime` 封装 Agno，不直接写产品表；SSE 由 API 从 `project_events` 重放给浏览器；首访 bootstrap 只负责 owner/默认项目/系统 Provider 检查。*

| 模块 | 拥有的组件 / 文件 | 允许依赖 | 禁止 / 边界 |
|---|---|---|---|
| `app/api/` | 路由、SSE 重放、匿名 Cookie 校验、bootstrap、Host 分流、Webhook 接收、健康检查、OpenAPI | `app/domain/` 服务；`agent_runtime` 仅调试门面 | 不执行长时 Agent run；不直接 import Agno；不绕过 domain 写表；不把 owner Cookie 下发应用子域 |
| `app/domain/` | 数据模型/迁移、repo、状态机、卡片/请求、消息队列/停止/附件、Issue/Ticket 汇总、版本谱系/恢复/预览/发布、画布/资产、策略、Eval、记忆、调度、outbox、project_events | 标准库、SQLAlchemy、Pydantic | **不 import Agno**；不发起外部 HTTP（模型/沙箱/MCP 由 worker 或 runtime 执行；Provider 连通性探测在 `app/services/provider_probe.py`，连接器探测在 `app/connector_probe.py`） |
| `app/agent_runtime/` | `runtime.py`、`factory.py`、`dispatch.py`、`events.py`、`event_helpers.py`、`hitl.py`、`mcp.py`、`models.py`（Provider 解析：Agent → owner default → system default）、`skills.py`、`materialize.py`、`recording.py`（`llm_calls`/`tool_calls` 审计）、`milo_tools.py`（Milo 24 个系统工具 + `MiloToolContext`）、`prompts.py`、`starter.py` | Agno SDK、模型适配器、MCP 客户端 | 不写业务领域状态（仅审计表 `llm_calls`/`tool_calls`）；不拥有卡片/版本语义；所有 Agno 调用收口于此 |
| `app/worker/` | Procrastinate app、任务注册：`process_inbox`（会话锁/队列，含 Milo 结构化决策与流式回复）/ `run_ticket_attempt` / `resume_requirement` / `cancel_ticket` / `build_version`（Nova/Pip 流水线）/ `retry_card_action` / `asset_job` / `auto_name` / `run_eval` / `always_on`（`schedule_scan` / `watchdog_tick` / `dispatch_outbox` / `look_around` 及周期任务） | `app/domain/`、`app/agent_runtime/`、`builder_sandbox` HTTP client | 不暴露业务 HTTP；不执行任意 shell；任务必须幂等；停止信号须协调 run 中断与 draft 保留 |
| `app/eval/` | 套件定义、运行器（`mock` 确定性规则 / 真实 Provider 两种模式；真实模式用 Agno `Agent`）、指标计算、报告写入、裁判分歧队列投影、CLI（`python -m app.eval`） | Agno SDK、`app/domain/` | 不在请求路径同步跑长评测；结果写 `eval_runs`/`feedback`/`eval_disagreements` |
| `builder_sandbox/` | HTTP 入口、文件树处理、离线 npm build、Playwright 验证 | Node、Vite starter、Playwright | **无 DB / 无密钥 / 无外网 / 无业务 API** |

### 5.2.2 Agent Runtime 组件

```mermaid
flowchart LR
  DEF["agent_definitions<br/>模板 / 项目 Agent / model_config"] --> FACT["factory.py"]
  TASK["worker task（含队列 follow-up / stop）"] --> DISP["dispatch.py"]
  PROV["provider_configs<br/>scope=owner|system · adapter / base_url / capabilities"] --> FACT
  SYS["system default Provider<br/>启动/迁移从 env seed"] --> PROV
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
| `dispatch.cancel` | `run_id` / 工单 id | 中断 run、保留已写 draft、取消 pending requests；写审计；由 STOP 或 Watchdog 触发 | 幂等；重复调用同一结果；watchdog 巡检兜底；ADR-0014 |
| `models.resolve` | Agent 定义 `model_config` + owner | 解析顺序：Agent 显式 → owner 默认 Provider → system default Provider；缺失/能力不足返回结构化错误 | 不静默切换模型；`/health/ready` 检查 system default；ADR-0016 |
| `events.subscribe/emit` | RunEvent、tool hook 事件 | 映射为 `tool_calls`、`llm_calls`、卡片/请求更新与 SSE 事件 | 事件带 `event_id`/递增 seq；重复事件可去重 |
| `mcp.build` | 项目 Agent 的 `agent_tool_grants` + owner `connector_accounts` | 按 grant 返回 Agno `MCPTools`（含对应账号 `header_provider` / `include_tools`）；无 grant 返回空 | 真实连接失败时由 mock 通道兜底（开发期）；不自动扩大工具集 |
| `skills.load` | 目录 / SKILL.md 路径 | 通过 Agno `Skills + LocalSkills` 渐进披露技能 | 按 run 注入，不污染其他租户 |

**Agent 定义（P0 系统模板，P1 用户自定义）**

| Bot | 角色 | 默认模型（配置可覆盖） | 工具 / 能力边界 | 主要输入 → 输出 |
|---|---|---|---|---|
| Milo | 管家 / Router / 准入与调度 + 对话 | 默认 DeepSeek 快速模型（以 `provider_configs` 为准） | 推断事件走结构化输出（`MiloDecision`，无工具）；显式 chat/home 对话轮可调 24 个内置系统工具（`MILO_TOOL_NAMES`：13 只读 + 11 低风险写，写入 `tool_calls` 审计），并可按 `agent_tool_grants` 获得连接器工具；高风险/破坏性/外部操作不暴露 | 事件 → `decisions`（accept/ignore/stop/would_accept）；显式消息 → 流式 Bot 回复（`message.delta`）+ 可选用工具操作项目 |
| Nova | 编码者 / Builder | 默认 DeepSeek 较强模型（以 `provider_configs` 解析为准） | 文件工具 `file.list/read/write/delete` + `asset.use`；Skills（内置 `atomsdb-client`、`project-kickoff`、`project-brief`、`weekly-status` 及市场安装技能）；不执行 shell、不运行 `npm build`、不发布；可选 AIGC 工具（需 grant）；构建由 `builder-sandbox` 执行，Nova 读取构建/验证报告并修复（≤2 轮） | Ticket + 版本文件树 + 失败清单 + 资产引用 → 文件变更草稿 |
| Pip | 质检 / 验收 / Verifier | 评审模型（按配置） | 硬规则（代码）；页面验证报告；LLM 清单逐项 judge（带证据，可 `uncertain`）；**上线前检查与验收结论**；不编辑代码、不执行部署；发布由 owner 通过 API 触发，服务端执行发布指针切换 | 版本 + 构建/页面验证报告 + 检查清单 → `eval_report` / 修复清单 |
| Scout | 调研 / Research | 按配置（默认研究/检索友好模型） | 资料检索、事实核对、参考整理、来源引用；**默认无连接器 grant**；需要外部数据时由 owner grant 或经领域事件转交 | 调研任务 → `research_note` / 参考卡片 / 证据链接 |
| 用户自定义 Agent（P1） | 用户克隆模板或自建 | 用户选择 provider_config + model | instructions、模型、工具/连接器 grants、触发器；owner 隔离；**不含任意代码/自定义工具** | 仅 owner 定义的触发器 → run |

> 系统模板为 **Milo / Nova / Pip / Scout**（Scout 是调研 Bot，非 Connector Bot；不拥有连接器特权，见 ADR-0008）。创建项目时克隆为项目级 Agent 实例（`agent_definitions.project_id`），以支持每项目模型覆盖、记忆与连接器授权；模板只读。
>
> **Agent 间通信边界**：内部 Milo/Nova/Pip/Scout 不走 A2A，协作通过领域事件与工单（`inbox_events / tickets / assignments / requests / cards`）；Agno 的 A2A 能力保留为后续跨边界可选接口（ADR-0009），P0 不启用 `a2a_interface`。

### 5.2.3 前端模块

```mermaid
flowchart TB
  APP["AppShell：三栏工作区"] --> NAV["左：全局导航<br/>首页 / 项目 / 定时 / 智能体 / 技能 + 设置入口<br/>（设置内含 控制台 / Eval / 连接器）"]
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
  APP --> PAGES["页面路由<br/>/projects/:id（Issues 看板/DAG）<br/>/projects/:id/workspace<br/>/settings/{console,eval,connectors}"]
```

| 前端模块 | 职责 | 使用的开源件 | 关键约束 |
|---|---|---|---|
| AppShell / 三栏布局 | 左全局导航（首页/项目/定时/智能体/技能）+ 底部设置入口；中聊天会话（多会话 tab）；右项目工作区；`sa_owner` Cookie 由浏览器自动携带 | React Router / Vite 路由；shadcn/ui | Cookie 仅工作台域（HttpOnly/host-only）；JS 不可读、不写入子域；窄屏降级为单栏/tab |
| 项目 / Issues 页面（v0.5） | 项目列表（状态/优先级/负责人/标签/Issue 进度）；项目详情看板+DAG+Issue 抽屉；默认项目 | `@dnd-kit`、`@dagrejs/dagre` + `@xyflow/react`、shadcn/ui | Issue 是产品对象，看板/DAG 只投影；逻辑分支/版本谱系（ADR-0011/0015） |
| 智能体 / 技能页面（v0.5） | 智能体列表与配置（提示词/模型/技能勾选/连接器与 AIGC tool grants）；技能市场 + 我的技能库 | shadcn/ui、TanStack Query | 技能从 GitHub 链接安装为 owner 快照；运行期由 Agno `Skills + LocalSkills` 渐进加载（ADR-0012）；无 grant 默认不可用 |
| 聊天会话窗口 | 项目级多会话 tab；消息流、内联卡片、Nova 步骤、输入/附件/停止、重连 | shadcn AI Elements Chat/Message/Tool/Trace/Prompt Input/Queue | **唯一聊天入口**；没有独立“时间线”tab；可编辑输入框 + 队列/停止/附件按 ADR-0014 接入；事件按 seq 重放 |
| 卡片注册表 | 10 类卡片有界 schema；流式 delta；回答幂等 | shadcn/ui + Zod + React | `CardRegistry` 是唯一 `kind → component` 映射；未知 kind 降级为系统卡 |
| World Canvas | 版本/预览/卡片/Bot/信号/**资产节点**；素材分组；视口/节点持久化；派生边渲染 | **@xyflow/react**、Playwright 缩略图、图片/视频 poster | 节点内不放活 iframe；与文件/预览 tab 平级；画布内不聊天、不放代码；边为只读派生（ADR-0007 §4）；P0 不做 minimap（原型 minimap 不上生产）；降级列表 |
| 项目概要 tab | 团队卡片/配置（本会话可调度团队，Milo 固定）、当前项目摘要、当前会话分支/当前版本/自检、逻辑版本树、Needs you、最近动态 | shadcn/ui、TanStack Query | 只显示当前项目；会话级团队不复制 Agent 定义；分支/版本来自 ADR-0015 的 `conversations.current_*`；左侧全局首页名称为 `首页`，右侧 tab 名为 `概要` |
| 文件 tab | 文件树、只读代码（CodeMirror 6）、`v1→v2` diff（`@codemirror/merge`）、构建/验收状态、`entry_route` 提示 | CodeMirror、AI Elements File Tree | 与画布同级；不嵌入画布；版本文件不可变；不引 Monaco/Shiki；不做 minimap（ADR-0013；原型 minimap 仅演示） |
| Bot 名册 / 头像 | 四 Bot（Milo/Nova/Pip/Scout）状态、Needs you 角标、Home 入口 | **open-bot-avatar** | 状态映射集中在 `avatarState(status)`；reduced motion 静态 |
| 设置页（控制台 / Eval / 连接器） | `/settings` 下分区承载：Needs you 聚合、Inbox、Tickets、Policy、Memory、Outbox（`/settings/console`）；Eval 2.0 套件/运行/门禁/分歧（`/settings/eval`）；连接器账号与工具包（`/settings/connectors`）；旧路径 `/console`、`/eval`、`/connectors` 重定向到此；定时任务在 `/schedules` | shadcn/ui、TanStack Query、Recharts | 只显示 owner 项目；所有查询带 token；控制台不再占用全局导航一级项 |
| SSE store | 订阅 `/api/projects/:id/events`；断线重放；合并卡片/头像状态 | Zustand + eventsource-parser 或 fetch-event-source | 服务端事件为唯一真相；不跨项目复用 |
| Preview / 发布 | 预览 tab 内嵌 iframe（`pv-*`）、桌面/手机切换（手机 390×844 + 纯 CSS 手机框）、刷新/新标签、页面选择、分享（复制预览链接）、发布/更新线上/下线、atomsdb 客户端；verified 版本缺少预览链接时前端自动调用幂等 `POST .../preview-link`（失败显示错误与重试） | iframe + CSP + localStorage `client_id` | 不在工作台 `srcdoc` 渲染；Share≠Publish（ADR-0015）；子域隔离见 §7.3；手机框不进入发布产物（ADR-0013） |

### 5.2.4 Builder 沙箱组件

```mermaid
flowchart LR
  IN["POST /internal/build-and-verify<br/>files + limits"] --> VAL["白名单 / 文件数 / 大小<br/>manifest 校验"]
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
| 请求（概念） | `files`（path→utf8）、`entry_file`、`assets`（base64 媒体，Worker 烘焙）、`limits`（源文件/资产/dist 大小与数量、超时）；完整 Schema 见 [`11-internal-sandbox.md`](../api/11-internal-sandbox.md) |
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
| 模型供应商配置 | `provider_configs`（PostgreSQL，`kind=llm|media`，`scope=system|owner`） | 设置页/Agent 配置；系统默认由 env seed | `api_key_ref` 引用 Secret，不存明文；首访解析 owner→system default；`/health/ready` 校验系统默认；能力声明与测试连接 |
| 连接器授权 | `connector_accounts` + `agent_tool_grants`（`kind=connector|media`） | Bot 配置页/连接器页 | 账号 owner 级；授权项目 Agent 级；默认拒绝；mock 账号显式 `is_mock` |
| 事件流 | `project_events` 表（领域表）保存事件；SSE 按项目重放 | 浏览器 SSE store | 事件带 `event_id`/递增 `seq`；断线按 `Last-Event-ID` 重放；超期发 `resync`；以 DB 状态为准 |
| Eval 报告 | `eval_runs` + 报告文件/页面 | 前端 Eval 页 | 报告标明样本量、模型、日期、限制 |

## 5.3 外部集成接口

| 集成 | 适配位置 | 协议 | 认证/密钥 | 降级 / 说明 |
|---|---|---|---|---|
| 模型供应商（任意 Agno 原生 / OpenAI 兼容） | `agent_runtime/models.py` | HTTPS（Agno 原生类 / `OpenAILike`） | `provider_configs.api_key_ref` 引用 Secret；`scope=system` 默认由 env seed；解析 Agent→owner→system；能力校验 | 首访无 owner 配置也能运行；缺失时 `/health/ready` 503 + `system_problem` 卡；新增 OpenAI-compatible 通常只配一行；**不引 Pi / LiteLLM**（ADR-0006/0016） |
| Composio Session MCP | `agent_runtime/mcp.py` | MCP over streamable HTTP | owner 级 `connector_accounts` + 项目 Agent `agent_tool_grants`；工具白名单；写前审批 | 无 grant 不构造工具；开发期 mock MCP（同协议）；真实 key/OAuth 验收阶段补（ADR-0008） |
| 外部事件源 | `app/api` Webhook + `inbox_events` | HTTPS POST | 来源校验 + `dedupe_key`；T0 细化签名方案 | 不可信输入只作数据；无入站通道（飞书/Slack/邮件）为 P2 |
| PostgreSQL | `app/domain` + Agno PostgresDb + Procrastinate | TCP/SQL | 服务内网账号；迁移分账 | 单库；领域/Agno 表禁止互相手写；媒体二进制不存库 |
| 资产存储 / AssetStore | `app/domain/assets`（或 `app/assets`）适配层 | P0 本地文件/PVC；P1 S3-compatible | 仅 Web/Worker 内网；目录/桶私有；项目前缀 | 媒体文件与缩略图/首帧；P0 默认本地，P1 再接 S3（ADR-0010）；不暴露公网桶 |
| AIGC Provider | `asset_jobs` worker + media adapter | HTTPS（开发期 mock） | `provider_configs(kind=media)` 的 api_key_ref 在 Secret；异步任务；按 Agent media grant 或 owner 直接生成；审批策略 | 真实厂商验收/后续接入；mock adapter 默认；不阻塞画布/上传/版本链路 |
| Ingress / TLS | K8s Ingress | HTTPS | 通配证书 `*.example.com`（单级） | T0 实测；不通回退主域 path |


## 5.4 数据模型

ER 图、表清单、ID 映射与协作新增关系见 **[03-data-model.md](03-data-model.md)**（ARC42 §5.4）。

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

- 阶段枚举以 proposal §6.3 为准；**用户停止/取消**通过 `tickets.outcome=stopped` 与请求状态记录，不新增阶段名（停止后进入终态 `done` + `outcome=stopped`，见 ADR-0014）；Issue 另有看板状态，由领域服务按关联 Ticket 汇总（ADR-0011）。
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
  failed --> cancelled: 重试会创建新 job（旧 job 保留失败态）
  queued --> cancelled: owner 取消 / 项目关闭
  running --> cancelled: 取消信号
  succeeded --> [*]
  cancelled --> [*]
```

- 上传的处理任务与 AIGC 生成共用 `asset_jobs`；上传通常很快（校验/缩略图），AIGC 视频可能长时运行。
- 任务幂等键 `(asset_id, job_kind, attempt)`；重复投递不得创建两个 `assets`；失败写 `error` 并可给出重试次数。
- 失败/取消的占位节点留在画布，可由 owner 重试或删除；不把失败伪装成 ready。

### 5.5.5 消息（Message）

```mermaid
stateDiagram-v2
  [*] --> queued: 用户发送（事务写入 queue_order）
  queued --> processing: Worker 持会话锁处理
  queued --> cancelled: 用户删除/停止（仅 queued 可取消）
  processing --> completed: Bot 回复 / 无待办完成
  processing --> failed: 运行错误 / 超时重试耗尽
  processing --> cancelled: STOP 请求
  completed --> [*]
  failed --> [*]
  cancelled --> [*]
```

- `queue_order` 会话内唯一递增；同一会话同一时间只有一个 Ticket 处于 `working`；运行中追问在下一个安全轮次边界注入，不并发双写。
- 只有 `queued` 消息允许 PATCH/DELETE；Bot/系统回复消息通常创建即 `completed`，例外是 Milo 流式回复（先 `processing` + 空 `content`，经 `message.delta` 增量更新，最终 `completed` 或 `failed`）。停止时 `processing` 消息转 `cancelled`、未处理的 `queued` 默认取消（参数 `cancel_queued=false` 保留）。
- 附件 `message_attachments` 只允许同项目 `ready` 且未归档的资产；详情见 ADR-0014。

### 5.5.6 版本（Version）

```mermaid
stateDiagram-v2
  [*] --> draft: Nova 写入草稿 / 修复轮
  draft --> verified: 构建 + 页面验证 + Pip 通过
  draft --> failed: 构建/验证失败或修复耗尽
  draft --> draft: STOP 后保留草稿（不推进 current）
  verified --> [*]: 不可变；恢复生成新版本（source=restore）
  failed --> [*]
```

- 只有 `verified` 可成为 `conversations.current_version_id`、项目 `head_version_id`（默认分支）或 `published_version_id`。
- `versions.parent_version_id` 记录父版本；`restored_from_version_id` 记录恢复目标；`branch` 为逻辑标签而非真实 git 分支（ADR-0015）。
- `draft`/`failed` 不影响已发布版本；停止产生 draft 保留供查看，默认下一轮仍以当前 verified 为基线。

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
| 契约生成 | 前端类型来自 FastAPI OpenAPI；卡片/SSE/消息/队列 schema 共享；当前冻结契约见 [`docs/api/`](../api/README.md) | 手写重复 TS 类型、差异字段名 |
| 消息队列与锁 | 同一会话由 Worker 以 advisory lock 串行；消息先落库再入队；停止信号可中断 run 但保留 draft | 并发 run 同时写同一版本；用浏览器本地状态判定消息已处理（ADR-0014） |
| 版本与发布指针 | 只有 domain service 改 `head_version_id` / `current_version_id` / `published_version_id`；恢复新建版本；发布切指针且要求 verified | Worker 或前端直接修改 `published_version_id`；恢复覆盖旧版本（ADR-0015） |
| 首访与默认 Provider | API bootstrap 只创建 owner 默认工作区；模型解析只在 `agent_runtime/models.py`；system default 缺失时 readiness 失败 | 前端在 localStorage 伪造 owner/project；各模块自行 fallback 模型（ADR-0016） |
