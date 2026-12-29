# ADR-0015: 版本谱系、恢复与 Preview/Share/Publish 语义

## Status

Accepted — 2026-12-28（补完原型 v03/v04 的版本、恢复与发布缺口）

## Context

- 原型每个会话显示当前分支/版本、Git 逻辑树与版本卡；版本卡有「恢复 / 预览」；预览 tab 有「分享 / 发布 / 首页选择 / 新标签打开 / 刷新」。
- 补齐前架构只有 `versions.parent_version_id` 与 `projects.published_version_id`，没有：
  - `versions.status`（草稿/已通过）、逻辑分支、会话当前版本与项目 head；
  - 恢复/回滚 API 与结果（是否覆盖历史、是否自动发布）；
  - 「分享」与「发布」的边界、预览链接如何生成/失效、发布后如何「更新线上」；
  - 多页面/入口路由与预览刷新的数据口径。
- 这些是考试「生成 → 预览 → 迭代 → 发布」与数据持久化验收入口，必须在实现前冻结。

## Decision

### 1. 版本、分支与 head

- `versions` 增补：
  - `status`：`draft | verified | failed`（只有 `verified` 可设为当前、预览、发布）；
  - `branch`：逻辑分支标签，默认 `main`；正则 `^[a-z0-9][a-z0-9._/-]{0,63}$`；
  - `restored_from_version_id`（可空）；`source_type` / `source_id`（chat/issue/restore/eval 等）；`ticket_id`；
  - `pages jsonb`（构建发现的路由数组，如 `[{path:"/"}]`；P0 starter 至少 `/`）；
  - `preview_slug text unique nullable`、`preview_enabled bool default true`、`verified_at`。
- `projects` 增补：`default_branch text default 'main'`、`head_version_id`（默认分支最新已验证版本）、`published_version_id`、`published_entry_route`、`published_at`。
- `conversations` 增补：`current_branch`（默认项目 `default_branch`）、`current_version_id`（该会话当前基线，可空）。
- 版本号 `versions.number` 在项目内递增（V1/V2...），与分支无关；`parent_version_id` 记录父版本。**不运行真实 git**；原型「Git 树」由版本父链 + `branch` + `summary` 投影。
- 新版本生成规则：
  1. Ticket 关联 Issue 且 `issues.branch` 非空 → 使用该 branch；否则使用 `conversations.current_branch`；
  2. 父版本 = `conversations.current_version_id`（为空则项目 `head_version_id`）；父版本文件树为上下文基线；
  3. 通过构建 + 页面验证 + Pip 后写 `status=verified`，更新 `conversations.current_version_id` / `current_branch`；若 branch == `projects.default_branch`，更新 `projects.head_version_id`；
  4. 已验证版本的 `files` / `artifacts` 不可变；草稿可被同一 Ticket 的修复轮更新；停止产生的草稿保留为 `status=draft`，不改变 current/published。
- 版本切换：`PATCH /api/conversations/{cid}` 可显式切换 `current_version_id`（必须属于同项目且 `verified`）与对应 `current_branch`；否则新对话默认使用 `main`。

### 2. 恢复（Restore）

- `POST /api/projects/{pid}/versions/{vid}/restore`，body `{conversation_id}`；目标 `vid` 必须是 `verified`。
- 恢复**不覆盖历史**：在会话当前 `current_branch` 上新建一个版本：
  - `parent_version_id = conversations.current_version_id`（当前基线，可空）；
  - `restored_from_version_id = vid`；`source_type = restore`；`files` 复制目标版本；`status = verified`；
  - 复用目标已验证版本的 `artifacts` 与 `eval_score/eval_detail`（文件树相同；构建产物 JSON 复制或引用同一 artifact 内容）；不调用模型；`summary` 标明「恢复自 Vn」；
  - 更新会话 `current_version_id/current_branch`；若在默认分支，更新项目 `head_version_id`。
- 恢复后**不自动发布**：线上仍指向原 `published_version_id`；owner 需要再调用 publish 才切换线上（「恢复 → 预览确认 → 发布」）。若要“回滚线上”，即 restore 后 publish。
- 若目标版本缺少可复用 artifact（异常数据），返回 409/422 并提示重新构建，不假装成功。

### 3. Preview / Share / Publish 边界

| 概念 | 语义 | 服务端行为 | API / 路由 |
|---|---|---|---|
| **Preview（预览）** | 工作台 iframe / 新标签里查看某个已验证版本 | 版本首次需要预览时生成随机不可枚举 `preview_slug`；Host `pv-<slug>` 按版本 dist 返回；命名空间 `pv-<slug>`；index 不缓存、静态资源按内容哈希缓存；预览页无 owner cookie | `GET /api/versions/{vid}` 返回 `preview_url`；`POST /api/projects/{pid}/versions/{vid}/preview-link` 生成/轮换；`DELETE .../preview-link` 关闭预览 |
| **Share（分享）** | 复制当前预览链接给别人看，不改变线上 | 没有独立 share 实体；点「分享」复制 `preview_url`；可 `rotate=true` 让旧预览链接失效；预览链接只对 `verified` 且 `preview_enabled=true` 生效 | 同上；分享动作是前端复制 |
| **Publish（发布）** | 把某个已验证版本发布到稳定短域 `<slug>.example.com` | 设置 `projects.published_version_id` / `published_entry_route` / `published_at`；Host `<slug>` 服务该版本 dist；应用数据命名空间 `<slug>`（独立于预览命名空间） | `POST /api/projects/{pid}/publish` |
| **Update live（更新线上）** | 线上已有版本，发布一个更新的已验证版本 | 再次调用 publish 切换指针；`published_at` 更新；旧版本文件不被修改 | 同上 |
| **Unpublish（下线）** | 关闭已发布链接但保留数据与版本 | `published_version_id=null`；`<slug>` 返回 404；`app_state` 保留，重新发布同 slug 数据仍在 | `POST /api/projects/{pid}/unpublish` |

