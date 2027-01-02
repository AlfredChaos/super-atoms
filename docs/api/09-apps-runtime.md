# 09 · 公开应用运行时与 atomsdb

> 相关：ADR-0004、ADR-0007、ADR-0015、04 §6.6、架构 §5.2.3。应用运行在独立子域，**不携带 `sa_owner` Cookie**；数据按匿名 `client_id` 持久化。

## 1. Host 路由与静态资源

| Host | 校验条件 | 行为 |
|---|---|---|
| `pv-<preview_slug>.example.com` | 存在 `versions.preview_slug=<preview_slug>`、`status=verified`、`preview_enabled=true`、`deleted_at IS NULL` 且预览未过期（`preview_expires_at IS NULL` 或 `> now`） | 返回该版本 dist；`namespace = pv-<preview_slug>`；关闭/轮换预览后 404；超过 `RETENTION_PREVIEW_TTL_DAYS`（默认 7 天）返回 **410 `preview_expired`**（`details.expired_at`、`details.hint=regenerate_preview_link_or_republish`，message 提示重新生成或重新发布；静态路径、`/sdk.js` 与 `/api/apps/pv-*` 同样 410）；重新调用 `preview-link` 续期/轮换后恢复 |
| `<slug>.example.com` | 存在 `projects.slug=<slug>` 且 `published_version_id` 非空 | 返回 `published_version_id` 的 dist；`namespace = <slug>`；未发布/下线后 404 |
| `super-atoms.example.com` | 工作台 | `/api/*`、`/health/*`、工作台 SPA；**不服务** `/api/apps/*` 应用数据（按 namespace Host 校验，返回 404 `namespace_host_mismatch`） |

**通用响应**

- `GET /` 与未知的非 `/api` 路径（SPA fallback）返回 `index.html`（`Cache-Control: no-store`）。
- 静态资源 `Cache-Control`（预览 `pv-*` 与发布 `<slug>` 一致；L0/L1/L2 应用通用）：

  | 资源 | `Cache-Control` | 说明 |
  |---|---|---|
  | `index.html` / SPA fallback | `no-store` | 入口 HTML 每次取最新 |
  | `manifest.webmanifest`（任意 `*.webmanifest`） | `no-cache` | 每次重新验证；`Content-Type: application/manifest+json` |
  | `sw.js` / `service-worker.js` 等 service worker | `no-cache` | 不可被长缓存，浏览器更新检查拿到最新脚本 |
  | `assets/*` | `public, max-age=31536000, immutable` | 带内容哈希的静态资源 |
  | `icons/*` 与其他非哈希静态文件 | `public, max-age=300` | 固定文件名短缓存（PWA 图标由 profile 颜色生成） |

  PWA 安装、离线壳与更新说明见 [`../engineering/pwa.md`](../engineering/pwa.md)。
- 响应头包含 CSP（示例）：`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'self' https://super-atoms.example.com`。若环境回退主域 path（ADR-0004/0015），必须按安全降级文档处理（iframe `sandbox` 无 `allow-same-origin`，atomsdb 限制）。
- 应用 Host **不设置** `sa_owner` Cookie；不开启 CORS；请求 `/api/projects/*` 等 owner API 因无 Cookie 返回 401（且应用域看不到工作台 Cookie）。
- `/sdk.js` 在应用 Host 上提供（`Content-Type: application/javascript`），由构建产物 `index.html` 引用或用户自行引入；见 §3。

**资源校验**：发布/预览 dist 来自该版本的 `artifacts`；版本文件树中的媒体资产在构建时已烘焙进 dist（`version_assets`），应用运行时不需要 owner 资产 API/Cookie。预览 TTL 到期只影响 `pv-*` Host，不影响已发布 `<slug>`（已发布版本 ptr 为空或非该版本时 404 `app_not_found`）。

## 2. 应用数据 API（atomsdb 后端）

**路径**：`/api/apps/{namespace}/state`；`namespace` 必须与请求 Host 对应（`pv-*` 或 slug），且应用存在/可见；否则 404 `app_not_found` / `namespace_host_mismatch`。无 owner Cookie；数据访问只凭 `client_id`。所有响应 `Cache-Control: no-store`。

**错误主体**（统一）：

```json
{"error": {"code": "invalid_client_id", "message": "client_id is required"}, "request_id": "req_..."}
```

### `client_id` 与 `key`

- `client_id`：1–64 字符，`^[A-Za-z0-9_-]{1,64}$`；由 SDK 在应用 localStorage 生成/保存（`atomsdb:client_id`）；不要求服务端签发；不同浏览器/设备不同 ID；缺失/非法 → 400 `invalid_client_id`。**不是认证**，只做匿名数据分区；不要在应用里把它当安全密钥/共享空间。
- `key`：1–128 字符，`^[A-Za-z0-9._:-]{1,128}$`（URL 路径中做 URL 编码）；不合法 → 400/422 `invalid_key`。
- `value`：任意 JSON（对象/数组/字符串/数字/布尔/null）；序列化后 ≤64KB（超限 413 `payload_too_large`）。每个 `(namespace, client_id)` 最多 256 个 key（超限 413 `app_state_quota_exceeded`）；工程性限制，不是产品配额。单次 `batch` ≤50 个操作。

### `GET /api/apps/{namespace}/state`

查询：`client_id`（必填）、`prefix`（可选，按 key 前缀过滤）、`limit`（默认 200，最大 1000）。返回：

```json
{
  "namespace": "todo-app",
  "client_id": "3b8e...",
  "items": [
    {"key": "todos", "value": [{"id":"1","text":"买咖啡豆","done":false}], "updated_at": "2026-12-28T04:20:00Z"}
  ],
  "total": 1
}
```

按 `key ASC` 排序。

