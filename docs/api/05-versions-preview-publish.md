# 05 · 版本、文件、恢复、预览与发布

> 相关：ADR-0003、ADR-0004、ADR-0013、ADR-0015、04 §6.6。只有 `verified` 版本可以成为会话当前版本、项目 head 或发布版本；`draft` 保留但不可预览/发布。

## 1. 通用对象

### VersionSummary

```json
{
  "id": "v_...",
  "project_id": "9d1e...",
  "number": 2,
  "status": "verified",
  "branch": "feat/booking-form",
  "parent_version_id": "v_1...",
  "restored_from_version_id": null,
  "source_type": "chat",
  "source_id": "m_...",
  "ticket_id": "t_...",
  "conversation_id": "c_...",
  "summary": "更新预约按钮文案与主题色",
  "entry_file": "index.html",
  "pages": [{"path": "/", "title": "山野咖啡"}],
  "eval_score": "4/4",
  "preview_url": "https://pv-a1b2c3d4.example.com",
  "preview_enabled": true,
  "preview_expires_at": "2027-01-09T04:12:00Z",
  "pinned": false,
  "created_at": "2026-12-28T04:12:00Z",
  "verified_at": "2026-12-28T04:13:00Z"
}
```

- `status ∈ {draft, verified, failed}`；`number` 项目内递增，展示为 V1/V2…；`branch` 逻辑标签（ADR-0015；非真实 git 分支）；`source_type ∈ {chat, issue, restore, system, manual_edit}`；`restored_from_version_id` 仅恢复产生；`pages` 为构建发现的路由（P0 至少 `[{"path":"/"}]`）；`preview_url` 仅 `verified`、未软删、`preview_enabled=true`、`preview_slug` 非空且未过期时非空（过期后为 `null`）；`preview_expires_at` 为预览 TTL 到期时间（`null` 表示未设置/永不过期/已关闭）；`pinned` 表示置顶保护（保留/回收站/资产 GC 均不删除 pinned 版本及其引用资产）。

### VersionDetail（在 Summary 基础上增加）

```json
{
  "...": "VersionSummary 字段",
  "file_count": 12,
  "total_bytes": 48211,
  "build": {
    "id": "b_...",
    "status": "passed",
    "duration_ms": 28400,
    "error": null
  },
  "eval_detail": {
    "verdict": "pass",
    "hard_checks": {"console_errors": 0, "page_errors": 0, "failed_requests": 0},
    "checks": [{"item": "移动端布局", "result": "pass", "evidence": "..."}]
  },
  "restored_from": null
}
```

`eval_detail` 为最近一次 Pip 验收摘要（可为 null）；完整评测记录见 Eval API。`restored_from` 仅在来源版本（`restored_from_version_id`）仍存活（同项目且未软删）时返回摘要，否则为 `null`（`restored_from_version_id` 字段仍保留 id）。

### Page

`{"path": "/", "title": "首页"}`；`path` 以 `/` 开头；P0 starter 产出至少 `/`；若实现多页/路由，服务端从构建输出发现。

## 2. 版本列表与文件

### `GET /api/projects/{project_id}/versions`

查询：`status`（draft/verified/failed）、`branch`、`limit`（默认 50 最大 200）、`cursor`。返回 `{items: VersionSummary[], next_cursor}`，按 `number DESC`。只返回项目内版本；已软删入回收站（`versions.deleted_at` 非空）的版本不返回（详情、文件、差异、恢复、发布、画布引用同样视为不存在，返回 404 `version_not_found`）。

### `GET /api/projects/{project_id}/versions/tree`

查询：`branch`（可选，缺省返回全部）。返回逻辑版本树（供「Git 树 · 附近提交」）：

```json
{
  "nodes": [
    {"id": "v_1", "number": 1, "status": "verified", "branch": "feat/booking-form", "parent_version_id": null, "summary": "初始化项目与 Vite 模板", "created_at": "..."}
  ],
  "edges": [{"from": "v_1", "to": "v_2", "edge_type": "parent"}]
}
```