- `POST /api/projects/{pid}/publish` 请求：`{version_id?: uuid, entry_route?: string(默认 "/"), slug?: string}`；`version_id` 缺省为项目 `head_version_id`（必须 verified）；首次发布必须提供 `slug`（或由服务端按项目名生成并校验唯一）；`entry_route` 必须在 `versions.pages` 中。
- **slug 在首次发布后不可修改**（P0）；要换 slug 需先 unpublish，再以新 slug 发布；旧 slug 返回 404。`app_state` 以命名空间字符串为键，换 slug 不自动迁移旧数据（文档写明）。
- 预览与发布命名空间隔离：`pv-<slug>` 与 `<slug>` 各自独立 `app_state`；预览数据不污染正式应用。
- 前端按钮契约：
  - **刷新**：重新加载 iframe，请求带 `Cache-Control: no-store`（服务端对 index 返回 no-store）；
  - **新标签打开**：打开 `preview_url`（当前版本）；
  - **首页选择**：从 `versions.pages` 选择 `entry_route`，默认 `/`；发布时写入 `published_entry_route`；
  - **分享**：复制当前 `preview_url`；
  - **发布 / 更新线上**：调用 publish；未 verified 版本按钮禁用并给出原因。

## Consequences

**更容易**

- 版本历史不可变，恢复/回滚可解释；预览分享与正式发布解耦，误点分享不会把半成品上线。
- 会话/项目/发布三层指针清晰，前端可直接展示当前分支、当前版本、已发布状态。
- 预览/发布各自独立子域与数据命名空间，符合安全隔离要求。

**更难 / 需承担**

- `projects` / `versions` / `conversations` 新增字段与迁移；恢复需复制 artifact/eval report 或共享引用。
- 没有真实 git（分支是标签、合并冲突不存在）；用户若理解成 Git 需在 UI/说明中标注「轻量分支/版本谱系」。
- slug 首次发布后不可改、换 slug 不迁移 app_state，是 P0 的产品取舍；P1 可做迁移/跳转。
- `pages` 多页发现依赖构建输出；P0 starter 默认只有 `/`，页面选择器可能只有一个选项。

**T0 验证**

1. 生成 V1 → 验证 → 改 prompt 生成 V2 → V2 父版本=V1、current_version=V2。
2. 恢复 V1 → 新版本 V3（parent=V2、restored_from=V1、status=verified）；线上仍为原发布版本；预览 V3 可见；发布 V3 后 `<slug>` 切到 V3。
3. 预览链接在无痕窗口可访问（无 owner cookie）；关闭/轮换预览后旧 `pv-*` 返回 404；发布/下线/换 slug 的行为符合上表。
4. 多页面路径（若有）在 `pages` 中，非法 `entry_route` 返回 422。

**参考**：原型 v03/v04 的概要与预览 tab；ADR-0004 子域规则；API [`docs/api/05-versions-preview-publish.md`](../api/05-versions-preview-publish.md)。

## 实现状态补充（2026-12-28 W7 核对）

- `versions.source_type` 实际取值为 `chat/issue/restore/system`（无 `eval`）；`preview_enabled` 默认 true 但 `preview_slug` 为 null，`preview_url` 仅在 verified 且 slug 非空时返回。
- 发布缺省 slug 由服务端生成 `app-<8 hex>`（`generate_slug`）；`entry_route` 不在 `versions.pages` 返回 **409 `entry_route_not_found`**（不是 422）；首次发布（`published_at` 非空）后 slug 锁定（`slug_locked`）；`unpublish` 幂等并保留 `published_at`/`app_state`。
- 预览链接创建由前端 PreviewTab 在 verified 版本缺 `preview_url` 时自动触发幂等 `POST .../preview-link`（`rotate=false`），API 本身不隐式生成；`rotate=true` 生成新 16 位 hex slug 使旧链立即 404；`DELETE .../preview-link` 幂等。
- 恢复：`POST /api/projects/{pid}/versions/{vid}/restore` 需 `conversation_id`（同项目会话）且支持 `Idempotency-Key`；复制源版本 files/artifacts/eval 并写 `restored_from_version_id`，不自动发布；恢复后的版本成为该会话 `current_version_id`，默认分支同时更新 `projects.head_version_id`。
- 版本列表/树/详情/文件/diff 端点见 API 05；`GET /api/projects/{pid}/versions/tree` 返回全部（或按 branch）节点与 parent 边，提供 `parent_version_id` 关系。

**W8 追加（2026-12-29 W10-FIX-E 核对）**：

- `versions.source_type` 新增 **`manual_edit`**（`PUT /api/versions/{vid}/files/{path}` 手动编辑保存产生；模型约束 `("chat","issue","restore","system","manual_edit")`，迁移 `alembic/versions/0006_manual_edit_source_type.py`）。因此当前取值为 `chat/issue/restore/system/manual_edit`（仍无 `eval`）；上方“实际取值为 `chat/issue/restore/system`”是 W7 核对时的状态。API 枚举见 [`docs/api/12-errors-enums-schemas.md`](../api/12-errors-enums-schemas.md)。

