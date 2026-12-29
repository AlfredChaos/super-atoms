# ADR-0018: Milo 先澄清后开工 + 人机验收状态机

## Status

Accepted — 2026-12-29（决策；**实现状态见文末补充**：Issue 状态汇总与人工验收入口已在 `main` 落地；Milo 的 `clarify` outcome 已随 W9-A（`9cc8b56`）合入 `main`，含迁移 `0007_milo_clarify_outcome`）。

## Context

- W9-A 之前 Milo triage（`prompts.MiloDecision`）只有四种 outcome：`accept / ignore / stop / would_accept`。当 owner 显式请求做应用但信息明显不足（例如只说“做一个好看的页面”，没说做什么、给谁用、核心交互是什么）时，triage 只能在“接单硬做”与“ignore 闲聊回复”之间二选一：接单会产生一次浪费额度的生成，ignore 又会让 owner 觉得请求被吞掉。
- 产品要求“**先澄清再开工**”：信息不足时 Milo 应该先问清楚（一条具体、有边界的问题或一组选项），**不接单、不建 Issue、不建 Ticket**；owner 补充后作为新的显式消息再走一次 triage。
- 同时，Issue 生命周期需要一条明确的人工验收闸门：Agent 交付后进入 `in_review`，只有 owner 确认才算 `done`；失败/取消/停止不自动推进；依赖完成后才派发下游。领域已实现投影与 UI 按钮，但：（a）Milo 的低风险写工具 `update_issue` 未在代码层禁止写 `done`（只有提示词约束）；（b）`clarify` 已随 W9-A（`9cc8b56`）合入，但 `triage-20` 尚无 clarify 标答。
- 需要一份 ADR 固定语义，避免“clarify 是否等于 ignore”“验收能否被 Agent 自动完成”这类口径漂移。

## Decision

### 1. Milo Decision 增加 `clarify`

| outcome | 语义 | 是否创建 Ticket / Issue | 对消息的处理 | 对 owner 的表现 |
|---|---|---|---|---|
| `accept` | 明确交付请求，接单 | 是（Ticket；显式 chat/home 尚无 Issue 则建 Issue 并关联） | `processing` → 交付完成 | 决定卡 + 后续版本/预览卡 |
| `ignore` | 闲聊、反馈、问题、Milo 可直接用工具处理 | 否 | `completed`（Milo 对话轮回复/工具调用） | 决定卡 + Milo 回复 |
| `stop` | 停止/取消当前工作 | 否 | `cancelled` | 决定卡 + 简短确认 |
| `would_accept` | 仅 `observe` 模式的推断事件 | 否 | `completed` | 决定卡标记“观察中” |
| **`clarify`** | **信息不足，先问清楚再开工** | **否**（不建 Issue/Ticket） | `completed`（Milo 对话轮给出澄清问题/选项） | 决定卡标记“需要澄清” + Milo 提问消息（可选 suggestion chips） |

落地要点（W9-A `9cc8b56` 已合入）：

1. `MiloOutcome` 增加 `"clarify"`（已合入）；`MiloDecision` 通过有界 `reply`（≤4000 字符）承载 1–3 个澄清问题（提示词要求，不一次问十个；无独立 `questions` 字段）。
2. `build_milo_decision_prompt` 已增加 clarify 定义与边界：只用于**显式交付请求但缺少必要信息**；闲聊/问题仍走 `ignore`；`observe` 模式不得用 clarify 绕过“非阻塞”（需遵循现有 observe 非阻塞规则）；不得把“还没确认是否要做”当 clarify。`build_milo_chat_instructions` 同步加入澄清例外（可向用户提问、先不开工/不建 Issue/工单）。
3. `finalize_decision`（已合入）：`clarify` 不建 Ticket、不建 Issue、不推进 `inbox_events` 为 failed；写 decision + 决定卡；消息 `completed`；显式消息进入 Milo 对话轮给出自然语言问题（沿用现有显式消息流式回复路径；流式失败回退 `DEFAULT_CLARIFY_REPLY`），不进入 Nova/Pip。
4. 需要澄清的追问仍是新的显式消息 → 再次经过 Fast Path + triage（若此时已足够，则 `accept`）；不做“挂起等待回答”的跨消息状态机（避免与 HITL `requests` 重复；如果未来要“结构化问答卡”，复用 `requests/cards` 而不是新状态）。
5. Eval：`triage-20` **尚未**新增 clarify 标答样本（当前 mock eval 仍 exit 0）；门禁与真实 LLM 阈值仍待校准。后续补 clarify 标答并同步 mock 规则，不得把 mock 指标当真实模型验证。
6. 文档：`docs/api/12-errors-enums-schemas.md` 的 Decision outcome 枚举、`docs/engineering/lifecycle-state-machines.md`、`docs/architecture/03/04` 与前端类型已随 W9-A 合入同步；后续改动保持同步。

