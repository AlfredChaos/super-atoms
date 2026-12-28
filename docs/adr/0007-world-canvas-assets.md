# ADR-0007: World Canvas 保留为唯一画布；资产节点并入；文件与画布同级，聊天独立窗口

## Status

Accepted — 2026-12-28。保留 World Canvas；撤销“另做资产画布 / 以资产画布取代 World Canvas”的中间方案。修订 ADR-0005 的“不引入对象存储”条款；存储实现由 [ADR-0010](0010-p0-asset-storage.md) 修订（P0 本地目录/共享 PVC，P1 对象存储）。工作区原型由负责人在 2026-12-28 确认；导航、画布连线/分组/视口由 2026-12-28 架构补完更新。

## Context

- World Canvas 原设计把版本树、焦点预览、动态卡片、Bot 停靠栏、信号节点放在同一张无限画布，回答“项目里有哪些工作对象、它们怎么关联”。
- 负责人提出：画布也要作为静态资产的暂存工作区——用户上传图片、Agent 通过 AIGC 工具生成图片/视频，都出现在画布上，为后续扩展 AIGC 能力留出口。
- 经过三视图（画布 / 时间线 / 代码）概念讨论，负责人确认了工作区原型：
  - 三栏布局：左侧全局导航；中间独立的聊天线程窗口（支持多个会话 tab）；右侧项目工作区 tab：**概要 / 预览 / 画布 / 文件**。
  - **保留 World Canvas**；**不做时间线 tab**；**代码/文件放在画布同级**（`文件` tab，可看文件树、代码与 diff）；**画布内不放聊天**（聊天在中间窗口）。
  - 同一资产节点并入统一画布；不做第二个“资产画布”。
- 需要一个清晰的数据边界：画布是视图，资产是领域对象；资产必须能进入版本/发布且不被画布操作意外破坏。

## Decision

### 1. 工作区信息架构（对齐原型）

| 区域 | 内容 | 交互 / 约束 |
|---|---|---|
| 左侧全局导航 | 品牌；`首页 / 项目 / 定时 / 智能体 / 技能`；项目列表；Owner 信息 | 左栏 `首页` 是全局首页；`智能体` 进入 Bot 管理，`技能` 进入技能市场/技能库；连接器授权在 Agent 配置与连接器设置中 |
| 中间聊天窗口 | 项目级会话 tab（如 `主聊天` / `菜单改版` / `上线前检查`）；消息流；Nova 工作步骤；内联卡片；建议 chips；输入框（附件、停止、发送） | **这是唯一聊天入口**；消息流不是“时间线 tab”；会话可按项目建立多个 |
| 右侧项目工作区 | tab：`概要`（项目概要）/ `预览` / `画布` / `文件`；右上角可全屏 | 四个 tab 平级；`文件` 与 `画布` 同级，不嵌在画布里；`预览` 为运行中的应用；左侧全局导航的 `首页` 保持不变 |
| 项目概要 | 团队（Bot 卡片与配置）、当前项目摘要、Needs you、最近动态 | 聚合视图，不替代画布 |
| 预览 | 当前/选中版本的应用 iframe（`pv-*` 子域） | 版本选择、打开全屏；不渲染 owner token |
| 画布 | World Canvas（见 §2） | 平移/缩放/拖动/持久化；画布内不聊天、不放代码编辑器、不放时间线 |
| 文件 | 文件树 + 只读代码查看器 + 版本 diff + 构建/验收状态 | 与画布同级；CodeMirror + Shiki；按文件切换；不写产品数据库 |

**明确不做**：独立“时间线”tab；画布内聊天；画布内代码编辑器；另建第二个资产画布。

### 2. World Canvas 节点与交互

- **节点类型**：`version`（版本卡、摘要、自检分、缩略图）、`preview`（焦点预览缩略图，点击打开预览/弹窗）、`card`（审批/问答/评测/工具结果/系统问题）、`bot`（Milo/Nova/Pip/Scout 停靠状态）、`signal`（P1：Inbox/Routine/连接器事件）、**`asset`（图片/视频/上传与 AIGC）**。
- **资产区**：画布内可以有一个可选的「素材」分组/框（`group`/`frame`）集中摆放 `asset` 节点；不是独立画布，不改变 `assets` 的所有权。
- **连线**：P0 为**只读派生边**（版本谱系 `parent_version_id`、卡片 ↔ 工单/版本、Bot ↔ 活跃工单、资产 ↔ 引用它的版本 `version_assets`）；不把派生关系再存一份；手绘自定义边与 `canvas_edges` 表留 P1（见 §4）。
- **位置持久化**：`canvas_items` 保存 `(project_id, item_type, ref_id)` 的 `x/y/width/height/z_index/group_id/data`；视口状态保存于 `projects.canvas_viewport`（或等价 JSON）。
- **不把活 iframe 塞进节点**：节点使用 Playwright 缩略图；点击节点在预览 tab/弹窗打开完整应用；预览 tab 与画布节点互不依赖。
- **降级**：`@xyflow/react` 不可用或性能不达标 → 列表视图（版本/资产/卡片），数据模型不变。

