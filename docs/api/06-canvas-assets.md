# 06 · World Canvas、资产与 AIGC Job

> 相关：ADR-0007、ADR-0010、ADR-0015、04 §6.9、架构 §5.4.3 / §5.4.6。画布是项目级共享视图；连线为只读派生边；资产是独立领域对象。

## 1. Canvas 对象

### `GET /api/projects/{project_id}/canvas`

返回当前画布快照：

```json
{
  "project_id": "9d1e...",
  "revision": 12,
  "viewport": {"x": 0, "y": 0, "zoom": 1},
  "groups": [
    {"id": "cg_...", "label": "素材", "x": 40, "y": 320, "width": 420, "height": 300, "z_index": 0, "created_at": "...", "updated_at": "..."}
  ],
  "nodes": [
    {
      "id": "cn_...",
      "item_type": "version",
      "ref_id": "v_...",
      "x": 28,
      "y": 34,
      "width": 152,
      "height": 104,
      "z_index": 1,
      "group_id": null,
      "data": {},
      "created_at": "...",
      "updated_at": "..."
    },
    {
      "id": "cn_...",
      "item_type": "asset",
      "ref_id": "as_...",
      "x": 60,
      "y": 350,
      "width": 180,
      "height": 110,
      "z_index": 2,
      "group_id": "cg_...",
      "data": {},
      "created_at": "...",
      "updated_at": "..."
    }
  ],
  "edges": [
    {"id": "e:version_parent:v_2:v_1", "source": {"type": "version", "id": "v_2"}, "target": {"type": "version", "id": "v_1"}, "edge_type": "version_parent", "label": null, "derived": true},
    {"id": "e:asset_version:as_1:v_1", "source": {"type": "asset", "id": "as_1"}, "target": {"type": "version", "id": "v_1"}, "edge_type": "asset_version", "label": "用于 V1", "derived": true}
  ]
}
```

| 字段 | 说明 |
|---|---|
| `revision` | 项目画布乐观锁版本；所有写操作必须带当前 `base_revision`，成功后 +1；不一致返回 409 `canvas_revision_conflict` |
| `viewport` | `{x, y, zoom}`；`zoom` 0.25–4.0；随 `PATCH /canvas/viewport` 保存，按项目隔离 |
| `nodes[].item_type` | P0：`version`、`preview`、`card`、`bot`、`asset`；`signal` 保留 P1（本版创建返回 422 `item_type_not_supported`） |
| `nodes[].ref_id` | `version` → `versions.id`；`preview` → 被预览的 `versions.id`；`card` → `cards.id`；`bot` → `agent_definitions.id`；`asset` → `assets.id` |
| `nodes[].data` | 可选前端/服务端附加信息（如 label）；不接受二进制/大文本 |
| `groups[]` | `canvas_groups` 分组/素材框；`canvas_items.group_id` 可空引用；删除分组不删节点/资产 |
| `edges[]` | **只读派生边**，不存表、不可直接写：`version_parent`（source=子版本→target=父版本）、`preview_version`（source=preview→target=version）、`asset_version`（source=asset→target=version，label「用于 Vn」）、`card_ticket`（source=card→target=ticket）、`bot_ticket`（source=bot→target=活跃 ticket） |

**自动节点规则（领域事件自动创建/维护，幂等 `(project_id,item_type,ref_id)` 唯一）**

> 节点存在性：版本软删/物理清理、资产 GC 删除、项目 `cleanup_project(mode="delete")` 删除领域对象时，会先锁 `projects` 行，再删除对应 `version`/`preview`/`asset` 节点，`canvas_revision` +1 并写 `canvas.updated`（`changed.change="node_deleted"`，`changed.reason ∈ {version_deleted, version_purged, asset_deleted, project_cleanup}`）；`restore_deleted_version` 恢复 verified 版本时重建缺失的 `version` 节点，`preview` 仅在不存在或恢复版本即项目 head（或 head 为空）时创建/改指（恢复旧版本不抢占现有 preview），有变化时写 `canvas.updated`（`changed.change="auto_nodes"`，`reason="version_restored"`）；`canvas_snapshot` 额外过滤指向已软删/不存在版本的 `version`/`preview` 节点（防御历史残留），不会返回悬空节点。