### `GET /api/apps/{namespace}/state/{key}`

查询 `client_id`；返回 `{"key":"todos","value":[...],"updated_at":"..."}`；不存在返回 **404 `state_not_found`**（SDK 的 `get` 映射为 null）。`key` URL 编码（如 `todos%3A1`）。

### `PUT /api/apps/{namespace}/state/{key}`

**请求**：

```json
{"client_id": "3b8e...", "value": [{"id":"1","text":"买咖啡豆","done":false}]}
```

- Upsert（存在则更新，`updated_at` 刷新）；返回 `200 {"key":"todos","value":[...],"updated_at":"..."}`；新建也返回 200（幂等写，`upsert:true` 可选）。
- 原子单 key 写入；并发同 key 后写覆盖（无版本号；SDK 不提供事务跨 key，需要原子多 key 用 batch）。

### `DELETE /api/apps/{namespace}/state/{key}`

查询 `client_id`；删除 key（不存在也成功）；返回 `200 {"key":"todos","deleted":true|false}`；幂等。

### `POST /api/apps/{namespace}/state/batch`

原子批量操作（≤50 操作；单事务；任一失败整体回滚）。

```json
{
  "client_id": "3b8e...",
  "operations": [
    {"op": "put", "key": "todos", "value": [...]},
    {"op": "delete", "key": "draft:1"},
    {"op": "put", "key": "meta", "value": {"count": 1}}
  ]
}
```

**200** `{"applied": 3, "results": [{"op":"put","key":"todos"}, ...]}`。`op ∈ {put, delete}`；`put` 必须带 `value`；超限/非法 key 返回 413/400 且不写入任何操作；通过 batch 新增 key 也计入 256 上限。

### 错误汇总

| HTTP | code | 场景 |
|---|---|---|
| 400 | `invalid_client_id` / `invalid_key` / `bad_request` | 缺/非法 client_id、key |
| 404 | `app_not_found` / `namespace_host_mismatch` / `state_not_found` | Host 与 namespace 不匹配、应用不可用、key 不存在（仅 GET 单 key） |
| 413 | `payload_too_large` / `app_state_quota_exceeded` | value 超 64KB / key 数超 256 / batch 超限 |
| 422 | `validation_error` | JSON/op 不合法 |
| 429/503 | `rate_limited` / `service_unavailable` | 工程性保护（按 owner/IP 限流，见 `docs/engineering/limits.md`）/服务不可用 |

## 3. atomsdb SDK（`/sdk.js`）

在应用 `index.html` 引入同源 `/sdk.js`（starter 模板已注入，确保构建产物包含此 script 标签）：

```html
<script src="/sdk.js"></script>
<script>
  async function save() {
    await window.atomsdb.set("booking:last", {name, phone, time});
    const all = await window.atomsdb.list("booking:");
    render(all);
  }
  async function load() {
    const items = await window.atomsdb.list("booking:");
    render(items);
  }
  load();
</script>
```

**全局 API**（全部返回 Promise；自动管理 `client_id`）：

| 方法 | 行为 | 对应后端 |
|---|---|---|
| `atomsdb.get(key)` | 读取一个 key；不存在返回 `null` | `GET /api/apps/{namespace}/state/{key}`（404 → null） |
| `atomsdb.set(key, value)` | 写入/覆盖 key | `PUT /api/apps/{namespace}/state/{key}` |
| `atomsdb.remove(key)` | 删除 key；返回 boolean 是否删除 | `DELETE /api/apps/{namespace}/state/{key}` |
| `atomsdb.list(prefix = "")` | 列出 key；返回 `[{key, value}]` | `GET /api/apps/{namespace}/state?prefix=...` |
| `atomsdb.batch(operations)` | 原子批量操作（`[{op:"put" 或 "delete", key, value?}]`） | `POST /api/apps/{namespace}/state/batch` |
| `atomsdb.clientId` | 当前浏览器该 origin 的匿名 client_id（只读字符串） | 本地 localStorage `atomsdb:client_id` |

**client_id 生成**：首次加载 `/sdk.js` 时读取 `localStorage["atomsdb:client_id"]`，无则用 `crypto.randomUUID()`（无 crypto 时随机 32 位 hex）生成并保存；不用 Cookie；预览（`pv-*`）与发布（`<slug>`）是不同 origin，各有独立 client_id 与数据命名空间。SDK 不发送 owner Cookie（浏览器也不会发送到应用域）。

**错误**：SDK 抛出 `Error`，带 `error.code`/`status`（可通过 `atomsdb.lastError` 读取）；不静默吞失败；写入失败时应用应显示错误，不伪装成功。

**验收要求**：starter/生成应用必须包含至少一个真实使用 atomsdb 的读写示例（如 Todo 列表、预约表单），手测：写入 → 刷新页面 → 数据仍在；构建/验收套件中 `build-5` 应覆盖持久化场景。不得用内存变量/静态 HTML 预填值假装持久化。

## 4. 边界与限制

- 应用数据**只按浏览器匿名 client_id 隔离**；默认不共享跨设备/跨用户；P1 才评估共享 space code/登录。
- 预览与发布命名空间隔离；`preview-link` 轮换（`rotate=true`）会产生新 `pv-*` slug，旧预览数据不可访问；下线/重新发布同 slug 保留应用数据；首次发布后 P0 不可改 slug，换 slug 不迁移数据（ADR-0015）。
- 应用不能访问 owner API/连接器/定时器/设置/资产上传；CSP `connect-src 'self'` 限制请求只到自身 origin。
- 不提供应用服务器端业务逻辑/数据库/SQL；P0 生成应用是静态前端 + `atomsdb` 键值持久化；第三方后端/支付/任意 npm 依赖不在范围。