### 2. Issue 状态机与人工验收闸门

```mermaid
stateDiagram-v2
  [*] --> todo: 创建（owner API / Milo create_issue）
  todo --> in_progress: 活跃 Ticket（queued/working/awaiting_answer/awaiting_review）
  in_progress --> in_review: 关联 Ticket done + outcome=delivered
  in_review --> done: owner 验收（PATCH status=done）
  in_review --> todo: owner 改回 / 重新派发条件满足
  in_progress --> todo: owner 改回（stopped/failed 不自动推进）
  todo --> todo: 依赖未完成（blocked 派生）/ 项目暂停
  done --> [*]
```

| 规则 | 约定 |
|---|---|
| 领域投影 | 活跃 Ticket → `in_progress`；无活跃且存在 `done + delivered` Ticket → `in_review`；`stopped/failed` 不自动推进；已是 `done` 不回头覆盖（`sync_issue_status_for_ticket`） |
| 人工验收 | 只有 owner 的显式操作（Issue 抽屉「验收通过」/ `PATCH /api/issues/{id}` 的 `status=done`）把 Issue 标 `done` 并写 `completed_at`；这是**唯一**从 `in_review → done` 的路径 |
| **Milo 不得自动写 done** | **已实现（W10-FIX-C）**：Milo 的低风险写工具 `update_issue` 在工具层拒绝 `status=done`，返回 `validation_error`（提示 owner 到 Issue 抽屉或 `PATCH /api/issues/{id}` 验收），Issue 保持不变；owner API 仍可直接写 `done`。不引入 LLM 判断“是否明确指示”，先做硬拒绝，后置可加上下文显式确认。测试：`tests/regressions/test_w10_known_gaps.py::test_milo_update_issue_cannot_mark_issue_done`、`tests/test_w6_4_milo_tools.py`、`tests/test_w2_01_issues_api.py` |
| 失败/停止 | Ticket `failed` 或 `done+stopped` 不改 Issue 状态；由 owner 决定重试或改回 `todo`；系统只写 `system_problem` 卡 |
| 依赖与派发 | 仅 `assignee_type=agent`、`status=todo`、无未完成依赖、无活跃 Ticket、项目未暂停时派发（`maybe_dispatch_issue`）；Issue 变 `done` 后 `notify_dependents_ready` 写 `source=dependency` 事件，下游 Fast Path 确定性建 Ticket |
| 停止/失败不伪装 | 停止的 Ticket `stage=done + outcome=stopped`，不会产生 `delivered`，因此不会把 Issue 推入 `in_review` |

### 3. 人类确认闸门（汇总）

| 闸门 | 机制 | 状态 |
|---|---|---|
| 需求澄清 | Milo `clarify`（不接单） | 已合入（`9cc8b56`）：MiloOutcome/迁移 0007/提示词/对话轮；clarify 不建 Ticket/Issue、消息 `completed`；遗留：`triage-20` 无 clarify 标答 |
| 写工具审批 | `requests/cards` + `requires_confirmation_tools` + 幂等回答 | 已实现（mock 路径；真实 Composio 只读冒烟通过，写工具端到端未验证） |
| OAuth 授权 | `connector_auth` 卡 + 回调 | mock 完整；真实 Composio 已实现（`fc27a49`）：connect link → 回调校验 ACTIVE → Session MCP，真实 API 冒烟通过；浏览器 OAuth 同意往返未实测 |
| Issue 验收 | `in_review → done` 仅 owner | 已实现（补 Milo 工具禁写 done） |
| 发布上线 | owner 显式 `POST /publish`（verified 校验、slug 锁定） | 已实现 |