- `asset`：上传完成或 AIGC 成功且 `place_on_canvas=true` 时创建（默认归入「素材」分组；若分组不存在则服务端按需创建 `label="素材"`）。
- `version`：verified 时创建；`preview`：项目的当前预览节点指向最新 verified/预览版本（每项目最多一个 `preview` 节点，更新 ref_id；`restore_deleted_version` 恢复旧版本时只重建其 `version` 节点，不移动已有 `preview`）。
- `card`：待处理/需要展示的卡片创建（`preview`/`approval`/`system_problem` 等按卡片协议自动投影）；`bot`：项目创建时为 Milo/Nova/Pip/Scout 创建四个节点。
- `signal` 节点 P1；P0 不生成。删除画布节点只删摆放，不删领域对象；下次领域事件可能重新创建对应节点（若已删除版本/资产节点，可由用户通过 POST nodes 重新放置）。

**写操作通用规则**：所有请求体必须含 `base_revision`（整数）；成功响应返回新 `revision`；客户端每次保存后用返回的 revision 更新本地。画布 SSE 推送 `canvas.updated`（见 10），收到后可 `GET /canvas` 重取。

### `PATCH /api/projects/{project_id}/canvas/viewport`

请求：`{"x": 120, "y": -40, "zoom": 1.25, "base_revision": 12}`。成功 **200** `{"revision": 13, "viewport": {"x":120,"y":-40,"zoom":1.25}}`。校验：zoom 0.25–4.0，x/y -100000–100000。409 冲突见上。

### `POST /api/projects/{project_id}/canvas/nodes`

在画布放置一个已存在领域对象的节点（手动添加/重新放置被删除节点）。

```json
{
  "item_type": "asset",
  "ref_id": "as_...",
  "x": 60, "y": 350,
  "width": 180, "height": 110,
  "z_index": 2,
  "group_id": "cg_...",
  "data": {},
  "base_revision": 13
}
```

- 校验：`item_type` 支持；`ref_id` 属于同项目且对应对象存在（`version/card/asset/bot`；`preview` 对应 verified 版本，逻辑为项目预览节点：若已存在 preview 节点则更新 ref_id）；坐标/宽高/层级合法（width/height 40–2000，z_index 0–10000，x/y -100000–100000）；`group_id` 同项目。
- 幂等：若 `(item_type, ref_id)` 已存在节点且不是 `preview`，返回 **200** 现有节点（不改变位置；需要移动用 PATCH）；否则 **201** `{revision, node}`；`preview` 节点存在时 POST 会更新其 ref_id（200）。
- 错误：422/404/409。

### `PATCH /api/projects/{project_id}/canvas/nodes/{node_id}`

局部更新：`x, y, width, height, z_index, group_id, data, base_revision`（至少一个可改字段）。`group_id:null` 移出分组。成功 **200** `{revision, node}`。404 `canvas_node_not_found`；409 冲突。

### `DELETE /api/projects/{project_id}/canvas/nodes/{node_id}?base_revision=13`

删除摆放（不删除领域对象/资产）；成功 **200** `{"revision": 14, "deleted_node_id": "cn_..."}`；幂等：节点不存在返回 404 `canvas_node_not_found`；`base_revision` 必填。

### `POST /api/projects/{project_id}/canvas/groups`

请求：`{"label":"素材","x":40,"y":320,"width":420,"height":300,"z_index":0,"base_revision":14}`；**201** `{revision, group}`；label 1–60 字符；宽高 80–4000。

### `PATCH /api/projects/{project_id}/canvas/groups/{group_id}`

可改 `label,x,y,width,height,z_index,base_revision`；成功 **200** `{revision, group}`。

### `DELETE /api/projects/{project_id}/canvas/groups/{group_id}?base_revision=14`

删除分组：将其中 `canvas_items.group_id` 置空（返回 `ungrouped_node_ids`），不删节点/资产；**200** `{"revision":15,"deleted_group_id":"cg_...","ungrouped_node_ids":["cn_..."]}`。

## 2. Asset 对象

