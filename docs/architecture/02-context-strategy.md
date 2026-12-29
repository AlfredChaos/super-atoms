# 3. 上下文与范围

> **对应 ARC42 §3**；上游依据：`docs/proposal.md` v1.0 §1–§6、ADR-0002–0020、API [`docs/api/`](../api/README.md)。

## 3.1 C4 Level 1 系统上下文

![Super Atoms 系统上下文 C4 L1](assets/c4-l1-system-context.svg)

*读图：Super Atoms 是单一软件系统；Owner 通过工作台使用它，应用访客访问已发布子域；模型推理、AIGC 素材与连接器工具分别依赖外部 LLM / AIGC Provider 与 Composio。*

| 上下文元素 | 类型 | 关系与数据 | 约束 |
|---|---|---|---|
| Owner（匿名主理人） | 外部角色 | 首次打开 bootstrap 获得匿名 owner；发消息、审批/回答卡片、配置 Agent/连接器/定时器、上传或生成素材；接收卡片、预览、版本、发布 | 无注册；`sa_owner` Cookie HttpOnly/host-only；首访自动创建默认项目与内置技能；系统默认 Provider 使其打开即可用 |
| 应用访客 | 外部角色 | 访问 `<slug>.example.com` 的已发布应用；读写应用数据 | 不可使用连接器、定时器、owner 设置、素材管理 |
| LLM 供应商 | 外部系统 | Worker 内的 Agno 模型调用：Agno 原生 provider 类 / `OpenAILike`；由 Provider Registry 解析 | provider 由配置决定；密钥经 Secret 引用；真实配置验收阶段补 |
| AIGC Provider | 外部系统 | Worker 的 `asset_jobs` 生成图片/视频；由 media provider adapter 调用 | 开发期 mock；真实厂商验收/后续接入；费用与限额占位 |
| Composio | 外部系统 | Session MCP：工具发现与调用、OAuth 代理 | 只对 owner 生效；按 Agent grant 授权；写工具必须审批；开发期 mock MCP 同协议替代 |
| 外部应用（Gmail / Calendar / Slack） | 外部系统 | 经 Composio OAuth 连接与调用 | 不直连用户私有凭证；不保存完整 token 明文 |
| 已发布应用 / 预览子域 | 系统边界内 | 独立 origin，按 Host 提供 dist 与 `atomsdb` API | 单级子域；无 owner cookie；CSP `connect-src 'self'` |
| 本地资产存储（P0）/ 对象存储（P1） | 基础设施 | P0 保存图片/视频等媒体资产（本地目录/共享 PVC）；Postgres 只存元数据与引用；P1 再接 S3-compatible | 仅 Web/Worker 内网访问；不暴露桶；生命周期与版本引用受控（ADR-0010） |

## 3.2 外部接口

| 接口 | 方向 | 协议 / 形式 | 认证与治理 | 主要数据 |
|---|---|---|---|---|
| Owner ↔ Web 工作台 | 双向 | HTTPS REST + SSE；`/api/session/bootstrap` 下发 Cookie | `sa_owner` Cookie（HttpOnly/Secure/SameSite=Lax/host-only）+ Origin 校验；CORS/CSP 限制 | 会话、消息/队列/停止、卡片、版本/恢复、发布、画布/资产、配置；文档见 [`docs/api/`](../api/README.md) |
| 应用访客 → 已发布应用 / 预览 | 单向为主 | HTTPS `<slug>` / `pv-*`；`window.atomsdb` | 无 owner 权限；匿名 `client_id`；CSP；预览可轮换/关闭 | 静态 dist；同源 `/api/apps/{namespace}/state`（`namespace` 为 slug 或 `pv-<slug>`） |
| Webhook / 事件源 → Web | 入站 | HTTPS POST（`application/json`，body ≤64KB） | 端点 HMAC-SHA256 签名（`X-Super-Atoms-Timestamp` + `X-Super-Atoms-Signature`，时间差 >300s 拒绝 401）+ `X-Idempotency-Key`/`dedupe_key`；不可信输入按数据隔离 | 事件文本与 payload |
| Worker → LLM 供应商 | 出站 | HTTPS（Agno 模型适配器；Provider Registry） | API key 放 Secret；服务端调用；按 Agent 选 provider_config + model | prompt、messages、structured output、token 用量 |
| Worker → AIGC Provider | 出站 | HTTPS（media adapter；开发期 mock） | API key 放 Secret；异步 job；审批策略 | prompt、生成参数、图片/视频 |
| Web/Worker → 本地资产存储（P0）/ 对象存储（P1） | 内部 | `AssetStore` 适配（本地目录/PVC，P1 S3-compatible） | 服务内网；bucket 私有；按项目前缀/目录隔离 | 媒体文件、缩略图/首帧 |
| Worker → Composio | 出站 | MCP over streamable HTTP（Agno MCPTools） | owner 级 session + 按 Agent grants；工具白名单；写前审批 | 工具列表、参数、结果 |
| Ingress → Web Service | 入站 | HTTPS / TLS（通配证书） | Host 分流；TLS 终止 | 请求与 SSE 连接 |
| Web/Worker → PostgreSQL | 内部 | TCP / SQLAlchemy + psycopg | 仅服务内网；最小权限账号（T0 细化） | 领域表、Agno 运行表、任务表、应用数据 |
| Worker → builder-sandbox | 内部 | HTTP/JSON（stateless） | 集群内 NetworkPolicy；无 DB、无密钥、无外网 | 文件树、限制 → dist、构建日志、页面验证报告 |