## Consequences

**更容易**

- 信息不足的请求不再浪费一次生成，也不会被 ignore 吞掉；owner 得到明确的补充问题。
- Issue 的“交付”与“验收”分离：Agent 只能把工作推进到待验收，最终确认权在人手里；依赖链的推进规则单一。
- clarify 不引入新状态机：不建 Ticket/Issue，只是 decision 的一种 outcome；与 HITL `requests` 职责清晰（澄清是对话，暂停恢复是结构化请求）。

**更难 / 需承担**

- 多一个 outcome 意味着：triage 提示词、Eval 标答、前端文案、API 枚举、文档、mock 规则六处同步；遗漏会漂移。
- clarify 的“问什么”由模型决定，可能问得过多/过少；需要提示词约束（1–3 个具体问题）与 Eval 样本，且真实 LLM 下未校准。
- 硬拒绝 Milo `update_issue(status=done)` 会减少“一句话验收”的便利，但这是验收闸门的代价；如未来要允许，必须经 owner 明确确认（例如卡片/两次确认）而不是隐式放权。

**验证（W9-A `9cc8b56` 已合入，部分已有测试；剩余项待补）**

1. 显式消息“做一个页面”（信息不足）→ triage 返回 `clarify`：无 Issue、无 Ticket、无 Nova run；decision 卡显示“需要澄清”；Milo 回复含具体问题。
2. 同一消息补充关键信息后 → 下一次 triage `accept` → 建 Ticket/Issue。
3. `observe` 模式下推断事件不得用 clarify 绕过非阻塞；`ignore` 与 `clarify` 的边界样本进 `triage-20`。
4. Issue 关联 Ticket `done + delivered` → `in_review`；owner PATCH `done` 才变 `done`；`stopped/failed` 不推进。
5. Milo `update_issue(status=done)` 被拒；API `PATCH` 由 owner 调用仍可 `done`。
6. 依赖 Issue `done` → 下游 `todo` 且已分配 Agent 的 Issue 写 `source=dependency` 事件并建 Ticket；未完成依赖不派发。

**参考**：ADR-0011（Issue/Ticket 分工）、ADR-0014（队列/停止）、[`../engineering/lifecycle-state-machines.md`](../engineering/lifecycle-state-machines.md)、[`../engineering/super-agent-architecture.md`](../engineering/super-agent-architecture.md)、[`../engineering/README.md`](../engineering/README.md)、`app/domain/issues.py`、`app/domain/inbox.py`、`app/agent_runtime/prompts.py`、`app/agent_runtime/milo_tools.py`。

## 实现状态补充（2026-12-29 W9-D 复核 `main@fc27a49`；W9-A `9cc8b56` 已合入）

- **已实现**：Issue 状态投影（活跃 Ticket → `in_progress`；`done+delivered` → `in_review`）；`done` 仅由 owner PATCH/抽屉验收写入；停止/失败不推进；依赖就绪 `source=dependency` 派发；Milo `create_issue`/`add_issue_dependency` 走同一领域服务并自动派发。
- **已实现（clarify，W9-A `9cc8b56`）**：`prompts.MiloOutcome` 含 `clarify`；`decisions.outcome` 的 CHECK 约束 `ck_decisions_outcome_valid` 含 `clarify`（迁移 `0007_milo_clarify_outcome`）；`build_milo_decision_prompt`/`build_milo_chat_instructions` 已更新；clarify 不建 Ticket/Issue、消息 `completed`、Milo 对话轮提问；有 `tests/test_w9_clarify_issue_lifecycle.py` 覆盖。
- **已实现（验收闸门，W10-FIX-C）**：`milo_tools.update_issue(status="done")` 在工具层返回 `validation_error` 且不修改 Issue；owner `PATCH /api/issues/{id}` 仍可写 `done`；补 `tests/regressions/test_w10_known_gaps.py::test_milo_update_issue_cannot_mark_issue_done` 与工具/API 测试。
- **未实现 / 缺口**：`triage-20` 无 clarify 标答（mock eval 仍 exit 0）；`awaiting_review` 阶段在主链未使用（人工验收通过 Issue 与发布承担）。
