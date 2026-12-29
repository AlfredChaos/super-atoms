# 04 · Agent 配置、技能与工具授权

> 相关：ADR-0008、ADR-0012、ADR-0016、04 §6.5、架构 §5.2.2。P0 只有四个系统模板（Milo/Nova/Pip/Scout）克隆的项目级 Agent；用户自定义 Agent 为 P1，不在本版端点中。

## 1. 通用对象

### AgentSummary / Agent

```json
{
  "id": "a_...",
  "project_id": "9d1e...",
  "key": "nova",
  "name": "Nova",
  "role": "编码 · 页面与文件",
  "description": "负责检索、读取项目文件、编写页面与样式，并跑构建；不负责最终验收与部署。",
  "avatar": "open-bot-avatar:nova",
  "instructions": "你是 Nova……",
  "soul": "说话简洁、先给结论再给依据，遇到不确定主动标注。",
  "model_config": {"provider_config_id": null, "model": null, "params": {}},
  "effective_model": {"provider_id": "sys_...", "adapter": "openai_like", "model": "deepseek-flash", "source": "system_default"},
  "tools_whitelist": ["file.list", "file.read", "file.write", "file.delete"],
  "revision": 3,
  "skills": [{"owner_skill_id": "os_...", "slug": "react-vite-starter", "name": "React Vite Starter"}],
  "tool_grants": [{"id": "g_...", "kind": "connector", "toolkit": "gmail", "tools": ["GMAIL_FETCH_EMAILS"], "write_policy": "deny", "enabled": true}],
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:10:00Z"
}
```

- `key ∈ {milo, nova, pip, scout}`（项目级克隆保留模板 key）；`name`/`role`/`tools_whitelist` 只读；`instructions`、`soul` 可改；`model_config` 可改。
- `soul`：人设（Soul），字符串，默认 `""`（≤4000 字符）；每次 run 组装系统提示词时，若 `soul` 非空，会作为 `## 人设（Soul）\n{soul}` 拼在 `instructions` 之后、角色/工具说明之前；对 Milo/Nova/Pip/Scout 均生效，仅影响后续 run。
- `model_config`：`provider_config_id`（可空）与 `model`（可空）；都为空时按解析顺序使用 owner 默认 → system default；`effective_model` 只读展示实际解析结果；`source ∈ {agent_config, owner_default, system_default}`（无可用时返回 null 和问题标记？运行时才出 system_problem；API 返回 `null`）。
- `tools_whitelist` 为该 Agent 允许的内置工具名（Nova：文件工具；Pip：只读校验；Scout：research 等）；任意自定义 shell/任意工具不可用。
- `skills` 与 `tool_grants` 展开在 `GET /agents/{id}`；列表接口可返回摘要（不带完整 grants）。

### ToolGrant（统一 connector / media）

```json
{
  "id": "g_...",
  "agent_definition_id": "a_...",
  "kind": "connector",
  "connector_account_id": "ca_...",
  "provider_config_id": null,
  "toolkit": "gmail",
  "tools": ["GMAIL_FETCH_EMAILS"],
  "write_policy": "deny",
  "enabled": true
}
```

- `kind ∈ {connector, media}`；`connector` 需要 `connector_account_id`（owner 的账号）且 `provider_config_id=null`；`media` 需要 `provider_config_id`（`provider_configs.kind=media`）且 `connector_account_id=null`；`toolkit` 为 connector 的 toolkit 或 `media`。
- `tools` 为非空字符串数组（≤50），必须是该 toolkit/媒体 provider 支持的 tool 名称（只读工具名如 `GMAIL_FETCH_EMAILS`，写工具如 `SLACK_SEND_MESSAGE`，媒体 `generate_image`/`generate_video`）；P0 不接受 `*`。
- `write_policy ∈ {approval, deny}`；连接器写工具默认 `approval`；媒体生成工具（付费/写副作用）默认 `approval`；读工具在 grant 内自动；`deny` 禁止写/付费调用。无 grant 即无权限；默认无 grant 行。
- 账号 owner 级，授权项目 Agent 级；审计 `tool_calls` 带 agent_definition_id、connector_account_id、decision、approved_by（ADR-0008）。

## 2. Agent

### `GET /api/projects/{project_id}/agents`

返回 `{items: AgentSummary[]}`，固定顺序 Milo、Nova、Pip、Scout，再按 name；只含项目 Agent（模板克隆）。