## 3.3 系统范围

| 范围 | 包含 | 不包含 / 后置 |
|---|---|---|
| **P0（本轮必须交付）** | 匿名 Owner bootstrap（Cookie + 默认项目 + 内置技能 + 系统默认 Provider）；项目/Issue 看板与依赖 DAG；会话消息队列/停止/附件；系统模板 **Milo / Nova / Pip / Scout**；多文件 Vite 应用生成；构建、页面验证、修复、版本谱系/恢复；预览/分享/发布/更新线上/下线；`atomsdb` 持久化；Inbox、定时任务、Webhook、记忆 4 文件、策略 observe/auto（限额仅占位）；卡片与 HITL；Composio Session MCP 接口（开发期 mock）；**World Canvas + 资产节点 + 上传 + 本地/PVC 资产存储 + 派生边/分组/视口**；**AIGC mock adapter/asset_jobs**；**Provider Registry（Agno 原生 + OpenAILike）**；**owner 连接器账号 + 每 Agent 授权（grant）**；Eval 2.0 骨架 + `triage-20` / `judge-12`；K8s 部署；原型 v03/v04 对齐（见附录 A） | 登录/注册、团队、计费、自定义域名、真实配额执行、真实 AIGC 厂商账号 |
| **P1（时间允许）** | 用户自定义 Agent 最小形态（创建/克隆、instructions/头像/模型/工具白名单/触发、owner 隔离）；真实 AIGC provider；交互冒烟与截图对比；文件树 diff；`build-5` / `concierge-8` / `connector-6` 全量；画布增强；记忆编辑 UI；Bot 群聊 | 任意 npm 依赖、任意 shell、每 build microVM、Webhook 入站之外的通道 |
| **P2（文档写明，不做）** | — | 用户自定义 Agent 任意代码执行；每 build 独立 microVM/gVisor；团队/登录/计费；Stripe/Supabase 等第三方集成；多模态高级编辑/视频后期；独立 LLM Watchdog |

## 3.4 C4 视图约定

| C4 层级 | 内容 | 对应文档 | 图形形式 |
|---|---|---|---|
| L1 系统上下文 | 系统、Owner/访客、外部系统（LLM / AIGC / Composio / 资产存储） | 本节 3.1 | 静态 SVG |
| L2 容器视图 | Browser、Web、Worker、PostgreSQL、builder-sandbox、资产存储（P0 本地，P1 对象存储） | §5.1 | 静态 SVG |
| L3 组件视图 | 后端模块、Agent Runtime、前端工作区/画布/文件、沙箱接口 | §5.2 | Mermaid + 表 |
| 动态 / 部署 | 主链路、HITL、连接器/grant、资产与 AIGC、Eval、K8s 拓扑 | §6、§7 | Mermaid + 静态 SVG |

# 4. 解决方案策略

