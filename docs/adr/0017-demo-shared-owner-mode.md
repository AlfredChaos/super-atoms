# ADR-0017: 演示共享身份模式（`DEMO_SHARED_OWNER`）

## Status

Accepted — 2026-12-28（W7-IDENTITY；补完面试/演示时「同一工作区可见」与默认匿名隔离的取舍）

## Context

- 默认模型（ADR-0016）是每设备一个匿名 owner：浏览器首次 bootstrap 生成独立 token，服务端只存 hash，所有资源按 `owner_token_hash` 隔离。隔离严格，但演示时面试官用自己的设备打开链接会拿到新的空 owner，看不到之前准备好的项目、会话、版本与画布。
- 需求有两面：既要让面试官直接看到准备好的内容，又要在工程上体现「多租户/用户隔离」的设计。可选方案：
  1. 统一匿名身份 + 文档（所有人共用一个固定匿名 owner）；
  2. 实现完整用户鉴权（账号、登录、session、迁移）；
  3. 保留现状（每人各自空工作区）。
- 时间盒内做完整鉴权（方案 2）风险高且会牵动大量查询与前端；方案 3 解决不了演示诉求；方案 1 简单，但需要明确隔离边界、风险与关闭方式。

## Decision

采用方案 1 的增强版：**默认保持 per-device 匿名隔离；新增 env 开关 `DEMO_SHARED_OWNER` 启用共享演示 owner**。

### 1. 配置

- `Settings.demo_shared_owner: bool = False`（环境变量 `DEMO_SHARED_OWNER`，默认关闭）。
- `Settings.demo_shared_owner_token: SecretStr`（环境变量 `DEMO_SHARED_OWNER_TOKEN`，默认固定占位值 `DEMO_SHARED_OWNER_TOKEN_DEFAULT`；`SecretStr` 不进 repr/日志，API 不返回该值）。
- `deploy/k8s/configmap.yaml` 线上演示开启 `DEMO_SHARED_OWNER: "true"`；`.env.example` 示例默认 `false`。

### 2. 行为

- `POST /api/session/bootstrap`：当 `DEMO_SHARED_OWNER=true` 时，无论请求是否带 Cookie，都解析到 `SHA-256(demo_shared_owner_token)` 对应的同一个 owner 行；不存在则创建（`owner_created=true`），存在则复用（`owner_created=false`）。旧 per-device Cookie 被忽略，不会创建新的 owner 行。响应仍下发 `sa_owner=<shared token>; HttpOnly; Secure; SameSite=Lax; Path=/`（无 `Domain`）。
- `GET /api/session` 与所有走 `get_owner_token_hash` / `authenticate_owner` 的 API：演示模式下统一解析到共享 owner；无 Cookie 或旧 Cookie 都生效（共享 owner 未 bootstrap 时仍 401）。
- `features` payload 新增 `demo_shared_owner: bool`（`GET /api/session` 与 bootstrap 响应），默认 `false`，供前端显示「演示模式 · 共享身份」提示；向后兼容。
- 共享 owner 只是普通 owner：项目/会话/消息/卡片/资产/SSE/eval/连接器/技能/供应商/沙箱/Host/namespace 的 owner 校验与过滤**全部不变**，没有绕过授权的新路径。
- `ensure_owner` 改为 `INSERT ... ON CONFLICT DO NOTHING RETURNING` + 行锁，保证并发首次 bootstrap（同一 Cookie 或共享 owner）只创建一行 owner。

### 3. 隔离与风险边界

- 演示模式下所有访客读写同一份内容：没有逐人隐私，任何访客可清空/污染演示数据。
- 当前限流/配额仍是占位（ADR-0016 §4）；共享 owner 下所有访客共用同一 owner 级配额（W7-PLATFORM 落地后仍如此），需依赖 IP 维度限流/网关限流与监控。
- 运维：演示前/每日备份 DB 与 `DATA_DIR`；演示结束把 `DEMO_SHARED_OWNER` 置回 `false` 并滚动重启即可恢复 per-device 隔离；共享演示 owner 的数据保留在 DB，按 `SHA-256(token)` 定位；无需新增迁移。
- 共享 token 是固定占位符而非凭证，设计上对所有访客公开；但仍不出现在日志/JSON 响应中（仅 Set-Cookie 头）。

## Consequences

**更容易**

- 面试官/访客打开即看到同一份准备好的项目，无需注册或切设备。
- 默认生产路径不变，开关切换只需改 env/ConfigMap，无 schema 迁移。
- 演示模式仍走原有 owner 校验，方便在同一套代码上讲解隔离设计。

**更难 / 需承担**

- 演示工作区公开可写：需要备份/恢复纪律，不能放隐私数据或真实密钥。
- 没有逐用户限流；恶意访客可消耗系统默认 Provider 额度或清空数据（残余风险，与 ADR-0016 §4 一致）。
- 共享 token 既然下发给所有访客，自定义 token 不能当作秘密；若泄露只能通过关闭开关或轮换 token 处理（轮换后旧共享数据不再被新访客看到）。

## Alternatives considered

1. **统一匿名身份（所有人共用一个硬编码 token，无开关）**：实现更简单，但生产与演示无法区分，默认隔离被永久放弃；否决。
2. **完整用户鉴权（账号/magic link/session/owner 合并）**：长期正确，但超出本次时间盒，会改动认证依赖、前端与数据模型；先记录设计在 [`docs/engineering/identity-and-isolation.md`](../engineering/identity-and-isolation.md) §4，未实现。
3. **保留现状**：隔离最好但演示效果差（面试官看不到历史项目）；否决。
4. **只读演示模式**：能降低清空/污染风险，但演示需要真实交互（生成/对话/发布），只读会削弱演示；留作后续可选增强。

**参考**：ADR-0016；[`docs/engineering/identity-and-isolation.md`](../engineering/identity-and-isolation.md)；[`docs/api/01-auth-session.md`](../api/01-auth-session.md)；`tests/test_demo_shared_owner.py`。
