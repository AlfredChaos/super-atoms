# 6. 运行时视图

> **对应 ARC42 §6**；描述跨容器的动态行为。全局规则：**Web 只做控制面/SSE/入队；Worker 执行长时 Agent run、构建编排、资产任务与 Eval；所有任务至少一次投递，必须幂等；领域表是产品真相，Agno 表是执行真相。** 本章已补齐消息队列/停止/附件（§6.11）、Issue 事件闭环（§6.12）、首访 bootstrap/默认 Provider（§6.13）；API 细节见 [`docs/api/`](../api/README.md)。

## 6.1 事件接入、Fast Path 与 Milo 决策

```mermaid
flowchart TD
  S["来源：Home/聊天 / Schedule tick / Webhook / Composio / Issue 创建·分配·依赖就绪 / manual / watchdog"] --> IN["Web 写 inbox_events<br/>dedupe_key 唯一约束"]
  IN --> Q["Procrastinate 任务 process_inbox"]
  Q --> FP["Fast Path（零 LLM）<br/>来源白名单 / 暂停 / 去重 / 截断"]
  FP --> D{"事件有效？"}
  D -->|否| DROP["记录忽略原因，不打扰"]
  D -->|是| TH{"thread_key 有活跃 Ticket？"}
  TH -->|是且权限允许| PASS["直送 Nova 下一轮<br/>（订阅直通）"]
  TH -->|否，或 bot/越界消息| MILO["Milo Eval<br/>Agno run + output_schema"]
  MILO --> DEC{"outcome / mode"}
  DEC -->|accept 或 needs_approval| TICKET["创建/更新 Ticket + decision 审计"]
  DEC -->|observe 下推断出来| WOULD["只记 would_accept<br/>不创建 Ticket"]
  DEC -->|ignore 或 stop| AUDIT["写 decisions，不打扰"]
  TICKET --> WORK["入队 run_ticket_attempt"]
  PASS --> WORK
```

| 输入类别 | Fast Path / Milo 行为 | 架构要点 |
|---|---|---|
| 首页 / 聊天消息（Owner） | 显式请求在 observe/auto 模式下**都有效**；首页消息落到默认项目并按 §6.12 建 Issue（纯答复可无 Issue）；Milo 先做结构化 triage 决策，再以真实 LLM 对话轮回复（流式 `message.delta`；可调 24 个低风险系统工具），项目描述/标签等有界上下文注入对话 prompt | 不在 LLM 侧做权限判断；Fast Path 先验 owner / 暂停；消息先入会话队列（§6.11） |
| Issue 创建 / 分配 / 依赖就绪 / 手动派发 | Owner 明确动作；Fast Path 校验 assignee、依赖、活跃 Ticket 后直接创建/更新 Ticket（`tickets.issue_id`），不经 Milo LLM；依赖未完成则阻塞；ADR-0011 | 领域服务写 `inbox_events(source=issue|dependency|manual)` 并广播 `issue.dispatched` 等 SSE；不把 Issue 当 Ticket |
| 推断事件（计划、Webhook、轮询） | 只有 `auto` 模式执行；`observe` 只记录 `would_accept` | `decisions.mode/outcome` 落库，Eval 可回放 |
| 同线程后续消息 | 有活跃 Ticket 时可直送 Nova；bot/CI 消息仍进 Milo | 订阅直通不得跳过权限与政策快照；运行中追问受会话锁与队列顺序约束（ADR-0014） |
| 重复/超长/非法来源 | 按 `dedupe_key` 去重；非法来源丢弃；超长截断标记 | 所有输入按不可信数据处理，不拼命令 |

## 6.2 生成主链路：Nova → 构建 → Pip → 版本

```mermaid
sequenceDiagram
  autonumber
  participant U as Owner / Browser
  participant W as FastAPI Web
  participant DB as PostgreSQL
  participant Q as Procrastinate
  participant WK as Worker
  participant SB as builder-sandbox
  participant LLM as LLM 供应商

  U->>W: POST /api/conversations/:cid/messages（可带 attachment_ids）
  W->>DB: messages(status=queued, queue_order) + message_attachments + inbox_events（dedupe_key=chat:{message_id}）
  W->>Q: 入队 process_inbox
  W-->>U: 202 + SSE 事件流建立
  Q->>WK: 领取 process_inbox（会话级 advisory lock）
  WK->>DB: Fast Path + Milo 决策（Agno run）；Issue 来源走确定性 Ticket 创建
  WK->>DB: 创建 Ticket / assignment（queued→working）；处理消息 status=processing
  WK->>LLM: Nova run（文件工具 + Skills；附件按 capability 注入）
  LLM-->>WK: tool_calls: list / read / write / delete
  WK->>DB: 写 versions 草稿（branch、parent_version_id、status=draft）
  WK->>Q: 入队 build_version（builds=pending）
  Q->>WK: 领取 build_version
  WK->>SB: POST /build-and-verify（files, limits）
  SB->>SB: 白名单校验 → 离线 npm build → Chromium 页面验证
  alt 构建/页面验证失败
    SB-->>WK: 结构化错误 + 验证报告
    WK->>LLM: 带失败清单回喂 Nova（最多 2 轮）
    LLM-->>WK: 修订后的文件
    WK->>SB: 再次 build-and-verify
  else 通过
    SB-->>WK: dist + build log + verify report
  end
  WK->>DB: 写 artifacts / builds=passed；版本先保持 draft，由 Pip 验证
  WK->>LLM: Pip 清单逐项 judge（带证据）
  LLM-->>WK: eval_report（pass/fail/uncertain）
  WK->>DB: 写 cards（preview / eval_report）+ outbox_messages；若通过则 versions.status=verified，更新 conversations.current_version_id/current_branch 与 projects.head_version_id（默认分支）；首个草稿版本创建后入队 auto_name 异步生成项目名/描述与会话标题（仅占位名）
  WK->>DB: 写 project_events（message.created / card.updated / version.created 等，带 seq）
  W->>DB: 读取 project_events（按 seq 重放）
  W-->>U: SSE 推送卡片 + 预览缩略图 + 版本 + 消息状态
```

