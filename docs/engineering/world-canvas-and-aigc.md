# World Canvas 机制与 AIGC 工作台演进

> **状态**：2026-12-29（W9-D #93）。以 `app/domain/canvas.py`、`app/api/canvas.py`、`app/domain/assets.py`、`app/worker/asset_jobs.py`、`frontend/src/components/workspace/CanvasTab.tsx`、`frontend/src/components/workspace/canvas/*` 为准。  
> **相关**：[ADR-0007](../adr/0007-world-canvas-assets.md)、[ADR-0010](../adr/0010-p0-asset-storage.md)、[ADR-0020](../adr/0020-canvas-aigc-control-plane.md)、[super-agent 架构](super-agent-architecture.md)、[API：画布与资产](../api/06-canvas-assets.md)。  
> **口径**：画布目前是**展示与素材工作台**，不是主控制面；联动深度逐项标注。

## 0. 一句话结论

World Canvas 用一张 `@xyflow/react` 无限画布呈现项目的版本、预览、卡片、Bot 与素材（上传/生成），摆放、分组与视口持久化在 `canvas_items/canvas_groups/projects.canvas_viewport`，关系边不落库而是从领域关系实时派生；所有写入带 `base_revision` 乐观锁。**当前它与开发过程的联动较浅**：Agent 与画布没有“选中区域 → 上下文”的通路，AIGC 是 mock 占位，画布尚未成为控制面（阶段规划见 §3）。

---

## 1. 现状（已实现）

### 1.1 数据模型与投影

| 对象 | 表 / 字段 | 说明 |
|---|---|---|
| 节点摆放 | `canvas_items`：`project_id, item_type, ref_id, x, y, width, height, z_index, group_id, data` | 唯一约束 **(project_id, item_type, ref_id)**；`item_type ∈ {version, preview, card, bot, asset}`（`signal` 仅 P1 占位，创建返回 422） |
| 分组 | `canvas_groups`：`project_id, label, x, y, width, height, z_index` | 资产节点默认进入「素材」分组（`ensure_asset_node` 找不到即建）；删分组只解除 `group_id`，不删节点/资产 |
| 视口与修订 | `projects.canvas_viewport` (jsonb，默认 `{x:0,y:0,zoom:1}`)、`projects.canvas_revision` (int) | 平移/缩放写视口并递增修订；节点/分组/视口写入都要 `base_revision`，不一致 `409 canvas_revision_conflict` |
| 坐标/尺寸边界 | `x/y ∈ ±100000`、节点 40–2000、分组 80–4000、`z_index 0–10000`、`zoom 0.25–4` | 服务端校验；防止异常值破坏画布 |
| 派生边（只读） | `GET /api/projects/{pid}/canvas` 返回 `edges` + `derived=true` | `version_parent`（版本谱系）、`preview_version`（预览节点→版本）、`asset_version`（`version_assets`，标注用于哪版）、`card_ticket`（卡片→工单）、`bot_ticket`（Bot→活跃工单）。**不存边表**，不做手绘边（P1） |
| 自动投影 | `ensure_bot_nodes`（项目创建/会话创建补齐 4 个 Bot 节点）、`ensure_version_nodes`（版本创建/恢复）、`ensure_card_node`（新卡片）、`ensure_asset_node`（资产就绪） | Worker/domain 写入时同步投影；`canvas.updated` SSE 事件触发前端重取 |
| 实时刷新 | `canvas.updated` 事件带 `revision/changed`；前端 `useCanvasController.refreshIfStale(revision)` | 节点拖动保存不广播给其他设备（单 owner） |

### 1.2 前端交互（`frontend/src/components/workspace/`）