> 逻辑树不是真实 git：没有 merge/冲突/分支提交对象；`parent_version_id` 指向谱系父版本；`branch` 是标签。已软删版本不作为节点返回；`edges` 只输出父版本仍存活（同项目且未软删）的 parent 边（`branch` 过滤时保留指向其他分支存活父版本的边），不会出现指向软删父节点的悬空边。

### `GET /api/versions/{version_id}`

返回 VersionDetail。404 `version_not_found`。

### `GET /api/versions/{version_id}/files`

返回该版本文件树（只读；`versions.files` 的 path→content 快照）：

```json
{
  "version_id": "v_...",
  "items": [
    {"path": "index.html", "bytes": 412, "sha256": "..."},
    {"path": "src/App.tsx", "bytes": 2310, "sha256": "..."}
  ],
  "file_count": 12,
  "total_bytes": 48211
}
```

### `GET /api/versions/{version_id}/files/{path}`

按路径返回文件内容；`path` 需 URL 编码（如 `src%2FApp.tsx`）。返回：

```json
{"version_id": "v_...", "path": "src/App.tsx", "content": "...", "bytes": 2310, "sha256": "...", "language": "tsx"}
```

- 不存在的版本/路径 404 `file_not_found`；非文本文件（若构建产物含二进制）返回 415 `binary_file`（版本文件树只存文本源文件，dist 产物在 artifacts，不通过本 API 读取）。
- 版本 `draft` 也可读取（停止保留的草稿供查看）；不可发布/预览。

### `PUT /api/versions/{version_id}/files/{path}`

保存编辑器内容：不原地修改源版本，而是**创建一个新 Version（draft）**并交给 worker 构建 + 硬规则 + Pip 验收（供 VSCode 式编辑器保存；W8）。`path` 需 URL 编码（含 `/`）。

**请求**

```json
{"content": "export default function App() { return <main>Hello</main> }"}
```

可选请求头 `Idempotency-Key`：同一 owner + 路由 + key 在 24h 内重放时返回首次成功的 **201** 响应体，不重复创建版本。

**校验与错误**

- 版本不存在或不属于当前 owner → **404 `version_not_found`**（不区分跨 owner）。
- `path` 未通过安全路径校验（空、绝对路径、`..`、反斜杠、NUL）→ **422 `invalid_file_path`**；`path` 不在 `version.files` 中或不是文本 → **404 `file_not_found`**。
- `content` 非字符串、缺省、含 NUL 或非法 UTF-8 → **422 `invalid_file_content`**；UTF-8 字节数 > 256KB（`262144`）→ **413 `file_too_large`**。
- 源版本正在构建（最新 `Build.status ∈ {pending, running}`、源版本关联活跃 Ticket、或源版本本身就是进行中的 `manual_edit` draft）→ **409 `version_building`**。
- 同一项目已有进行中的手动编辑构建（存在 `source_type="manual_edit"` 且 `status="draft"` 的版本）→ **409 `edit_in_progress`**（`details.version_id` 指向进行中的版本；项目级串行）。
- 配额/构建预检：owner 当日构建次数、活跃构建数或排队草稿超限 → **429 `build_quota_exceeded`**（`details.scope ∈ {daily_builds, active_builds, queue_full}`、`retryable=true`、`retry_after_seconds`；响应头 `Retry-After`；排队草稿按“将新增一个草稿”即 `used+1 > limit` 判定，避免 201 后异步失败）；项目/版本数量或 owner/应用存储超限 → **429 `count_quota_exceeded`** / **413 `storage_quota_exceeded`**（中文可操作提示；草稿按完整复制后的 `files` 字节计费）。
- 所有校验通过后，按项目 advisory lock 串行分配 `number = max+1`。

**行为**

