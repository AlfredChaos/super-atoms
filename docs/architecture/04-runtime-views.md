# 6. 运行时视图

> **对应 ARC42 §6**；描述跨容器的动态行为。全局规则：**Web 只做控制面/SSE/入队；Worker 执行长时 Agent run、构建编排、资产任务与 Eval；所有任务至少一次投递，必须幂等；领域表是产品真相，Agno 表是执行真相。**

## 6.1 事件接入、Fast Path 与 Milo 决策

```mermaid
flowchart TD
  S["来源：聊天 / Schedule tick / Webhook / Composio 轮询"] --> IN["Web 写 inbox_events<br/>dedupe_key 唯一约束"]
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
| 聊天消息（Owner） | 显式请求在 observe/auto 模式下**都有效** | 不在 LLM 侧做权限判断；Fast Path 先验 owner / 暂停 |
| 推断事件（计划、Webhook、轮询） | 只有 `auto` 模式执行；`observe` 只记录 `would_accept` | `decisions.mode/outcome` 落库，Eval 可回放 |
| 同线程后续消息 | 有活跃 Ticket 时可直送 Nova；bot/CI 消息仍进 Milo | 订阅直通不得跳过权限与政策快照 |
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

  U->>W: POST /projects/:id/messages
  W->>DB: messages + inbox_events（dedupe_key）
  W->>Q: 入队 process_inbox
  W-->>U: 202 + SSE 事件流建立
  Q->>WK: 领取 process_inbox
  WK->>DB: Fast Path + Milo 决策（Agno run）
  WK->>DB: 创建 Ticket / assignment（queued→working）
  WK->>LLM: Nova run（文件工具 + Skills）
  LLM-->>WK: tool_calls: list / read / write / delete
  WK->>DB: 写 versions.files 草稿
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
  WK->>DB: 写 artifacts / builds=passed / versions
  WK->>LLM: Pip 清单逐项 judge（带证据）
  LLM-->>WK: eval_report（pass/fail/uncertain）
  WK->>DB: 写 cards（preview / eval_report）+ eval_runs + outbox_messages
  W->>DB: 读取新卡片/事件（按 seq 重放）
  W-->>U: SSE 推送卡片 + 预览缩略图 + 版本
```

| 阶段 | 执行者 | 输入 | 输出 / 副作用 | 失败路径 |
|---|---|---|---|---|
| 草稿 | Nova（Agno run，文件工具） | Ticket 目标、验收清单、记忆摘要、当前版本文件树、事件 | 文件变更写入 `versions.files`（草稿区） | 超时/超限 → warning 卡 + Eval 记录；不得写已发布版本 |
| 构建 | Worker + builder-sandbox | 文件树、依赖白名单、限制 | `builds` 状态/日志；`artifacts` dist | 结构化错误回喂 Nova；最多 2 轮构建修复 |
| 验证 | Pip + 硬规则 + 无头 Chromium | 版本、构建产物、验证报告 | `eval_report` 卡片；失败清单 | 最多 2 轮修复；仍失败交付 warning 卡并进入裁判分歧候选 |
| 版本 | domain service | 通过验证的文件树 + 产物 + 自检结果 | 新 `versions` 行；版本卡；更新项目记忆 | 不自动发布；发布需要 owner 动作 |
| 通知 | Worker outbox + Web SSE | 事件/卡片 | `outbox_messages`；SSE 事件 | 断线后可重放大致投影（以 DB 为准） |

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
| Look around | 定时/按需只读巡检 | 仅使用被授权 Agent 的只读工具白名单；不自动写入；结果需 owner 决策 | `suggestion_chips` / 摘要卡 |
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

## 6.6 预览、发布与回滚

```mermaid
flowchart LR
  V["通过验证的 Version"] -->|预览| PV["预览子域<br/>pv-ID.alfred-develop.online"]
  PV -->|atomsdb| PVA["/api/apps/pv-ID/state"]
  V -->|Owner 点击发布| PUB["projects.published_version_id"]
  PUB -->|Host 路由| DOM["发布子域<br/>slug.alfred-develop.online"]
  DOM -->|atomsdb| DOMA["/api/apps/slug/state"]
  OWNER["Owner"] -->|发布/回滚/改 slug| PUB
  OLD["旧 Version 内容"] -->|回滚 = 新版本 | V
  V -. 与工作台隔离 .-> DASH["工作台 super-atoms.alfred-develop.online<br/>owner token / cookie"]
```