| 能力 | 实现 | 说明 |
|---|---|---|
| 画布渲染 | `CanvasFlow.tsx`（`@xyflow/react`）；节点类型统一为 `canvasNode` / `canvasGroup`，按 `data.kind` 分派 `version / preview / card / bot / asset` | 画布内不放活 iframe；点击节点打开预览 tab/弹窗、卡片抽屉、Bot 配置 |
| 工具栏 | 标题/修订号/保存状态；`新建分组`、`刷新`、`上传素材`、`图片/视频` + `AIGC 提示词` + `生成（mock）`；缩放/适配由 React Flow 控件提供 | 生成/上传按钮走真实 API；AIGC 明确标注 mock |
| 节点操作 | 拖动保存（防抖后 PATCH）、分组移动保存、视口保存、素材重试 | 每个写操作带当前 `base_revision`；冲突提示刷新 |
| 列表降级 | 宽度 < 1024 时用 `CanvasListView`（按类型列出节点） | 数据模型不变，只是无空间布局 |
| 资产节点 | 图片/视频/文本缩略图或 poster；失败态显示错误并允许重试；生成中占位 | 上传/生成统一进「素材」分组 |

### 1.3 资产管线（上传 + AIGC mock）

| 环节 | 实现（`app/domain/assets.py`、`app/worker/asset_jobs.py`） |
|---|---|
| 上传限制 | MIME 白名单（PNG/JPEG/WebP/GIF、MP4/WebM、MP3/WAV、TXT/MD）；**拒绝 SVG/HTML/JS**；默认单文件上限 `DEFAULT_MAX_BYTES = 25 MB`（`ASSET_MAX_BYTES` 可配）；文件名/路径规范化 |
| 图片处理 | 服务端用 Pillow 重编码并 `ImageOps.exif_transpose` **去 EXIF**；生成缩略图（WebP/JPEG）；保留动图帧信息 |
| 文本/媒体 | 文本快照入库（有上限）；FFprobe 解析音视频时长/尺寸（可用时）；校验容器 |
| 存储 | P0 `LocalDirAssetStore`：`DATA_DIR/assets/<project_id>/<asset_id>/...`；元数据在 `assets`；`version_assets` 钉版本引用；删除节点不删资产 |
| 异步任务 | `asset_jobs`：`upload_process / generate_image / generate_video`；状态 `queued/running/succeeded/failed/cancelled`；只领取 queued，取消先于提交则胜出；重试创建新 job |
| AIGC mock | `make_mock_image` / `make_mock_video`（确定性占位内容，`is_mock=true` 写入元数据）；`resolve_media_provider` 走 `provider_configs(kind=media)`，默认生成 mock provider；真实媒体适配器 **未实现**（显式失败，不伪造） |
| 失败路径 | job failed 写 `error`；画布节点显示失败可重试；`mock_fail` 可演示失败；发布版本不受单个 job 失败影响 |

---

## 2. 联动深度评估（诚实标注）

| 维度 | 现状 | 差距 |
|---|---|---|
| 画布 ↔ 项目/版本数据 | **已联动**：版本/卡片/Bot/资产由服务端投影；点击可跳转预览/文件/抽屉；`version_assets` 记录素材被哪版引用 | 画布展示的是摘要，不是编辑入口 |
| 画布 ↔ Agent | **未联动**：没有“选中节点/框选区域 → 传给 Milo/Nova 作为上下文/任务”的 API 或前端动作；Nova 只能由 Ticket 指派 `asset.use(asset_id)` 引用素材 | 画布不是 Agent 的输入/输出界面 |
| 画布 ↔ AIGC | **占位联动**：可发起 mock 生成、看到素材节点；没有 prompt → 多候选 → 选入版本/设计系统的流程 | 无候选对比、无提示词迭代、无 LLM 自动选图 |
| 画布 ↔ 开发主链 | 版本/卡片节点展示主链结果；不能从画布创建 Issue/派发 Ticket/回滚版本 | 画布是只读视图，不是控制面 |
| 多人协作 | 单 owner 匿名身份；无多人光标、无并发编辑协同 | 远期（P2） |
| 性能 | 列表降级；无虚拟化/大规模节点压测 | 节点数增长后需验证 |

> **结论**：目前画布是“项目工作对象与素材的空间总览”，**尚未成为主控制面**。下文给出把它变成 AIGC 通用 Agent 控制面的路线。