```json
{
  "id": "as_...",
  "project_id": "9d1e...",
  "kind": "image",
  "source": "upload",
  "status": "ready",
  "original_filename": "storefront.jpg",
  "mime": "image/jpeg",
  "bytes": 223344,
  "sha256": "abc...",
  "width": 1280,
  "height": 960,
  "duration_ms": null,
  "meta": {"prompt": null, "provider": null, "model": null},
  "created_by": "owner",
  "created_by_agent_id": null,
  "ticket_id": null,
  "run_id": null,
  "latest_job_id": "aj_...",
  "canvas_node_id": "cn_...",
  "referenced_by_versions": [{"id": "v_...", "number": 1, "path": "assets/hero.jpg", "sha256": "abc..."}],
  "content_url": "/api/assets/as_.../content",
  "thumbnail_url": "/api/assets/as_.../thumbnail",
  "archived_at": null,
  "created_at": "2026-12-28T04:10:00Z",
  "updated_at": "2026-12-28T04:10:03Z"
}
```

- `kind ∈ {image, video, audio, text, other}`；`source ∈ {upload, aigc, app}`；`status ∈ {pending, processing, ready, failed, archived}`；`created_by ∈ {owner, agent, system}`。
- `meta` 可包含 AIGC `prompt/provider/model/params`（不包含密钥）；文本资产可在 `meta.text` 保存 ≤256KB UTF-8 文本快照（超过则只存文件，`meta.has_text=false`）。
- `content_url` / `thumbnail_url` 是 owner API 相对路径（需要 Cookie）；不暴露内部 `storage_key`。`referenced_by_versions` 来自 `version_assets`，只返回同项目未软删版本（已软删/回收站版本视为不存在，但其 `version_assets` 引用仍保护资产不被物理 GC，直到回收站物理清理）；发布后删除画布节点不影响它。
- `thumbnail_url` 对 image/video 可用，其他 kind 为 null。

## 3. 资产 API

### `GET /api/projects/{project_id}/assets`

查询：`kind`、`source`、`status`、`include_archived`（bool，默认 false）、`limit`、`cursor`。返回 `{items: Asset[], next_cursor}`，按 `created_at DESC`。

### `POST /api/projects/{project_id}/assets`

上传文件（`multipart/form-data`）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `file` | binary | 是 | 单文件 ≤25MB（T0 校准）；白名单：`image/png,jpeg,webp,gif`、`video/mp4,webm`、`audio/mpeg,wav`、`text/plain,text/markdown`；**拒绝 SVG/HTML/JS**；否则 415/413 |
| `place_on_canvas` | bool | 否 | 默认 `true`；完成后生成/确保 `asset` 节点 |
| `group_id` | string | 否 | 仅 `place_on_canvas=true`；必须是同项目 `canvas_groups`；缺省归入/创建「素材」分组 |
| `purpose` | string | 否 | `canvas`（默认）或 `message`；仅元数据用途，不影响权限 |

**行为**：写 `assets(status=pending, source=upload)` + `asset_jobs(type=upload_process)`，入队；返回 **202** `{"asset": Asset, "job_id": "aj_..."}`。图片重编码/去 EXIF、视频 poster、文本快照等由 Worker 处理；完成后 `assets.status=ready`，SSE `asset.updated` + `canvas.updated`。失败 `status=failed`，可 retry。
**错误**：415 `unsupported_media_type`、413 `file_too_large`、422、404 `canvas_group_not_found`、400 缺文件。

### `GET /api/assets/{asset_id}`

返回 Asset（同上）。404 `asset_not_found`。不属于当前 owner 的项目也 404。

### `GET /api/assets/{asset_id}/content`

Owner 鉴权后返回原文件二进制（`Content-Type: <mime>`、`Content-Length`、`ETag: "<sha256>"`）。支持 `HEAD`、`If-None-Match`（匹配返回 304）与 `Range`（视频/音频）→ 206/416；`?download=1` 添加 `Content-Disposition: attachment`。已归档资产仍可读（供历史消息/画布查看，策略见下）；已物理删除返回 404。`Cache-Control: private, max-age=3600`。OpenAPI 将该端点声明为 200/206/304/416，成功响应为二进制 `*/*`（实际 `Content-Type` 取资产 mime）。

### `GET /api/assets/{asset_id}/thumbnail`

返回缩略图/视频 poster（WebP/JPEG/PNG）；非媒体或未生成返回 404 `thumbnail_not_available`；已归档仍可用。Owner 鉴权。OpenAPI 声明 200/304 与二进制 `image/*`。

### `POST /api/assets/{asset_id}/retry`

