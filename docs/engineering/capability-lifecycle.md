# 能力档位与资源生命周期（配额、清理与 GC）

> **状态**：2027-01-01 起为**设计稿**；对应 [GitHub #168](https://github.com/AlfredChaos/super-atoms/issues/168)（CAP-10），档位与 profile 契约见 [ADR-0021](../adr/0021-capability-profiles.md)。**2027-01-02：§3 配额、§4 构建前配额预检/并发/队列/日志/清理已由 CAP-10a（#186）实现；§5 版本/资产/预览 GC、预览 TTL、构建日志 TTL 与项目清理钩子已由 CAP-10b（#187）实现；CAP-10c（#188 / #202 / #204）已实现 L3/L4 运行时生命周期服务层（`runtime_instances` 状态机、`RuntimeAdapter` 契约/stub、`ensure_runtime_ready`/`execute_runtime_request`、`runtime_watchdog` 周期收敛、retention/cleanup 停止钩子与配置），实际配置与默认值以 [`limits.md`](limits.md) §9/§10/§11 为准；真实 L3 平台动作（#165）与 L4 托管后端（#166）运行时/HTTP 路由仍未实现。** 文中“建议初始值”不再是唯一口径。
> **相关**：[`limits.md`](limits.md)（已实现的 HTTP/队列/并发/token 限流）、[`lifecycle-state-machines.md`](lifecycle-state-machines.md)（业务状态机）、[`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md)（沙箱现状）。

## 1. 范围与现状

能力边界路线图把应用分为 L0–L4 五个档位（[ADR-0021](../adr/0021-capability-profiles.md)）。L0–L2 是静态托管，不占常驻进程，但版本、文件、预览、资产、构建产物会持续占 PVC 和数据库；L3/L4 一旦引入函数或常驻后端就会占 CPU、内存、端口，必须有配额与休眠/唤醒。本文定义这些资源的配额、清理、保留与收敛规则。

**当前已实现的保护**（沿用，不改语义）：

- HTTP / 消息 / Webhook / SSE / Agent run 并发限流与 owner/全站每日 token 预算（见 [`limits.md`](limits.md)）。
- 上传单文件 25MB 上限、上传 MIME 白名单、图片去 EXIF（[`../api/06-canvas-assets.md`](../api/06-canvas-assets.md)）。
- `app_state` 每 client 256 key、单 value ≤64KB。
- 项目事件 SSE 保留 1000 条 / 7 天；HITL 请求 24h 过期（watchdog）。
- builder-sandbox 每请求独立临时目录并在响应/超时后清理；构建超时 120s、页面验证 30s；并发信号量 2；`/tmp` 2Gi、`/cache` 1Gi；请求级文件数（≤200）、源码总大小（≤2 MiB）、资产数与大小（≤30 / ≤20 MiB）与 profile 驱动的依赖白名单/离线缓存覆盖校验在构建前执行（L0 纯静态、L1 React、L1 Vue 3、L2 PWA 共用同一校验框架，分别读取 `builder_sandbox/profiles/*.json`）；构建日志截断到 256KB。
- 版本 `files`/`artifacts` 不可变；已发布版本引用自有 dist；资产被版本/发布引用时不能删除、只能归档（`DELETE /api/projects/{pid}/assets/{aid}` 已实现“被引用归档 / 无引用物理删除”）；预览链接支持生成/轮换/关闭，已发布应用支持 unpublish；版本软删/回收站与无引用资产自动 GC 见下方 CAP-10b；项目删除/归档接口与 UI 仍未实现（#125）。

**CAP-10a（#186 / #191 / #192）已实现**：owner/应用（项目）存储配额（含手动编辑/恢复/Nova 草稿完整复制计费与资产任务完成复查）、项目/已发布应用/版本/资产数量配额、每日构建次数/并发/排队草稿上限、构建前源码/存储预检、`storage_quota_exceeded` / `source_limits_exceeded` / `count_quota_exceeded` / `build_quota_exceeded` 稳定错误码与中文可执行提示、CAP-10a 及共享锁写路径统一全局 advisory 顺序（幂等 → 会话 → 项目 → owner）；owner advisory 在所有 `owners`/`projects` 行锁与 owner 外键子表（idempotency_keys/projects/tickets）写入之前取得（`create_project`/`set_default_project` 不锁 `owners` 行，`lock_owner` 先 advisory 再行锁）；`evaluate_manual_edit_version` 与 `auto_name_project` 统一会话行先于项目行、`publish`/`restore`/attempt `_lock_scope`（含 follow-up drain）统一在行锁/事件写入前取项目 → owner advisory；`quota_rejected` 结构化日志与用量口径（详见 [`limits.md`](limits.md) §9）。构建日志计入存储配额，保留期限（TTL）由 CAP-10b 实现；Nova 覆盖 `version.files` 先写后查与构建产物预检预留口径见 §9 已知局限。

**CAP-10b（#187）已实现**：版本保留（默认保留最近 `RETENTION_VERSION_KEEP_COUNT=20` 个 verified + 当前已发布 + pinned + head/current）、软删回收站（`versions.deleted_at`，默认 `RETENTION_TRASH_DAYS=7` 后物理清理并释放 artifacts/builds/version_assets 存储）、草稿/失败版本 TTL（`RETENTION_DRAFT_TTL_DAYS=7`，跳过构建中/活跃 Ticket）、无引用资产超 TTL 清理（`RETENTION_ASSET_TTL_DAYS=7`；被 published/pinned 版本引用的资产只归档不物理删除；其他引用/活跃 job 保护）、构建日志 TTL（`RETENTION_BUILD_LOG_TTL_DAYS=30` 置 NULL）、孤儿文件与草稿临时目录扫描（`RETENTION_ORPHAN_FILE_TTL_DAYS=7`、`RETENTION_TEMP_TTL_DAYS=1`）、预览链接 TTL（`RETENTION_PREVIEW_TTL_DAYS=7`，过期返回 410 `preview_expired`，重新调用 preview-link 续期/轮换）、项目清理服务钩子 `cleanup_project(mode="archive"|"delete")`、周期任务 `retention_gc`（每小时 `17 * * * *`）；结构化日志 `retention_gc_completed` / `gc_item_failed`，清理后 `storage_usage` 与 CAP-10a 配额自动下降（详见 [`limits.md`](limits.md) §10）。

**尚未实现**：版本回收站恢复/置顶的 API 与 UI、项目/应用删除/归档接口与 UI（#125，服务层钩子已就绪）、真实 L3 平台动作（#165）与 L4 托管后端（#166）运行时及 HTTP 路由（CAP-10c 已交付服务层状态机/适配契约/watchdog/清理钩子，HTTP 503 错误映射与项目归档状态门禁随 #166）、L3/L4 内存上限与 cgroup 计量、独立 `/metrics` 导出。

## 2. 应用档位与运行时生命周期

| 档位 | 运行时类型 | 运行形态 | 生命周期 |
|---|---|---|---|
| L0 / L1 / L2 | `static` | 共享静态托管（app host 直接返回 `dist`） | **无常驻进程**；不受空闲休眠约束，只受存储配额、版本保留与预览 TTL 约束 |
| L3 | `function` | 平台受控动作（atomsdb / 定时 / Webhook / 连接器 / LLM），请求触发 | **请求级执行**：无请求即无资源占用；单次调用有超时、内存、CPU 与并发配额；不保存进程内状态 |
| L4 | `container` | 每应用独立运行时（平台固定镜像），持久数据放数据库/持久卷 | **`sleeping -> waking -> running -> stopping -> sleeping`**（CAP-10c 服务层已实现；真实容器待 #166）：空闲/最大运行时长自动停止，首个请求触发唤醒；默认每应用最多 1 副本 |

L4 运行时状态机（CAP-10c 服务层已实现；`app/domain/runtime.py:ALLOWED_TRANSITIONS`）：

```mermaid
stateDiagram-v2
  [*] --> sleeping: 创建 runtime_instances 行 / 停止完成
  sleeping --> waking: 首个请求到达（wake_attempts+1）
  waking --> running: adapter.wake/status 成功
  waking --> wake_failed: 唤醒超时/失败（可重试）
  waking --> stopping: 清理钩子停止
  running --> stopping: 空闲超时/最大运行时长/清理钩子
  running --> failed: invoke 失败（可重试）
  stopping --> sleeping: adapter.stop 成功
  stopping --> failed: 状态机保留边（当前无自动路径）
  failed --> waking: 下一请求重试
  wake_failed --> waking: 下一请求重试
```

| 规则 | 约定 |
|---|---|
| 唤醒入口 | 服务层 `ensure_runtime_ready` / `execute_runtime_request`：发现目标实例 `sleeping`（或 `failed`/`wake_failed`）在短事务内置 `waking` 并锁外调用 `adapter.wake`；`waking` 时返回加载态（`ready=false`、`retryable=true`、`retry_after_seconds=1`），后续请求用 `status` 推进并锁外 `invoke`；HTTP 路由、503 `runtime_waking`/`runtime_unavailable` 与 `Retry-After` 映射随 #166 接入 |
| 唤醒失败 | `waking` 超时（`wake_started_at + RUNTIME_WAKE_TIMEOUT_SECONDS + 5s` 宽限）或 adapter 失败转 `wake_failed`（记录 `failure_reason` 与 `wake_attempts`），下一次请求可重试；`wake_attempts` 代次栅栏忽略旧 attempt 结果，真实 adapter 须按 `runtime_id` 幂等/单飞（详见 `limits.md` §11） |
| 空闲判定 | `last_active_at` 为最后一次成功请求/激活时间；`RUNTIME_IDLE_TIMEOUT_SECONDS=900`、`QUOTA_RUNTIME_MAX_RUN_SECONDS=1800` 到期由请求路径或 `runtime_watchdog`（每分钟 cron）经 `running → stopping → adapter.stop → sleeping` 停止 |
| 状态持久化 | 运行状态、`last_active_at`、`idle_deadline`、`wake_started_at/wake_attempts`、`max_run_seconds`、`cpu_seconds_used/usage_day` 与配额使用写 `runtime_instances`（迁移 0010）；进程重启不丢状态，孤儿/超时实例由 watchdog 收敛 |
| 数据持久 | 持久数据在数据库或持久卷，不依赖进程内存；实例重启/休眠不丢数据 |
| 副本与并发 | 每应用默认 1 副本（`uq_runtime_instances_project_id` 兜底）；不提供横向扩容；adapter 调用全部在短事务/锁外，`_session_factory` 调用方 session 不得带未提交写/行锁 |

## 3. 配额（CAP-10a #191/#192 已实现；实际默认/配置见 [`limits.md`](limits.md) §9）

配额按 owner / 项目 / 应用三级生效；超限在入口或预检阶段拒绝，不创建版本/构建。所有值可按环境配置，默认值面向单节点演示环境。

| 类别 | 配额项 | 作用域 | 默认值 | 超限行为（已实现） |
|---|---|---|---|---|
| 存储 | 总存储（源文件 + 版本 + 构建产物 + 日志 + 资产 + 预览快照） | owner | 512 MiB（可调） | 413 `storage_quota_exceeded`（`scope=owner`） |
| 存储 | 单应用存储（含历史版本） | 应用 | 50 MiB（可调） | 413 `storage_quota_exceeded`（`scope=app`） |
| 存储 | 单文件大小 | 文件 | 沿用现有单文件上限（源码 2MB、上传 25MB） | 上传沿用 413 `file_too_large`；构建预检写 `builds.error`（`source_limits_exceeded`） |
| 数量 | 项目数 | owner | 20（含默认项目，可调） | 429 `count_quota_exceeded`（`scope=projects`） |
| 数量 | 应用数（已发布应用） | owner | 10（可调） | 429 `count_quota_exceeded`（`scope=apps`） |
| 数量 | 版本数（未回收） | 项目 | 50（可调） | 429 `count_quota_exceeded`（`scope=versions`） |
| 数量 | 资产数与单资产大小 | 项目 | 100 个未归档；单资产沿用 25MB；总量计入存储配额 | 429 `count_quota_exceeded`（`scope=assets`）；单资产大小超限沿用 413 `file_too_large` |
| 构建 | 每日构建次数 | owner | 20 次/UTC 日 | 429 `build_quota_exceeded`（`scope=daily_builds`，API 带 `Retry-After`；worker 预检拒绝写 `builds.error` 且不计次） |
| 构建 | 同时进行的构建数 | owner | 2 | 429 `build_quota_exceeded`（`scope=active_builds`，`retryable=true`） |
| 构建 | 排队草稿 | owner | 20 | 429 `build_quota_exceeded`（`scope=queue_full`，`retryable=true`；API 按将新增草稿的 `used+1` 判定） |
| 构建 | 并发构建总数 | 全局 | 沿用沙箱并发 2（`SANDBOX_MAX_CONCURRENCY`） | 503 `overloaded`（现状）；构建超时/资产加载失败不消耗每日额度 |
| 运行时 | 每日 CPU-秒 | owner | `QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER=600`（0 关闭；UTC 日） | 服务层已实现（CAP-10c）：超限 429 `runtime_quota_exceeded`（`scope=owner_daily_cpu_seconds`、`limit/used/reset_at/retry_after_seconds`、`Retry-After`），写 `quota_rejected` 日志；HTTP 路由待 #166；在途并发可超发为已知局限（见 `limits.md` §11） |
| 运行时 | 内存上限 | 应用 | 建议 L3 256MB / L4 512MB | 未实现（#166）；超限终止并记录 |
| 运行时 | 单次执行时长 | 应用 | `QUOTA_RUNTIME_MAX_RUN_SECONDS=1800`、`RUNTIME_REQUEST_TIMEOUT_SECONDS=30` | 服务层已实现（CAP-10c）：请求 timeout 与 `max_run_seconds` 到点经 `stopping → adapter.stop` 停止；真实执行超时终止待 #166 |
| 复用 | LLM token 预算 / API 限流 | owner / 全局 | 沿用 [`limits.md`](limits.md) 现有值 | 429（已实现） |

> 单版本产物 `max_dist_bytes=10MiB`、沙箱 `/tmp` 2Gi 与默认值已在 #191/#192 校准；构建前预检按 `max_dist_bytes` 预留产物空间，Phase 3 写入 artifact 前按实际新增字节串行复查存储配额，详细口径见 [`limits.md`](limits.md) §9。

## 4. 构建沙箱生命周期

每轮构建独立、可回收，结束即释放，不把中间产物留在节点上。

| 环节 | 规则 | 状态 |
|---|---|---|
| 独立临时目录/容器 | 每次构建使用独立临时目录（`/tmp/build/<request_id>`）；若未来容器化则每轮独立容器或每轮重建工作目录 | 临时目录已实现；容器级隔离未实现 |
| 每轮清理 | 无论成功、失败、超时还是客户端断开都在 `finally` 清理临时目录、终止子进程组（当前实现）；容器/进程级清理随每请求隔离补齐 | 部分已实现 |
| 超时强杀 | 构建 120s（受 `QUOTA_BUILD_TIMEOUT_MS` 夹紧）、页面验证 30s、worker 整体 160s；超时后终止子进程并标记 `build.error.code=timeout`（`details.retryable=true`） | 已实现 |
| 资源上限 | 文件数、源码/产物字节、产物文件数、资产数与大小、沙箱并发；CPU/内存 cgroup 上限可配置 | 大小/并发已实现；CPU/内存依赖 K8s 限制（待实测） |
| 构建前预检（请求级） | 请求进入沙箱后、启动构建前校验路径、文件数（≤200）、源码总大小（≤2 MiB）与单文件大小、资产数与大小（≤30 / ≤20 MiB）、依赖白名单；Pip 静态规则复核源码上限 | 已实现（`builder_sandbox/lib/validate.js`、`app/domain/pip.py`） |
| 构建前配额预检（owner/应用） | 入口或构建前检查 owner/应用存储配额、每日构建次数与并发；超限直接拒绝，不启动沙箱 | 已实现（CAP-10a #192；`app/domain/quotas.py`、`app/worker/version_pipeline.py`） |
| 队列与等待 | owner 级构建并发/队列上限；排队超时返回可重试错误，不无限堆积；队列积压进观测 | 已实现（并发/草稿队列上限 + `retryable` 错误；自动重排与指标导出未实现） |
| 日志 | 构建日志截断到 256KB（`builder_sandbox/lib/builder.js` 的 `LOG_LIMIT`）与 worker 20,000 字符；日志字节计入存储配额；`builds.log` 按 `RETENTION_BUILD_LOG_TTL_DAYS=30` 置 NULL 释放存储 | 截断、计入存储配额与 TTL 清理已实现（#191/#192、#187） |

## 5. 版本、资产与预览的保留与 GC

### 5.1 版本保留

| 规则 | 约定 | 状态 |
|---|---|---|
| 保留集合 | 每个项目保留：最近 N 个 verified 版本（默认 N=20，`RETENTION_VERSION_KEEP_COUNT`）+ 当前已发布版本 + pinned 版本（`versions.pinned`）+ `head_version_id`/`conversations.current_version_id` | 已实现（`app/domain/retention.py`；迁移 `0009_retention_gc`） |
| 软删/回收站 | 超出保留集合的版本先软删（`versions.deleted_at=now`、关预览、移除 version/preview 画布节点并 `canvas_revision`+1/`canvas.updated`），进入回收站 `RETENTION_TRASH_DAYS=7` 天；期间 `restore_deleted_version` 可恢复（verified 版本重建缺失 version 节点；preview 仅不存在或恢复版本即 head 时更新，`canvas.updated` reason `version_restored`）；默认 diff 对软删父版本按空基线 | 已实现（服务层恢复；无 API/UI） |
| 物理清理 | 回收站到期后物理删除版本行并级联 artifacts/builds/version_assets；删除版本/预览画布节点（revision+1、`canvas.updated`）与 `DATA_DIR/drafts/<version_id>`；先 `versions` 行后 `projects` 行锁；存储自动释放 | 已实现 |
| 保护 | 草稿（`draft`/`failed`）超过 `RETENTION_DRAFT_TTL_DAYS=7` 软删（跳过构建中/活跃 Ticket）；pinned、已发布、head/current 不在清理范围 | 已实现 |

### 5.2 资产 GC

| 规则 | 约定 | 状态 |
|---|---|---|
| 无引用资产 | `created_at` 超过 `RETENTION_ASSET_TTL_DAYS=7` 且无任何 `version_assets`（含回收站版本）、`message_attachments`、画布资产节点引用、无 queued/running `asset_jobs` 的资产：删除存储文件与 `assets` 行，释放存储 | 已实现（单阶段物理删除，无独立资产回收站；见 [`limits.md`](limits.md) §10 已知局限） |
| 被引用资产 | 被已发布版本（`projects.published_version_id`）或 pinned 版本引用的资产**永不物理删除**，到期只置 `archived`/`archived_at`；被其他版本/消息/画布引用或活跃 job 时跳过 | 已实现 |
| 发布产物 | 每个版本 `artifacts` 随版本回收站物理清理级联删除；已发布版本自有 dist 不依赖其他版本产物 | 已实现 |
| 预览快照/构建日志/临时文件 | 预览快照即版本 artifact（无独立文件快照），随版本清理；`builds.log` 超过 `RETENTION_BUILD_LOG_TTL_DAYS=30` 置 NULL；`DATA_DIR/assets` 无引用旧文件（`RETENTION_ORPHAN_FILE_TTL_DAYS=7`）与无主 `DATA_DIR/drafts` 目录（`RETENTION_TEMP_TTL_DAYS=1`）定期扫描删除；builder-sandbox `/tmp/build` 每次请求 finally 清理（崩溃残留依赖容器/节点临时目录回收） | 已实现 |

### 5.3 预览链接 TTL

| 规则 | 约定 | 状态 |
|---|---|---|
| 预览 TTL | 预览链接默认 TTL 7 天（`RETENTION_PREVIEW_TTL_DAYS`，0=永不过期，`versions.preview_expires_at`）；到期后访问 `pv-*` 返回 410 `preview_expired`（details 含 `expired_at`、`hint=regenerate_preview_link_or_republish`）并提示重新生成或重新发布 | 已实现 |
| 发布链接 | 已发布 `<slug>` 不受预览 TTL 影响，只随 unpublish 或项目删除失效 | 已实现 |
| 续期 | `POST .../preview-link` 首次生成、`rotate=true`、重新启用或已过期重新调用时刷新到期时间；未过期且未 rotate 幂等返回不刷新；`DELETE .../preview-link` 关闭并清空到期时间；重新发布启用了预览的版本也会刷新其 `preview_expires_at`（不自动开启已禁用预览） | 已实现 |

### 5.4 删除/归档项目或应用

删除或归档项目时在同一清理流程中：撤销预览链接（`preview_enabled=false`/清 slug）、下线发布路由、停止运行实例（L3/L4）、释放源文件与版本、解除资产引用（无引用的进入 GC，被其他项目引用的不动）、清理构建产物与日志；删除可进入 7 天回收站，归档保留只读数据但停止实例与预览。

**现状**：已提供可复用服务层钩子 `app.domain.retention.cleanup_project(session, project, mode="archive" | "delete")`（供 #125 项目删除/归档接口调用，不新增 UI/API）：`archive` 撤销全部版本预览并 unpublish、保留只读数据；`delete` 额外删除版本（级联 artifacts/builds/version_assets）、版本/预览/资产画布节点、资产文件与行，释放存储并保持幂等；状态变化时写 `preview.updated`、`publish.updated`、`asset.updated` 与 `project.updated` 域事件（重复调用无变化不写事件）。CAP-10c（#204）起两种模式都会先经独立短事务停止该应用的 runtime（`runtime_stopped`；stop 失败保留 `stopping`/`failure_reason` 可重试并记 `runtime_stop` failure），`run_retention_gc` 物理清理命中 runtime 版本的回收站版本时也在项目事务提交后停止 runtime（`runtimes_stopped`）；详见 `limits.md` §10/§11。**项目删除/归档 API 与 UI（以及版本回收站 API/UI）仍未实现**（#125）。

## 6. 观测与错误码

### 6.1 错误响应（稳定错误码；CAP-10a/CAP-10b 与 CAP-10c 服务层已实现，HTTP 503 映射待 #166）

超限不静默失败：返回稳定 HTTP 格式错误（服务层抛 `AppError` 时含状态/错误码/details/headers）与中文可操作提示，并在日志记录原因与作用域。错误码最终以 [`../api/12-errors-enums-schemas.md`](../api/12-errors-enums-schemas.md) 为准；下表 CAP-10a 配额、CAP-10c `runtime_quota_exceeded` 与 `preview_expired` 已实现；`runtime_waking`/`runtime_unavailable` 为 #166 HTTP 路由计划映射（当前服务层返回 `RuntimeRequestResult(state, ready, retryable, retry_after_seconds)`）。

| HTTP / 落点 | 错误码 | 触发 | details |
|---|---|---|---|
| 413 | `storage_quota_exceeded` | owner/应用存储超限（资产任务完成时写入 `asset_jobs.error`） | `scope`（owner/app）、`phase`、`limit_bytes`、`used_bytes`、`requested_bytes`、`retry_hint` |
| `builds.error`（非 HTTP API 413） | `source_limits_exceeded` | worker 构建前预检：文件数/单文件/源码总大小超限（不调用沙箱、不计每日额度） | `scope=build_preflight`、`phase=source`、`field`、`limit`、`actual`（单文件含 `path`）、`retryable=false` |
| 429 | `build_quota_exceeded` | 每日构建次数/同时构建数/排队草稿超限 | `scope`（daily_builds/active_builds/queue_full）、`limit`、`used`、`retryable`、`retry_after_seconds`（daily 另有 `reset_at`） |
| 429 | `count_quota_exceeded` | 项目/已发布应用/版本/资产数量超限 | `scope`、`limit`、`used`、`retry_hint` |
| 429（服务层已实现；HTTP #166） | `runtime_quota_exceeded` | 运行时 owner 每日 UTC CPU-秒配额耗尽（`QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER`） | `scope=owner_daily_cpu_seconds`、`limit`、`used`、`reset_at`、`retryable=true`、`retry_after_seconds`；响应头 `Retry-After`；写 `quota_rejected` warning |
| 503（#166 计划） | `runtime_waking` / `runtime_unavailable` | L4 唤醒中（可带 `Retry-After`）或唤醒失败 | `app_id`、`state`、`retryable`；当前服务层以 `RuntimeRequestResult` 返回等价字段 |
| 410 | `preview_expired` | 预览链接超过 TTL（`pv-*` 静态/`/sdk.js`/`/api/apps/pv-*`；已发布 `<slug>` 不受影响） | `expired_at`、`hint=regenerate_preview_link_or_republish`；message 提示重新生成或重新发布 |

### 6.2 用量与日志

- 记录每 owner/应用的存储字节数、版本/资产/项目数、每日构建次数、构建/运行时长、CPU-秒、配额拒绝次数与原因。
- 构建、清理、唤醒/休眠、GC 各写结构化日志（含 `owner` 哈希、`app_id`/`project_id`、动作、结果、耗时）；不记录密钥或完整文件内容。
- 运维指标（`/health` 或管理视图）：磁盘/PVC 使用率、构建队列长度与等待时长、沙箱 OOM/重启次数、运行实例数、GC 清理数量与失败数、过期资源积压量。

### 6.3 周期收敛（watchdog + retention_gc）

- 已实现 `retention_gc`（`app/worker/always_on.py`，Procrastinate `@app.periodic(cron="17 * * * *", periodic_id="retention_gc")`）：版本软删/回收站到期物理清理、草稿/失败 TTL、无引用资产 GC（published/pinned 引用只归档）、构建日志 TTL、孤儿资产文件与 `DATA_DIR/drafts` 临时目录扫描；每个项目只取项目 advisory 串行（纯删除路径，不取 owner advisory）且**逐项目独立事务提交**（项目行锁不跨项目持有；孤儿/临时目录各自独立事务），单项目每阶段受 `RETENTION_BATCH_LIMIT=500` 限制（回收站与资产候选在 SQL 先过滤受保护/已归档行再 LIMIT），资产文件在 DB 删除提交后 unlink，重复执行幂等，失败写 `gc_item_failed` 日志并下周期重试（详见 [`limits.md`](limits.md) §10）。
- 已实现 `runtime_watchdog`（`app/worker/always_on.py`，Procrastinate `@app.periodic(cron="* * * * *", periodic_id="runtime_watchdog")`；CAP-10c）：逐行短事务 `SKIP LOCKED` 收敛超空闲/超最大运行时长的 `running` → `stopping → adapter.stop → sleeping`、超时 `waking` → `wake_failed`（含 5s 宽限）、stale `stopping` 重试 stop；`RUNTIME_WATCHDOG_INTERVAL_SECONDS=60` 仅作 stale stopping 宽限/建议周期（cron 固定每分钟），`RUNTIME_WATCHDOG_BATCH_LIMIT=200` 限批；幂等、owner 作用域可选、结构化日志与 DB 字段可观测。已实现既有 `watchdog_tick`（每 5 分钟）与 `recover_stalled_jobs`。
- 预览 TTL 由请求路径 `HostRoutingMiddleware` 实时判定（过期返回 410 `preview_expired`，不删除版本 artifact）；版本软删/物理清理与项目清理钩子会撤销预览链接。
- 所有周期任务幂等；清理顺序：先撤销预览/下线发布，再软删，最后物理删除；被引用或被保护资源跳过并计入观测统计。

## 7. 落地顺序与前置依赖

| 顺序 | 内容 | 前置 | 对应 issue |
|---|---|---|---|
| 1 | profile 契约（单一来源）+ 沙箱/Pip/Nova/验收按 profile 运行 | 无（ADR-0021） | #159、#161 |
| 2 | 入口能力路由：接单前识别/拒绝/替代方案 | profile 契约 | #160 |
| 3 | L0 纯静态与 L1 Vue 3 profile（已实现，CAP-4 / CAP-5） | 1、2 | #162、#163 |
| 4 | 配额（存储/数量/构建/运行时）+ 构建前预检 + 临时资源清理 + 稳定错误码 | profile 契约与档位 | #168（本文） |
| 5 | 版本保留/回收站、资产 GC、预览 TTL、项目级级联清理 | 4 | #168（本文）；已实现 #187（项目钩子待 #125 接口接入） |
| 6 | L2 PWA | 3 | #164 |
| 7 | L3 平台服务端动作（函数配额、调用计量） | 4（运行时配额） | #165 |
| 8 | L4 托管后端评估；若落地，先完成休眠/唤醒与持久卷生命周期 | 4、5（配额 + 生命周期 + GC） | #166（CAP-10c 服务层/适配契约/watchdog/清理钩子已完成 #188/#202/#204） |
| 9 | 能力路由与档位边界 Eval | 2、3 | #167 |

> L3/L4 的前置是配额与生命周期（步骤 4、5）：没有配额与休眠/唤醒，常驻/计算型运行时不能开放。步骤 4、5 与 L0/Vue 可以并行推进，但都不得绕过 profile 契约。

**参考**：[ADR-0021](../adr/0021-capability-profiles.md)、[`limits.md`](limits.md)、[`lifecycle-state-machines.md`](lifecycle-state-machines.md)、[`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md)、[GitHub #168](https://github.com/AlfredChaos/super-atoms/issues/168)、[Epic #158](https://github.com/AlfredChaos/super-atoms/issues/158)。
