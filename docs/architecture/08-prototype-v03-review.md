# 附录 A：原型 v03 对齐复核（2026-12-28）

> **性质**：对 ARC42 主文档（v1.3）与 `docs/proposal.md` v0.5 的原型复核补充；与主文档冲突时，以本附录引用的 ADR-0010–0013 为准（0010/0012/0013 Accepted；0011 Proposed）。  
> **依据**：`prototype/CONCEPT.md`、`prototype/direction-g.html`、`prototype/screenshots/*`；ADR-0010–0013。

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

**结论**：不嵌入 Plane/Huly/Kaneo/Linear/GitHub Issues；**Issue 与 Bot run、版本、资产、卡片、发布是强绑定的产品对象**，必须由我们自己的领域模型掌握。详见 [ADR-0011](../adr/0011-project-issues.md)（Proposed）。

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

**文件**：原型是 VS Code 风格只读视图；采用 **CodeMirror 6（`@uiw/react-codemirror`，MIT）+ `@codemirror/merge`（MIT）**。不引 Monaco（MIT 但体积/worker 重；等未来需要手动编辑 + IntelliSense 时再评估）；不做 minimap；Shiki 不用于文件 tab，避免重复高亮依赖。文件树用自建轻量组件 + `lucide-react`；大文件树再考虑 `react-arborist`。

## A.5 对象存储降为 P1

- P0 保留 `AssetStore` 抽象，使用 `LocalDirAssetStore`（`DATA_DIR` / 共享 PVC）；Web 与 Worker 跨 Pod 时必须共享 PVC，否则单副本运行并写明限制。
- P1 再接 S3-compatible（MinIO/平台 bucket）；切换只换 `AssetStore` 实现与 `ASSET_STORE` 配置，API/表不变。
- PostgreSQL 仍只存资产元数据与 `storage_key`；媒体二进制不塞 JSONB；上传校验/版本钉住/发布烘焙规则不变。详见 [ADR-0010](../adr/0010-p0-asset-storage.md)（Accepted）。

## A.6 待确认 / 需拍板

| 项 | 建议 | 状态 |
|---|---|---|
| Issue（项目工作项）与 Ticket（通用执行订单）分工；加 `issue_dependencies` / `projects.is_default` | 采用（ADR-0011） | 待负责人确认（Proposed） |
| 技能快照存 DB，不存对象存储；GitHub 来源脚本默认不可执行 | 采用（ADR-0012） | 已确认（Accepted） |
| 预览手机框纯 CSS；文件用 CodeMirror 6，不引 Monaco | 采用（ADR-0013） | 已确认（Accepted） |
| 逻辑分支/版本谱系代替真 git；会话级团队 `conversation_agents`；定时默认 Milo | 按原型实现；不把真 git 放 P0 | 需在实现契约冻结前确认 |
| 对象存储 P0 本地/PVC、P1 S3 | 采用（ADR-0010） | 已确认 |