- 创建新版本：`status="draft"`、`number=max+1`、`parent_version_id=源版本`、`branch=源版本.branch`、`source_type="manual_edit"`、`source_id=null`、`summary="手动编辑：{path}"`、`conversation_id` 取源版本会话（无则项目最早会话/空）；复制源版本 `files` 并替换 `path` 内容；复制 `entry_file`/`pages`；**不复制 artifacts**、`eval_score`/`eval_detail`/`verified_at` 为空、`preview_slug=null`。`projects.published_version_id` 不变。
- 同事务写 `version.created` 事件；随后 enqueue worker 任务 `build_version`（manual_edit 模式，无 `build_id`/`ticket_id`）：`build_version` 构建 + 验证 → 硬规则 + Pip judge → 成功 `verified` / 失败 `failed`。
- 手动编辑版本的档位（profile）**不来自草稿文件**：沿 `parent_version_id` 链取最近的带 `ticket_id` 的版本，用其 ticket 的 profile（显式 `mandate.profile_id` → pipeline 持久化的 `profile_id` → L1 默认）；链上没有任何 ticket 时，只允许对**已验证**（`status="verified"`）版本的文件做嗅探，未验证（`failed`/`draft`）父版本的文件不参与判定。因此编辑一个失败的 L0 版本仍按 `l0-static` 构建并返回中文 `dependency_not_allowed`，不会切到 npm/vite；失败的 L1 版本也不会被降级成 L0。
- 验收成功：`version.status="verified"`、写 `version.updated`；更新会话 `current_version_id/current_branch`（写 `conversation.updated`）；若 `branch == project.default_branch` 更新 `projects.head_version_id`（写 `project.updated`）；**不改 `published_version_id`**。
- 验收失败：`version.status="failed"`、写 `version.updated`；`eval_detail.error={code, message}` 与 `eval_detail.failures[]` 记录失败原因，`builds.error` 保留构建/验证错误；会话/项目 head/发布指针不变。
- 客户端可订阅 SSE：`version.created`（新 draft 摘要）、`build.updated`（pending/running/passed/failed 与 error）、`version.updated`（draft 开始/verified/failed 摘要）；`run.step`/`bot.status` 记录 Pip 构建与验收步骤。收到后重取 `GET /api/versions/{id}` 或版本列表；不要用事件推断指针。

**201 响应**

```json
{
  "version": {
    "id": "v_...",
    "project_id": "9d1e...",
    "number": 3,
    "status": "draft",
    "branch": "main",
    "parent_version_id": "v_2...",
    "source_type": "manual_edit",
    "summary": "手动编辑：src/App.tsx",
    "file_count": 6,
    "total_bytes": 12345,
    "build": null
  },
  "build": null
}
```

- `version` 为 VersionDetail（含 Summary 全字段）；`build` 当前为 `null`（构建由 worker 异步启动，后续通过 `GET /api/versions/{id}` 或 `build.updated` 观察）。
- 失败不会返回 4xx；版本进入 `failed` 由 worker 落库，重试由用户再次保存生成新版本。

### `GET /api/versions/{version_id}/diff`

查询 `against`（可选，默认 `parent_version_id`；若都没有则视为空基线）。返回：

```json
{
  "version_id": "v_2",
  "against_version_id": "v_1",
  "files": [
    {"path": "src/App.tsx", "status": "modified", "additions": 12, "deletions": 4, "patch": "--- a/src/App.tsx\n+++ b/src/App.tsx\n@@ ..."},
    {"path": "src/components/BookingForm.tsx", "status": "added", "additions": 38, "deletions": 0, "patch": "..."}
  ],
  "additions": 50,
  "deletions": 4,
  "truncated": false
}
```

- `status ∈ {added, modified, deleted, renamed?}`（P0 不追踪 rename，按 added/deleted）；`patch` 为 unified diff 文本；总 patch 超过 256KB 时截断并 `truncated:true`（仍返回文件列表/计数）。
- `against` 必须同项目版本；否则 404/422。缺省 `against` 且 `parent_version_id` 对应版本已软删（或不存在）时，按无 parent 的空基线返回（`against_version_id=null`，所有文件为 `added`），不会读取回收站父版本文件。

## 3. 恢复（Restore）