| 阶段 | 执行者 | 输入 | 输出 / 副作用 | 失败路径 |
|---|---|---|---|---|
| 草稿 | Nova（Agno run，文件工具；不执行构建/部署） | Ticket 目标、验收清单、记忆摘要、当前版本文件树、事件、附件/资产引用 | 文件变更写入 `versions.files`（`status=draft`，带 `branch`/`parent_version_id`） | 超时/超限 → warning 卡 + Eval 记录；不得写已发布版本；STOP 后保留 draft |
| 构建 | Worker + builder-sandbox（不是 Nova/Pip 的职责） | 文件树、依赖白名单、限制、已烘焙资产 | `builds` 状态/日志；`artifacts` dist | 结构化错误回喂 Nova；最多 2 轮构建修复 |
| 验证 | Pip + 硬规则 + 无头 Chromium | 版本、构建产物、验证报告、验收清单 | `eval_report` 卡片；失败清单 | 最多 2 轮修复；仍失败交付 warning 卡并进入裁判分歧候选；不自动发布 |
| 版本 | domain service | 通过验证的文件树 + 产物 + 自检结果 | `versions.status=verified`；版本卡（含 `preview` 卡）；更新会话/项目版本指针；更新项目记忆 | 不自动发布；发布需要 owner 调用 publish（ADR-0015）；不自动创建预览链接（预览 tab 打开 verified 版本时前端幂等调用 `POST .../preview-link`） |
| 自动命名 | Worker `auto_name`（首个草稿版本后） | 项目/会话占位名 + 最近消息/工单/版本有界摘要 | 仅在仍为占位名时写回 `projects.name`/`description`、`conversations.title`，广播 `project.updated`/`conversation.updated`；失败保留占位名 | 不阻塞主链路；不覆盖手动改名；不访问外部服务 |
| 消息/通知 | Worker outbox + Web SSE | 事件/卡片/消息状态 | Bot 回复消息、`project_events` 与 SSE；`outbox_messages` | 断线后按 seq 重放；以 DB 为准；丢失事件用快照重取 |

## 6.3 HITL：暂停、审批/问答与恢复

```mermaid
sequenceDiagram
  autonumber
  participant U as Owner / Browser
  participant W as FastAPI Web
  participant DB as PostgreSQL
  participant Q as Procrastinate
  participant WK as Worker
  participant A as Agno 运行时
  participant T as 工具（MCP / 内置）

  WK->>A: 执行 Agent run（worker 内）
  A->>T: 发现需要确认的工具调用
  T-->>A: requires_confirmation
  A-->>WK: 暂停态：run_id / session_id / requirement_id
  WK->>DB: 写 requests（pending）+ cards（approval/question）；assignment 标 awaiting_answer
  W->>DB: SSE 投影读取新卡片
  W-->>U: 推送审批/问答卡片
  U->>W: POST /api/requests/:id/respond（answer）
  W->>DB: 事务：requests.status=answered + cards.state=answered（幂等）
  W->>Q: 入队 resume_requirement（request_id）
  W-->>U: 200（重复提交返回同一结果）
  Q->>WK: 领取 resume_requirement
  WK->>DB: 读 assignment.run_id/session_id + request.requirement_id
  WK->>A: continue_run(run_id, session_id, answers)
  A->>T: 执行/拒绝工具调用（按回答）
  T-->>A: 结果
  A-->>WK: 继续产生 RunEvent / 最终输出
  WK->>DB: 写 tool_calls、卡片、assignment 状态、审计
  W->>DB: 事件投影
  W-->>U: SSE 更新卡片与 Bot 状态
```

| 场景 | Agno 要求 | 领域映射 | 约束 |
|---|---|---|---|
| 写工具审批（例如 Slack 发送） | `requires_confirmation` / approval | `requests.kind=approval` + `cards.kind=approval` | 未批准不得执行写工具；审计 `approved_by` |
| 向用户提问（缺少信息） | `requires_user_input` | `requests.kind=question` + `cards.kind=question` | 同一 `request_id` 只回答一次 |
| OAuth 连接器授权（P0 mock/阶段） | 外部认证流程 | `requests.kind=oauth` + `cards.kind=connector_auth` | 授权回调只更新 `connector_accounts`；真实 Composio 在验收阶段验证 |
| 「总是允许」 | 后续 run 不再逐次询问 | 写入 `policies.rules`；只对 owner 项目生效 | 可撤销；作用域/工具/参数条件需有界 |
| Worker 崩溃 / 重启 | Agno 暂停态持久化在 DB | 任务重试后加载 `run_id/session_id/requirement_id` 调 `continue_run` | **T0 必须实测**；失败则退回 SDK-only 自管 requirement 持久化（ADR-0002） |
| 用户 STOP | `POST /api/conversations/:cid/stop` 设置 `cancel_requested_at` | cancel Agno run、取消 pending requests；已写文件保留为 draft；Ticket `outcome=stopped`；排队消息按 `cancel_queued` 处理 | 幂等；current/published 不变；详见 §6.11 / ADR-0014 |
| 用户不回答 / 工单关闭 | run 不再恢复 | 卡片/请求标记 `expired` 或 `cancelled` | Watchdog 清理；不把未完成写成完成 |