---

## 3. 下一阶段设计：AIGC 工作台（响应「跟项目开发过程联动」）

### 3.1 为什么是无限画布，而不是聊天（简述）

聊天是**线性**的：上下文只能追加与截断，分支要靠“另开一个会话”，产物与讨论混在一串文本里。画布提供聊天给不了的三件事：

1. **空间关系**：版本谱系、素材与版本的引用、卡片与工单的关联可以直接看见（派生边）；
2. **可寻址对象**：每个节点有稳定 ID/引用（`version_id`、`asset_id`、`card_id`、`issue_id`），人和 Agent 都能说“改这张图/这个版本”，而不是“刚才那段”；
3. **并行分支**：同一张画布可并列放多个候选版本/变体/提示词结果，对比后再选用进主链。

完整论证与演进路线见 [super-agent 架构 §5–§6](super-agent-architecture.md) 与 [ADR-0020](../adr/0020-canvas-aigc-control-plane.md)。

### 3.2 设计要点

#### A. Canvas-as-Context（画布 → Agent 上下文）

- **选区作为引用集合**：前端把框选/多选的节点导出为 `CanvasSelection = {nodes: [{type, id}], region?: {x,y,w,h}, note?}`；服务端校验节点属于当前项目、owner 一致，生成一个**不可变快照引用**（如 `canvas_ref_id`，存节点 ID 列表 + 选中时的 `revision` + 可选裁剪缩略图）。
- **进入任务**：选区可作为一个 `Issue`/`Ticket` 的输入附件（mandate 字段），或作为 Milo 对话轮的上下文附件；Nova 收到的是**ID 列表 + 读取工具**（`canvas.inspect(canvas_ref_id)`），而不是把整张画布塞进提示词（延续 Inline & Spill）。
- **可寻址引用**：Agent 的输出（新版本、生成的素材、Issue）也回写到画布对应位置/分组，形成闭环。
- **权限**：选区必须属于当前项目与 owner；缩略图走资产存储签名访问；不把其他项目节点拼进上下文。

#### B. AIGC 节点流（prompt → job → 多候选 → 选用）

```mermaid
flowchart LR
  P["画布上的生成节点<br/>prompt + 参考素材 + provider"] --> J["asset_jobs（kind=generate_image/video）<br/>1..N 个候选"]
  J --> C["候选集（job 分组，共享 generation_id）"]
  C -->|选用| V["进入版本草稿<br/>version_assets / Nova 迭代任务"]
  C -->|舍弃/重试| J2["改写 prompt / 换种子 / 换 provider"]
  V --> R["构建 + Pip 验收 + 预览"]
```

- 一次生成 = 一个**生成批次**（`generation_id`），产出 1–N 个候选资产节点，并排显示在画布同一位置；用户可比较、选定、局部重生成。
- 选中的候选可以：① 设为版本素材（`asset.use` 类似语义，走 `version_assets`）；② 作为 Nova 迭代任务的输入（“把选中的图用到 X 页面”）；③ 留作下一轮参考图（img2img / 图生视频）。
- 真实厂商接入必须走 Provider Registry（`kind=media`）、密钥 Secret 引用、成本/配额、内容安全与审批（付费调用）；mock 继续保留为测试/离线模式。
- 任务状态、失败重试、取消沿用现有 `asset_jobs` 状态机；候选选择写审计事件。

#### C. 与生成主链联动（画布注释 / diff 变体 / 迭代任务）

- **画布注释**：在节点/分组上留下文字/结构备注（或框选区域 + 说明），一键“交给 Milo/Nova 处理”→ 生成 Issue/Ticket（带 `canvas_ref_id`）；执行结果以新版本/新素材节点回到画布。
- **分支/版本对比**：画布上并列显示两个版本的预览与 diff 摘要（文件差异、验收报告），支持“以此为基础新建分支”（现有逻辑分支/版本谱系机制，非真 git）。
- **设计系统**：从选中的素材提取色板/字体/组件规范，写入项目 `memory` 或技能，供后续页面复用（规划）。
- **失败/回滚**：版本回滚仍走 `restore_version`（新建版本），画布只展示，不直接改指针。

