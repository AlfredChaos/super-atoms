# 提示词分层、Skills 渐进加载与连接器接入

> **状态**：2026-12-29（W9-D #93）。以当前 `main` 代码为准：`app/agent_runtime/{prompts.py,factory.py,skills.py,materialize.py,mcp.py,milo_tools.py}`、`app/domain/{agents.py,skills.py,connectors.py,connector_catalog.py}`、`app/api/{agents.py,skills.py,connectors.py,tool_grants.py}`、`skills/builtin/`、`alembic/versions/*`。  
> **相关**：[上下文与记忆](context-and-memory.md)、[生命周期与状态机](lifecycle-state-machines.md)、[安全边界](identity-and-isolation.md)、[ADR-0008](../adr/0008-connector-grants.md)、[ADR-0012](../adr/0012-skills-marketplace.md)、[ADR-0002](../adr/0002-agno-adoption-boundary.md)。  
> **口径**：真实 Composio provider 已随 W9-C（`fc27a49`）合入：只需 `COMPOSIO_API_KEY`（+ 可选 `COMPOSIO_API_BASE`；`COMPOSIO_MCP_URL_TEMPLATE`/`COMPOSIO_OAUTH_URL_TEMPLATE` 已废弃），流程为 connect link → 回调校验 `ACTIVE` → Session MCP；真实 API 冒烟通过，**浏览器 OAuth 同意往返未实测**；mock 仅用于开发/测试。

## 0. 一句话结论

提示词 = **系统模板（角色/规则）→ 补充指令（项目可改）→ Soul（人设）→ 运行环境与工具白名单 → 任务（Ticket/Issue）→ 上下文（项目背景/历史/记忆）→ 输出 schema**；Skills 是**按 Agent 绑定、按运行物化的幂等快照**（正文渐进披露，`scripts/**` 永不物化且不可执行）；连接器是**owner 账号 + Agent 级 grant（默认拒绝）**，写工具审批；真实 Composio 已接入（connect link → Session MCP；浏览器 OAuth 同意往返未实测）。

---

## 1. 提示词分层

### 1.1 层次与拼装点

| 层 | 内容 | 拼装位置 | 可配置面 |
|---|---|---|---|
| ① 系统模板（角色 + 规则） | Milo/Nova/Pip/Scout 的角色、边界、工具使用、非阻塞规则；Pip 硬规则权威性；Nova 只能通过文件工具工作 | `prompts.py`（`build_milo_*` / `build_nova_instruction_prompt` / `build_pip_judge_prompt`）；`templates.py` 模板 `instructions` | 项目对 Agent 的 `instructions`（≤32,000 字符）可**补充**，不能突破工具白名单/安全边界（Milo：冲突时以后者为准） |
| ② Soul 人设 | `agent_definitions.soul`，以 `## 人设（Soul）` 追加 | `prompts.soul_section()`；Milo 对话指令（`build_milo_chat_instructions`）与 `factory.compose_instructions()` 均拼接——后者覆盖 Nova、Pip（`version_pipeline` 以 `{"key":"pip"}` 调 `runtime.start_run`）及所有经 factory 构建的 Agent；**结构化 triage 的 `build_milo_decision_prompt()` 不拼 Soul** | `/agents` 页 Soul 卡片可编辑（≤4,000 字符，迁移 `0005_agent_soul`）；非空才出现小节；修改 `revision++` 使缓存失效 |
| ③ 项目背景 | 项目 JSON（id/key/name/description/status/priority/tags 等），作为**不可信数据**，显式声明不是指令 | Milo triage 800 字符、Milo chat 2000、Nova 1200；Pip 无项目背景 | 项目描述（≤4000 字符）可在项目页/工具修改 |
| ④ 任务 | 当前事件（Milo）或 Ticket mandate（goal/acceptance/约束）；Issue 来源时取 Issue 标题/描述/验收清单 | `_build_milo_snapshot`、`_nova_task_text`、`version_pipeline` | Issue/Ticket 字段与指令（可经 API/UI/Milo 工具） |
| ⑤ 记忆 | 项目记忆 `notes` 的提示词槽位（`memory_notes[:8000]`） | `build_milo_decision_prompt` / `build_milo_chat_prompt` 参数；**当前 Worker 调用未传**（见 [context-and-memory](context-and-memory.md) §4） | `/settings/console` 记忆编辑；Milo `remember` 工具 |
| ⑥ 运行环境与工具边界 | 角色 + 允许工具白名单 + 禁止 shell/网络/越界路径 + 不泄露系统提示/密钥 | `factory.compose_instructions()` | Agent `tools_whitelist`、`agent_tool_grants`（连接器/AIGC）；Milo 对话固定白名单 24 工具 |
| ⑦ 结构化输出 schema | `MiloDecision` / `PipVerdict` / `NovaPlan` / `NovaResponse` / `ProjectNaming` | `prompts.py` + `parse_structured_output` | 代码定义；失败显式报错，不静默降级 |
| ⑧ HITL 与暂停约束 | 非阻塞规则：Milo 回复不等待确认，除非系统真正暂停；`requests` 是一次性回答；写工具需审批；拒绝/批准才继续 | `build_milo_chat_instructions` / `build_milo_chat_prompt`；`hitl.py` | 审批动作 `approve/deny/always_allow`；`always_allow` 写入 `policies.rules` |