### `GET /api/agents/{agent_id}`

返回完整 Agent（含 skills 与 tool_grants、effective_model）。404 `agent_not_found`。

### `PATCH /api/agents/{agent_id}`

修改项目级 Agent 配置。

**请求**（至少一项）

```json
{
  "instructions": "新的系统提示词……",
  "soul": "新的角色人设……",
  "model_config": {"provider_config_id": "pc_...", "model": "deepseek-flash", "params": {}}
}
```

- `instructions`：≤32,000 字符；非空；只影响后续 run。
- `soul`：字符串，≤4000 字符，可为空字符串（清空人设）；非字符串或超长返回 **422 `invalid_agent`**（`details.field="soul"`）；只影响后续 run。
- `model_config`：可传 `{provider_config_id, model, params}`；`provider_config_id` 必须属于当前 owner 或为 system 可见 Provider（kind=llm）且 enabled；`model` 为空则用 provider 的 `default_model`；`params` 为对象（上限 4KB）；不可在此写入 API key。
- 只读字段（传入即 **422 `readonly_field`**，`details.fields` 列出全部违规字段）：`key`、`name`、`role`、`description`、`avatar`、`tools_whitelist`、`revision`、`skills`、`tool_grants`、`project_id`、`is_template`、`template_key`、`owner_token_hash`、`created_at`、`updated_at`。OpenAPI 的 `AgentPatchRequest` 为这些字段保留了可选声明，目的仅是显式返回 `readonly_field`，不代表可写；`api_key` 单独返回 **422 `invalid_api_key_ref`**；`model_config` 内出现明文 key 或未知字段返回 **422 `invalid_agent`**。
- 成功：`revision += 1`，更新 `updated_at`，写 `agent.updated` 事件（项目 SSE）；返回完整 Agent。运行中的 Ticket 继续使用旧缓存快照直到下次 run；新 run 用新 revision。

## 3. 工具授权

### `GET /api/agents/{agent_id}/tool-grants`

返回 `{items: ToolGrant[], revision: <agent.revision>}`。

### `PUT /api/agents/{agent_id}/tool-grants`

整体替换该 Agent 的 grants（事务内删除旧集合、插入新集合）。**默认拒绝**：未列出的工具不可见/不可调用。

**请求**

```json
{
  "grants": [
    {
      "kind": "connector",
      "connector_account_id": "ca_...",
      "tools": ["GMAIL_FETCH_EMAILS"],
      "write_policy": "deny",
      "enabled": true
    },
    {
      "kind": "media",
      "provider_config_id": "pc_media_...",
      "tools": ["generate_image"],
      "write_policy": "approval",
      "enabled": true
    }
  ]
}
```

- 每个 grant 校验：kind 对应字段；connector 账号属于当前 owner 且状态连接/可用；media provider 属于 owner 或 system 且 `kind=media` 启用；tools 非空、均在支持列表内；`write_policy` 合法；同账号/同 provider 的 `(tools)` 不重复（合并即可）；最多 20 条 grant/agent。
- 写/付费工具默认 `approval`（未指定时按 approval）；`enabled=false` 保留配置但不生效。
- 成功：`revision += 1`，写 `agent.updated`；返回 `{items: ToolGrant[], revision}`。
- 错误：404、422 `invalid_grant` / `connector_account_not_connected` / `provider_not_found` / `tool_not_allowed`；409? 无。

### Agent 技能绑定

#### `PUT /api/agents/{agent_id}/skills`

Body `{"skill_ids": ["os_...", "os_..."]}`；必须是当前 owner 已安装的 `owner_skills`；整体替换绑定（去重）；Milo 也可以绑定（技能仅提供 instructions/references，不会越权）；最多绑定 20 个。成功 `revision += 1`、写 `agent.updated`，返回 `{items: [{owner_skill_id, slug, name}], revision}`。未安装/跨 owner → 422 `skill_not_installed`。

（技能运行期由 Agno `Skills + LocalSkills` 渐进加载，见 ADR-0012；远程 scripts 默认不可执行。）

## 4. 技能市场

### SkillCatalogItem