## 4.1 技术选型总览

| 层 | 选择 | 主要理由 | 对应支柱 |
|---|---|---|---|
| 前端 | React 19 + Vite SPA；shadcn/ui + AI Elements；@xyflow/react；open-bot-avatar；TanStack Query + Zustand + Zod；eventsource-parser；CodeMirror 6 + `@codemirror/merge`；`@dnd-kit` / `@dagrejs/dagre`（Issues） | 开源复用成熟 UI；画布/头像/聊天/文件组件不必自研；OpenAPI 生成类型（ADR-0011、ADR-0013） | Build / Team |
| 控制面 | FastAPI + sse-starlette；匿名 owner Cookie；Host 路由 | 单服务、异步 SSE、低运维；Host 路由服务工作台/预览/发布 | Build / Alive |
| Agent 执行 | Agno 3.3.6（SDK + AgentOS 机制）：Agent/Workflow、Skills、MCPTools、hooks/guardrails、HITL | loop / 工具 / 暂停恢复是核心能力；不自证 runtime 边界 | Team / Trust / Connect |
| 模型供应商 | **Provider Registry**：`provider_configs` + Agno 原生类 / `OpenAILike` | 不再为每个供应商写分支；每 Agent 可覆盖模型；密钥不落明文 | Team / Trust |
| 任务队列 | Procrastinate（Postgres only） | 不加 Redis/中间件；支持重试/锁/周期任务；单一任务入口 | Alive |
| 数据 | PostgreSQL + SQLAlchemy 2 / Alembic；领域表 + `agno_*` + 队列表；`app_state`；P0 本地/PVC 资产存储（P1 对象存储）；技能文本快照入 DB（ADR-0010/0012 Accepted） | 事务与隔离简单；领域真相与执行真相同库不同表；大文件不塞 JSONB | Build / Trust |
| 构建 / 验证 | stateless `builder-sandbox`：Node + 官方 Vite starter + Playwright/Chromium | 沙箱执行不可信生成代码；无 DB/密钥/外网；页面验证可审计 | Build / Trust |
| 画布与资产 | World Canvas（@xyflow/react）；`assets` / `asset_jobs` / `canvas_items` / `version_assets`；`AssetStore` 抽象 | 一张画布承载关系与素材；资产可进入版本/发布；AIGC 只是工具能力 | Build / Team |
| 模型与连接器 | Provider Registry + owner `connector_accounts` + `agent_tool_grants` + Composio Session MCP / mock | 供应商可扩展；连接器不属于某个 Bot；默认拒绝、写前审批 | Team / Connect |
| 观测与评测 | Agno sessions/runs/traces + `llm_calls` / `tool_calls` / `eval_runs`；Eval 2.0 自建 runner（mock 与真实 Provider 两种模式）+ 指标/报告 | P0 不引 Langfuse / promptfoo；证据字段与度量自建 | Trust |

## 4.2 核心设计策略

