# ADR-0009: 内部 Agent 通信走领域事件，A2A 只作为跨边界接口

## Status

Accepted — 2026-12-28。作为 Super Atoms 的协议边界：内部 Agent 通信只走领域事件；Agno A2A 仅保留为跨边界可选接口，P0 不启用。

## Context

- 当前架构是**单一 Python 服务**（FastAPI Web + 同镜像 Procrastinate Worker）+ 单一 PostgreSQL；Milo / Nova / Pip / Scout 是同一进程池中按需实例化的 Agno Agent run，不是独立部署的 Agent 服务。
- 产品层已有明确的持久化协作机制：`inbox_events` → `decisions` → `tickets` / `assignments` → `requests` / `cards` → `versions` / `artifacts` / `assets` → `Eval 2.0`。这些对象承担多租户隔离（匿名 owner token）、工单状态机、人工审批、重放与审计；它们是产品真相。
- Agno 已有 **A2A（Agent2Agent）** 能力（2026-12-28 核对官方文档与 v3.2 发布说明）：
  - AgentOS 可通过 `a2a_interface=True` 发布已注册的本地 Agent / Team / Workflow；也可用 `A2A(agents=[...])` 选择性发布；
  - 每个组件提供 Agent Card（`/a2a/agents/{id}/.well-known/agent-card.json`）与 JSON-RPC 端点；Agno 提供 `A2AClient`、`RemoteAgent(protocol="a2a")`；
  - 支持 A2A v1.0（`a2a-sdk 1.x`），兼容 v0.3；任务记录存入数据库，暂停等待输入时状态为 `INPUT_REQUIRED`，可由任意副本继续；
  - 官方博客明确限制：不提供 push notifications / extended Agent Card；进程崩溃会让运行中的任务停在 `working`，不会自动恢复。
- A2A 是开放标准，用于**跨框架 / 跨服务 / 跨组织的 Agent 互操作**；它不替代产品内部的任务状态机，也不是单服务内 Agent 协作的必需条件。

## Decision

### 1. 内部 Agent 协作不经过 A2A

Milo / Nova / Pip / Scout 之间的协作继续走**领域事件与工单**：

| 交互 | 载体 | 原因 |
|---|---|---|
| 用户消息 → 准入 | `inbox_events` → Milo `decisions` | 已有 Fast Path、policy、去重与审计 |
| 分派 / 回传 | `tickets`、`assignments`、`ticket_events` | 持久、可重试、可回放；跨进程/重启一致 |
| 审批 / 提问 | `requests` ↔ `cards` ↔ 审批流，内部映射 Agno HITL `continue_run` | 产品卡片协议与匿名 owner 身份是唯一契约 |
| 调研 / 构建 / 验收 | 各自 Agent run 写领域结果（`research_note` / 文件变更 / `eval_report`） | 结果进入版本、资产与 Eval，而不是 A2A 消息 |
| 外部副作用 | `tool_calls`、`outbox`、`assets` | 审计、审批与重放已经有统一路径 |

**不在内部使用 A2A 的理由：**

- 同一服务、同一 PostgreSQL、同一 Worker：A2A 会额外引入 HTTP 跳转、Agent Card 发现、鉴权与 task/context ID，却不提供额外的持久性。
- 会形成两套任务状态：`tickets/assignments` 与 A2A Task；身份、暂停/恢复、重试和审计需要双重映射，容易出现分叉。
- 我们的产品对象（版本、构建、资产、Eval、卡片、匿名 owner）不是 A2A 标准对象；A2A 的 Task/Message/Artifact 无法直接替代它们。
- A2A 的崩溃恢复限制明确（运行任务停在 `working`，不会自动恢复）；我们的 Worker/Ticket/Watchdog 已经负责恢复，不应再依赖 A2A 生命周期。

### 2. Agno A2A 的定位：跨边界接口，不是内部消息总线

保留 A2A 作为**可选的外部接口**，按需启用，不进入 P0 默认部署：

