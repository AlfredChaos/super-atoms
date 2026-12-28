# 附录 A：原型 v03/v04 对齐复核与缺口关闭（2026-12-28）

> **性质**：对 ARC42 主文档（v1.4）与 `docs/proposal.md` v0.5 的原型复核补充；与主文档冲突时，以本附录引用的 ADR-0010–0016 为准（全部 Accepted）与 [`docs/api/`](../api/README.md) 为准。本附录保留 A.1–A.6 的原型差异记录，并在 A.7 给出 2026-12-28 架构缺口关闭清单。  
> **依据**：`prototype/CONCEPT.md`、`prototype/direction-g.html`、`prototype/screenshots/*`；ADR-0010–0016；API 文档；浏览器实测（1440×900 与 1248×784）中的死按钮/差异项。

## A.1 原型 v03 相对基线的新增面

| 原型面 | 原型内容 | 当前架构缺口 | 处理 |
|---|---|---|---|
| 左侧全局导航 | `首页 / 项目 / 定时 / 智能体 / 技能` + 项目列表（可展开会话） | 旧文档仍写 `首页 / 项目 / 定时 / 团队` | 以原型为准：`团队` 拆为 `智能体`（Bot 配置）与 `技能`（市场/技能库）；`定时` 默认由 Milo 执行 |
| 项目列表 | 项目名/描述/标签、状态（进行中/待确认/已完成/草稿）、优先级、负责人、时间、Issue 进度 | `projects` 只有 id/name/slug/owner/published_version | 增补 `key`、`is_default`、`description`、`status`、`priority`、`tags`、`updated_at`；Issue 进度由 `issues` 投影 |
| 项目详情 + Issues | 看板（待办/进行中/待验收/已完成）、依赖 DAG、Issue 抽屉（优先级/负责人/标签/pt/分支/依赖/验收清单） | 只有内部 `tickets`（mandate/stage/outcome） | 见 A.2：新增 `issues`（项目工作项），`tickets` 保留为通用执行订单；`issue_dependencies`；看板/DAG 为 Issue 投影 |
| 会话级团队 | 右栏概要显示“本会话可调度的智能体”，Milo 固定不可移除；每个会话可配置 | 只有项目级 Agent；无会话级团队表 | 增补 `conversation_agents(conversation_id, agent_definition_id)`；Milo 始终存在；仅该会话调度 |
| 分支 / Git 树 | Issue 的 branch、右栏当前分支与附近提交、文件 tab 分支名 | 只有 `versions` 文件树；无 Git/分支模型 | **逻辑分支/版本谱系**：`branch` 标签 + `versions.parent_version_id`；不运行真实 git（P2 再评估） |
| 定时 | 默认执行者固定 Milo，用户只写任务与时间；Milo 调度 Nova/Pip/Scout | `schedules` 未明确默认执行者 | `schedules` 不提供选择 Agent；到期写 Inbox，由 Milo 建 Issue/分配 |
| 技能市场 | 市场 9 个技能、我的技能库 4 个；分类；来源官方/社区；应用到技能库/移除；Agent 配置勾选 | 无技能目录、安装、绑定表；`skills` 只是 JSON 名列表 | 见 A.3：三层模型 + GitHub 链接安装；Agno `Skills + LocalSkills` 渐进加载 |
| 预览设备 | 桌面/手机切换（仅改宽度，没有手机框） | 已选 iframe；原型缺手机框 | 见 A.4：纯 CSS 手机框 + 390×844 真实 iframe；无新依赖 |
| 文件 tab | VS Code 风格：文件树、tab、面包屑、行号、语法高亮、minimap、状态栏 | 已选 CodeMirror + Shiki；未明确是否 Monaco/编辑能力 | 见 A.4：CodeMirror 6 只读 + `@codemirror/merge`；不引 Monaco；不做 minimap |
| 默认项目 | 原型有项目列表和“新建项目”，但没有显式默认项目标记 | 无默认项目概念 | 自建 `projects.is_default`；owner 初始化创建默认项目；首页提示词进入默认项目并建 Issue |

## A.2 项目与 Issues：自建领域模型，复用组件

**结论**：不嵌入 Plane/Huly/Kaneo/Linear/GitHub Issues；**Issue 与 Bot run、版本、资产、卡片、发布是强绑定的产品对象**，必须由我们自己的领域模型掌握。详见 [ADR-0011](../adr/0011-project-issues.md)（Accepted）。