```json
{
  "id": "sk_official_webapp_testing",
  "slug": "webapp-testing",
  "name": "Webapp Testing",
  "description": "用 Playwright 验证本地 Web 应用功能、截图与浏览器日志",
  "category": "ops",
  "source_type": "official",
  "repo_url": "https://github.com/anthropics/skills",
  "path": "skills/webapp-testing",
  "ref": "719bc4d770751e89b8937629f83a2f87bcdef070",
  "license": "Apache-2.0",
  "installed": true,
  "installed_skill_id": "os_..."
}
```

- `category` 为字符串分类（如 `frontend/design/data/research/ops/general`，对应 UI 筛选）；`source_type ∈ {official, community}`；市场只存 GitHub 链接，不预下载源码（ADR-0012）。
- 内置技能（仓库 `skills/builtin/<slug>/`，当前含 `atomsdb-client`、`project-kickoff`、`project-brief`、`weekly-status`）在 bootstrap 时自动发现并安装为 `sk_builtin_<slug>`（`source_type="builtin"`），标记 `installed=true`；官方/社区种子固定到具体 GitHub commit（40 位 SHA），不使用会漂移的分支名。

### `GET /api/skills/catalog`

查询 `category`、`q`、`limit`、`cursor`；返回 `{items: SkillCatalogItem[], next_cursor}`；`installed` 针对当前 owner。无需项目参数（owner 级）。

### `GET /api/skills/catalog/{skill_id}`

返回单项 catalog 元数据 + `files_preview`（可选的 SKILL.md 元信息，不含完整正文）；404。

### `POST /api/skills/catalog/{skill_id}/install`

把技能子目录（`SKILL.md`、`references/`、`scripts/` 等，按 ADR-0012 上限）从 GitHub 拉取并快照到 `owner_skills` / `skill_files`（PostgreSQL 文本快照）；pin 到解析后的 commit SHA。

- 成功 **201** OwnerSkill（见下）；已安装返回 **200** 现有 OwnerSkill（幂等，`already_installed:true`）。
- 上限/校验（实现可按 T0 校准，但必须结构化拒绝）：文件数 ≤100、总文本 ≤2MB、必须含合法 `SKILL.md`（name/description 符合 Agent Skills）；超限 413 `skill_too_large`；拉取失败 502 `skill_fetch_failed`；无效 422 `invalid_skill`。
- 脚本仅作为文件快照，不在服务端执行；远程 skills 不自动获得执行权限。

### OwnerSkill

```json
{
  "id": "os_...",
  "catalog_id": "sk_official_webapp_testing",
  "slug": "webapp-testing",
  "name": "Webapp Testing",
  "description": "...",
  "source": {"repo_url": "https://github.com/anthropics/skills", "path": "skills/webapp-testing", "ref": "719bc4d770751e89b8937629f83a2f87bcdef070", "commit": "719bc4d770751e89b8937629f83a2f87bcdef070"},
  "file_count": 4,
  "total_bytes": 12345,
  "files": [{"path": "SKILL.md", "bytes": 1234, "sha256": "..."}],
  "installed_at": "2026-12-28T04:00:00Z"
}
```

### `GET /api/skills/installed`

返回当前 owner 已安装技能 `{items: OwnerSkill[]}`；含 bootstrap 安装的内置技能。

### `GET /api/skills/installed/{owner_skill_id}`

返回单个 OwnerSkill；`?include_content=true` 可在 files 中附带文本内容（总量上限内；默认只返回元数据）。

### `GET /api/skills/installed/{owner_skill_id}/files/{path}`

返回单个快照文本文件 `{path, content, bytes, sha256}`；`path` 需 URL 编码（含 `/`）；路径遍历/不存在 404。P0 只读。

### `DELETE /api/skills/installed/{owner_skill_id}`

卸载技能：删除 `agent_skill_bindings`（级联，记录受影响 Agent）并可清理/归档快照；**200**：

```json
{"removed": true, "owner_skill_id": "os_...", "affected_agents": ["a_..."]}
```

- 删除后运行中的 run 已物化快照不受影响；后续 run 不再加载。内置技能可卸载，之后可通过市场重新安装。

## 5. 边界与 P1

- 本版**没有** `POST /api/projects/{pid}/agents` 自定义 Agent 创建；用户自定义 Agent 放 P1（需 `features.custom_agents=true` 且另行发布端点契约）。
- 本版没有自定义工具/任意代码/自定义 MCP 服务器注册；连接器只通过 owner 已有账号 + grant，媒体只通过 media provider + grant。
- Agent 配置变更不自动重跑已有 Ticket；需要重新派发时使用 `POST /api/issues/{id}/dispatch` 或新消息。

