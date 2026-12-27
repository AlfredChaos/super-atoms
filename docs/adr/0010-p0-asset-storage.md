# ADR-0010: P0 资产存储本地优先，对象存储延后到 P1

## Status

Accepted — 2026-12-28。修订 ADR-0007 的媒体存储实现与 ADR-0005 的 MinIO/对象存储引入项；资产领域模型与 `AssetStore` 抽象不变。

## Context

- 主流程（生成 → 构建 → 预览 → 迭代 → 发布）必须在 24 小时内跑通；媒体资产是加分项，不是主链路的阻塞条件。
- 原方案要求 S3-compatible 对象存储（MinIO/平台 bucket），带来桶权限、签名 URL、备份、容量与额外 Deployment 的运维面。
- 负责人决定：**对象存储优先级不高，调整为 P1，可以延后开发**；先让主流程跑通。
- 浏览器上传/预览仍需要读写图片与视频，因此不能完全取消存储；只需要一个可替换的本地实现。

## Decision

### 1. P0 使用本地文件系统 / 共享 PVC

- 保留 `AssetStore` 抽象（`put/get/delete/exists/signed_url` 或等价接口），业务代码只依赖接口。
- P0 默认实现 `LocalDirAssetStore`：写入 `DATA_DIR/assets/<project_id>/<asset_id>/...`，元数据仍存 PostgreSQL `assets`。
- 生产若 Web 与 Worker 分 Pod，必须使用**共享 PVC 挂载同一 `DATA_DIR`**；若 T0 不提供共享卷，P0 以单副本或本地联调运行，并在部署/README 写明限制。
- 不引入 MinIO、SeaweedFS 或平台对象存储；不暴露公网桶；上传仍执行 MIME 白名单、拒绝 SVG/HTML/脚本、图片重编码/去 EXIF、单文件/总量限制与路径规范化。
- `version_assets` 与发布时烘焙进 dist 的规则不变；发布产物不依赖画布节点或临时文件。

### 2. P1 切换到 S3-compatible

- P1 新增 `S3AssetStore`（MinIO/平台 bucket），通过 `ASSET_STORE=s3` 与配置切换；数据模型、表、调用方与 URL 语义保持不变。
- 迁移只迁移 `storage_key` 指向的文件，PostgreSQL 元数据不变；可双写/校验后切换。
- 资产缩略图/首帧、清理/归档任务仍可 P0 先做（本地实现），不因 S3 后置而阻塞上传/AIGC mock 主流程。

### 3. 明确不做

- P0 不部署对象存储服务，不要求公网/私有桶凭据。
- 不以 PostgreSQL JSONB 存媒体二进制（技能文本快照除外，见 ADR-0012）；Postgres 只存 `assets.storage_key` 与元数据。
- 不因为对象存储后置而把上传/资产节点从 World Canvas 中移除；功能仍在，只是存储后端改为本地。

## Consequences

**更容易**

- P0 少一个基础设施依赖和一套运维/备份/权限配置；本地开发与单机部署更接近。
- `AssetStore` 是唯一存储接口，后续切换 S3 不需要改业务层或 API。
- 主流程可先跑通：上传图片 → assets ready → 画布节点 → Nova `use_asset` → 构建 → 发布。

**更难 / 需承担**

- 本地磁盘/PVC 成为单点与容量风险；多副本必须共享卷，否则无法横向扩 Web/Worker。
- 备份必须覆盖 `DATA_DIR` 与 PostgreSQL；丢失本地卷会丢媒体文件（元数据仍在）。
- P1 迁 S3 时要处理存量文件复制、校验、回滚；不迁移就无法声称“对象存储已接入”。
- 预签名 URL/公开访问策略在 P0 只能由 Web 提供文件响应或短期代理；安全边界需测试。

**T0 验证**

1. `LocalDirAssetStore` 的 upload → read → delete/archive 契约测试与路径穿越检查。
2. Web/Worker 共享 `DATA_DIR`（PVC）时上传文件可见；无共享卷时文档写明单副本限制。
3. 拒绝 SVG/HTML/可执行脚本上传；图片重编码/大小限制生效。
4. 构建时烘焙资产到 dist，发布后删除画布节点仍可访问媒体文件。

**参考**：ADR-0007（World Canvas 与资产）、ADR-0005（开源栈；原 MinIO 行）、`docs/proposal.md` §6.10。