#### D. 多人光标（远期）

- 需要真实用户身份与协作通道（WebSocket/CRDT），与当前匿名 owner 模型冲突，列为 P2；在此之前单 owner 画布不做伪协作 UI。

### 3.3 三阶段路线与验收

| 阶段 | 范围 | 关键交付 | 验收标准 |
|---|---|---|---|
| **P0（现状，已完成）** | 画布展示 + 上传 + mock AIGC 占位 | 节点/分组/视口持久化、派生边、乐观锁、上传校验/去 EXIF、asset_jobs 状态机、列表降级 | 现有证据：`evidence/w2/w2-f1/`（画布/分组/409/上传/失败重试）、`tests/test_w2_02_canvas.py`、`tests/test_w2_02_assets.py` |
| **P1（联动）** | Canvas-as-Context + 注释派单 + 候选集 | `canvas_ref` 选区 API 与快照；选区作为 Issue/Ticket/Milo 上下文；框选/注释“交给团队”生成 Issue；生成批次多候选与选用入版本；版本对比视图；画布→Agent→画布闭环 | ① 选区只能引用本项目节点（跨项目 403/404 测试）；② 从画布发起一次需求能产出 verified 版本并回到画布；③ 多候选生成可比较、选定后 `version_assets` 正确、发布不破图；④ 真实/ mock provider 明确标识；⑤ 真实浏览器 journey 留证 |
| **P2（AI 原生画布）** | 画布作为主控制面 + 自主协作 | 画布上的 Agent 任务/分支/评审直接可视化；Eval 准入的候选对比；多用户身份与光标；自进化技能/设计系统；A2A/外部 Agent 接入画布对象 | ① 多数开发任务从画布发起且可追溯到 Ticket/版本；② 多人/多 Agent 并发写有冲突解决；③ Eval gate 在选用/发布前生效；④ 安全模型（对象级 ACL、审计）通过评审 |

> P1/P2 均**未实现**；本文只给设计与验收口径，不代表已有代码。真实 AIGC 厂商、画布批注、选区 API 都需新迁移/新接口与前端改动。

---

## 4. 复用与边界

| 能做 | 不做（当前范围） |
|---|---|
| 画布写只保存摆放/分组/视口；资产本体独立 | 不在画布内聊天、不放代码编辑器、不做时间线 tab（ADR-0007） |
| 派生边实时计算，不复制关系 | 不持久化手绘边（P1 再评估） |
| 资产删除只删节点；被引用资产只能归档 | 不物理删除被版本/发布引用的资产；不把二进制放 JSONB/Postgres |
| 上传 MIME 白名单 + 重编码去 EXIF + 25MB 限制 | 不接受 SVG/HTML/JS；不把 AIGC 做成专用 Bot（应是可授权工具） |
| mock provider 明确 `is_mock=true` | 不把 mock 结果标成真实生成；不绕过审批调用付费厂商 |

---

## 5. 未实现 / 未验证清单

| 项 | 状态 |
|---|---|
| 画布选区 → Agent 上下文（`canvas_ref`） | 未实现 |
| 画布注释/框选一键派单 | 未实现 |
| AIGC 多候选/批次/选用入版本 | 未实现 |
| 真实 AIGC 厂商 | 未实现；mock 已实现并测试 |
| 版本对比视图（画布内） | 文件 diff 在「文件」tab 已实现；画布内对比未实现 |
| 画布内创建 Issue/派发/回滚 | 未实现（Issue 页/API 已有） |
| 多人光标/实时协作 | 未实现（P2，需身份体系） |
| 大规模节点性能 | 未压测；当前项目节点量小 |
| 真实生成素材进发布产物 | `use_asset` 与构建烘焙有后端测试；真实 AIGC 素材未验证；mock 上传路径在本地栈有证据 |
