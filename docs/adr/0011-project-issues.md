# ADR-0011: 项目与 Issues 用自建领域模型；Ticket 保留为通用执行订单

## Status

Accepted — 2026-12-28。修订初版“`issues` 取代 `tickets`”的过度简化：两者是不同层级，不是替代关系；架构与 API 按本 ADR 落地（运行闭环见 [ADR-0015](0015-version-preview-publish.md) 与 API 文档）。

## Context

- 原型 v03 参考 Linear：左侧项目列表，项目详情页有默认项目、Issue 看板、依赖 DAG、Issue 抽屉。
- Issue 字段包括：状态（待办/进行中/待验收/已完成）、优先级、负责人（Bot 或 owner）、标签、工作量 pt、分支、依赖、描述、验收清单；项目有状态、优先级、负责人、标签与 Issue 进度。
- 但**不是所有触发都来自 Issue**：
  - 定时任务到点、Webhook、连接器事件、用户聊天、Issue 创建/分配/依赖就绪、审批回答、失败重试、Watchdog 巡检等都可能触发 Agent；
  - 这些事件需要被执行、审计、暂停/恢复，本身不一定属于项目看板上的 Issue；例如“每天 8:30 上线巡检”的定时事件需要成为 Ticket，即使它没有对应的 Issue。
- 旧架构已有 `tickets`（工单/执行单）与 `assignments`（一次执行尝试）；原型新增的是用户可见的项目工作项 `issues`。需要明确两者边界，避免把“任意事件的执行单”和“项目工作项”混成一个对象。
- 需要决定：用开源 issue tracker 替代，还是用开源组件 + 自建领域模型。

## Decision

### 1. 两个对象：Issue 与 Ticket 分工

| 对象 | 回答的问题 | 生命周期 | 是否出现在项目看板 |
|---|---|---|---|
| **Issue**（`issues`） | 项目要交付什么？谁负责、依赖什么、验收标准是什么？ | 长期工作项；待办→进行中→待验收→已完成 | 是（项目级） |
| **Ticket**（`tickets`） | 这次事件要执行什么工作？由哪个 Agent、什么 mandate、何时执行？ | 一次执行订单；queued→working→needs_human→done/failed | 否（除非关联某个 Issue） |
| **Assignment**（`assignments`） | 这次 Ticket 的第几次尝试？实际 run/session 是什么？ | 一次 attempt；失败可重试 | 否 |

- **Issue 不等于 Ticket**：Issue 是项目工作项；**Ticket 是任意触发事件的通用执行单**，可以关联 0 或 1 个主 Issue，也可以完全没有 Issue。
- **Ticket 不“包含” Issue**：关系是引用而不是所有权：
  - 一个 Issue 可以有多个 Ticket（如 Nova 实现、Pip 验收、修复、Scout 调研）；
  - 一个 Ticket 可以有 `issue_id`（可空）作为主执行目标；
  - 一个 Ticket 可以创建多个 Issue：`issues.source_ticket_id`（如 Milo 在定时/聊天 Ticket 中拆出多个项目 Issue）。
  - 不建“Ticket 拥有 Issue”的父子容器模型；Issue 的看板/依赖/验收语义独立于 Ticket。
- **执行产物引用 Ticket**：`assignments.ticket_id`、`requests.ticket_id`、`versions.ticket_id`、`assets.ticket_id`、`tool_calls.ticket_id` **保留**；不再改为 `issue_id`。需要按 Issue 查询时，经 `tickets.issue_id` join，或只读投影；不要为了看板查询复制第二份执行状态。

### 2. 触发器与工作项的关系

| 触发器 | 入口 | 生成 Ticket？ | 是否生成/关联 Issue？ |
|---|---|---|---|
| 用户聊天 | `inbox_events(source=chat)` → Milo 决策 | 是（`source_type=chat`） | 若产生项目交付则创建 Issue 并作为主目标；纯答复可不建 |
| 定时 Routine | 到点写 Inbox → Milo | 是（`source_type=schedule`） | **不强制**；如“上线巡检”可直接执行并出报告/卡片；发现问题再创建 Issue |
| Webhook / 连接器事件 | Inbox → Milo | 是（`source_type=webhook/connector`） | 可选；需要落地为项目工作时创建 |
| Issue 创建 / 分配 / 依赖就绪 / 评论 | 领域事件 → Milo/Worker | 是（`source_type=issue/dependency`） | **必须关联该 Issue**；依赖未满足则阻塞 |
| 审批 / 提问回答 | `requests` 回答 | **不新建**；继续同一 Ticket 的暂停 run | 关联原 Ticket 的 Issue（若有） |
| 失败重试 / Watchdog | Worker / 定时扫描 | 新 attempt 或新 Ticket（`source_type=watchdog`） | 可选；修复任务关联原 Issue |
| 手动“立即运行” | UI / API | 是（`source_type=manual`） | 可选 |