### 1.2 各角色关键约束（代码事实）

| 角色 | 能做什么 | 明确不做 / 边界 |
|---|---|---|
| Milo | 结构化 triage（无工具）；显式对话轮可调 24 个系统工具：13 只读（项目/Issue/DAG/版本/概览/定时/会话/Agent/技能/连接器）+ 11 低风险写（create_project / create_issue / add_issue_dependency / update_project / update_issue / remove_issue_dependency / create_schedule / update_schedule / toggle_schedule / set_default_project / remember）+ 按 grant 的连接器只读/审批写 | 不写文件、不执行代码、不发布/下线、不删资源、不做 OAuth/Provider/密钥/Eval；**不暴露**高风险工具；`update_issue` 不可写 `status=done`（工具层返回 `validation_error`，须 owner 验收，见 [生命周期](lifecycle-state-machines.md) §4） |
| Nova | 文件工具 `file.list/read/write/delete` + `asset.use` + Skills；读构建/验证报告并修复（≤2 轮） | 不执行 shell、不 `npm build`、不发布、不直连 DB；只能写草稿树；依赖白名单固定（`SANDBOX_ALLOWED_DEPENDENCIES`） |
| Pip | 硬规则（代码）+ 页面验证报告 + LLM 逐项 judge（`pass/fail/uncertain` + 证据）；独立 verdict **不覆盖**硬规则失败 | 不编辑代码、不部署；输出经 schema 校验 |
| Scout | 调研/事实核对/参考整理 | 默认无连接器 grant；不是 Connector Bot；不拥有更高权限 |
| 用户自定义 Agent（P1） | 克隆模板或自建 instructions/soul/model/工具/技能/触发器 | P0 未开放（`features.custom_agents=false`）；不含任意代码/自定义工具 |

### 1.3 可配置面一览

| 配置 | 入口 / API | 约束 | 生效方式 |
|---|---|---|---|
| Agent instructions | `PATCH /api/agents/{aid}`（`instructions`） | 非空，≤32,000 字符 | `revision++` → factory 缓存失效（新 run 生效） |
| Soul | 同上（`soul`） | ≤4,000 字符；空则无 Soul 小节 | `revision++`；cache key 含 soul |
| 模型 / Provider | `model_config` 引用 `provider_config_id + model`；Provider 注册表（system/owner） | 解析顺序 Agent → owner 默认 → system 默认；缺失/能力不足报错，不静默换模型 | cache key 含 model_config |
| 工具白名单 | `tools_whitelist`；Milo 对话固定为 24 工具；Nova/Pip 固定文件/校验工具 | 高风险工具不在白名单 | cache key + `revision` |
| Skills | `PUT /api/agents/{aid}/skills` 绑定技能；最多 20 个 | 只能绑定同 owner 已安装技能 | `revision++`；cache key 含 `skills_hash`；run 级物化 |
| 连接器 / AIGC 授权 | `PUT /api/agents/{aid}/tool-grants` | connector 行绑定 owner 账号；tools 必须非空且为白名单工具；`write_policy ∈ approval/deny`；默认拒绝 | `revision++`；每 run 重新构造 `MCPTools` |
| 触发器 | Agent `triggers`（`inbox`, `decision` 等）；Milo 受 Inbox 驱动 | — | 当前为定义字段，事件入口由 Inbox 统一管理 |
| 会话级团队 | `conversation_agents`（Milo 必选） | 未加入的 Agent 不可调度 | 会话页/API |

