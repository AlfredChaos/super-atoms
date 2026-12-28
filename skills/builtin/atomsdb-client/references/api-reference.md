# atomsdb API Reference

应用域只暴露同源 `/api/apps/{namespace}/state` 接口，`/sdk.js` 已封装下列操作；一般直接用 `window.atomsdb`，排查问题时对照本表。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/apps/{namespace}/state?client_id=...&prefix=...&limit=...` | 列出 key（`limit` 默认 200，最大 1000），按 key 升序 |
| `GET` | `/api/apps/{namespace}/state/{key}?client_id=...` | 读取单 key；不存在 404 `state_not_found`（SDK 的 `get` 返回 `null`） |
| `PUT` | `/api/apps/{namespace}/state/{key}` | Upsert：body `{"client_id": "...", "value": <json>}` |
| `DELETE` | `/api/apps/{namespace}/state/{key}?client_id=...` | 删除 key，幂等 |
| `POST` | `/api/apps/{namespace}/state/batch` | 原子批量：`{"client_id": "...", "operations": [{"op": "put"/"delete", ...}]}`，≤50 条 |

- `namespace` 由 Host 决定：预览 `pv-<preview_slug>`、发布 `<slug>`；跨 namespace/不存在返回 404。
- `client_id`：1–64 字符，`^[A-Za-z0-9_-]{1,64}$`；SDK 自动在 `localStorage` 生成并保存。
- `key`：1–128 字符，`^[A-Za-z0-9._:-]{1,128}$`；URL 路径中含 `:` 等字符由 SDK 编码。
- `value`：任意 JSON，序列化后 ≤64KB；每个 `(namespace, client_id)` ≤256 个 key。

## 错误码

| HTTP | code | 处理建议 |
|---|---|---|
| 400 | `invalid_client_id` / `invalid_key` | 检查调用参数与 key 字符集 |
| 404 | `app_not_found` / `state_not_found` | 单 key 不存在时 SDK 返回 `null`；其它 404 提示应用不可用 |
| 413 | `payload_too_large` | 拆小 value（>64KB） |
| 413 | `app_state_quota_exceeded` | 清理旧 key 或改用更少的 key |
| 422 | `validation_error` | 检查 batch 操作结构与 JSON 类型 |
| 429/503 | `rate_limited` / `service_unavailable` | 显示可重试提示，稍后重试 |

## 安全与数据生命周期

- 应用 Host 不携带工作台 `sa_owner` Cookie，也拿不到工作台 API；应用数据只按匿名 `client_id` 隔离。
- 预览与发布 origin 不同，`client_id` 与数据互不相通；预览链接轮换后旧 `pv-*` 数据不可访问。
- 下线/重新发布同一 slug 保留数据；首次发布后 P0 不改 slug，换 slug 不迁移数据。
