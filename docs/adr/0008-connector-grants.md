# ADR-0008: 连接器归 owner 账号，按 Agent 授权；Scout 保留为调研 Bot

## Status

Accepted — 2026-12-28。取代此前“Scout 是 Connector Agent / 由 Scout 拥有连接器”的设计；**Scout 作为调研 Agent 保留**，只移除它作为 Connector Bot 的专属身份与连接器特权。

## Context

- 早期方案把连接器能力绑定在 Scout 这个 Bot 上：Scout 持有 Composio MCP 白名单与工具权限，其他 Bot 想用连接器必须经过 Scout/转述。
- 负责人指出：**每个 Bot 都应该能配置自己的连接器能力**；连接器不是某个 Bot 的身份属性，而是资源与授权。
- 负责人确认：**连接器 = owner 级账号 + 每个 Agent 授权**；**Scout 仍是调研 Bot，要保留；之前要移除的是“连接器身份的 Scout”，不是调研 Bot**。
- 现有数据模型只有 `connector_accounts` 连接状态缓存，没有“哪个 Agent 被允许用哪个账号的哪些工具”的关系；需要补上并保证默认拒绝。

## Decision

### 1. 资源与授权分离

| 层 | 对象 | 归属 | 说明 |
|---|---|---|---|
| 账号 | `connector_accounts` | Owner（匿名 owner token） | 一次 OAuth/Composio 连接，多个项目/Agent 可引用；不存明文 token（Composio 持有） |
| Agent 定义 | `agent_definitions` | Owner / 项目 | 系统模板克隆到项目；每个 Agent 有自己的 instructions/model/tools/skills/triggers |
| 授权 | `agent_tool_grants` | 项目 Agent | 把某账号的某些工具授予某个 Agent；默认拒绝 |

`connector_accounts` 建议字段：

```sql
connector_accounts (
  id uuid pk,
  owner_token_hash text not null,
  toolkit text not null,             -- gmail / googlecalendar / slack / notion ...
  external_account_id text null,     -- Composio 侧账号/entity id
  display_name text not null,
  status text not null,              -- pending / connected / expired / error
  scopes jsonb not null default '[]',
  metadata jsonb not null default '{}',
  created_at timestamptz,
  updated_at timestamptz
)
```

`agent_definitions` 的系统模板（P0：**Milo / Nova / Pip / Scout**）为只读种子；创建项目时克隆为项目级 Agent 实例（`project_id` 非空、`is_template=false`），用于项目级模型覆盖、记忆与连接器授权。用户自定义 Agent（P1）使用同一张表与同一授权规则。

`agent_tool_grants` 建议字段：

```sql
agent_tool_grants (
  id uuid pk,
  agent_definition_id uuid fk -> agent_definitions.id,
  connector_account_id uuid fk -> connector_accounts.id,
  toolkit text not null,
  tools jsonb not null,              -- 允许的工具名列表；空 = 不授权
  write_policy text not null default 'approval', -- approval | deny
  enabled bool not null default true,
  created_at timestamptz,
  updated_at timestamptz,
  unique (agent_definition_id, connector_account_id, toolkit)
)
```

### 2. 运行时构造与默认拒绝

- Agent run 启动时，`agent_runtime` 查询该 Agent 的 `agent_tool_grants`（enabled）并关联 owner 的 `connector_accounts`；**无 grant 就不构造任何连接器 `MCPTools`**。
- 多账号/多 toolkit 时按账号分别构造 `MCPTools`（或等价的工具集合），`header_provider` 注入对应账号的 session headers；只传 `include_tools` 中列出的工具；每次 run 结束 `close()`。
- 连接器配置只在 owner 工作台可见；已发布应用/匿名访客不能使用；owner 之外不可授权。
- **读工具**可在 grant 内自动执行（受 policy 约束）；**写工具**必须走 Agno `requires_confirmation` → `approval` 卡 → HITL 暂停/恢复；`write_policy` 默认 `approval`，`deny` 完全禁止；不允许“总是允许”绕过单次审批之外的范围（如开启 always-allow，规则必须写入 `policies.rules` 且有界、可撤销）。
- 审计：`tool_calls` 增加 `agent_definition_id`、`connector_account_id`、`tool_name`、`decision(allow/deny/approval)`、`approved_by`、`run_id`、`ticket_id`；不存完整敏感参数/结果。
- 连接失败/授权过期 → 明确错误卡/`system_problem`，不静默降级为无工具运行；开发期 mock MCP 与真实连接器走相同工具协议与授权检查。
- **不新增专用 Connector Bot**：系统模板为 **Milo / Nova / Pip / Scout** 四人；任何 Agent（含 Scout 与未来用户自定义 Agent）在授权后都可以使用连接器工具；**Scout 默认没有连接器 grant，也不拥有任何连接器特权**。