## 6.4 定时、Webhook 与 Look around

```mermaid
flowchart LR
  CRON["croniter + schedules<br/>周期扫描（Procrastinate）"] -->|到期| INBOX[("inbox_events")]
  WH["Webhook POST<br/>dedupe_key / 来源校验"] -->|Owner 项目| INBOX
  CP["Composio 轮询（或 mock MCP）<br/>owner 账号 + Agent grant"] -->|新邮件 / 日程 / 消息| INBOX
  INBOX --> PROC["process_inbox（§6.1）"]
  OWNER["Owner"] -->|创建 / 编辑| SCH["schedules / policies"]
  SCH --> CRON
  OWNER -->|OAuth / 查看| CONN["connector_accounts<br/>owner 级"]
  OWNER -->|每 Agent 配置| GR["agent_tool_grants"]
  GR --> CONN
  CONN --> CP
  LOOK["Look around（定时只读巡检）"] -->|按 Agent grant 的只读工具| CP
  LOOK -->|摘要 + suggestion_chips 卡| OWNER
  CP -. 不可用 .-> MOCK["mock MCP（同协议）"]
```

| 能力 | 触发 | 权限与边界 | 结果 |
|---|---|---|---|
| Routine / schedule | 周期任务按 `next_run_at` 写入 Inbox | 仅 owner 创建/修改；`schedules` 存 cron + timezone + instruction | 到期事件进入 §6.1 主流程 |
| Webhook | 外部向 owner 项目投递 | 来源校验 + `dedupe_key`；不可信文本按数据处理 | 入 Inbox；不直接触发写工具 |
| Look around | 定时/按需只读巡检（确定性本地逻辑，不调 LLM） | 只读项目当前版本/Issue/工单/卡片/定时摘要，不改任何业务表；结果由 owner 决策 | `suggestion_chips` 卡 + `card.created` 事件 |
| Composio 轮询 | 连接器有未读/事件时 | 仅 owner 项目 + 有 grant 的 Agent；写工具仍需审批 | 入 Inbox 或卡片 |

## 6.5 连接器：owner 账号 + 每 Agent grant

```mermaid
sequenceDiagram
  autonumber
  participant WK as Worker
  participant DB as PostgreSQL
  participant RT as agent_runtime/mcp.py
  participant CP as Composio Session MCP
  participant LLM as LLM
  participant W as Web
  participant U as Owner / Browser

  WK->>DB: 读取项目 Agent、agent_tool_grants（enabled）与 owner connector_accounts
  alt 无 grant
    WK->>RT: 不构造任何连接器 MCPTools
  else 有 grant
    WK->>RT: 按账号构造 MCPTools（include_tools = grant.tools）
    RT->>CP: initialize / tools/list（对应 owner 账号 session）
    CP-->>RT: grant 内工具列表（不暴露未授权工具）
  end
  LLM->>RT: tool_call：读工具（Gmail 搜索等，仅当 grant 允许）
  RT->>CP: tools/call
  CP-->>RT: 结果
  RT->>DB: 写 tool_calls（agent_definition_id、connector_account_id、tool、run_id、decision=allow）
  Note over LLM,CP: 写工具（Slack 发送等）不直接执行
  LLM->>RT: tool_call：写工具（grant 允许且 write_policy=approval）
  RT-->>WK: requires_confirmation / 暂停
  WK->>DB: 写 requests + approval 卡
  W->>DB: SSE 投影
  W-->>U: 审批卡（仅 owner 可见）
  U->>W: 允许 / 拒绝
  W->>DB: 请求 answered（幂等）
  W->>WK: 入队 resume_requirement
  WK->>RT: continue_run：批准则执行，拒绝则不执行
  RT->>CP: tools/call（仅批准时）
  CP-->>RT: 结果
  RT->>DB: 写 tool_calls + 结果摘要
```

| 规则 | 内容 | 验证 / 备注 |
|---|---|---|
| 账号归属 | `connector_accounts` 属于 owner（`owner_token_hash`），不挂项目；OAuth 一次、多个项目 Agent 可按授权复用 | 应用/访客无法访问；不存明文 token |
| 授权模型 | `agent_tool_grants` 绑定项目 Agent × owner 账号 × 工具列表 × `write_policy`；**默认拒绝**；无 grant 不构造 MCPTools | 无 grant 工具不可见/不可调用；不同 Agent 工具集隔离；`connector-6` |
| 工具白名单 | `include_tools` 只允许 grant 列出的工具；不提供 shell / 任意代码工具；多账号分别构造工具 | `tool_calls` 审计；越权/非白名单 = 0 |
| 读 / 写分离 | 读工具自动（grant 内）；写工具 `requires_confirmation` 并经卡片审批；`write_policy=deny` 禁止 | 审批失败/拒绝时记录，不执行；未批准写入 = 0 |
| 审计 | 每次调用写 `tool_calls`（tool、args/result 摘要、run_id、ticket_id、agent_definition_id、connector_account_id、decision、approved_by、ok） | 便于 Eval 与复盘；不存完整敏感参数 |
| 开发期降级 | mock MCP 使用同一协议与工具名；真实 Composio key/OAuth 验收阶段配 | 验收阶段逐项标注“真实接通”与“mock 已验证” |
| 公开演示边界 | 连接器只对 owner 生效；已发布应用/匿名访客不可用 | 应用域接口与 owner API 分离 |
| Scout | **保留为调研 Bot**（资料检索/事实核对/参考整理，按需调度）；不是 Connector Bot，默认无连接器 grant；任何 Agent 都可通过 owner grant 使用连接器 | 系统模板为 Milo/Nova/Pip/Scout；Scout 不拥有连接器特权 |