### 3. 数据模型

- `issues`（项目工作项）：
  `id, project_id, number, key, title, description, acceptance_checklist jsonb, status(todo/in_progress/in_review/done), priority(P0-P3 或 urgent/high/medium/low), assignee_type(agent/owner/none), assignee_agent_id nullable, assignee_owner_token_hash nullable, labels jsonb, estimate int, branch text nullable, source_ticket_id nullable, created_at, updated_at, completed_at`
- `issue_dependencies(issue_id, depends_on_issue_id)`：有向边；写入时拒绝环；依赖未完成时 Issue 被阻塞（派生）。
- `tickets`（通用执行订单，保留原表并扩展）：
  `id, project_id, issue_id nullable, kind, source_type, source_id, decision_id nullable, mandate jsonb, stage, outcome, priority, thread_key, conversation_id nullable, created_at, closed_at`
  - `stage` 沿用原工单状态机（queued/working/awaiting_answer/awaiting_review/blocked/failed/done/cancelled）；
  - `source_type/source_id` 记录触发来源（schedule/webhook/chat/issue/dependency/approval/watchdog/manual）；
  - `issue_id` 是主执行目标（可空）；`source_ticket_id` 记录由哪个 Ticket 创建了 Issue。
- **状态不混淆**：
  - `tickets.stage` 是执行真相；`assignments.status` 是 attempt 状态；`requests`/Agno run 记录 HITL 暂停态。
  - `issues.status` 是看板/产品状态，由领域服务根据关联 Ticket 的变化和 owner 操作维护（或等价只读投影）；它是 Issue 层的汇总，不是第二份执行阶段。
  - `blocked` / `waiting` 这类状态由依赖未完成、open requests、assignments 派生展示，不写死在 Issue 状态列里。
- **项目默认值**：
  - `projects` 新增 `key`（如 `SY`、`CS`，用于 `SY-98`）与 `is_default`；owner 初始化/首次访问时创建一个默认项目；首页输入默认路由到默认项目；无项目可用的项目工作才需要创建 Issue。
  - 新建项目生成 `未命名项目 N`；可重命名、切换默认；默认项目不可删除直到转移默认标记。
- **分支**：
  - 原型中的 `branch` / Git 树先作为**逻辑分支/版本谱系**（字符串标签 + `versions.parent_version_id`），不引入真实 git 服务、worktree、merge/conflict；真实 git 深集成列为 P2。
- **会话级团队**：
  - `conversation_agents(conversation_id, agent_definition_id)`；Milo 始终包含且不可移除；未加入的 Agent 在该会话中不可被调度；不复制项目级 Agent 定义。
- **定时默认执行者**：`schedules` 不提供“选择 Agent”字段；到点写 Inbox，由 Milo 接手决定是否创建 Ticket、是否创建 Issue、调度哪些 Agent。

### 4. 复用组件而非重写全部 UI

| 能力 | 采用 | 说明 |
|---|---|---|
| 看板拖拽 | `@dnd-kit`（MIT） | React 可访问拖拽；Issue 卡片列间移动 |
| 依赖 DAG 布局 | `@dagrejs/dagre`（MIT） + 现有 `@xyflow/react` | 分层布局与渲染；无需再引图编辑库 |
| 抽屉 / 表格 / 标签 / 选择器 | shadcn/ui | 已有设计系统；不引入完整 tracker UI |
| Issue 图标/文件图标 | `lucide-react` | 已有依赖 |
| 状态/优先级徽标 | 自建轻量组件 | 避免引入整套 design 库 |