| 方案 | 结论 | 主要代价 / 不选原因 |
|---|---|---|
| 嵌入 Plane | 不采用 | AGPL-3.0；自托管最低 4GB/推荐 8GB，Web/API/worker/DB/Redis 等一套服务；独立 workspace/project/auth；Issue 与 Agent run/version 仍需同步 |
| 嵌入 Huly / Kaneo / Vikunja 等 | 不采用 | 资源重（Huly 最低 8GB）或产品模型不匹配；增加第二套账号/数据库/权限；许可需评估 |
| 接 Linear API / GitHub Issues | 不用于 P0 核心 | 外部 SaaS/账号依赖，匿名 owner 无法直接用；离线/公网 demo 不可靠；同步方向冲突 |
| **自建 `issues` + 复用组件** | **采用** | 需自己实现看板/依赖/抽屉/编号/权限；但数据与工作流统一，24h 内可控 |

**领域模型要点（建议）**

```mermaid
erDiagram
  PROJECTS ||--o{ ISSUES : "contains"
  PROJECTS ||--o{ TICKETS : "runs"
  ISSUES ||--o{ ISSUE_DEPENDENCIES : "depends_on"
  ISSUES ||--o{ TICKETS : "execution"
  TICKETS ||--o{ ASSIGNMENTS : "attempts"
  TICKETS ||--o{ REQUESTS : "asks"
  TICKETS ||--o{ VERSIONS : "produces"
  TICKETS ||--o{ ASSETS : "references"
  TICKETS ||--o{ ISSUES : "source_creates"
  CONVERSATIONS ||--o{ CONVERSATION_AGENTS : "team"
  AGENT_DEFINITIONS ||--o{ CONVERSATION_AGENTS : "member"

  ISSUES {
    uuid id PK
    uuid project_id FK
    int number
    string key
    string title
    string status
    string priority
    string assignee_type
    uuid assignee_agent_id
    jsonb acceptance_checklist
    jsonb labels
    int estimate
    string branch
    uuid source_ticket_id
  }
  TICKETS {
    uuid id PK
    uuid project_id FK
    uuid issue_id FK "nullable"
    string kind
    string source_type
    uuid source_id
    string stage
    string outcome
    jsonb mandate
  }
  ISSUE_DEPENDENCIES {
    uuid issue_id FK
    uuid depends_on_issue_id FK
  }
```

- **Issue 与 Ticket 并存分工**：Issue 是项目工作项（看板/DAG/验收），Ticket 是任意触发事件的通用执行订单；定时/Webhook/聊天等没有 Issue 的触发直接生成 Ticket（`issue_id=null`）；Issue 事件生成 `ticket.issue_id` 指向该 Issue。
- **引用而非包含**：Issue 1:N Ticket（`tickets.issue_id`）；Ticket 0..1 主 Issue；Ticket 可经 `issues.source_ticket_id` 创建多个 Issue（如 Milo 在定时/聊天 Ticket 中拆出多个项目 Issue）；`assignments.ticket_id`、`requests.ticket_id`、`versions.ticket_id`、`assets.ticket_id`、`tool_calls.ticket_id` **全部保留**，不改为 `issue_id`。
- **两层状态不混用**：`tickets.stage` 是执行状态（queued/working/awaiting_answer/awaiting_review/blocked/failed/done）；`issues.status` 是看板状态（todo/in_progress/in_review/done），由领域服务按关联 Ticket 和 owner 操作汇总；`blocked/waiting` 由依赖/请求派生；`assignments.status` 是一次 attempt 的执行状态。
- 编号：`projects.key`（如 `SY`） + 项目内递增 `issue.number`；并发安全由数据库序列/行锁保证；`UNIQUE(project_id, number)`。
- 依赖：`issue_dependencies` 只存直接边；读取时做拓扑分层（DAG 视图），写入时拒绝自环/环；依赖未完成时卡片显示被阻塞，不进入 worker 可领取集合。
- 复用组件：`@dnd-kit`（看板拖拽，MIT）、`@dagrejs/dagre` + `@xyflow/react`（依赖布局与渲染，MIT）、shadcn/ui（抽屉/表单/标签）、`lucide-react`；不引完整 tracker。
- 默认项目：`projects.is_default` 每个 owner 恰好一个；首次访问/初始化创建（名称可用“默认项目”或“未命名项目”）；首页提交直接在该项目下建 Issue；切换默认需显式操作。
- 会话团队：`conversation_agents` 仅控制该会话可调度 Agent；Milo 固定；项目 Agent 定义仍是全局/项目级配置；不把“会话团队”写成新的 Agent 定义。

## A.3 Skills：链接市场、快照入库、Agno 渐进加载