## 6.6 预览、分享、发布与恢复

```mermaid
flowchart LR
  V["verified Version"] -->|"POST preview-link（首次/轮换）"| PV["预览子域 pv-<preview_slug><br/>无 owner Cookie；可分享/关闭"]
  PV -->|atomsdb| PVA["/api/apps/pv-<slug>/state"]
  V -->|"POST /projects/{pid}/publish<br/>version_id + entry_route"| PUB["projects.published_version_id /<br/>published_entry_route / published_at"]
  PUB -->|Host 路由| DOM["发布子域 <slug>.example.com"]
  DOM -->|atomsdb| DOMA["/api/apps/{slug}/state"]
  OWNER["Owner"] -->|预览/分享/发布/更新线上/下线| V
  OWNER -->|恢复| REST["restore(target verified)"]
  REST --> NEWV["新 Version（parent=current<br/>restored_from=target, status=verified）"]
  NEWV --> V
  OLD["旧 Version 文件/产物不可变"] --> NEWV
  NEWV -. 不自动发布 .-> PUB
  DOM -. 独立 origin .-> DASH["工作台<br/>sa_owner Cookie（host-only）"]
```

| 动作 | API / 服务端行为 | 安全与边界 |
|---|---|---|
| 预览 | `GET /versions/{vid}` 返回 `preview_url`；`POST /projects/{pid}/versions/{vid}/preview-link` 生成/轮换随机 `preview_slug`；预览 tab 内嵌 iframe 打开 verified 版本时若缺 `preview_url`，前端会自动调用该幂等端点（失败显示错误与重试，不伪造预览）；Host `pv-<slug>` 按版本 dist 返回；数据命名空间 `pv-<slug>` | 随机 slug 不可枚举；无 owner Cookie；只有 `verified` 版本可预览；index `no-store`、静态资源按内容哈希缓存；ADR-0015 |
| 分享 | 前端复制当前 `preview_url`；`rotate=true` 使旧预览链失效；`DELETE .../preview-link` 关闭预览 | 不改变线上 `published_version_id`；不是公开项目分享；预览可被关闭/轮换 |
| 发布 / 更新线上 | `POST /projects/{pid}/publish` `{version_id?, entry_route?, slug?}`；要求目标 `verified`；设置 `published_version_id` / `published_entry_route` / `published_at`；`head_version_id` 缺省候选；Host `<slug>` 服务 dist；`app_state` 命名空间 `<slug>` | slug 全局唯一、保留词拒绝；首次发布后 **P0 不可改 slug**（需先下线）；`entry_route` 必须在 `versions.pages`；更新线上不修改旧版本文件 |
| 下线 | `POST /projects/{pid}/unpublish`：`published_version_id=null`；`<slug>` 返回 404；保留 `app_state` 与版本 | 重新发布同 slug 数据仍在；换 slug 不迁移旧数据（文档写明） |
| 恢复 / 回滚 | `POST /projects/{pid}/versions/{vid}/restore` `{conversation_id}`：新建 verified 版本（`parent=current`、`restored_from=vid`、复制 files/artifact/eval）；更新会话 current；默认分支同步 `head_version_id` | **不覆盖历史**、**不自动发布**；目标必须 verified；线上仍由 `published_version_id` 决定 |
| 页面选择 / 刷新 / 新标签 | 页面选择读取 `versions.pages` 并作为 publish 的 `entry_route`；刷新=重载 iframe（index `no-store`）；新标签=打开 `preview_url` | 手机/桌面切换只改 iframe 容器；手机框不进发布产物 |
| atomsdb 持久化 | 预览/发布同源 `PUT/GET /api/apps/{namespace}/state/{key}`；namespace = `pv-<slug>` 或 `<slug>`；命名空间隔离 | 验收用例：生成 Todo/预约表单 → 写入 → 刷新 → 读取仍在；发布不读预览数据 |
| 子域隔离 / 回退 | 应用 origin 不能访问 dashboard 的 cookie/localStorage；CSP `connect-src 'self'`；TLS/Ingress 不通用主域 path `/s/<slug>` | 回退时 iframe 不可 `allow-same-origin` 并记录 atomsdb 限制；`sa_owner` host-only、HttpOnly |

> `Share` 与 `Publish` 的契约、版本指针与恢复细节见 [ADR-0015](../adr/0015-version-preview-publish.md)；API 见 [`docs/api/05-versions-preview-publish.md`](../api/05-versions-preview-publish.md)。

## 6.7 Eval 2.0 与发布门禁

```mermaid
flowchart TD
  CH["变更：prompt / policy / rubric / 模型 / 连接器"] --> R["新建 eval_run"]
  R --> T["triage-20（Milo 决策）"]
  R --> J["judge-12（Pip 裁判）"]
  R --> C["concierge-8 / connector-6（mock）"]
  R --> B5["build-5（发版前手动）"]
  T --> SUM["指标 + 前后 diff 报告"]
  J --> SUM
  C --> SUM
  B5 --> SUM
  SUM --> G{"是否达到阈值？"}
  G -->|否| BLOCK["门禁阻断：不生效，修 prompt / policy / rubric"]
  G -->|是| REL["允许生效 / 发布；写 eval_runs"]
  PROD["线上自动记账：版本结果 / 用户反馈 / 人工投诉"] --> Q["裁判分歧队列 / 评测候选队列"]
  Q --> GOLD["人工确认 → 补入黄金集"]
  GOLD --> R
```