**不引入**：Plane、Huly、Kaneo、OpenProject、Taiga、Vikunja、Linear API、GitHub Issues 作为核心存储；若要 P1 外部同步，只做单向 connector，不反向作为真相源。原因：独立认证/项目/数据库/额外服务与许可成本，且无法原生表达“Milo 决策 → Ticket → Agent run → 构建/验收 → 版本/发布 → 卡片审批”，需双向同步。Plane 约 6.4 万星、AGPL-3.0，自托管最低 4GB/推荐 8GB；Huly 约 8GB 最低、EPL-2.0（截至 2026-12-28 的公开信息，详见评审讨论）。

## Consequences

**更容易**

- 定时/Webhook/聊天等非 Issue 事件有合法的执行载体（Ticket），不会被迫伪造 Issue；项目看板只显示真正的项目工作项。
- Ticket 的执行、HITL、重试、审计仍与 `assignments`/`requests`/`versions`/`assets` 保持一致；Issue 只是精炼的工作项层。
- 24 小时内不用自建第二个认证/项目/数据库系统；不会引入 AGPL 服务。
- 组件复用减少看板、DAG 与抽屉的前端样板；可沿用已有 @xyflow/react 生态。

**更难 / 需承担**

- 两个领域对象 + 关联（`ticket.issue_id`、`issue.source_ticket_id`）与状态汇总规则必须写清；如果领域服务不统一维护，Issue 看板会与 Ticket 进度漂移。
- 需要明确 Ticket 的主 Issue 规则：没有 Issue 的 Ticket（定时/Webhook/聊天答复）不出现在项目看板，而出现在运行/审计/通知视图；用户需要理解两个入口。
- 依赖图需做环检测与重排；看板拖拽/Issue 抽屉/筛选/分页等仍是我们的代码。
- 逻辑分支不是真 Git；用户可能误解为真实分支，需要在 UI/文档写明（“轻量分支/版本谱系”）。
- 默认项目、项目 key 唯一性、Issue number 并发分配（`SELECT ... FOR UPDATE` 或序列）要处理。
- 会话级团队与默认 Milo 定时需要额外权限/调度测试，防止某会话意外调度未加入的 Agent。

**T0 验证**

1. 定时任务触发：Inbox → Milo → Ticket（issue_id=null）→ Agent run → 报告/卡片；不强制创建 Issue。
2. Issue 工作流：Issue 创建/分配 → 执行 Ticket（issue_id 关联）→ 多次 assignment → 验收 Ticket → Issue 状态汇总正确。
3. 定时 Ticket 拆出多个 Issue（`issues.source_ticket_id`）并分别生成执行 Ticket；看板/DAG 与运行审计可互相追溯。
4. `projects.key` 唯一；Issue `number` 在项目内并发安全；默认项目创建与首页路由。
5. `@dnd-kit` + `@dagrejs/dagre` 在现有 Vite React 19 下可用；DAG 20 节点内性能可接受。

**参考**：原型 v03 `prototype/CONCEPT.md`（项目/Issues/依赖图/Issue 抽屉）；现有 `tickets` 模型见 `docs/proposal.md` §6.2/§6.3；组件许可与选型见 ADR-0005。

## 实现状态补充（2026-12-28 W7 核对）

- `issues.priority` 实际枚举为 `low/medium/high`（非 P0–P3 / urgent）；`assignee_type ∈ {agent, owner, none}`；`description ≤20,000`、`labels ≤20×32`、`estimate 0–1000`、`acceptance_checklist ≤50 项`；`branch` 正则 `^[a-z0-9][a-z0-9._/-]{0,63}$`。
- `tickets.stage` 实际枚举为 `queued/working/awaiting_answer/awaiting_review/blocked/failed/done`（无 `cancelled`；停止 = `done` + `outcome=stopped`）；`outcome ∈ {delivered, stopped, failed, null}`。
- Issue 自动派发：创建/分配且依赖完成且未暂停 → `inbox_events(source=issue)`；PATCH 改派 / 删除最后一条未完成依赖 / 依赖变 `done` → 对应 `source=issue|dependency`；手动 `POST /api/issues/{id}/dispatch` 写 `source=manual` 并支持 `Idempotency-Key`；Fast Path 不经 Milo LLM 直接建 Ticket。
- 本版无项目删除接口、无 Issue 删除/评论接口；默认项目通过 `POST /api/projects/{id}/set-default` 切换。
- 实现中的 Issue 状态投影：活跃 Ticket → `in_progress`；Ticket `done + delivered` → `in_review`；仅 owner PATCH 或领域验收写 `done`；`stopped/failed` 不自动推进。