### `POST /api/projects/{project_id}/versions/{version_id}/restore`

把历史已验证版本恢复为一个**新版本**；不覆盖历史、不自动发布（ADR-0015）。

**请求**

```json
{"conversation_id": "c_..."}
```

- `conversation_id` 必填（同项目会话；恢复后的版本成为该会话 `current_version_id`）。
- 规则：`version_id` 必须 `verified` 且属于该项目（否则 409 `version_not_verified` / 404）；在会话 `current_branch` 上创建新版本：
  - `parent_version_id = conversation.current_version_id`（可为空）；
  - `restored_from_version_id = version_id`；
  - `source_type = restore`；`status = verified`；
  - 复制源版本的 `files`、`page` 信息、`artifacts` 与 `eval_score/eval_detail`（不重新调用模型）；
  - 更新会话 `current_version_id` / `current_branch` 为新版本；若分支等于项目 `default_branch`，更新 `projects.head_version_id`；
  - `projects.published_version_id` **不变**；发布需再调用 publish。
- **201** 返回新 VersionDetail（含新 id/number、`parent_version_id`、`restored_from_version_id`、`restored_from` 摘要）。
- 幂等：同一请求重复提交会创建多个新版本（恢复是显式命令，不做隐式去重）；客户端应使用 `Idempotency-Key` 防重复点击。
- 错误：404 `conversation_not_found`/`version_not_found`；409 `version_not_verified`/`missing_artifact`（异常数据需重建）；422；数量/存储超限 429 `count_quota_exceeded` / 413 `storage_quota_exceeded`（按完整复制的文件与 artifact 计费）。

## 4. 预览与分享

### `POST /api/projects/{project_id}/versions/{version_id}/preview-link`

获取或轮换预览链接（预览/分享按钮使用）。仅 `verified` 版本。

**请求**：`{"rotate": false}`（可选，默认 false）

**200**

```json
{
  "version_id": "v_...",
  "preview_slug": "a1b2c3d4e5f6g7h8",
  "preview_url": "https://pv-a1b2c3d4e5f6g7h8.example.com",
  "preview_enabled": true,
  "preview_expires_at": "2027-01-09T04:30:00Z"
}
```

- 首次调用：生成随机不可枚举 `preview_slug`（≥16 字符），保存 `versions.preview_slug`、`preview_enabled=true`、`preview_expires_at=now+RETENTION_PREVIEW_TTL_DAYS`（默认 7 天；`RETENTION_PREVIEW_TTL_DAYS=0` 时为 `null` 永不过期）。
- `rotate=true`：生成新 slug，旧 `pv-*` 立即 404；`preview_enabled` 置 true 并刷新 `preview_expires_at`。
- 同一版本在 `preview_enabled=true`、未过期且未 rotate 时幂等返回同一响应（不刷新 TTL、不产生新事件）；已过期时重新调用会刷新 `preview_expires_at` 并重新发出 `preview.updated`；禁用后重新启用（`rotate=false`）复用原 slug 并设置新到期时间。
- 预览链接到期后访问 `pv-*`（静态路径、`/sdk.js`、`/api/apps/pv-*`）返回 **410 `preview_expired`**（`details.expired_at`、`details.hint=regenerate_preview_link_or_republish`，message 提示重新生成或重新发布）；已发布 `<slug>` 不受影响。重新调用本端点或重新发布均可恢复/续期：发布 `POST /api/projects/{project_id}/publish` 时若该版本 `preview_enabled=true` 且有 `preview_slug`，会同时刷新 `preview_expires_at = now + RETENTION_PREVIEW_TTL_DAYS` 并写 `preview.updated`/`version.updated`（`RETENTION_PREVIEW_TTL_DAYS=0` 时置 `null` 永不过期）；已禁用预览或没有预览链接的版本发布不会自动开启预览。迁移前已存在且未重新调用本端点的旧预览链接 `preview_expires_at` 为 `null`（按永不过期兼容处理）。
- `versions.status != verified` → 409 `version_not_verified`；**不改变** `published_version_id` 或线上链接。
- 预览分享就是复制 `preview_url`；无独立 share 实体；预览页无 `sa_owner` Cookie，可被任何拿到链接的人访问。
- **自动生成（前端）**：预览 tab 内嵌 iframe 打开 `verified` 版本时，若该版本尚无 `preview_url`，前端会自动调用一次 `POST .../preview-link`（`rotate=false`，幂等）；失败时显示错误与「重试」按钮。API 本身不隐式创建预览链接，仍由此显式调用产生。

