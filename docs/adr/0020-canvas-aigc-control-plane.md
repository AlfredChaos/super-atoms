# ADR-0020: World Canvas 作为 AIGC 工作台控制面（现状 + 演进路线）

## Status

Accepted — 2026-12-29（**方向决策**；现状是 P0 展示/素材画布，P1/P2 未实现）。补充 [ADR-0007](0007-world-canvas-assets.md)（保留唯一 World Canvas、资产并入、派生边/分组/视口）；存储由 [ADR-0010](0010-p0-asset-storage.md) 修订。详细机制与路线见 [`../engineering/world-canvas-and-aigc.md`](../engineering/world-canvas-and-aigc.md)。

## Context

- 现状：World Canvas 用 `@xyflow/react` 展示版本、预览、卡片、Bot 与素材节点，支持分组、视口持久化、`base_revision` 乐观锁、上传与 mock AIGC；派生边由领域关系实时计算。它把“项目工作对象 + 素材”放在一个空间里，但与开发过程联动浅：
  - 没有“画布选区/节点 → Agent 上下文/任务”的通路；Nova 只能通过 Ticket 与 `asset.use(asset_id)` 引用素材；
  - AIGC 是单次 mock 生成占位，没有 prompt → 多候选 → 选用进版本/设计系统的流程；
  - 画布是只读视图，不能从画布创建 Issue/派发/回滚。
- 负责人要求“画布跟项目开发过程联动”，且产品愿景是 AIGC 工作台；同时我们主张 **AIGC 通用 Agent 的控制面应是画布而不是聊天**：聊天线性、对象不可寻址、分支不可并列；画布是共享工作记忆，可看见对象/关系/并行分支，适合“选区 → 派单 → 产出回画布 → 验收/发布”。
- 需要一份 ADR 把“现状—目标—路线”固定，防止把 P1/P2 写成已实现，也防止画布失控变成第二套聊天/编辑器/状态库。

## Decision

### 1. 方向：画布是最终控制面，但分阶段落地

- **P0（当前）**：画布是展示与素材工作台（版本/预览/卡片/Bot/资产节点 + 派生边 + 分组 + 视口 + 上传/mock AIGC）。数据归属不变：`canvas_items/canvas_groups/projects.canvas_viewport` 只存摆放；资产在 `assets/version_assets`；关系不落库。
- **P1（联动）**：画布产出可寻址的上下文引用（`canvas_ref`），选区/注释可直接变成 Issue/Ticket/Milo 上下文；“交给团队”把任务派回主链；Agent 产物（新版本、生成素材、Issue）自动投影回画布；AIGC 生成按**批次**产出多候选，选用后进版本（`version_assets`）或作为 Nova 迭代输入。
- **P2（AI 原生）**：画布成为主控制面——任务/分支/评审/Eval 候选在画布上直接呈现与操作；多人/多 Agent 协作（真实身份 + 光标 + 冲突解决）；外部 Agent（A2A）作为画布上的 Worker；自进化技能与设计系统。

### 2. P1 的最小契约（设计目标，尚未实现）

| 对象 / 接口 | 约定 | 约束 |
|---|---|---|
| `canvas_ref`（选区快照） | `{id, project_id, revision, nodes: [{item_type, ref_id}], region?, note?, thumbnail_asset_id?}`；创建时校验节点均属当前项目/owner 且类型合法；不可变 | 跨项目/跨 owner 拒绝；缩略图走资产存储鉴权；TTL/可清理 |
| 作为上下文 | Issue/Ticket 的 `mandate` 或 Milo 对话轮可带 `canvas_ref_id`；Worker 通过只读工具 `canvas.inspect(ref_id)` 取节点清单与摘要（ID 指针，不把整张画布塞提示词） | 不绕过 owner/项目边界；不自动把未选节点带入 |
| 画布派单 | 选区/分组注释 → “交给 Milo/团队” → 走现有 Issue 创建/派发（Fast Path）或显式消息；执行结果以版本/素材/卡片节点回到画布 | 不新建第二套任务系统；仍受 Policy（observe/auto）与 Issue/Ticket 状态机约束 |
| 生成批次（AIGC） | 一次生成 = 一个批次（`generation_id`）产出 1–N 个候选资产节点；可比较、重试、选用；选用写入 `version_assets` 或版本草稿 | 真实厂商走 Provider Registry（`kind=media`）、Secret 引用、成本/配额、内容安全与审批；mock 保留并显式 `is_mock=true` |
| 画布写入 | 仅摆放/分组/视口/注释；全部带 `base_revision` 乐观锁 | 不把聊天/代码编辑器/时间线塞进画布；不持久化派生边（手绘边 P1 单独评估） |
| 版本对比 | 画布并列版本摘要/预览与 diff，支持“以此为基础新建分支” | 分支仍为逻辑分支/版本谱系，不是真 git；回滚走 `restore_version`（新建版本，不自动发布） |

### 3. 边界（不做 / 必须保持）