**结论**：市场存 GitHub 链接，安装时才拉技能子目录并快照到 PostgreSQL；**渐进式发现由 Agno 原生提供**，我们只做选择/物化/租户隔离。详见 [ADR-0012](../adr/0012-skills-marketplace.md)。

| 问题 | 方案 |
|---|---|
| 技能放在哪里 | 市场目录 `skill_catalog`（只存元数据 + `repo_url/path/ref/license`）；用户安装后 `owner_skills`（owner 级快照）；Agent 用 `agent_skill_bindings` 绑定 |
| 为什么不下整个 GitHub 仓库 | 市场只链接；安装只 fetch `SKILL.md` 与 `references/`/`scripts/` 子目录；pin commit；不 clone、不后台同步 |
| 怎么存储 | P0 文本快照存 PostgreSQL `skill_files(path, content, sha256, bytes)`（有大小/数量上限）；媒体资产才走 `AssetStore`（P0 本地/PVC，见 ADR-0010）；不依赖对象存储 |
| 怎么加载 | 每次 run 按绑定集合把技能快照物化到 `run` 级临时目录 → `Skills(loaders=[LocalSkills(tmpdir)])`；run 结束清理；不共享目录 |
| 渐进式加载谁设计 | **Agno 已有**：系统提示只含目录（名称/描述/脚本与引用元数据）；模型按需调用 `get_skill_instructions` / `get_skill_reference` / `get_skill_script`。注意 `LocalSkills` 在 load 时会解析文件，但正文只在工具调用时进入上下文 |
| 我们要建什么 | `skill_catalog` / `owner_skills` / `skill_files` / `agent_skill_bindings`、GitHub 安装器（校验/许可/大小）、materializer（按 run 物化 + 清理）、脚本安全开关 |
| 脚本安全 | GitHub 来源的 scripts 默认不执行；P0 只读 instructions/references；内置受信脚本可按白名单执行；不把远程脚本直接丢 worker |

```mermaid
flowchart LR
  M["技能市场<br/>GitHub 链接"] --> C["skill_catalog<br/>repo/path/ref/license"]
  C -->|应用安装：只取技能子目录| S["owner_skills + skill_files<br/>PostgreSQL 快照"]
  S --> B["agent_skill_bindings"]
  B --> R["run 级 materializer<br/>选中技能 → 临时目录"]
  R --> A["Agno Skills + LocalSkills"]
  A --> T["系统提示：目录元数据"]
  T -->|get_skill_instructions| F["按需加载正文"]
  T -->|get_skill_reference| RF["按需加载引用"]
```

## A.4 预览手机框与文件查看

**预览**：不需要开源预览框架；现有 iframe + 单级子域已足够。生产预览 tab 的移动模式加**纯 CSS/SVG 手机外框**（推荐），内部 iframe 保持 390×844 真实视口；外层只在右栏内缩放。开源设备框组件（如 `react-device-frameset`，MIT，较旧）仅作备选，不值得成为 P0 依赖。详见 [ADR-0013](../adr/0013-preview-files-open-source.md)。

**文件**：原型是 VS Code 风格只读视图；采用 **CodeMirror 6（`@uiw/react-codemirror`，MIT）+ `@codemirror/merge`（MIT）**。不引 Monaco（MIT 但体积/worker 重；等未来需要手动编辑 + IntelliSense 时再评估）；生产不做 minimap（原型里的 minimap 仅保留为视觉稿，不上生产）；Shiki 不用于文件 tab，避免重复高亮依赖。文件树用自建轻量组件 + `lucide-react`；大文件树再考虑 `react-arborist`。

## A.5 对象存储降为 P1

- P0 保留 `AssetStore` 抽象，使用 `LocalDirAssetStore`（`DATA_DIR` / 共享 PVC）；Web 与 Worker 跨 Pod 时必须共享 PVC，否则单副本运行并写明限制。
- P1 再接 S3-compatible（MinIO/平台 bucket）；切换只换 `AssetStore` 实现与 `ASSET_STORE` 配置，API/表不变。
- PostgreSQL 仍只存资产元数据与 `storage_key`；媒体二进制不塞 JSONB；上传校验/版本钉住/发布烘焙规则不变。详见 [ADR-0010](../adr/0010-p0-asset-storage.md)（Accepted）。

## A.6 待确认 / 需拍板