重试该资产最近失败的处理/AIGC job（无请求体或 `{}`）；仅当资产 `status=failed` 且最近 job 为 failed/cancelled 时允许，否则 409 `asset_not_retryable`；创建新的 job（新 id），资产回到 `pending`；**202** `{"asset": Asset, "job_id": "aj_..."}`。不重复创建资产。

### `POST /api/assets/{asset_id}/cancel`

取消该资产当前 queued/running 的 job（幂等；无活跃 job 返回 200 当前资产）；**202** `{"asset": Asset}`；job 状态 `cancelled`；资产 `status=failed`（failure 原因 `cancelled` 写入 job.error），不伪装 ready。

### `DELETE /api/assets/{asset_id}`

显式删除/归档：

- 若资产被任何 `version_assets` 引用（含历史版本）：**不能物理删除**；置 `status=archived`、`archived_at=now()`；**200** `{"id":"as_...","status":"archived"}`；文件保留（供版本/历史消息读取），不再出现在默认列表（`include_archived` 可见）；已发布版本仍从自身 dist 加载，不受影响。
- 若未被引用：删除资产存储文件与元数据，并删除对应 `canvas_items`（节点消失）；**200** `{"id":"as_...","status":"deleted"}`。
- 删除画布节点（`DELETE /canvas/nodes/{id}`）与资产删除无关；删除节点不删资产（ADR-0007）。

### 资产自动 GC（CAP-10b）

周期任务 `retention_gc`（`app/domain/retention.py`，配置见 [`../engineering/limits.md`](../engineering/limits.md) §10）对 `created_at` 超过 `RETENTION_ASSET_TTL_DAYS`（默认 7 天）的资产执行：

- **无引用**（无任何 `version_assets` 行——含回收站版本、无 `message_attachments`、无画布 `item_type=asset` 节点）且无 `queued/running` `asset_jobs`：删除 `assets` 行并写 `asset.updated`（`deleted=true`），事务提交后删除 `DATA_DIR/assets/<project>/<asset>` 文件与缩略图目录，释放存储配额（`storage_usage` 自动下降）。
- **被已发布版本（`projects.published_version_id`）或 `pinned=true` 版本引用**：**永不物理删除**；到期后仅置 `status=archived`、`archived_at=now()` 并写 `asset.updated`，文件保留可读（沿用显式删除的归档语义）。
- **被其它版本（草稿/回收站）、消息附件或画布节点引用**，或存在活跃 `queued/running` job：跳过（受保护），不归档不删除。
- 文件删除时机：资产 GC/清理先删除并提交 `assets` 数据库行（级联附件/任务/画布节点并写事件），成功后在事务提交回调里删除 `DATA_DIR/assets/<project>/<asset>` 文件目录；回滚/死锁/中途异常不会删除文件（不会出现行仍在、文件已删）。提交后 unlink 失败（`OSError`/`AssetStoreError`）时记录结构化日志 `action=gc_item_failed`、`stage=asset_file_delete`（清理钩子 `project_cleanup_asset_file`）并进入返回的 `failures`，遗留目录由孤儿文件扫描回收；重复 GC 幂等。
- `DATA_DIR/assets` 中不被任何 `storage_key`/缩略图引用且 mtime 超过 `RETENTION_ORPHAN_FILE_TTL_DAYS` 的孤儿文件（含 `.upload-*` 残留）会被同一周期任务清理；`DELETE /api/assets/{asset_id}` 的显式删除/归档行为保持不变。

### `POST /api/projects/{project_id}/assets/generate`

owner 直接触发 AIGC 生成（不需要 Agent；工具调用路径走 Agent grant，见 04/07）。

**请求**

```json
{
  "kind": "image",
  "prompt": "咖啡店新品海报，陶土橙与奶油色",
  "params": {},
  "provider_config_id": null,
  "place_on_canvas": true,
  "group_id": null
}
```