### `DELETE /api/projects/{project_id}/versions/{version_id}/preview-link`

关闭该版本的预览（`preview_enabled=false`、`preview_expires_at=null`，保留 `preview_slug`）；**200** `{version_id, preview_enabled:false}`；`pv-*` 立即 404；幂等；不影响已发布 `<slug>`。

> 预览 Host 行为：`GET /`（及静态路径）返回该版本 dist；`index.html` `Cache-Control: no-store`，`manifest.webmanifest` 与 `sw.js` 为 `no-cache`，`assets/*` 长缓存，其余非哈希静态资源 `public, max-age=300`（与发布 Host 相同，详见 [09-apps-runtime.md](09-apps-runtime.md) 与 [`../engineering/pwa.md`](../engineering/pwa.md)）；`/api/apps/pv-<preview_slug>/state` 使用独立命名空间（见 [09-apps-runtime.md](09-apps-runtime.md)）。预览链接超过 `preview_expires_at` 后上述访问返回 410 `preview_expired`（`Cache-Control: no-store`，包含 `expired_at` 与重新生成/重新发布提示）。

### 版本保留与回收站（CAP-10b）

- 每个项目保留最近 `RETENTION_VERSION_KEEP_COUNT`（默认 20）个 `verified` 版本，以及 `projects.published_version_id`、`projects.head_version_id`、`conversations.current_version_id`、`versions.pinned=true` 的版本；其余旧 `verified` 与超过 `RETENTION_DRAFT_TTL_DAYS`（默认 7 天；跳过 `builds(pending/running)`/活跃 Ticket）的 `draft`/`failed` 版本由周期任务 `retention_gc` 软删入回收站（`deleted_at=now`、关预览、清 `preview_expires_at`、删除 `DATA_DIR/drafts/<version_id>`），并移除其 version/preview 画布节点（`canvas_revision` +1、`canvas.updated`）；软删后版本列表/树/详情/文件/差异默认 parent/恢复/发布/画布快照均视为不存在。
- 回收站版本保留 `RETENTION_TRASH_DAYS`（默认 7 天）后物理删除：删除版本行并级联 `artifacts`、`builds`、`version_assets`，删除 version/preview 画布节点（`canvas_revision` +1、`canvas.updated`），释放源文件与构建产物存储；`projects.published_version_id`/`head_version_id`/`conversations.current_version_id`/`pinned` 版本永不物理删除。
- 回收站期间可调用服务函数 `restore_deleted_version` 恢复，或用 `set_version_pinned` 置顶保护（当前无 API/UI，软件层供后续回收站界面使用）；恢复 `verified` 版本时会重建缺失的 `version` 画布节点，`preview` 节点仅在不存在、或恢复版本即项目 `head`（或 `head_version_id` 为空）时创建/改指（恢复旧的非 head 版本不改变已有 `preview` 指向），有变化时 `canvas_revision` +1、`canvas.updated` reason `version_restored`；恢复 `draft`/`failed` 版本不自动投影节点。API 列表/详情/文件/差异/恢复/发布均不返回或接受已软删版本（404 `version_not_found`）。
- 周期任务与配置详见 [`../engineering/limits.md`](../engineering/limits.md) §10；本轮未新增版本删除或回收站 API。

## 5. 发布

### 发布状态对象