| 项 | 处理 | 状态 |
|---|---|---|
| Issue（项目工作项）与 Ticket（通用执行订单）分工；加 `issue_dependencies` / `projects.is_default` | [ADR-0011](../adr/0011-project-issues.md) + 04 §6.12 + API 02 | Accepted |
| 技能快照存 DB，不存对象存储；GitHub 来源脚本默认不可执行 | [ADR-0012](../adr/0012-skills-marketplace.md) | Accepted |
| 预览手机框纯 CSS；文件用 CodeMirror 6，不引 Monaco；不做 minimap | [ADR-0013](../adr/0013-preview-files-open-source.md)；原型 minimap 仅作原型 | Accepted |
| 逻辑分支/版本谱系代替真 git；会话级团队 `conversation_agents`；定时默认 Milo；恢复/发布规则 | [ADR-0015](../adr/0015-version-preview-publish.md) + 04 §6.6/§6.12 + API 05 | Accepted |
| 对象存储 P0 本地/PVC、P1 S3 | [ADR-0010](../adr/0010-p0-asset-storage.md) | Accepted |
| 会话消息队列、STOP、附件；首访 bootstrap/系统 Provider | [ADR-0014](../adr/0014-conversation-queue-stop-attachments.md) / [ADR-0016](../adr/0016-anonymous-owner-bootstrap.md) + 04 §6.11/§6.13 + API 01/03 | Accepted |

## A.7 架构缺口关闭清单（2026-12-28）

> 对照：对原型与架构文档的浏览器/文档复核发现 10 类缺口；本节逐项给出承接文档与 API，确保「原型功能都有契约」。

| # | 复核缺口 | 关闭决定 | 承接文档 |
|---|---|---|---|
| G1 | 会话消息队列/停止/附件语义缺失；原型 composer 为静态 div | 消息先落库（`queued`/`queue_order`）、会话锁串行、运行中追问直通活跃 Ticket、STOP 保留 draft、附件复用资产（`message_attachments`） | [ADR-0014](../adr/0014-conversation-queue-stop-attachments.md)、03 §5.4/§5.5.5、04 §6.11、API [`03-conversations.md`](../api/03-conversations.md) |
| G2 | 版本/分支/会话 head/恢复没有数据模型与 API | `versions.status/branch/parent/restored_from/pages/preview_slug`、`projects.head_version_id/default_branch/published_*`、`conversations.current_branch/current_version_id`；恢复新建 verified 版本、不覆盖历史、不自动发布 | [ADR-0015](../adr/0015-version-preview-publish.md)、03 §5.4.6/§5.5.6、04 §6.6、API [`05-versions-preview-publish.md`](../api/05-versions-preview-publish.md) |
| G3 | Issue 创建/分配/依赖就绪未接入运行时与 API；Issue/Ticket 混用风险 | 领域服务写 `inbox_events(source=issue|dependency|manual)` + 广播 `issue.dispatched` → Fast Path 建/更新 Ticket（`ticket.issue_id`）；Issue 状态由领域服务汇总；DAG 环检测 | [ADR-0011](../adr/0011-project-issues.md)、03 §5.4.6、04 §6.1/§6.12、API [`02-projects-issues.md`](../api/02-projects-issues.md) |
| G4 | 画布无连线/分组/视口模型与实时同步契约 | 画布连线为只读派生边（不存 `canvas_edges`）；`canvas_groups` + `canvas_items.group_id`；`projects.canvas_viewport/canvas_revision` 乐观锁；SSE `canvas.updated` | [ADR-0007 §4](../adr/0007-world-canvas-assets.md)、03 §5.4.3/§5.4.6、04 §6.9、API [`06-canvas-assets.md`](../api/06-canvas-assets.md) |
| G5 | Share 与 Publish 边界/预览链接/更新线上/页面选择未定义 | Share=复制预览链接（`pv-<preview_slug>`，可轮换/关闭）；Publish=稳定短域 `<slug>`；更新线上=重新 publish；页面选择取 `versions.pages`；slug 首次发布后 P0 不可改；atomsdb 持久化验收 | [ADR-0015](../adr/0015-version-preview-publish.md)、04 §6.6、API [`05-versions-preview-publish.md`](../api/05-versions-preview-publish.md) / [`09-apps-runtime.md`](../api/09-apps-runtime.md) |
| G6 | 首访匿名 owner 无系统默认 Provider / 种子数据不确定 | `POST /api/session/bootstrap`（HttpOnly host-only Cookie、默认项目、内置技能、幂等）；`provider_configs(scope=system)` 从 env seed；解析 Agent→owner→system；`/health/ready` 检查；不自动克隆示例项目 | [ADR-0016](../adr/0016-anonymous-owner-bootstrap.md)、03 §5.2.2、04 §6.13、05 §8、API [`01-auth-session.md`](../api/01-auth-session.md) |
| G7 | 首页 → 默认项目 → Issue 的契约与新建项目流程 | bootstrap 创建默认项目；`POST /api/home/messages` 或默认项目会话消息；Milo 接受为交付时创建 Issue（纯答复可无 Issue）；新建项目 API 返回项目并跳转；项目 key 唯一 | [ADR-0011](../adr/0011-project-issues.md)、[ADR-0016](../adr/0016-anonymous-owner-bootstrap.md)、04 §6.1/§6.12、API [`02-projects-issues.md`](../api/02-projects-issues.md) |
| G8 | 生成应用持久化缺少强制验收 | `atomsdb` 公开 `window.atomsdb.get/set/remove/list/batch`；starter 示例必须有一个真实表单/列表写入并在刷新后读取；发布/预览各自命名空间隔离 | 03 §5.2.3、04 §6.6、05 §8.4、API [`09-apps-runtime.md`](../api/09-apps-runtime.md) |
| G9 | 文档漂移/旧状态（README 过时、ADR Proposed、旧路径/`app_slug`/`团队`/`Shiki`/`minimap`） | 全部修正 ADR 状态与文档索引；API 契约成为完整参考；README 更新为原型+架构+API 基线 | [`README.md`](../../README.md)、[`docs/architecture/README.md`](README.md)、[`docs/adr/README.md`](../adr/README.md)、[`docs/api/README.md`](../api/README.md) |
| G10 | Atoms 对应的失败恢复/反馈/预览动作缺接口 | 卡片 `system_problem` 的 retry/dismiss 动作、`POST /projects/{pid}/feedback` 与 decision 反馈、预览刷新（`no-store`）/新标签/页面选择；交互冒烟与截图对比仍 P1 | 04 §6.3/§6.6/§6.8、API [`08-eval-feedback.md`](../api/08-eval-feedback.md) / [`03-conversations.md`](../api/03-conversations.md) |