| 场景 | 使用方式 | 阶段 |
|---|---|---|
| 外部 Agent/客户端调用 Super Atoms 的某个 Agent | AgentOS 显式挂载 `A2A(agents=[...])`（不要用全量 `a2a_interface=True` 暴露所有 Agent/Team/Workflow），只暴露明确列出的 Agent；开启授权 scope；匿名 owner token 不直接作为 A2A 凭据 | P1/P2 |
| 用户自定义 Agent 接入外部 A2A Agent | 用 `A2AClient` 或 `RemoteAgent(protocol="a2a")` 适配；先支持本地定义 Agent，远程 A2A Agent 作为后续扩展 | P2 |
| 将来把 Agent 执行拆成独立服务 | A2A 或 AgentOS API 作为服务边界；届时再评估 | P2 |
| 内部 Milo / Nova / Pip / Scout 通信 | **不经过 A2A**；继续走领域事件/工单/Worker | P0 及以后 |

### 3. 若启用 A2A，必须是显式适配层

- **默认关闭**：P0 不设置 `a2a_interface=True`；不自动发布所有本地 Agent/Team/Workflow；A2A 路由只在单独开关开启时注册。
- **显式白名单**：只有 `/a2a/agents/{id}`（或明确的 team/workflow）且列在允许列表中的组件可暴露；不暴露 `RemoteAgent` 的内部配置、工具或密钥。
- **身份与授权**：使用 AgentOS 授权 scope / bearer token；把调用者映射到 owner/project 身份，禁止匿名公共 A2A 端点直接操作私有项目；遵守 `user isolation`。
- **任务映射**：A2A task/context 只作为外部调用协议；`adapter` 将其映射到我们的 `tickets/assignments/requests`，产品状态仍以领域表为准。A2A 的 `INPUT_REQUIRED` 只能映射到外部调用方的输入需求，内部审批仍走产品卡片。
- **不依赖 A2A 恢复**：A2A 任务不会自动从崩溃恢复；我们的 Worker/Watchdog 必须保留为恢复机制。
- **观测**：A2A 调用写入 `a2a_calls` / 审计日志（调用者、组件 id、task/context id、状态、延迟、错误），不记录敏感正文。

## Consequences

**更容易**

- 内部 Agent 协作保持单一真相、可重放、可审计；不需要维护第二套 Task 状态和 HTTP 鉴权。
- 单一 Python 服务的部署/调试更简单；不因 A2A 引入额外网络面与攻击面。
- 外部互操作有清晰插入点：以后要对外发布能力或接第三方 A2A Agent 时，不需要重写内部状态机。

**更难 / 需承担**

- 目前不能对外宣称“平台 Agent 可直接 A2A 互联”；若产品需要演示 A2A 互操作，需要增加显式适配层与授权配置。
- 若未来拆分 Agent 服务，需要补 A2A/AgentOS 客户端、服务发现、超时与重试，并重新验证 HITL 跨边界。
- A2A 上游能力仍在演进（v1.0、sdk 版本、授权、任务恢复限制）；pin Agno 版本并在 T0/升级时验证。

**T0 / 升级验证**

1. 默认部署中 A2A 路由不存在；`a2a_interface` 未开启；内部 Agent run 不产生 A2A Task。
2. 开启显式 `A2A(agents=[milo])` 后，卡片/端点只暴露指定 Agent；未授权调用返回拒绝；`A2AClient` 能发现 Agent Card 并完成一次无副作用调用。
3. 外部调用映射到 owner/project 身份；用户隔离测试通过。
4. 崩溃/重启后，A2A Task 不承担恢复责任；领域 `tickets` / Worker 仍能恢复；A2A 任务状态不覆盖领域状态。

**参考**：

- Agno A2A 文档：<https://docs.agno.com/agent-os/interfaces/a2a/introduction>
- Agno A2A Client 文档：<https://docs.agno.com/agent-os/client/a2a-client>
- Agno RemoteAgent（A2A 协议）：<https://docs.agno.com/agent-os/remote-execution/remote-agent>
- Agno 博客：<https://www.agno.com/blog/serve-agno-agents-over-a2a-v1-0-with-tasks-stored-in-your-database>
- A2A Protocol 官方文档：<https://a2a-protocol.org/latest/topics/what-is-a2a/>、<https://a2a-protocol.org/latest/topics/key-concepts/>