## 6. W2-05 实现补充（错误码与行为细化）

本节补充上述契约在实现中的具体错误码与边界，保持向后兼容：

- `GET /api/projects/{project_id}/agents`：若 S1-01 创建的默认项目尚无项目级 Agent，会在本次请求内一次性补齐 Milo/Nova/Pip/Scout（与聊天团队懒修复一致）。列表项省略 `tool_grants`（避免重负载），详情 `GET /api/agents/{agent_id}` 含完整 `tool_grants`。
- `PATCH /api/agents/{agent_id}`：
  - 只读字段（`key`/`name`/`role`/`description`/`avatar`/`tools_whitelist`/`revision`/`skills`/`tool_grants`/`project_id`/`is_template`/`template_key`/`owner_token_hash`/`created_at`/`updated_at`，与 `app/api/agents.py:READONLY_AGENT_FIELDS` 一致）传入返回 **422 `readonly_field`**；`api_key` 返回 **422 `invalid_api_key_ref`**；`model_config` 中出现明文 key 或未知字段返回 **422 `invalid_agent`**。
  - `model_config.provider_config_id` 不存在/跨 owner/非 llm/禁用均返回 **422 `invalid_agent`**（`details.reason` 为 `provider_not_found` / `provider_kind_invalid` / `provider_disabled`）。
  - `instructions` 空白或超过 32,000 字符返回 **422 `invalid_agent`**；空 body 返回 **422 `invalid_agent`**。
  - `soul` 非字符串或超过 4000 字符返回 **422 `invalid_agent`**；空字符串合法（清空 Soul）；成功时 `changed` 含 `"soul"`。
  - 成功 `revision += 1`，同事务写 `project_events(type=agent.updated, data={agent_id, revision, changed[]})`。
- `PUT /api/agents/{agent_id}/skills`：
  - `skill_ids` 去重后超过 20 个返回 **422 `validation_error`**（`details.max=20`）；任一技能不属于当前 owner 或不存在返回 **422 `skill_not_installed`**（不区分跨 owner 与不存在，防止枚举）。
  - 成功整体替换绑定、`revision += 1` 并写 `agent.updated`（`changed=["skills"]`）。
- 技能目录：
  - `source_type="official"` 条目为平台官方种子（默认是 GitHub 链接；若部署镜像在 `skills/builtin/` 提供本地内置技能，则 bootstrap 时安装为 `source_type="builtin"` 快照并标记 `installed=true`）；`source_type="community"` 条目仅存 GitHub 链接与元数据。
  - 目录详情 `files_preview` 为当前 owner 已安装该技能时的文件元数据列表（`path`/`bytes`/`sha256`），不含正文；未安装时为空数组。
  - 列表/详情不存在的 catalog id 返回 **404 `skill_not_found`**。
- 安装 `POST /api/skills/catalog/{skill_id}/install`：
  - 只抓取技能子目录内的 `SKILL.md`、`references/**`、`scripts/**` 文本；其他目录/文件忽略。必须含合法 `SKILL.md` frontmatter（`name` 匹配 `^[a-z0-9]+(?:-[a-z0-9]+)*$` 且 ≤64，`description` 1–1024 字符）。
  - 文件数 >100 或总文本 >2MB 返回 **413 `skill_too_large`**；路径穿越/绝对路径/隐藏文件/非法 frontmatter/二进制（含 NUL）返回 **422 `invalid_skill`**；GitHub/传输失败返回 **502 `skill_fetch_failed`**，`details.reason` 区分 `not_found`（404，检查 `repo_url`/`path`/`ref`）、`rate_limited`（403/429，提示配置 `GITHUB_TOKEN` 或稍后重试，可带 `retry_after`/`reset_at`）、`unauthorized`（401）、`http_error`、`network_error`。
  - 可选环境变量 `GITHUB_TOKEN` 用于提升 GitHub API 限流额度（仅服务端读取，不写入日志/响应）；种子 `ref` 为完整 commit SHA 时不再调用 commits API 解析，直接按该 SHA 抓取。
  - 快照记录 `source={repo_url, path, ref, commit}`（commit 为解析后的 40/64 位 SHA）、各文件 `sha256`/`bytes`、整体 `content_sha256` 与 `license`（优先源仓库 license，缺失时回退 catalog license）。
  - 已安装返回 **200** 且响应带 `already_installed: true`（不再抓取）；新安装 **201** 且 `already_installed: false`。内置技能卸载后可通过同一端点从本地内置快照重新安装。