| 策略 | 做法 | 为什么 | 代价 / 边界 |
|---|---|---|---|
| **单一 Python 服务 + 同镜像双进程** | FastAPI Web 与 Procrastinate Worker 共用代码库/镜像，部署为两个 Deployment | 无跨服务 HITL/事务一致性成本；仍可按进程独立扩缩/独立故障域 | 放弃 Go 吞吐与资产；Worker 不提供公网 HTTP |
| **领域真相 vs 执行真相** | 业务表存产品状态；Agno `agno_*` 表存 run/session/trace；两边只通过 `run_id` / `session_id` / `requirement_id` 关联 | 不让通用框架的任务模型绑死产品卡片/版本/Eval；但执行机制交给框架 | 需要维护双表一致性与映射；HITL 跨重启验证是 T0 必过项 |
| **Agent 是定义、run 是按需实例** | `agent_definitions` 存系统模板 + 项目级 Agent（Milo/Nova/Pip/Scout）；共享运行池按 `(agent_id, revision, model_config)` 缓存；每次 attempt = 一次 run | “always-on”= 定义/记忆/触发器在库，事件来才唤醒；不常驻进程 | 多租户隔离必须靠命名空间/工具授权/连接器 session + 越权测试 |
| **Provider Registry，而非供应商分支** | `provider_configs` 保存 adapter/base_url/api_key_ref/capabilities；Agent 的 `model_config` 只引用 `provider_config_id + model` | 新增 OpenAI-compatible 供应商通常只配一行；避免为每个渠道写 if/Literal；不引 Pi/LiteLLM | 供应商能力差异需声明与测试连接；无原生适配的私有协议需薄适配器 |
| **连接器是资源，不是 Bot** | owner 连接账号一次，项目 Agent 通过 `agent_tool_grants` 获得具体工具；默认拒绝；写工具审批 | 每个 Bot 可独立配置连接器；审计能回答“哪个 Agent 用哪个账号调了什么”；Scout 也按同一规则无特殊路径 | 授权 UI/运行时解析复杂；多账号 MCPTools 生命周期与错误隔离需处理 |
| **内部 Agent 通信用领域事件，A2A 留作跨边界**（ADR-0009） | 同服务、同库、同 Worker 下，Milo/Nova/Pip/Scout 通过 `inbox_events / tickets / assignments / cards` 协作；不启用 `a2a_interface=True` | 单一任务状态机；不增加 HTTP/鉴权复杂度；保留未来对外 A2A 接口 | 暂不支持外部 A2A 直连；如未来需要，用显式 `A2A(...)` 白名单 + 授权适配 |
| **一张 World Canvas，资产是节点** | 版本/预览/卡片/Bot/信号 + 资产节点同画布；`assets` 存对象/元数据，`canvas_items` 存摆放；`version_assets` 钉住版本引用；P0 本地/PVC 存储 | 避免两张画布的心智分裂；素材可被 Nova 复用、进入构建/发布；AIGC 扩展不需改画布 | 新增资产存储、上传校验、异步 job、引用计数/归档；媒体性能与安全需处理（ADR-0010） |
| **Issue 是项目工作项，Ticket 是通用执行单** | `issues`：项目 key + 编号 + 依赖 DAG + 看板；`tickets`：任意触发事件的执行订单（`issue_id` 可空）；`assignments` 为 Ticket attempt；复用 dnd-kit + dagre + @xyflow/react | Issue 与 Ticket 分工清晰；定时/Webhook 等非 Issue 事件也有合法执行载体；不引入第二套 tracker/认证/数据库 | 需维护 Issue 状态汇总（Ticket/owner 操作 → 看板）与两个入口；逻辑分支非真 git（ADR-0011） |
| **技能链接市场 + Agno 渐进加载** | 市场只存 GitHub 链接；安装时快照技能子目录入 DB；Agent 绑定；run 级 materializer + `LocalSkills` | 不镜像大仓库；按 owner/Agent 隔离；复用 Agno 渐进披露 | GitHub 抓取/限流、DB 体积、远程脚本安全、清理（ADR-0012 Accepted） |
| **工作区三栏：聊天 / 项目 / 文件** | 左全局导航；中聊天会话；右 `概要/预览/画布/文件`；无独立时间线 tab；画布内不聊天、不放代码 | 聊天、关系、代码各有清楚边界；文件与画布同级便于审计 | 需要保证节点/卡片可跳转到文件/预览；响应式布局需降级 |
| **Worker 驱动长时执行与 HITL** | Web 只做 API/SSE/写库/入队；Worker 执行 Agent run、continue_run、构建编排、Eval、Outbox、Watchdog | 避免 Web 请求被长时模型调用拖住；执行路径单一、可重试 | Web 与 Worker 之间没有同步 RPC；靠任务表与领域状态衔接 |
| **Stateless 沙箱 + 隔离子域** | Worker 内部 HTTP 调用 builder-sandbox；生成应用只运行在 `<slug>` / `pv-*` 子域 | 用户生成代码不可信：沙箱无 DB/密钥/外网；应用 origin 与工作台 origin 隔离 | 需要构建/验证接口契约、超时/大小限制、子域 TLS 验证；回退路径写入文档 |
| **开源优先、领域自建** | 用 shadcn/ui、AI Elements、@xyflow/react、open-bot-avatar、Agno、Procrastinate、Playwright；不引第二套 Agent / 不引 CompanyOS | 减少样板与验证风险；领域差异化保留 | 依赖面变大，需要锁版本与许可证登记（ADR-0005） |
| **会话消息队列与停止语义** | 消息先入 `messages(queued)` 再写 Inbox；会话级 advisory lock 串行；运行中追问直通活跃 Ticket；停止保留 draft；附件复用资产 | 不丢消息、不并发双写、停止不写坏版本 | 队列上限/锁粒度/异步停止状态需 T0 验证（ADR-0014） |
| **版本谱系与恢复、Preview/Share/Publish 分离** | `versions.status/branch`、会话 current 与项目 head；恢复新建版本；Share 复制预览链接，Publish 切稳定短域 | 历史不可变、回滚可审计、分享不误上线 | 无真实 git；slug 首次发布后 P0 不可改（ADR-0015） |
| **首访 bootstrap + 系统默认 Provider** | HttpOnly Cookie + 默认项目/内置技能；`provider_configs.scope=system` 环境变量 seed；解析顺序 owner→system | 无痕评审打开即用，不依赖 localStorage/自带 key | 共享 key 消耗与无配额风险（ADR-0016 / §11） |