### 3. Scout 的定位

- **Scout 是调研 Bot**：负责资料检索、事实核对、参考整理、为 Milo/Nova/Pip 提供外部信息摘要；由 Milo 按需调度。
- Scout 与连接器解耦：它不是 Connector Bot；调研可以来自 Web/文档/项目记忆等工具；若任务需要 Gmail/Calendar/Slack 等信息，必须由 owner 在 Scout 的项目级 Agent 上显式授予对应只读工具，或者由已有 grant 的 Agent 取回数据后经领域事件转交。
- `tools_whitelist` 与 `agent_tool_grants` 仍按每个 Agent 独立配置；Scout 没有被其他 Agent 更高的默认权限。

### 4. 工作台交互

- **连接器页**：owner 级账号列表（Gmail / Google Calendar / Slack / Notion…）、状态、测试连接、OAuth 授权入口、工具调用审计。
- **团队 → Bot 配置**：每个 Bot 有「工具 / 连接器」tab；选择 owner 已连接账号 + 允许的工具（默认空）；写工具显示“需审批”。没有 grant 时显示“未授权连接器”。
- Agent 若需要新账号：只能创建 `connector_auth` 卡片请 owner 完成 OAuth；**不能自行授权或读取凭据**。OAuth 完成只创建账号，授权仍由 owner 在 Agent 配置中勾选。
- **Eval**：`connector-6` 保留为连接器能力评测集，运行对象是“持有 grant 的 Agent / 测试 harness”，指标为工具选对率、调用成功率、未批准写入 = 0、越权/非白名单工具 = 0。测试必须覆盖“无 grant 时工具不可见/不可调用”；不再有“Scout 连接器”专属评分卡；若需要评测 Scout 的调研质量，另建独立的调研评测集。

## Consequences

**更容易**

- 连接器不再是某个人格的专属能力；Milo/Nova/Pip/Scout 或用户自定义 Agent 都可通过授权获得连接器能力。
- 权限模型直接对应“owner 账号 + agent grant”，审计可以回答“哪个 Agent 用哪个账号调了什么工具”。
- Agent 定义与连接器账号解耦；一个账号可被多个项目 Agent 复用，OAuth 不必重复授权。
- 连接器身份与 Scout 解耦后，既保留了调研 Bot，又让系统模板、名册、Eval、前端与测试少一条专属连接器路径。

**更难 / 需承担**

- 新增 `agent_tool_grants` 表、配置 UI、运行时解析、越权/未授权测试；需要把旧的 Scout 连接器配置迁移到 owner 账号/授权模型。
- 必须把“授权账号”与“授权工具”分开管理，UI 与权限边界更复杂；owner 需要为每个 Agent 显式授权。
- 每个 Agent 可能挂多个 MCP 连接，`MCPTools` 生命周期/错误隔离/超时需要按账号处理；持久化与日志不能泄露 session headers。
- 系统模板克隆为项目级 Agent 会增加行数与初始化逻辑（项目创建时创建 4 个 Agent），需要保持模板升级/重置策略清晰；Scout 作为第四个模板会增加一点 P0 范围，但保留调研能力是产品要求。

**T0 验证**

1. 创建项目自动克隆 Milo/Nova/Pip/Scout 四个项目 Agent；模板仍只读。
2. 无 grant 的 Agent `MCPTools` 构造为空，尝试调用连接器工具被拒；有 grant 的 Agent 只看到白名单工具；Scout 默认无连接器 grant。
3. 给不同 Agent 授予同一 owner 账号的不同工具，工具列表与调用严格按 grant 隔离。
4. 写工具触发 `requires_confirmation` → approval 卡 → 拒绝不执行 / 允许后继续；审计字段完整。
5. OAuth（mock/真实）只更新 owner 的 `connector_accounts`，不会自动授权任何 Agent。
6. `connector-6` 以有 grant 的测试 Agent 运行，未批准写入 = 0、越权/非白名单 = 0。