- **不复制状态**：画布不成为第二真相源；版本/Issue/Ticket/卡片的真相仍在领域表，画布只做摆放与投影。
- **不把二进制塞 JSONB/Postgres**：资产二进制在 `AssetStore`（P0 本地/PVC，P1 对象存储），画布节点只引用 `asset_id`。
- **不把 AIGC 做成专用 Bot**：生成能力是可按 Agent 授予的媒体工具/授权；任何获授权 Agent 都可生成，付费调用默认审批。
- **不破坏发布**：删除画布节点不删资产；被版本/发布引用的资产只能归档；已发布版本使用自身 dist 与钉住的资产。
- **多人协作（光标/CRDT/实时 presence）为 P2**：当前匿名 owner 单人多端模型下不做伪协作 UI；需要真实身份体系与冲突策略。
- **聊天仍是入口**：画布是控制面，不取代 Milo 对话；画布内不聊天（ADR-0007）。

### 4. 三阶段路线与验收

| 阶段 | 范围 | 验收 |
|---|---|---|
| **P0（现状）** | 展示 + 上传 + mock AIGC 占位 | 现有证据：`evidence/w2/w2-f1/`（画布/分组/409/上传/失败重试）、`tests/test_w2_02_canvas.py`、`tests/test_w2_02_assets.py`；当前无回归 |
| **P1（联动）** | `canvas_ref` 选区 API/快照；选区/注释派单；生成批次多候选与选用入版本；产物自动回画布；版本对比 | ① 跨项目选区拒绝（403/404）测试；② 画布发起任务产出 verified 版本并回画布可见；③ 多候选可比较/选定，`version_assets` 正确、发布不破图；④ 真实/ mock provider 明确标识；⑤ 真实浏览器 journey 留证；⑥ 不新增第二套任务/状态表 |
| **P2（AI 原生）** | 画布作为任务/分支/评审主入口；真实多用户与光标；A2A 外部 Worker；自进化技能/设计系统；Eval 候选准入 | ① 多数开发任务可从画布发起并可追溯到 Ticket/版本；② 多用户 ACL 与并发写冲突解决通过安全/并发评审；③ Eval gate 在选用/发布前生效；④ 外部 Agent 仅经显式授权接口；⑤ 可回滚到 P1 行为 |

> 时间盒与资源不支持在本次交付内做 P1/P2；本文只固定方向与验收，不给“已实现”暗示。

## Consequences

**更容易**

- 画布从“漂亮但浅”的展示升级为有明确职责的控制面：对象可寻址、选区可派单、产出回画布，符合 AIGC 工作台的真实工作方式。
- 与 Super-agent 架构天然对齐：画布是共享工作记忆/注意力面，Milo 是入口，Worker 的产出以对象形式回到画布；派生边复用现有领域关系，不新增同步负担。
- 复用已有基础设施：资产/版本/Issue/Ticket/卡片/SSE/乐观锁；P1 增量主要是新 API 与前端交互。

**更难 / 需承担**

- `canvas_ref` 快照、生成批次、多候选选择、画布派单都需要新表/新迁移与新权限校验；候选对比与版本联动的 UI 复杂度高。
- AIGC 真实厂商涉及费用、配额、内容安全、审核与 SLA；mock 与真实边界必须继续严格标注。
- 画布成为控制面后，用户可能在画布上做高风险动作（派单/回滚/发布）；必须坚持闸门（人工验收、审批、Eval gate）与可撤销设计，避免“点错即上线”。
- 多人协作与真实身份是 P2 前置，短期无并发协作能力；如果产品对外宣称“团队共享画布”会不实。

**验证（P1 开始时补）**

1. 选区 API：节点跨项目/跨 owner/不存在/类型非法均拒绝；快照不可变且可按权限读取。
2. 画布派单：从选区生成 Issue/Ticket 可追溯到 `canvas_ref_id` 与 `revision`；Policy observe/auto 行为符合既有规则。
3. 生成批次：N 候选用一个 `generation_id` 关联；选用后 `version_assets` 与发布产物正确；取消/失败不产生 ready 资产。
4. 产物回画布：新版本/素材/卡片节点自动投影且不重复（`(project_id,item_type,ref_id)` 幂等）。
5. 禁用项：画布内不放聊天/代码编辑器；派生边不落库；删除节点不删资产；已发布版本不依赖画布节点存活。

**参考**：[`../engineering/world-canvas-and-aigc.md`](../engineering/world-canvas-and-aigc.md)、[`../engineering/super-agent-architecture.md`](../engineering/super-agent-architecture.md)、[ADR-0007](0007-world-canvas-assets.md)、[ADR-0010](0010-p0-asset-storage.md)、[ADR-0012](0012-skills-marketplace.md)、[ADR-0019](0019-super-agent-framework.md)、[`../api/06-canvas-assets.md`](../api/06-canvas-assets.md)。

## 实现状态补充（2026-12-29 W9-D 核对 `main@fc26d17`）

- **已实现**：`canvas_items/canvas_groups/projects.canvas_viewport/canvas_revision`；节点类型 `version/preview/card/bot/asset`（`signal` 创建 422）；派生边五类；`base_revision` 409；自动投影（Bot/版本/卡片/资产）；上传白名单/25MB/拒绝 SVG·HTML·JS/图片去 EXIF；`asset_jobs` 状态机；mock 图片/视频生成；画布列表降级。
- **未实现**：`canvas_ref` 选区 API、画布注释/派单、生成批次/多候选/选用入版本、产物回画布闭环、画布内版本对比、多人光标、真实 AIGC 厂商；画布与 Agent 目前无上下文联动。
- **文档纠偏**：任务描述中的“AIGC 生成任务节点占位”对应当前 `asset` 节点 + `asset_jobs` 失败/生成中表现的实现；没有单独的“生成任务节点类型”。