## 4.3 控制面 / 执行面 / 数据面

```mermaid
flowchart TB
  subgraph CP["控制面 · FastAPI Web 进程"]
    API["REST API<br/>SSE / Webhook"]
    HOST["Host 路由<br/>dashboard / pv-* / slug"]
    AUTH["sa_owner Cookie<br/>输入校验 / 去重 / Origin"]
  end

  subgraph EX["执行面 · Worker 进程（Procrastinate）"]
    TASK["任务：process_inbox / run_ticket_attempt / resume_requirement / cancel_ticket<br/>build_version / asset_job / auto_name / run_eval / retry_card_action<br/>schedule_scan / watchdog_tick / dispatch_outbox / look_around"]
    AGENTS["Agno Agent runs<br/>Milo / Nova / Pip / Scout"]
    HITL["HITL 暂停 / 恢复<br/>continue_run"]
    GRANTS["per-agent connector grants<br/>MCPTools 白名单"]
    ASSETJOB["asset_jobs<br/>AIGC / 缩略图 / 资产处理"]
  end

  subgraph SBN["构建 / 验证面"]
    BOX["builder-sandbox<br/>stateless HTTP · 无 DB · 无外网"]
  end

  subgraph DATA["数据面"]
    PG[("PostgreSQL<br/>领域表 + agno_* + 队列")]
    ART["artifacts / app_state"]
    OBJ[("本地/PVC 资产存储（P0）<br/>对象存储（P1）<br/>assets 媒体文件")]
  end

  API --> PG
  AUTH --> PG
  API -->|入队| PG
  HOST --> PG
  PG -->|领取任务| TASK
  TASK --> AGENTS
  TASK --> ASSETJOB
  AGENTS --> HITL
  AGENTS --> GRANTS
  AGENTS -->|内部 HTTP| BOX
  BOX -->|dist + 验证报告| AGENTS
  AGENTS --> PG
  TASK --> PG
  ASSETJOB --> OBJ
  PG --> ART
  PG --> OBJ
```

*读图：Web 进程不执行长时 Agent run；Worker 从 Postgres 领取 Procrastinate 任务；Agent 的工具/模型在 Worker 内执行；构建与页面验证离开业务进程进入沙箱；P0 媒体资产存本地目录/共享 PVC（P1 对象存储），元数据存 PostgreSQL。*

## 4.4 边界与接口原则