```json
{
  "project_id": "9d1e...",
  "slug": "shanye-coffee",
  "published_version_id": "v_...",
  "published_url": "https://shanye-coffee.example.com",
  "published_entry_route": "/",
  "published_at": "2026-12-28T04:30:00Z",
  "head_version_id": "v_...",
  "latest_verified_version_id": "v_...",
  "update_available": false
}
```

- `published_version_id` 为 null 表示当前未发布；`published_at` 为最近一次成功发布时间（下线后保留，用于 slug 锁定）；`published_url` 仅在已发布时非空。
- `update_available = (published_version_id === null && latest_verified_version_id !== null) || (published_version_id !== null && published_version_id !== latest_verified_version_id)`。

### `GET /api/projects/{project_id}/publish`

返回发布状态对象；404 `project_not_found`。

### `POST /api/projects/{project_id}/publish`

发布/更新线上（首次发布、更新线上均用本端点）。**只有 `verified` 版本可发布。**

**请求**

```json
{
  "version_id": "v_...",
  "entry_route": "/",
  "slug": "shanye-coffee"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version_id` | string | 否 | 缺省取 `projects.head_version_id`；若为空则取 `latest_verified_version_id`；必须属于项目、未软删且 `verified` |
| `entry_route` | string | 否 | 默认 `/`；必须出现在该版本 `pages[].path` 中 |
| `slug` | string | 首次发布可选/后续不可改 | 缺省时服务端生成合法 slug（如 `app-<短随机>`）；必须符合规则且未被占用；首次发布后传不同值 → 409 `slug_locked` |

**行为**：校验 → 设置 `projects.published_version_id = version_id`、`published_entry_route`、`published_at=now()`、首次发布若项目 `slug` 为空则保存生成的 slug；若该版本 `preview_enabled=true` 且有 `preview_slug`，同时刷新 `version.preview_expires_at = now + RETENTION_PREVIEW_TTL_DAYS`（并写 `preview.updated`、`version.updated`）；写 `project_events`（`publish.updated`、`project.updated`）；Host `<slug>` 立即路由到新版本 dist。**不修改版本文件/历史**。
**200**：发布状态对象（`update_available:false` 或按最新计算）。若触发预览续期，先写 `preview.updated`、`version.updated`；发布事件顺序：`publish.updated` → `project.updated`。
**错误**：404 `project_not_found`/`version_not_found`；409 `version_not_verified`、`entry_route_not_found`、`slug_locked`、`slug_taken`；422 `invalid_slug`、`slug_reserved`。

### `POST /api/projects/{project_id}/unpublish`

下线当前发布版本：`published_version_id=null`；`published_at` 保留；`<slug>` 立即 404；`app_state` 保留（重新发布同 slug 数据仍在）。**200** 返回发布状态对象（`published_url:null`）。幂等（未发布时返回 200 当前状态）。**不会**清空版本、预览或画布。

### 发布相关边界

- **slug 规则**：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 字符，小写字母/数字/连字符，不能首尾连字符）；保留词 `www,app,api,admin,super-atoms,auth,docs,help,status,assets,static,cdn,mail,preview,pv`；`pv-` 前缀禁止；全局唯一（首次发布锁定）。
- **slug 变更**：P0 首次发布后不可改；要换先 unpublish，再以新 slug 发布；旧 slug 404；`app_state` 不迁移（文档/UI 明示）。
- **预览与发布隔离**：预览数据命名空间 `pv-<preview_slug>`；发布数据命名空间 `<slug>`；数据不互通。
- **多页面**：`versions.pages` 来自构建；`entry_route` 选择入口；未列出的 route 发布 409/422。P0 starter 可能只有 `/`。
- **atomsdb 持久化验收**：生成应用必须能用 `window.atomsdb` 写入数据，刷新后仍在；见 [09](09-apps-runtime.md)。

## 6. 与版本相关的 SSE 事件

`version.created` / `version.updated` / `version.restored` / `preview.updated` / `publish.updated` / `build.updated` 的 payload 见 [10-events-sse.md](10-events-sse.md)。客户端收到后重取 `GET /versions/{id}` 或版本列表；不要从事件 payload 推测指针状态。