### 3. 资产模型与 AIGC

| 对象 | 关键字段 | 说明 |
|---|---|---|
| `assets` | `id, project_id, kind(image/video/audio/text/other), source(upload/aigc/app), status(pending/processing/ready/failed/archived), storage_key, mime, bytes, sha256, width, height, duration_ms, original_filename, meta jsonb, created_by, created_by_agent_id, ticket_id, run_id, created_at, updated_at, archived_at` | 资产本体元数据；文件内容 P0 在本地目录/共享 PVC、P1 在对象存储（ADR-0010）；`meta` 可记录 AIGC prompt/provider/model/params，文本资产可在大小上限内保存快照 |
| `asset_jobs` | `id, project_id, asset_id, provider_config_id, kind, prompt, params jsonb, status(queued/running/succeeded/failed/cancelled), error, attempts, started_at, finished_at` | AIGC 异步任务；视频等长任务不阻塞 Agent run |
| `canvas_items` | 见 §2 | 画布摆放；删除节点不删除资产 |
| `version_assets` | `version_id, asset_id, path, sha256` | 版本引用资产快照；发布后即使画布归档/删除资产，已发布版本仍可用（内容不可变或复制） |

- **上传**：owner 项目内上传；进入 `assets(source=upload)`；异步生成缩略图/校验；画布出现 `asset` 节点。
- **AIGC 是工具能力，不是专用 Bot**：`generate_image` / `generate_video` 等工具通过 `agent_tool_grants` 授予任意 Agent（见 ADR-0008 的授权模型；AIGC 工具 grants 与 connector grants 同一原则）；工具调用创建 `asset_jobs` → worker 调 provider adapter → 完成后写 `assets` 并推送 SSE；画布上先显示“生成中”占位节点，完成后替换为 media 节点。
- **Provider 抽象**：统一的 Provider Registry（`provider_configs(kind=media)`；`kind=llm|media`、`scope=system|owner`）保存 AIGC provider 配置，密钥用 `api_key_ref`；开发期先提供 mock adapter，真实厂商在验收/后续接入；`asset_jobs` 记录 provider/model/prompt/参数与成本估算占位。
- **进入版本/发布**：Nova 通过工具（如 `use_asset(asset_id, target_path)`）把资产纳入构建；worker 从 `AssetStore`（P0 本地/PVC，P1 对象存储）取文件写入 `public/assets/...` 或构建输入，构建产物 `artifacts` 记录引用；`version_assets` 保底追踪；发布后应用使用自身子域资源，不依赖画布节点存活。
- **删除/归档**：删除画布节点只删 `canvas_items` 行；显式删除资产 → 若被任何版本/发布引用则只能归档（`archived`），无引用时清理对象存储；不物理删除有引用资产。
- **安全**：上传 MIME 白名单（`image/png|jpeg|webp|gif`、`video/mp4|webm`、`text/plain|markdown` 等，具体 T0 确认）；**拒绝 SVG、HTML、JS 直接作为资产**；图片重编码/去 EXIF；路径与文件名规范化；单文件/总配额上限（工程性保护；产品限额仍占位）；资产二进制不经过页面对 HTML 的 `innerHTML` 渲染；预览/发布子域与 dashboard 隔离；视频 Range 支持；私有存储访问用服务端鉴权/短期 URL，不暴露桶。
- **资产存储实现**：按 [ADR-0010](0010-p0-asset-storage.md)，P0 使用 `LocalDirAssetStore`（本地目录/共享 PVC；跨 Pod 必须共享卷或单副本）；P1 再接 S3-compatible（MinIO/平台 bucket），通过 `AssetStore` 接口切换。`artifacts`（dist）仍按 §5.4/ADR-0003 存 Postgres，不强制走对象存储。**此项修订 ADR-0005 的“不引入 MinIO/SeaweedFS”行**。
- **AIGC 工具授予**：任何被授予 AIGC 工具的 Agent 均可生成素材；不新增“AIGC Bot”；工具写操作/付费调用默认走审批（`approval`），开发期 mock provider 可无真实费用。

### 4. 画布分组、视口与派生边（2026-12-28 补齐）

| 对象 / 字段 | 约定 |
|---|---|
| `canvas_groups`（新增） | `id, project_id, label, x, y, width, height, z_index, created_at, updated_at`；表示画布上的「素材」等可选分组框；删除分组只解除 `canvas_items.group_id`，不删除节点或资产 |
| `canvas_items.group_id` | 可空外键 → `canvas_groups.id`；节点仍以 `(project_id, item_type, ref_id)` 唯一 |
| `projects.canvas_viewport` | `jsonb` 默认 `{"x":0,"y":0,"zoom":1}`；随画布平移/缩放保存，按项目隔离 |
| `projects.canvas_revision` | 整数、默认 0；节点/分组/视口写入使用乐观并发（`base_revision` 不一致返回 409，客户端重取后重试） |
| 派生边（`GET /api/projects/{pid}/canvas` 返回 `edges`） | P0 从领域关系实时计算：`version → parent_version`（谱系）、`asset → version`（`version_assets`，标注「已用于 VN」）、`card → ticket/version`、`bot → ticket`（活跃 assignment）、`preview → version`；边带 `edge_type` 与 `derived=true` |
| 手绘边 / `canvas_edges` 表 | **P0 不做**；P1 再评估自定义边 CRUD。P0 画布写入只保存节点摆放、分组与视口；不把派生关系复制进数据库 |
| 实时同步 | 领域对象变化（版本、卡片、资产、Assignment）由 Worker 产生 `canvas.updated` SSE 事件；浏览器收到后重取 `GET /canvas` 或合并增量；节点位置拖动的保存不向其他设备广播（单 owner，本地乐观更新） |