**参考**：`docs/proposal.md` 6.4 / 6.7；ADR-0002（Agno MCPTools 边界）；Composio Session MCP 文档 <https://docs.composio.dev/docs/sessions-via-mcp>。

## 实现状态补充（2026-12-28 W7 核对）

- `connector_accounts.status` 实际枚举为 `connected/pending/error/disconnected`（非建议草稿中的 `expired`）；含 `is_mock` 标记；mock 账号的 `mcp_url`/`session_token` 不返回 API。
- `agent_tool_grants` 实际结构：`kind(connector|media)`；connector 行使用 `connector_account_id`，media 行使用 `provider_config_id`；`tools` JSON 数组、`write_policy(approval|deny)`、`enabled`、`revision++`；接口为 `GET/PUT /api/agents/{aid}/tool-grants`（默认拒绝）。
- 连接器通道由 `CONNECTOR_PROVIDER=mock|composio` 选择；mock OAuth 经 `GET /api/connectors/oauth/mock-authorize` 302 到回调；Composio 缺 `COMPOSIO_API_KEY`/URL 模板时 connect 返回 503 `connector_unavailable`。
- 审计 `tool_calls` 实际字段含 `tool_name, tool_kind(read|write), ok, arguments_summary, result_summary, error_summary, run_id, project_id, ticket_id, assignment_id, agent_definition_id, connector_account_id, decision`（摘要脱敏截断，不存完整敏感参数）。
- `toolkits` 响应每项含 `available` 与 `is_mock`；`verify` 失败返回 `{ok:false, error:{code:"connector_auth_failed", message}}`（200）。

## W9-C 实现补充（2026-12-29）

- **真实 Composio 接入**：`CONNECTOR_PROVIDER=composio` + `COMPOSIO_API_KEY` 即可启用（`COMPOSIO_MCP_URL_TEMPLATE`/`COMPOSIO_OAUTH_URL_TEMPLATE` 废弃不再要求）；新增 `app/domain/composio_client.py`（标准库 `urllib`，base 可配 `COMPOSIO_API_BASE`，默认 `https://backend.composio.dev/api/v3.1`）。
- **连接流程**：owner 稳定 Composio user id `sa-<owner_token_hash[:24]>`；`resolve_auth_config` 查/建 managed auth config（进程内缓存）；`POST /connected_accounts/link` 返回真实 `redirect_url` 作为 202 `auth_url`；pending 账号 `is_mock=false`，metadata 记 `composio_user_id/composio_slug/auth_config_id/link_token/connected_account_id`。
- **回调**：`GET /api/connectors/oauth/callback` 新增 `connected_account_id` 与 `status` 参数；仅 `status=success` + `connected_account_id` 且 Composio 账号 `ACTIVE`、`toolkit.slug` 匹配时创建 Session MCP（必须传 `connected_accounts: {slug: [ca_id]}` 否则 MCP 找不到连接）并置 `connected`、`external_account_id=ca_...`、metadata `mcp_url/session_id`；失败/校验不过走 `_finish_oauth_failure`，不伪造 connected；Composio 上游失败统一 503 `connector_unavailable`（不泄漏 key）。
- **卡片「已完成」**：`POST /api/requests/{id}/respond`（`action=complete`）对 Composio 账号按 metadata / `GET /connected_accounts?user_ids=...&toolkit_slugs=...` 找最新 ACTIVE 账号再建 Session；找不到返回 422 `connector_account_not_connected`。
- **运行时 / 运维**：`build_mcp_tools_for_agent` 用 `metadata.mcp_url` + `x-api-key`（不再要求 URL 模板）；`verify_account` 做真实 MCP probe；`delete_account` best-effort 调 Composio `DELETE /connected_accounts/{id}`。部署：`configmap` 设 `CONNECTOR_PROVIDER: "composio"`，新增 Secret `composio-credentials`（仅挂 web/worker，不挂 sandbox），见 `docs/api/07` §9 与 `docs/implementation/deploy.md` §3.2。