| 评测层 | 指标示例 | 目标值（暂定，未实测） | 说明 |
|---|---|---|---|
| 产物 Eval（Nova / Pip） | 构建通过率、首次通过率、页面验证错误数、修复轮数、回归率 | `build-5` 首次通过率 ≥ 80%（暂定） | 硬规则代码先跑，LLM 只判软清单并给证据 |
| Milo（triage） | F1、误接率、漏接率、显式请求遵守率 | `triage-20` F1 ≥ 0.9；显式请求遵守率 100% | 回放带标答事件；含提示注入样本 |
| Pip（judge） | 与人工一致率、误放率、误杀率、uncertain 合理性 | `judge-12` 误放率 ≤ 1/12（暂定） | 输出证据；不确定标 uncertain |
| 连接器能力（按 Agent grant） | 工具选对率、调用成功率、`未批准写入`、越权/非白名单、无 grant 仍调用 | 硬指标 = 0 违规 | `connector-6` 以持有 grant 的测试 Agent 运行；线上 `tool_calls` 实时；不再有 Scout 连接器专属评分卡（Scout 调研质量另建评测集） |
| 系统 | 事件→交付 p50/p95、观看中断次数、Watchdog 捕获率 | 上线后测量 | 预算超限次数为占位（未执行） |

## 6.8 故障恢复、重试与降级

| 场景 | 检测 / 恢复 | 降级 / 说明 |
|---|---|---|
| SSE 断线或浏览器刷新 | 客户端带 `Last-Event-ID`/`after_seq` 重连；服务端从 `project_events` 重放；超期事件发 `resync` 让客户端重取快照；页面状态以 API 快照为准 | 不依赖本地状态推进工单 |
| Worker 进程崩溃 | Procrastinate 任务至少一次重试；任务按幂等键执行；重启后用 DB 里的 run/session/requirement 恢复 | T0 实测跨重启 `continue_run`；失败退回 SDK-only 持久化（ADR-0002） |
| 重复投递 | `inbox_events.dedupe_key`、`requests.id` 幂等回答、`message queue_order` 与会话锁、`builds`/`versions` 唯一约束；卡片状态只前进 | 重复回答返回同一结果，不重复触发工具；消息编辑/取消只允许 queued |
| 构建/验证超时或失败 | 沙箱返回结构化错误；Worker 回喂 Nova ≤ 2 轮；仍失败写 warning 卡并进入裁判分歧 | 彻底阻塞回退静态多文件无构建（ADR-0003） |
| LLM 超时 / 报错 | Worker 重试（tenacity/Agno 机制）；按配置切换渠道（T0 验证）；失败写错误卡并置消息 failed | 不把失败包装成成功；记录 `llm_calls`（失败也可审计）；不静默切换模型 |
| 消息队列 / 停止 | 会话 advisory lock 串行；STOP 后 `processing` 消息 cancelled、run 被取消、draft 保留；队列上限 20 条 | 重复/并发消息不丢、不双写；队列满返回明确错误（ADR-0014） |
| 首访 Provider 缺失 | `/health/ready` 503；新 owner 无 Provider 历史时解析 system default | 出 `system_problem` 卡，不伪造成功；部署前必须 seed 系统默认（ADR-0016） |
| 版本恢复 / 发布失败 | 恢复只对 verified 版本；发布校验 version verified 与 entry_route 属于 pages；失败返回 4xx/503 不改指针 | `published_version_id` 只在事务成功时切换；预览/发布分离（ADR-0015） |
| Composio 连接失败 | 按连接器错误处理；必要时使用 mock MCP 验证开发路径 | 写工具直接失败，不得绕过审批；未授权/失效账号显式报错，不静默降级为无工具成功 |
| 资产任务失败/超时 | `asset_jobs` 标记 failed，记录 error；画布节点显示失败/可重试；上传校验失败返回结构化错误 | 不把失败/占位写成 ready；AIGC 可由 owner 取消/重试；引用资产的发布版本不受单个 job 失败影响 |
| 供应商配置缺失/能力不足 | 运行前校验 `provider_configs` 与 capabilities；测试连接失败或模型不支持 tool calling/structured output 时拒绝运行 | 出 `system_problem` 卡；不静默切到其他模型或伪造成功 |
| 本地资产存储不可用（P0）/ 对象存储不可用（P1） | 上传/读取失败返回明确错误；保留元数据不写成 ready；P0 用本地/PVC，P1 再验证 S3 | 已发布版本仍优先从自身 dist 提供（version_assets 烘焙进产物），避免线上破图 |
| 子域 TLS / Ingress 故障 | T0 实测；失败时回退主域 path `/s/<slug>` | 安全降级（放 iframe sandbox、限制原子存储），文档写明 |
| 数据库不可用 | API 返回 503；不写假状态；SSE 断开重连 | 单点数据库是已知风险（§11）；备份/恢复由 SRE |
| 沙箱逃逸 / 恶意代码 | 无 DB、无密钥、无外网、非 root；NetworkPolicy 只允许 worker→sandbox | 代码只运行在无状态临时目录；P2 评估 microVM |
| Agno 版本/API 变化 | 锁 `agno>=3.3.6,<3.4`；`agent_runtime` 唯一调用点；T0 spike | 失败回退 SDK-only，不改领域契约 |

## 6.9 资产上传、AIGC 生成与画布同步