- 资产节点由上传/AIGC 完成时自动放到「素材」分组（若用户未手动指定），重复放置按 `(item_type, ref_id)` 幂等；删除画布节点只删 `canvas_items`，不删 `assets`。
- 画布内不放聊天、不放代码编辑器、不做时间线 tab；编辑器在 `文件` tab，预览在 `预览` tab，两者与 `画布` 同级。

## Consequences

**更容易**

- 一张 World Canvas 同时回答“工作对象关系”和“素材在哪里”，不再出现两张画布的心智分裂。
- 画布、预览、文件、聊天四区边界清楚：聊天专心对话，画布专心关系/资产，文件专心代码，预览专心运行态。
- 资产成为领域对象后可被 Builder/版本/发布复用；AIGC 只是工具层扩展，不改变 Bot 模型；对象存储避免大文件塞进 JSONB。
- 未来增加视频、音频、更多 AIGC 工具时，不需要重做画布或版本模型。

**更难 / 需承担**

- 新增 `assets` / `asset_jobs` / `canvas_items` / `version_assets` 与对象存储/文件存储适配；上传、缩略图/首帧、MIME 校验、EXIF 处理、异步生成与清理任务都是新代码路径。
- 对象存储成为新的基础设施依赖（单点/容量/权限）；T0 需确认 MinIO/平台 bucket/PVC 方案；备份策略要覆盖。
- 画布上放媒体节点带来体积与性能问题（大图/视频）；必须缩略图化、懒加载、限制单页节点/文件大小，视频用 poster 与 Range。
- 资产删除/归档与版本/发布引用需要一致的引用计数或 `version_assets` 检查，否则可能出现发布页破图或孤儿对象。
- AIGC 生成延迟、失败、成本与内容安全需要任务状态与审批；真实 provider 的 key/模型/内容策略验收阶段才补，不能宣称已接入。
- 画布只有画布视图，没有独立时间线/代码 tab；需要保证节点点击能到达文件/预览，否则可审计性下降。

**T0 验证**

1. `@xyflow/react` 资产节点（图片/视频 poster）、`canvas_items` 持久化、缩放/平移/拖动。
2. 上传一张图片 → `assets` ready → 画布节点出现 → 预览/缩略图可见；SVG/HTML/超大文件被拒。
3. AIGC mock job：queued → running → succeeded → 画布出现资产；失败/取消状态可见。
4. Nova 引用资产 → 构建产物包含 `assets/...` → 发布后关闭画布/删除节点仍可访问（版本钉住）。
5. 对象存储或共享 PVC 方案可行性；资产二进制不出现在 HTML/JSONB 中。
6. 工作区原型（左导航 / 中间聊天 / 右四 tab）可交互；无“时间线”tab；文件 tab 与画布同级。

**参考**：`docs/proposal.md` 7.1（前端设计）、6.2（数据模型）、6.8（Agno 边界）；ADR-0003（Builder 管线）；负责人 2026-12-28 原型截图与口头确认。

## 实现状态补充（2026-12-28 W7 核对）

- 导航实际为 `首页 / 项目 / 定时 / 智能体 / 技能` + 底部设置入口（`/settings`、`/settings/console|eval|connectors`）；`文件` tab 用 CodeMirror 6 + `@codemirror/merge` 只读/差异，`Shiki` 仅用于消息/代码块高亮（不用于文件 tab）。
- 画布实现：`canvas_items`、`canvas_groups`、`projects.canvas_viewport/canvas_revision` 乐观锁；派生边由 `GET /api/projects/{pid}/canvas` 实时计算（`version_parent`、`preview_version`、`asset_version`、`card_ticket`、`bot_ticket`）；`POST/PATCH/DELETE` 节点/分组/视口均需 `base_revision`。
- 资产：`LocalDirAssetStore` 写入 `DATA_DIR/assets/<project_id>/<asset_id>/...`；上传 MIME 白名单 + 默认 25MB（`ASSET_MAX_BYTES`）+ 拒绝 SVG/HTML/JS + 图片重编码去 EXIF；`asset_jobs` 处理上传/生成；`use_asset` 通过 `version_assets` 钉住资产并由 worker 从 `AssetStore` 读出发给沙箱烘焙进 dist。
- 预览：预览 tab 内嵌 `pv-*` iframe；verified 版本缺少预览链接时前端自动调用幂等 `POST /api/projects/{pid}/versions/{vid}/preview-link`（失败展示错误与重试）；API 不隐式创建链接。