| 边界 | 允许 | 禁止 | 验证方式 |
|---|---|---|---|
| Web ↔ Worker | 通过 Postgres 领域表 + Procrastinate 任务表交换状态 | Web 直接调用 `agent_runtime` 执行长 run；Worker 暴露公网 HTTP | 代码依赖规则；T0 集成测试 |
| `domain` ↔ `agent_runtime` | `domain` 只调用 `agent_runtime` 门面（dispatch / continue / cancel / events） | `domain` 直接 import Agno 或写 `agno_*` 表；`agent_runtime` 写领域业务表 | import 检查 / 代码评审；表归属见 §5.4 |
| Worker ↔ builder-sandbox | 仅内部 HTTP；worker 写 `builds` / `artifacts` | 沙箱连接数据库、读取密钥、访问外网、访问业务 API | NetworkPolicy；T0 实际网络测试 |
| 工作台 ↔ 应用子域 | 各自独立 origin；应用域只访问自身 `/api/apps/:slug/state` | 应用域读取 dashboard cookie/localStorage；共享 `.example.com` cookie | CSP/cookie 设置；子域隔离测试 |
| Owner ↔ 访客 | Owner 可用连接器/定时器/设置/资产；访客只访问发布页面 | 访客触发 owner 连接器、定时任务或素材管理 | 权限守卫 + 越权测试 |
| Agent 定义 ↔ 用户数据 | 按 `(owner_token_hash, project_id, agent_id, session_id)` 命名空间 | `namespace="global"` 等共享记忆；跨项目读取 run/session | 越权测试；命名空间检查 |
| Agent ↔ 连接器 | Agent 只能看到 `agent_tool_grants` 中列出的工具与对应 owner 账号 | Agent 自授权、读取凭据、使用未授权账号/工具 | `connector-6`；无 grant 不可见/不可调用的测试 |
| 画布 ↔ 资产 | 画布节点引用 `assets`；`version_assets` 钉住版本引用 | 画布删除节点导致资产本体/已发布版本失效；资产二进制入 Postgres/JSONB | 删除/归档测试；发布后关闭画布仍可访问 |

## 4.5 成功场景（架构验收口径）

| 场景 | 通过条件 | 验证层级 |
|---|---|---|
| 生成并发布待办应用 | 新项目/默认项目 → 发一句需求（含运行中追问队列）→ Nova 写文件 → 构建通过 → Pip 验证 → 版本卡 → 预览可交互 → 发布 `<slug>` → 刷新后数据仍在（atomsdb） | 浏览器主链路 + 构建/数据库 |
| 无痕首访 | 新浏览器 bootstrap → 默认项目 + 内置技能就绪，未配置任何 Provider 也能生成/预览/发布；不依赖 localStorage 预置数据 | 首访验收（ADR-0016） |
| 消息队列与停止 | 运行中连发 2 条按序处理；STOP 后当前 run 停止、排队按参数取消、draft 保留、current/published 不变 | 并发/停止集成测试（ADR-0014） |
| 版本恢复与发布边界 | 生成 V1/V2 → 恢复 V1 生成 V3 → 线上仍保持 V2 → 发布 V3 后切到 V3；预览链接无 owner cookie 可访问 | 浏览器 + API 测试（ADR-0015） |
| Issue 触发执行 | 创建/分配 Issue → Inbox → Ticket → Agent run；依赖未完成时阻塞，完成后自动就绪；定时 Ticket（`issue_id=null`）不生成 Issue | 领域/集成测试（ADR-0011） |
| HITL 审批 | 写工具触发 `requires_confirmation` → 卡片出现 → 用户拒绝/允许 → run 继续或关闭；重启 worker 后仍可继续 | 服务集成测试 + 浏览器 |
| 连接器按 Agent 授权 | owner 连接一个账号 → 只授权 Milo 的只读工具 → Milo 可见/可调；Nova 无 grant 不可见；写工具需审批 | 权限/审计测试 |
| 内部 / 外部协议边界 | 内部协作只写领域表与领域事件；外部跨框架调用经 A2A 适配层 | 默认不开放 A2A 端点；两端协议与身份映射测试 |
| 资产进入发布 | 上传图片 / mock AIGC 生成 → 画布资产节点 → Nova 引用 → 构建 → 发布后删除画布节点仍可访问 | 浏览器 + 构建/本地或对象资产存储 |
| 事件常驻 | 创建 Routine → 到期写 Inbox → 目标满足时出审批卡/工单；owner 可暂停/删除 | 调度与 Inbox 测试 |
| 隔离 | A 的 Cookie 访问 B 的项目/卡片/run/asset 失败；发布页不能读 dashboard Cookie；越权/未批准写入为 0 | 安全测试 + 代码检查 |
| 评测门禁 | 修改 prompt/rubric 后跑 `triage-20` / `judge-12` 报告落库；失败阻断发布 | Eval runner + Eval 页 |