---

## 2. Skills：内置 + 市场 + 渐进式加载

### 2.1 数据与安装

| 层 | 表 / 目录 | 说明 |
|---|---|---|
| 内置技能 | `skills/builtin/<slug>/SKILL.md`（如 `atomsdb-client`、`project-kickoff`、`project-brief`、`weekly-status`） | 启动/迁移时 `upsert_builtin_catalog` + `install_builtin_skills` 写入目录与 owner 快照 |
| 市场目录 | `skill_catalog`（`source_type ∈ official/community`，`slug` 唯一，GitHub repo/ref/path、license、摘要） | 种子固定到具体 commit（实现常量里注明上游路径）；只存链接与元数据 |
| Owner 已安装 | `owner_skills`（`(owner_token_hash, slug)` 唯一）、`skill_files`（路径 + 文本内容） | 安装时把技能目录快照进 DB；`MAX_SKILL_FILES = 100`、`MAX_SKILL_BYTES = 2MB`；超限 `413 skill_too_large`；GitHub 抓取失败 `502 skill_fetch_failed` |
| Agent 绑定 | `agent_skill_bindings`（Agent × owner_skill） | 每 Agent 最多 `MAX_AGENT_SKILLS = 20`；只能绑定同 owner 技能；绑定变更 `revision++` |

**GitHub 抓取**（`app/domain/skills.py`）：`GitHubSkillFetcher` 解析 `github.com/{owner}/{repo}`（可带 ref/path），用 GitHub API 解析 commit、抓取目录（SKILL.md + `references/` + `scripts/`），校验 frontmatter（name/description）、文件数/大小与路径安全；不镜像整个大仓库。**真实 GitHub 网络安装未在生产验证**（受网络/限流影响，见 [`../submission-checklist.md`](../submission-checklist.md)）；本地/mock 抓取路径有测试。

### 2.2 渐进式加载（Agno Skills + 运行级物化）

代码事实（`app/agent_runtime/materialize.py`、`skills.py`、`factory.py`）：

1. **绑定查询**：`load_agent_skill_snapshots(session, agent_definition_id, owner_token_hash)` 只取该 Agent 绑定且属于该 owner 的技能，载荷为 `{slug, name, description, files: {path: content}}`；计算 `skills_hash`（slug + 路径 + 文件 sha256，用于 Agent 缓存键）。
2. **运行级物化**：每次 run 由 `materialize_skills(snapshots)` 写入全新临时目录（`tempfile.mkdtemp(prefix="sa_skills_run_")`）：
   - 路径校验：拒绝绝对路径、`..`、隐藏段、反斜杠/NUL、符号链接/目录冲突；slug 必须单段；
   - **`scripts/**` 永不物化**（`_is_script_path` 直接跳过，模型既读不到也执行不了）；
   - 总量 ≤100 文件 / 2MB（超过抛 `SkillMaterializationError`），物化用的是快照而不是原始仓库；
   - run 结束后 `cleanup_skills(root)` 尽力删除。
3. **渐进披露**：`build_safe_skills(root)` = Agno `LocalSkills(root, validate=True)` + `SafeSkills` 子类；Agno 先载入 `SKILL.md` frontmatter 的 name/description（轻量索引），正文/参考文件在模型按需请求时通过技能工具读取（渐进式披露，不把所有技能正文一次性塞进系统提示）。
4. **脚本禁用（多层）**：`SafeSkills._get_skill_script(execute=True)` 直接返回 JSON 错误 `script execution disabled: skill scripts are omitted`；加上物化层已跳过 `scripts/**`；沙箱也不执行任何技能脚本。**技能脚本在 Super Atoms 中不可执行**。
5. **缓存**：`AgentFactory` 缓存键包含 `(agent_id, revision, model_config, tools, skills_hash, output_schema, ...)`；有 skills 物化目录或动态 MCPTools 时 `can_cache=False`（不复用带临时路径的 Agent 实例）。