| 动作 | 服务端行为 | 安全与边界 |
|---|---|---|
| 预览 | Host=`pv-<shortid>` → 按版本 dist 返回；数据命名空间 `pv-*` | 随机 shortid 不可枚举；无 owner cookie；可被 owner 失效 |
| 发布 | `projects.published_version_id` 指向通过版本；Host=`<slug>` 服务 dist + `/api/apps/:slug/state` | slug 唯一、保留词拒绝；旧 slug 变更后 404 |
| 回滚 | 新建 Version 指向旧内容（保留真实版本谱系） | 同样需要构建/发布流；不覆盖历史文件树 |
| 子域隔离 | 应用 origin 不能访问 dashboard 的 cookie/localStorage | 工作台 token 为 host-only；应用响应带 CSP |
| 回退 | 子域 TLS/Ingress 不通时使用主域 path `/s/<slug>` | 安全降级并记录：iframe 不可 `allow-same-origin`、`atomsdb` 限制 |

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
| SSE 断线或浏览器刷新 | 客户端带 last event seq 重连；服务端按项目重放事件；页面状态以 API 快照为准 | 不依赖本地状态推进工单 |
| Worker 进程崩溃 | Procrastinate 任务至少一次重试；任务按幂等键执行；重启后用 DB 里的 run/session/requirement 恢复 | T0 实测跨重启 `continue_run`；失败退回 SDK-only 持久化（ADR-0002） |
| 重复投递 | `inbox_events.dedupe_key`、`requests.id` 幂等回答、`builds`/`versions` 唯一约束；卡片状态只前进 | 重复回答返回同一结果，不重复触发工具 |
| 构建/验证超时或失败 | 沙箱返回结构化错误；Worker 回喂 Nova ≤ 2 轮；仍失败写 warning 卡并进入裁判分歧 | 彻底阻塞回退静态多文件无构建（ADR-0003） |
| LLM 超时 / 报错 | Worker 重试（tenacity/Agno 机制）；按配置切换渠道（T0 验证）；失败写错误卡 | 不把失败包装成成功；记录 `llm_calls`（失败也可审计） |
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

  U->>W: 在画布拖拽/缩放
  W->>DB: canvas_items x/y/w/h/z_index 持久化
  W-->>CAN: 保存后的布局
```

| 步骤 | 执行者 | 输入 / 约束 | 输出 / 失败路径 |
|---|---|---|---|
| 上传校验 | Web | 项目 owner token；MIME 白名单；单文件/总大小；拒绝 SVG/HTML/脚本 | 201/202；不合法 4xx 结构化错误；不写资产存储 |
| 资产处理 | Worker + `AssetStore` | 原始文件、项目前缀、缩略图/首帧规格 | `assets.status=ready/failed`；失败可重试；不把二进制写进 Postgres |
| AIGC 生成 | Worker + media adapter | grant 允许；`asset_jobs` 异步；provider config + prompt；成本/限额仅占位 | `asset_jobs=succeeded/failed`；SSE 更新画布；真实 provider 可替换 mock |
| 画布同步 | Web/SSE + @xyflow/react | 只推元数据与媒体 URL（签名/短期），不推文件本体 | 节点新增/更新/失败态；节点位置持久化 |
| 版本引用 | Worker / builder | `use_asset` 复制/烘焙进构建输入；`version_assets` 记录 path/sha256 | 未引用资产不进入产物；失败在构建/验证阶段暴露 |
| 删除 / 归档 | domain service | 删除画布节点只删 `canvas_items`；显式删除资产先查 `version_assets` | 有引用则 `archived`；无引用才清资产存储；不允许物理删除已发布引用 |

## 6.10 A2A 边界（可选；ADR-0009 Proposed）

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