- `kind ∈ {image, video}`；`prompt` 1–4000 字符；`params` 对象 ≤4KB；`provider_config_id` 可空（使用系统/owner 默认启用的 media provider，默认 mock adapter；没有可用 media provider 时 409 `media_provider_unavailable`）；`place_on_canvas` 默认 true。
- **202** `{"asset": Asset, "job_id": "aj_..."}`（`source=aigc`，`status=pending`）；worker 完成后 `ready` + SSE + 自动画布节点；失败可 retry。成本/限额仅占位记账，不执行拦截。
- 所有 AIGC 生成必须通过 `asset_jobs` 异步执行；不在 HTTP 请求内同步等待视频/图片。
- **P0 mock 语义**：系统默认 media provider 为 `adapter="mock"`；产物为确定性占位媒体，`asset.meta.is_mock=true`/`provider`/`model`/`prompt`/`params` 显式标明，不代表真实厂商生成。`params.mock_fail=true`（或 `params.mock_mode="fail"`）用于验证失败路径，job 以 `mock_generation_failed` 失败。显式指定不可用/已禁用/非本 owner 的 `provider_config_id` 或禁用系统 media provider 时返回 409 `media_provider_unavailable`；非 mock adapter 在 P0 明确失败为 `media_provider_unavailable`，不伪造成功。

## 4. Asset Job

### AssetJob

```json
{
  "id": "aj_...",
  "project_id": "9d1e...",
  "asset_id": "as_...",
  "type": "generate_image",
  "provider_config_id": "pc_media_...",
  "prompt": "咖啡店新品海报，陶土橙与奶油色",
  "params": {},
  "status": "running",
  "error": null,
  "attempts": 1,
  "created_at": "2026-12-28T04:10:00Z",
  "started_at": "2026-12-28T04:10:01Z",
  "finished_at": null
}
```

`type ∈ {upload_process, generate_image, generate_video}`；`status ∈ {queued, running, succeeded, failed, cancelled}`。

### `GET /api/projects/{project_id}/asset-jobs`

查询 `asset_id`、`status`、`limit`、`cursor`；返回 `{items: AssetJob[], next_cursor}`，按 `created_at DESC`。

### `GET /api/asset-jobs/{job_id}`

返回 AssetJob。

### `POST /api/asset-jobs/{job_id}/retry`

仅当 job `status=failed|cancelled` 且对应资产非 ready 时可重试；创建一个新 job（不修改旧 job 历史），资产置 `pending`；**202** `{job: AssetJob, asset: Asset}`；否则 409 `job_not_retryable`。

### `POST /api/asset-jobs/{job_id}/cancel`

仅 `queued|running` 可取消；置 `cancelled`、`finished_at`；若运行中的 provider 支持中断则取消；资产置 `failed`；**200** AssetJob；幂等（已 cancelled 返回 200；其他终态 409 `job_not_cancellable`）。

## 5. 事件与验收

- 相关 SSE：`asset.created`（插入 pending）、`asset.updated`（状态/元数据/ready/failed/archived）、`asset_job.created`、`asset_job.updated`、`canvas.updated`（节点/分组/视口变更）。完整 payload 见 [10-events-sse.md](10-events-sse.md)。
- 画布写冲突：并发两标签页改变节点/视口 → 后到者 409 `canvas_revision_conflict`，重取 `GET /canvas` 后重试（质量场景 Q14）。
- 安全：上传 MIME 白名单、拒绝 SVG/HTML/JS、图片重编码/去 EXIF（T0 实现细节）；不通过 `innerHTML` 渲染；资产二进制不入 PostgreSQL；媒体存储 P0 本地/PVC、P1 对象存储（ADR-0010）。
- 验收：上传图片 → ready → 画布节点出现；删除画布节点 → 资产仍在；恢复该节点可重新放置；删除被版本引用资产 → 只能 archived；已发布版本访问图片仍成功。
- **部署限制（ADR-0010）**：P0 `LocalDirAssetStore` 写入 `DATA_DIR/assets/<project_id>/<asset_id>/...`。Web 与 Worker 必须挂载同一个共享 `DATA_DIR`（PVC）或按单副本运行；`DATA_DIR` 不共享时上传文件对 Worker/其他副本不可见（单副本限制）。已发布版本从自身 artifact dist 提供资源，不依赖运行中的资产存储或画布节点。
- **`use_asset` 烘焙**：Nova 工具 `asset.use`（`use_asset(asset_id, target_path)`）把同项目 `ready|archived` 资产钉到当前草稿版本：`target_path` 必须位于 `public/assets/...` 且扩展名匹配资产 MIME；写入 `version_assets(version_id, asset_id, path, sha256)`。构建时 Worker 从 `AssetStore` 读取并按 `assets[]` 发送给 builder-sandbox 烘焙进 dist；发布产物从 artifact 读取，删除画布节点或被引用资产归档后仍可访问。