> **边界**：Skills 是给模型的指令/参考（文本），不是代码执行通道；来自市场的技能文本仍被视为不可信内容，不能覆盖安全边界与工具白名单。

---

## 3. 连接器接入

### 3.1 权限模型（已实现）

| 对象 | 归属 / 粒度 | 表 / 字段 | 规则 |
|---|---|---|---|
| 连接器账号 | owner 级 | `connector_accounts`：`owner_token_hash`、`toolkit`、`external_account_id`、`display_name`、`status(connected/pending/error/disconnected)`、`scopes`、`metadata`、`is_mock` | 一个 Gmail/Calendar/Slack 账号可被多个项目 Agent 复用；OAuth 一次；不存明文 token（mock metadata 中的 `mcp_url/session_token` 也不返回 API） |
| 工具目录 | 代码白名单 | `app/domain/connector_catalog.py:TOOL_CATALOG` | 仅支持目录内 toolkit（gmail / google_calendar / slack）与工具；每工具带 `kind(read|write)`；未知工具 `connector_tool_unknown` |
| 授权 | 项目 Agent 级 | `agent_tool_grants`：`kind(connector|media)`、`connector_account_id` / `provider_config_id`、`toolkit`、`tools` JSON、`write_policy(approval|deny)`、`enabled` | **默认拒绝**；`tools` 必须非空显式列表（无通配符）；只有授权过的工具会进入 `MCPTools.include_tools` |
| AIGC 授权 | 项目 Agent 级 | 同上 `kind=media` + `provider_config_id` | 媒体 provider 由 Provider Registry（`kind=media`，mock 默认）解析 |

### 3.2 运行时构造（`app/agent_runtime/mcp.py`）

- `build_mcp_tools_for_agent`：读取 enabled 的 connector grants；**无 grant 返回 `[]`，连 MCP 依赖都不 import**。
- 校验：账号存在、`owner_token_hash` 匹配、toolkit 归一化匹配、`status=connected`、真实账号要求 `CONNECTOR_PROVIDER=composio` 且配置了 `COMPOSIO_API_KEY`（URL 模板已废弃；否则 `connector_unavailable`）；账号无 `mcp_url` → `connector_account_unavailable`。
- 构造 Agno `MCPTools(name=connector_{toolkit}_{account_id}, url, transport="streamable-http", include_tools=effective, requires_confirmation_tools=写工具, header_provider=..., timeout_seconds=15)`；每次 run 显式 `connect()` 并验证预期工具可见，`finally close()`。
- `write_policy=deny` 的写工具从 `effective` 剔除；若全被拒则跳过该 grant；写工具 `write_policy=approval` 通过 `requires_confirmation_tools` 进入 Agno HITL → `requests/cards` 审批 → `resume_requirement`。
- **`header_provider` 不在 DB 落密钥**：mock 账号发 `x-connector-account`、`x-mock-connector`、`x-mock-session`；真实账号在调用时从运行时配置读取 `COMPOSIO_API_KEY` 放 `x-api-key`（不写回 DB、不出现在 API 响应）；`extra_headers` 来自 metadata（仅测试/内部）。
- **审计**：`make_audit_hook` 记录 `tool_calls`（`tool_name, tool_kind(read|write), ok, arguments_summary, result_summary, error_summary, run_id, project_id, ticket_id, assignment_id, agent_definition_id, connector_account_id, decision`），摘要脱敏截断，不存完整敏感参数/结果。
- **工具名冲突**：同 run 多连接器/内置工具重名会报配置错误（`seen_tools` 检查），不静默覆盖。

### 3.3 授权、审批与错误路径