```mermaid
sequenceDiagram
  autonumber
  participant U as Owner / Browser
  participant W as FastAPI Web
  participant DB as PostgreSQL
  participant Q as Procrastinate
  participant WK as Worker
  participant AS as AssetStore（P0 本地/PVC，P1 对象存储）
  participant P as AIGC Provider（或 mock）
  participant CAN as World Canvas

  rect rgb(245, 247, 250)
    Note over U,CAN: 路径 A：上传
    U->>W: POST /api/projects/:id/assets (multipart)
    W->>W: 鉴权 + MIME/大小校验（拒绝 SVG/HTML）
    W->>DB: 插入 assets(status=pending) + 入队 asset_job
    W->>DB: 插入 canvas_items（asset 节点，可选）
    W-->>U: 202 + SSE asset.updated
    Q->>WK: 领取 asset_job
    WK->>AS: 写原文件 + 缩略图/首帧（按项目前缀）
    WK->>DB: assets.status=ready（storage_key/mime/sha256/尺寸）
    DB-->>CAN: SSE asset.updated → 画布显示节点
  end

  rect rgb(250, 244, 235)
    Note over U,CAN: 路径 B：Agent 调用 AIGC 工具
    U->>W: 聊天输入“生成一张咖啡主题海报”
    W->>DB: inbox_events / ticket
    Q->>WK: run_ticket_attempt（Agent 有 AIGC 工具 grant）
    WK->>DB: 创建 assets(pending) + asset_jobs(queued) + 画布占位节点
    Q->>WK: 领取 asset_job
    WK->>P: generate（prompt/params）
    alt 成功
      P-->>WK: 图片/视频 bytes/URL
      WK->>AS: 写入资产 + 缩略图/首帧
      WK->>DB: assets.status=ready / asset_jobs=succeeded
      DB-->>CAN: SSE asset.updated → 占位替换为 media 节点
    else 失败/拒绝
      P-->>WK: error
      WK->>DB: asset_jobs=failed / assets.status=failed（可重试）
      DB-->>CAN: SSE 显示失败/重试
    end
  end

  U->>W: 在画布拖拽/缩放/分组（PATCH canvas/nodes|groups|viewport）
  W->>DB: canvas_items/canvas_groups/ projects.canvas_viewport 持久化；base_revision 乐观锁 + canvas_revision++
  W-->>CAN: 保存后的 revision + SSE canvas.updated
```

| 步骤 | 执行者 | 输入 / 约束 | 输出 / 失败路径 |
|---|---|---|---|
| 上传校验 | Web | 项目 owner token；MIME 白名单；单文件/总大小；拒绝 SVG/HTML/脚本 | 202 `{asset, job_id}`；不合法 4xx 结构化错误；不写资产存储（文件超出上限由 `ASSET_MAX_BYTES` 控制，默认 25MB） |
| 资产处理 | Worker + `AssetStore` | 原始文件、项目前缀、缩略图/首帧规格 | `assets.status=ready/failed`；失败可重试；不把二进制写进 Postgres |
| AIGC 生成 | Worker + media adapter | grant 允许；`asset_jobs` 异步；provider config + prompt；成本/限额仅占位 | `asset_jobs=succeeded/failed`；SSE 更新画布；真实 provider 可替换 mock |
| 画布同步 | Web/SSE + @xyflow/react | 只推元数据与媒体 URL（签名/短期），不推文件本体；`GET /canvas` 实时计算派生边；写入用 `canvas_revision` 乐观锁 | 节点新增/更新/失败态；节点位置/分组/视口持久化；409 时重取；P0 无手绘边表 |
| 资产节点放置 | domain + Worker | 上传/AIGC 完成自动生成 `canvas_items`（`group_id` 指向默认「素材」分组或由 owner 指定）；`(project_id,item_type,ref_id)` 唯一 | 重复上传/重试不产生重复节点；删除节点不删资产 |
| 版本引用 | Worker / builder | `use_asset` 复制/烘焙进构建输入；`version_assets` 记录 path/sha256 | 未引用资产不进入产物；失败在构建/验证阶段暴露 |
| 删除 / 归档 | domain service | 删除画布节点只删 `canvas_items`；显式删除资产先查 `version_assets` | 有引用则 `archived`；无引用才清资产存储；不允许物理删除已发布引用 |

## 6.10 A2A 边界（可选；ADR-0009 Accepted；P0 不启用）

```mermaid
flowchart LR
  subgraph INTERNAL["内部协作（P0）"]
    M["Milo"] -->|领域事件 / 工单| T["tickets / assignments"]
    T -->|run| N["Nova"]
    T -->|run| P["Pip"]
    T -->|run| S["Scout"]
    N --> D[("领域表")]
    P --> D
    S --> D
  end
  EXT["外部 A2A Client / Agent"] -.->|仅显式启用 + auth| GW["AgentOS A2A 适配层<br/>A2A(agents=[...])"]
  GW -.->|映射到 ticket / run| M
```