- 已安装技能读取：
  - `GET /api/skills/installed/{owner_skill_id}` 默认仅返回元数据；`include_content=true` 时 `files[].content` 附带文本（总量受 2MB 上限约束）。
  - 文件读取路径需 URL 编码（含 `/`），路径遍历/不存在统一 **404 `file_not_found`**。
  - 跨 owner 的 `owner_skill_id` 统一 **404 `owner_skill_not_found`**。
  - `DELETE /api/skills/installed/{owner_skill_id}` 删除快照与绑定，逐一对受影响 Agent `revision += 1` 并写 `agent.updated`，返回 `affected_agents`（按 Milo/Nova/Pip/Scout 顺序）；下一次 run 的 materializer 不再加载该技能。

### 种子与内置技能来源（W2-S5 修复）

- 上游探测（2026-12-28，GitHub API/raw）：`anthropics/skills` 固定在 commit `719bc4d770751e89b8937629f83a2f87bcdef070`；以下目录的 `SKILL.md` 均返回 HTTP 200，可被安装端点按目录抓取：

| 种子 id | source_type | 上游路径 | 许可 |
|---|---|---|---|
| `sk_official_webapp_testing` | official | `skills/webapp-testing` | Apache-2.0（目录内 LICENSE.txt） |
| `sk_official_skill_creator` | official | `skills/skill-creator` | Apache-2.0（目录内 LICENSE.txt） |
| `sk_community_frontend_design` | community | `skills/frontend-design` | Apache-2.0（目录内 LICENSE.txt） |
| `sk_community_doc_coauthoring` | community | `skills/doc-coauthoring` | 无 LICENSE 文件，`license=null` |

- 仓库内置技能随镜像发布，bootstrap 时由 `discover_builtin_skills()` 自动发现并安装为 `source_type="builtin"` 快照（卸载后可通过 `POST /api/skills/catalog/sk_builtin_<slug>/install` 从本地快照重新安装，不访问网络）：
  - `skills/builtin/atomsdb-client`（`SKILL.md` + `references/api-reference.md`）：前端应用使用同源 `window.atomsdb` 持久化数据。
  - `skills/builtin/project-kickoff`（`SKILL.md` + `references/example.md`）：把一句想法拆成项目 + Issues + 依赖 DAG，并给出 Milo 工具调用顺序。
  - `skills/builtin/project-brief`（`SKILL.md` + `references/interview-guide.md`）：采访式整理项目背景长描述（≤4000 字）并用 `update_project` 落盘。
  - `skills/builtin/weekly-status`（`SKILL.md` + `references/template.md`）：汇总 Issue 完成度、活跃运行/阻塞、版本自检输出周报。
- Milo 内置工具能力边界（W6-4）：当前共 24 个（13 只读 + 11 低风险写，`MILO_TOOL_NAMES`）。A 只读（`list_projects`/`get_project`/`get_project_overview`/`list_issues`/`get_issue`/`get_issue_dag`/`list_versions`/`get_version`/`list_schedules`/`list_conversations`/`list_agents`/`list_skills`/`list_connectors`）与 B 低风险写（`create_project`/`update_project`/`create_issue`/`update_issue`/`add_issue_dependency`/`remove_issue_dependency`/`create_schedule`/`update_schedule`/`toggle_schedule`/`set_default_project`/`remember`）直接可调并写 `tool_calls` 审计；C 必须审批（发布/下线、连接器 OAuth/工具授权、Provider/密钥、Webhook 密钥轮换、运行 Eval）与 D 不做（删除、对外发消息、成员/计费、文件读写与执行代码）不暴露为 Milo 工具，需用户在页面操作或用卡片确认。`MILO_TOOL_NAMES`/`MILO_WRITE_TOOLS` 是工具白名单的唯一来源，回归测试断言不存在 C/D 类工具名。
- 注意 `skills/xlsx`、`skills/web-artifacts-builder` 等目录因含 100+ 文件或二进制文件，不符合当前安装边界（≤100 文件、仅 UTF-8 文本），未纳入种子。