**关闭原则**：A.1–A.6 中「当前架构缺口」列保留为历史差异快照；实现/契约以 A.7、ADR-0007/0011/0014–0016、API 文档和 ARC42 主文档为准。

## A.8 实现后补充（2026-12-28 W7-DOCS 核对）

> 原型对齐记录（A.1–A.7）保持原样；以下是 W4–W6 实现后与原型/早期设计的差异，已同步到 01–07 与 API/ADR 文档。

- **设置页与路由**：全局导航为 `首页 / 项目 / 定时 / 智能体 / 技能` + 底部设置入口；控制台、Eval、连接器收拢进 `/settings/console`、`/settings/eval`、`/settings/connectors`（旧路径 `/console`、`/eval`、`/connectors` 重定向）。项目详情/Issues 在 `/projects/:id`，工作区在 `/projects/:id/workspace`；中间聊天支持多会话 tab。
- **Milo 对话与工具**：Milo 在显式 chat/home 消息上先做结构化 triage，再以真实 LLM 对话轮流式回复（`message.created` → `bot.status` → `message.delta` → `message.updated`），可调用 24 个内置系统工具（`MILO_TOOL_NAMES`：13 只读 + 11 低风险写），审计落 `tool_calls`；推断事件仍只走结构化决策（无工具）。高风险/破坏性/外部操作不暴露。
- **项目背景注入**：Milo 对话 prompt 注入有界的项目描述/标签/最近消息/工单/版本摘要（项目描述是 Agent 理解需求的背景）。
- **自动命名**：首个草稿版本创建后，Worker `auto_name` 异步生成项目名（≤30）/描述（≤120，仅空时）与会话标题（≤20），只替换占位名并广播 `project.updated`/`conversation.updated`。
- **预览内嵌与自动 preview-link**：预览 tab 以 `pv-*` iframe 内嵌展示 verified 版本；缺少 `preview_url` 时前端幂等调用 `POST .../preview-link`（失败显示重试）；API 不隐式创建。
- **共享 UI 与运行快照**：Select 等基础控件统一到共享组件；`overview.run_steps` 基于 `run.step` 事件持久快照（按 `(ticket_id, assignment_id, agent_key, run_id, round_index, step_index)` 折叠，终态归一），刷新/晚加入可恢复运行进度。
- **可靠性参数**：Watchdog 运行超时默认 1800s、排队超时默认 900s（可由 `WATCHDOG_*` 环境变量调整）；消息上限 32,000 字符；限流/每日 token 配额仍为占位（未实现）。
- **沙箱与 CI**：`builder-sandbox` 用 Node 内置 `http` + `playwright-core`；CI 覆盖 backend/frontend/sandbox 测试与可选镜像推送；部署清单与冒烟记录见 `docs/implementation/deploy.md`。