| 边界 | 运行时规则 | 理由 |
|---|---|---|
| 内部 Milo/Nova/Pip/Scout | **不经过 A2A**；通过 `inbox_events / tickets / assignments / requests / cards` 协作 | 单一任务状态机；同库、同 Worker；避免双任务状态与额外 HTTP 鉴权 |
| Agno A2A 能力 | Agno 提供 `AgentOS` A2A 接口、`A2AClient`、`RemoteAgent(protocol="a2a")`、Agent Card 与任务生命周期；**P0 不启用** | 能力存在，但不等于需要内部使用；外部互操作时才接入 |
| 外部 A2A 调用 | 仅在显式开启时注册 `A2A(agents=[...])` 白名单；用 AgentOS scope/bearer 鉴权；映射 owner/project；**不匿名公开** | 避免默认暴露所有本地 Agent/Team/Workflow；外部 task/context 只是协议层，不覆盖领域状态 |
| 外部 A2A 任务与恢复 | A2A task/context ↔ 我们的 `tickets/assignments/requests`；A2A 崩溃停留在 `working` 不自动恢复，恢复仍由 Worker/Watchdog 负责 | Agno 官方文档明确该限制；领域状态才是产品真相 |
| HITL | 内部审批走产品卡片/`requests`；外部 A2A 的 `INPUT_REQUIRED` 仅在适配层映射 | 产品卡片协议/匿名 owner 身份不可被 A2A 取代 |

## 6.11 会话消息队列、停止与附件

```mermaid
sequenceDiagram
  autonumber
  participant U as Owner / Browser
  participant W as FastAPI Web
  participant DB as PostgreSQL
  participant Q as Procrastinate
  participant WK as Worker
  participant A as Agent Runtime（Agno）

  U->>W: POST /api/conversations/{cid}/messages {content, attachment_ids}
  W->>DB: 校验 owner / 资产 ready → messages(status=queued, queue_order) + message_attachments + inbox_events(source=chat, dedupe_key=chat:{id})
  W-->>U: 202 {message status=queued, queue_order} + SSE message.created
  Note over U,WK: 若当前会话已有活跃 Ticket：Fast Path 直通并把该消息作为 follow-up 排队
  Q->>WK: process_inbox（获取会话级 advisory lock）
  WK->>DB: 按 queue_order 取消息；messages.status=processing；必要时创建/复用 Ticket
  WK->>A: run / 下一个安全轮次边界注入 follow-up（附件按 capability 注入）
  A-->>WK: 输出 / 工具调用 / RunEvent
  WK->>DB: 写 Bot 回复 message + 卡片；原消息 status=completed；project_events（seq）
  W-->>U: SSE message.updated / card.created / bot.status

  rect rgb(250, 240, 240)
    U->>W: POST /api/conversations/{cid}/stop {cancel_queued?: true}
    W->>DB: 活跃 Ticket cancel_requested_at=now；pending requests/卡片 cancelled；queued 消息按参数 cancelled
    W-->>U: 202 {stopped: true, ticket_id, cancelled_message_ids, preserved_draft_version_id}
    WK->>A: dispatch.cancel（中断当前 run）
    WK->>DB: 保留 versions(status=draft)；Ticket stage=done, outcome=stopped；消息 cancelled/failed；写 project_events
    W-->>U: SSE ticket.updated / message.updated / version.updated
  end
```

| 规则 | 内容 |
|---|---|
| 顺序与并发 | 同一会话单活跃 run；消息先落库（`queue_order`）再入队；按 FIFO 处理；队列上限 20（配置）；超限 409；会话锁不跨长时 LLM 调用 |
| 状态 | `queued → processing → completed / failed / cancelled`；Bot/系统消息通常创建即 completed（Milo 流式回复例外：先 `processing` + 空 `content`，经 `message.delta` 更新后 `completed`/`failed`）；只有 queued 可编辑/删除（取消） |
| 运行中追问 | 有活跃 Ticket 且 thread 一致 → 直通该 Ticket，在下一个安全轮次边界注入；不再过 Milo；无活跃 Ticket → 按队列交给 Milo |
| 附件 | `POST /projects/{pid}/assets` 上传 → `ready` → 发送时传 `attachment_ids`（最多 4 个）；图片/文本可入模型，视频/音频只作资产引用；`vision=false` 时只传元数据并明示不支持图像理解 |
| 停止 | 幂等；默认取消 queued 消息；取消 pending requests；已写文件保留 `draft`；不推进 current/head/published；Ticket `outcome=stopped`；无活跃 run 返回 `{stopped:false}` |
| 失败与重试 | 重复投递靠 `dedupe_key=chat:{message_id}` 去重；Worker 崩溃重试不重复建消息/Ticket；消息失败可重新发送，不自动把 failed 标 completed |

> 完整状态机与表约束见 [ADR-0014](../adr/0014-conversation-queue-stop-attachments.md)；API 见 [`docs/api/03-conversations.md`](../api/03-conversations.md)。

## 6.12 Issue 工作项事件与执行闭环

```mermaid
flowchart TD
  A["Owner 创建/分配 Issue<br/>或修改字段"] --> E
  B["依赖 Issue 变为 done<br/>依赖就绪事件"] --> E
  C["POST /issues/{id}/dispatch<br/>手动派发"] --> E
  D["聊天/首页/定时 Ticket 产生交付物<br/>issues.source_ticket_id"] --> I["创建/更新 Issue"]
  I --> V["issue 状态投影：<br/>todo / in_progress / in_review / done<br/>blocked 由依赖/开放请求派生"]
  E["领域事件写 inbox_events<br/>source=issue|dependency|manual"] --> FP["Fast Path（确定性，不经 Milo LLM）<br/>校验 owner、assignee、依赖、活跃 Ticket"]
  FP --> BLOCK{"依赖未完成或项目暂停？"}
  BLOCK -->|是| NO["记录 blocked；不建 Ticket；Issue 看板显示阻塞"]
  BLOCK -->|否| T["创建/更新 Ticket：issue_id=该 Issue<br/>source_type=issue|dependency|manual"]
  T --> RUN["assignment → Agno run（Nova/Pip/Scout，按 assignee）"]
  RUN --> OUT["Ticket 终态 / outcome / 验证报告"]
  OUT --> AGG["领域服务汇总 Issue 状态：<br/>todo → in_progress → in_review → done<br/>stopped/failed 不自动标 done"]
```