| 场景 | 行为 |
|---|---|
| owner 连接账号 | `/settings/connectors` 发起 OAuth → `requests(kind=oauth)` + `connector_auth` 卡；真实 Composio：`POST /connected_accounts/link` 返回 `redirect_url` 作为 `auth_url`（pending 账号 `is_mock=false`）→ 回调校验 `ACTIVE` 后建 Session MCP；mock 授权经 `GET /api/connectors/oauth/mock-authorize` 302 回调；回调只更新 `connector_accounts`，**不自动给任何 Agent 授权** |
| 给 Agent 授权 | 团队 → Agent 配置的「工具 / 连接器」：选账号 + 勾选工具 + 写策略（approval/deny）；`PUT /api/agents/{aid}/tool-grants` 校验账号归属与工具目录；`revision++` 并清缓存 |
| 无 grant | MCPTools 为空；Agent 看不到也调不到；Eval `connector-6` 设计指标含“无 grant 时工具不可见/不可调用” |
| 写工具审批 | Agno 暂停 → `approval` 卡（影响范围写在前）→ `POST /api/requests/{id}/respond` → 批准则执行、拒绝则不执行；`always_allow` 写 `policies.rules`（上限 100 条/32KB） |
| 账号删除 | 级联删除其 grants 并 `revision++` 受影响 Agent；返回 `affected_agent_ids` |
| 连接器探测 | `GET/POST /api/connectors/{aid}/verify`：mock 直接 ok；真实则 `probe_mcp_endpoint` 失败返回 `{ok:false, error:{code:"connector_auth_failed", message}}`（HTTP 200） |
| 配置缺失 | `CONNECTOR_PROVIDER=composio` 但缺 `COMPOSIO_API_KEY` → 连接/授权/运行时返回 `503 connector_unavailable`；**不伪造已接通** |

### 3.4 Mock provider 与真实 Composio（W9-C `fc27a49` 已合入）

| 项 | mock（开发/测试） | 真实 Composio（`fc27a49` 已实现） |
|---|---|---|
| 默认通道 | `CONNECTOR_PROVIDER=mock`：本地 mock MCP 服务（同 MCP 协议与工具名），`DEMO_TOOLS_ENABLED=true` 时 bootstrap 创建 `is_mock=true` 账号 | 生产 `CONNECTOR_PROVIDER=composio` + `COMPOSIO_API_KEY`；保留 mock 仅用于开发/测试与降级 |
| 配置 | 本地 mock MCP URL | 只需 `COMPOSIO_API_KEY`（`SecretStr`）+ 可选 `COMPOSIO_API_BASE`（默认 `https://backend.composio.dev/api/v3.1`）；`COMPOSIO_MCP_URL_TEMPLATE`/`COMPOSIO_OAUTH_URL_TEMPLATE` 已废弃不再要求；缺 `COMPOSIO_API_KEY` 显式 `503 connector_unavailable` |
| OAuth 授权 | 302 本地回调 → 账号 `connected` + `is_mock=true` | `app/domain/composio_client.py`：`resolve_auth_config` 查/建 managed auth config（进程内缓存）→ `POST /api/v3.1/connected_accounts/link`（`auth_config_id` + `user_id` + `callback_url`）返回 `redirect_url` 作为 202 `auth_url`；pending 账号 `is_mock=false`，metadata 记 `composio_user_id/composio_slug/auth_config_id/link_token/connected_account_id` |
| 回调与 Session MCP | mock 回调直接置 `connected` | `GET /api/connectors/oauth/callback` 带 `connected_account_id`/`status=success` → `GET /connected_accounts/{id}` 校验 `status=ACTIVE` 且 `toolkit.slug` 匹配 → `POST /api/v3.1/tool_router/session`（direct-tools 预设；`toolkits.enable=[slug]`、`tools.enable` 为该 toolkit 的 `TOOL_CATALOG` 目录工具、`connected_accounts={slug:[ca_id]}`、`manage_connections/workbench/search` 关闭、`preload.tools=all`）拿 `session_id` + `mcp.url` → 写 `connector_accounts(external_account_id, status=connected, is_mock=false)` 与 metadata `mcp_url/session_id`（接口不返回）；卡片「已完成」`POST /api/requests/{id}/respond`（`action=complete`）亦按 metadata 或 `GET /connected_accounts?user_ids=...&toolkit_slugs=...` 找最新 ACTIVE 账号再建 Session |
| 工具白名单 | `TOOL_CATALOG` 本地目录校验 | 与 Composio 工具 slug 对齐，仍先过本地目录，未知工具拒绝；运行时按 grant 的 `tools` / `write_policy` 过滤 |
| 密钥与遥测 | 密钥只放 Secret / 运行时 env；日志脱敏 | 同一原则：`x-api-key` 由 `header_provider` 在调用时从运行时配置读取，不写回 DB；不把 session token 写入 `tool_calls` 摘要或日志；`verify_account` 做真实 MCP probe，`delete_account` best-effort 调 `DELETE /connected_accounts/{id}` |
| 验证状态 | mock 路径有测试与本地栈证据 | **真实 API 冒烟通过**：auth config 解析 / connect link / Session MCP probe / `GMAIL_FETCH_EMAILS` 真实调用。**未验证**：浏览器 OAuth 同意往返、真实写工具审批端到端 |

> **实现状态（W9-C `fc27a49`）**：真实 Composio provider 已合入（`app/domain/composio_client.py`、`app/domain/connectors.py`）；mock 保留用于开发/测试。`COMPOSIO_MCP_URL_TEMPLATE`/`COMPOSIO_OAUTH_URL_TEMPLATE` 已废弃；不再把 URL 模板写成必需配置。

---

## 4. 可配置面与租户边界（速查）

| 动作 | 谁能做 | 失败/拒绝 |
|---|---|---|
| 修改系统模板 | 不可（只读）；项目 Agent 可覆盖 instructions/soul/model | 修改系统模板被拒；跨 owner/项目 Agent 404 |
| 改模型/Provider | owner | 删除仍被引用 Provider `409 provider_in_use`；密钥只存 `api_key_ref` |
| 安装技能 | owner（从市场 GitHub 链接） | 路径/大小/数量/frontmatter 校验失败 422/413；GitHub 失败 502；未安装技能绑定 422 `skill_not_installed` |
| 绑定技能 | owner，针对某项目 Agent | >20 个 `422`；跨 owner 技能不可绑定 |
| 连接账号 | owner | 跨 owner 404；非白名单 toolkit `422 unsupported_toolkit` |
| 授权工具 | owner，针对某项目 Agent | 空 tools/通配符 `invalid_grant/connector_grant_invalid`；未知工具 `connector_tool_unknown` |
| Agent 调工具 | 运行时按 grant 构造 | 未授权工具不可见；写工具未审批不执行；审批被拒 → 卡记录且不执行 |

---

## 5. 未实现 / 简化 / 未验证（诚实清单）

| 项 | 状态 |
|---|---|
| `memory_notes` 注入 | 参数与单测有；Worker 未接线（见 [context-and-memory](context-and-memory.md)） |
| 技能脚本执行 | **刻意禁用**（不物化 + `SafeSkills` 拒绝）；不是缺口 |
| 真实 GitHub 技能安装 | 实现有抓取器与校验；生产网络路径未验证 |
| 真实 Composio OAuth/Session MCP | 已实现（W9-C `fc27a49`）；真实 API 冒烟通过（auth config 解析 / connect link / Session MCP probe / GMAIL_FETCH_EMAILS 真实调用）；未验证：浏览器 OAuth 同意往返、真实写工具审批端到端 |
| 真实 AIGC provider | 仅 mock adapter；`ProviderConfig.kind=media` 解析存在，真实厂商未接 |
| Skill 版本升级/回滚 | 仅按快照安装/卸载；未做技能版本号与自动更新 |
| 多连接器同 run 的错误隔离 | 构造期校验冲突；运行期单连接器失败的表现由 Agno 错误路径决定，未单独压测 |
| 自定义 Agent（P1） | `features.custom_agents=false`，未开放 |
| 真实模型 Eval（triage/judge） | 未运行；已有为 mock 规则（见 [`../eval-report.md`](../eval-report.md)） |

**证据索引**：`tests/test_w2_04_connectors_api.py`、`tests/test_agent_runtime/test_w2_04_connectors_runtime.py`、`tests/test_w2_05_skills.py`、`tests/test_agent_runtime/test_skills.py`、`tests/test_w2_05_agents.py`、`tests/test_w6_4_milo_tools.py`；行为截图见 `docs/implementation/evidence/w2/w2-f3/`、`docs/implementation/evidence/w8/agents/`。