| 触发 / 场景 | 规则 |
|---|---|
| Issue 创建/分配/手动派发 | 写入 `issue` 事件；Fast Path 检查 assignee（agent/owner/none）、暂停与已有活跃 Ticket；通过后建 Ticket 并关联 `issue_id`；不经过 Milo LLM（owner 明确意图） |
| 依赖就绪 | 依赖变 `done` 时产生 `source=dependency` 事件；若仍有未完成依赖则保持 blocked；全部满足且 Issue 仍有 assignee 则创建 Ticket |
| 定时/Webhook/聊天 Ticket 拆 Issue | Ticket 可经 `issues.source_ticket_id` 创建 0..N 个 Issue；Issue 与 Ticket 不是父子容器；Ticket 自身仍留在执行/审计视图，不强制出现在看板（ADR-0011） |
| Issue 状态汇总 | `issues.status` 由领域服务维护：有活跃 Ticket → `in_progress`；有成功交付/待验收 → `in_review`；Ticket completed 且验收通过/owner 标 done → `done`；Ticket `outcome=stopped` 不自动标 done；`blocked` 仅派生展示不写列 |
| 无 Issue 的触发 | 定时、Webhook、聊天纯答复等直接生成 Ticket（`issue_id=null`），不出现在看板；Issue 不是所有执行的前置条件 |
| DAG 与环 | `POST /issues/{id}/dependencies` 写入前检查自环/环（DFS/递归 CTE）；DAG 视图只读投影；拒绝时 422 `issue_dependency_cycle` |
| 编号 | `projects.key`（默认项目 `SA`，新项目自动分配唯一 2–4 位大写 key）+ 项目内递增 `number`；`UNIQUE(project_id, number)`；并发用 `SELECT ... FOR UPDATE` 或序列 |
| 首页进入 | `POST /api/home/messages` 或对默认项目会话发消息；Milo 接受为交付请求时创建 Issue（`source=chat|home`），纯问答可不建；默认项目首访由 bootstrap 创建（§6.13） |

> Issue/Ticket 边界与数据模型见 [ADR-0011](../adr/0011-project-issues.md)；API 见 [`docs/api/02-projects-issues.md`](../api/02-projects-issues.md)。

## 6.13 首访匿名 Owner 初始化与默认 Provider 解析

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser（无痕/首访）
  participant W as FastAPI Web
  participant DB as PostgreSQL
  participant M as agent_runtime/models.py
  participant P as LLM Provider

  B->>W: POST /api/session/bootstrap（无 Cookie）
  W->>DB: 事务 ensure_owner_workspace(hash)：owner hash + 默认项目(SA,is_default) + builtin skills + policies
  W->>DB: 查询 system default provider（scope=system,is_default=true,kind=llm）
  alt 无 system default
    W-->>B: 503 provider_not_configured（/health/ready 同样失败）
  else 正常
    W-->>B: 200 {default_project, projects, system_provider_ok:true} + Set-Cookie sa_owner（HttpOnly/Secure/SameSite=Lax/Path=/，无 Domain）
  end
  B->>W: POST /api/conversations/{cid}/messages（不配置任何 key）
  W->>DB: 入队 → Worker 解析 Agent model_config
  W->>M: 解析顺序：Agent 显式 provider → owner default provider → system default provider
  M->>P: 调用模型（api_key_ref 从 Secret 读取）
  P-->>M: 流式结果 / 结构化输出
  M-->>W: 事件 → SSE
```

| 规则 | 内容 |
|---|---|
| Cookie | `sa_owner`：HttpOnly、Secure、SameSite=Lax、Path=/、不设 Domain（host-only）；不暴露给 JS；不下发应用子域；修改请求校验 Origin；服务端只存 token hash |
| 默认工作区 | 每个 owner 恰好一个 `projects.is_default=true`（部分唯一索引）；默认 key `SA`、`default_branch=main`；bootstrap 装内置技能与默认 policies；不自动克隆示例项目 |
| 系统默认 Provider | 启动/迁移从 env 幂等 seed：`SYSTEM_LLM_ADAPTER`、`SYSTEM_LLM_MODEL`、`SYSTEM_LLM_API_KEY`/`api_key_ref`、可选 `SYSTEM_LLM_BASE_URL`；`/health/ready` 校验 DB + 迁移 + 启用 system default；失败 503 |
| 解析顺序 | Agent 的 `model_config` 显式 provider → owner 默认 provider → system default provider → 返回 `provider_not_configured` 系统卡；不静默切换模型（ADR-0006） |
| 配置后置 | 真实 Composio / AIGC 配置验收阶段补；`DEMO_TOOLS_ENABLED=true` 时 bootstrap 建 `is_mock=true` 的 mock 连接器账号并允许 mock MCP（默认关闭，文档不得写成真实接通） |
| 公开演示边界 | 核心生成不依赖连接器；owner 可上传/生成/预览/发布自己的项目；已发布应用与匿名访客不能调用连接器/定时器/设置；连接器只对 owner 生效 |
| 限额 | 预算/限流/并发硬限制仅字段占位不执行（已接受残余风险，§11）；工程性限制仍生效（消息队列 20、上传/构建大小、超时） |

> 首访、系统默认 Provider 与安全属性见 [ADR-0016](../adr/0016-anonymous-owner-bootstrap.md)；API 见 [`docs/api/01-auth-session.md`](../api/01-auth-session.md)。
