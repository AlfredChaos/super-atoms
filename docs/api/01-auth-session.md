# 01 · 认证、首访与首页

> 相关：ADR-0016、ADR-0017、04 §6.13、架构 §8.1。所有 `/api` 路径在工作台 Host 上；认证通过 `sa_owner` Cookie。演示共享身份模式见 §2.1。

## 1. 健康检查

### `GET /health/live`

进程存活探针；不校验依赖。200 示例：

```json
{"status":"alive","service":"super-atoms"}
```

### `GET /health/ready`

就绪探针：检查 PostgreSQL 可连接、Alembic 迁移完成、存在启用的 `provider_configs(scope=system, is_default=true, kind=llm)`，以及 S3/本地资产存储配置可用（只读探测）。

- 200：`{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"...","adapter":"openai_like","default_model":"deepseek-flash"}}`（生产 ConfigMap 的系统默认配置；代码内置默认在未设置环境变量时为 `deepseek`/`deepseek-chat`/`base_url=null`，见 deploy.md §3.1）
- 503：`{"status":"not_ready","checks":{...,"system_provider":"missing"},"error":{"code":"provider_not_configured","message":"system default provider missing"}}`；数据库/迁移/资产存储不可用时 `error.code` 为 `service_unavailable`（配置不完整时同为 `service_unavailable`）
- 该端点不返回密钥/内部连接串；不暴露于应用子域（仅工作台 Host）。

## 2. 首访与匿名 Owner

### `POST /api/session/bootstrap`

无需认证。幂等：已有有效 Cookie 时直接返回当前会话；无 Cookie 时在事务内 `ensure_owner_workspace` 并设置 Cookie。

**行为**

1. 若 `sa_owner` 无效/不存在：生成 256-bit 随机 token，只存 SHA-256 hash；事务创建：
   - 默认项目（`is_default=true`，`key="SA"`，`name="未命名项目"`，`default_branch="main"`）；
   - 内置技能安装到 `owner_skills`（快照自内置 `skill_catalog` 条目；仓库默认交付 `atomsdb-client`，bootstrap 后技能库非空）；
   - 默认 `policies`（`accept_mode="observe"`）。
2. 校验 `provider_configs` 存在启用的 system default；缺失返回 503（见下），不返回可用工作区。
3. 设置响应头：`Set-Cookie: sa_owner=<token>; HttpOnly; Secure; SameSite=Lax; Path=/`（**不设 Domain**）。
4. `DEMO_TOOLS_ENABLED=true` 时，可为新 owner 创建 `is_mock=true` 的 mock 连接器账号并安装最小 mock 工具；默认关闭。
5. `DEMO_SHARED_OWNER=true`（演示共享身份模式，ADR-0017）时：忽略请求中的 per-device Cookie，始终复用/创建 `SHA-256(DEMO_SHARED_OWNER_TOKEN)` 对应的同一个演示 owner（首次创建 `owner_created=true`，之后 `false`）；仍下发 `sa_owner` Cookie，属性与默认路径相同（`HttpOnly`、`Secure`、`SameSite=Lax`、无 `Domain`）；共享 token 不出现在响应 body/日志。`features.demo_shared_owner` 为 `true`。

**请求**：无 body（或 `{}`）。

**200 响应示例**

```json
{
  "owner_created": true,
  "authenticated": true,
  "default_project": {
    "id": "9d1e...",
    "key": "SA",
    "name": "未命名项目",
    "is_default": true,
    "default_branch": "main",
    "status": "in_progress",
    "priority": "P1"
  },
  "projects": [
    {"id": "9d1e...", "key": "SA", "name": "未命名项目", "is_default": true, "status": "in_progress", "priority": "P1"}
  ],
  "system_provider_ok": true,
  "features": {
    "demo_tools": false,
    "demo_shared_owner": false,
    "aigc": "mock",
    "custom_agents": false
  },
  "limits": {
    "message_chars": 32000,
    "conversation_queue": 20,
    "message_attachments": 4,
    "quota_enforcement": "enforced"
  }
}
```

**错误**

- `503 provider_not_configured`：system default Provider 缺失/停用；不设 Cookie、不返回默认项目。响应带 `error.code`，客户端展示系统错误（部署/运维问题）。
- `500 internal_error`：事务失败；不设置 Cookie。

**安全属性（验收）**：Cookie `HttpOnly`、`Secure`、`SameSite=Lax`、无 `Domain`；页面 `document.cookie` 读不到；`pv-*.example.com` 与 `<slug>.example.com` 收不到；重复调用不产生第二个 owner/默认项目。

### `GET /api/session`

需要 Cookie。返回当前匿名 owner 的会话状态（无 owner 名称/邮箱；无注册信息）：

```json
{
  "authenticated": true,
  "default_project_id": "9d1e...",
  "project_count": 1,
  "system_provider_ok": true,
  "features": {"demo_tools": false, "demo_shared_owner": false, "aigc": "mock", "custom_agents": false},
  "limits": {"message_chars": 32000, "conversation_queue": 20, "message_attachments": 4, "quota_enforcement": "enforced"}
}
```

- 401 `unauthenticated`：无有效 Cookie（客户端应调用 bootstrap）。

### 2.1 演示共享身份模式（`DEMO_SHARED_OWNER`）

默认关闭（`false`）：每个浏览器独立匿名 owner，跨 owner 访问返回 404。设为 `true` 时（线上演示 ConfigMap 已开启）：

- `POST /api/session/bootstrap` 总是指向同一个共享演示 owner（固定 `DEMO_SHARED_OWNER_TOKEN` 的 SHA-256），无论是否带 Cookie；旧 per-device Cookie 被忽略，不创建新 owner 行。
- `GET /api/session` 等所有 owner 解析路径同样解析到共享 owner；因此没有 Cookie 或带旧 Cookie 也能读取同一工作区（前提是共享 owner 已 bootstrap，否则仍 401）。
- 共享 owner 是普通 owner，项目/会话/资源过滤、Host、namespace、资产、SSE、eval、webhook 隔离逻辑全部不变；但它同样受「owner 不得引用系统/运维 Provider Secret、owner Provider `base_url` 不得指向 loopback/私网/元数据」约束（`SYSTEM_LLM_API_KEY` 与系统默认 Provider 仅由 system scope 使用）。
- `features.demo_shared_owner`（bootstrap 与 `GET /api/session` 均返回）指示当前是否处于演示模式，供前端显示共享身份提示。
- 代价：所有访客共享同一份可读写内容（无逐人隐私、无逐用户限流）。风险、备份与关闭方式见 [`docs/engineering/identity-and-isolation.md`](../engineering/identity-and-isolation.md) §3 与 ADR-0017。

## 3. 首页

### `GET /api/home`

需要 Cookie。首页聚合数据；不返回示例/预置项目（首访只有默认项目）。

```json
{
  "default_project": {"id": "9d1e...", "key": "SA", "name": "未命名项目", "is_default": true},
  "projects": [
    {"id": "9d1e...", "key": "SA", "name": "未命名项目", "is_default": true, "status": "in_progress", "priority": "P1", "issue_progress": {"done": 0, "total": 0}}
  ],
  "needs_you_count": 0,
  "recent_conversations": [],
  "suggestions": [
    {"id": "todo-app", "title": "做一个可添加和勾选待办的网页", "prompt": "帮我做一个待办清单网页，数据刷新后还在"},
    {"id": "booking-site", "title": "做一个咖啡店预约页", "prompt": "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单"},
    {"id": "landing-page", "title": "做一个活动报名落地页", "prompt": "帮我做一个周末市集活动报名页，包含报名表单"}
  ]
}
```

- `needs_you_count`：当前项目/全部项目中 `requests` 仍 `pending` 的数量；可带 `?project_id=` 限定。
- `suggestions`：服务端可配置的静态提示词，不是预生成项目。

### `POST /api/home/messages`

需要 Cookie。首页输入入口：**不再固定落到默认项目**。`conversation_id` 缺省时先做一次轻量路由判定（同步、小 prompt、结构化输出 `HomeRouteDecision`），再按 [03-conversations.md](03-conversations.md) 的消息语义入队。

**请求**

```json
{
  "content": "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
  "attachment_ids": [],
  "conversation_id": null
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `content` | string | 是 | 1–32,000 字符，非空 |
| `attachment_ids` | string[] | 否 | ≤4 个同项目 `ready` 资产（上传走 `POST /api/projects/{pid}/assets`） |
| `conversation_id` | string/null | 否 | owner 自有任意项目下的会话（按 owner 校验，跨 owner 或不存在返回 404 `conversation_not_found`）；缺省走路由判定 |

**响应 202**（与 03 的 `POST /messages` 同构）：

```json
{
  "project_id": "9d1e...",
  "conversation_id": "...",
  "message": {
    "id": "m_...",
    "conversation_id": "...",
    "role": "user",
    "status": "queued",
    "queue_order": 1,
    "content": "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
    "attachments": [],
    "created_at": "2026-12-28T04:20:00Z"
  }
}
```

- **目标选择（路由规则）**：
  - 带 `conversation_id`：直接使用该会话所属的 owner 项目，不调用路由判定；入队 `source="home"`。
  - 不带 `conversation_id`：若 owner 只有 1 个项目、它就是 bootstrap 默认项目、且 0 会话 0 Issue、名字仍是默认占位（如「未命名项目」/「未命名项目 N」），直接复用该项目（避免首访多建空项目）。
  - 否则同步调用 Milo 轻量路由：prompt 只包含 owner 现有项目列表（`id`/`key`/`name`/`description` 前 300 字/`status`）和用户消息，不带任何默认项目背景；规则是用户明显要修改/延续已有项目（提到项目名或明确指向）→ `existing_project` 并填 `project_id`，否则 `new_project`；不确定时倾向 `new_project`。进入调用前先做 token 预算检查（耗尽返回 429 `token_budget_exceeded` / `global_token_budget_exceeded`）；LLM 失败、输出非法或 `project_id` 不属于 owner → 回退 `new_project`。
  - `existing_project` 且项目属于 owner：复用该项目主会话；`new_project`：新建 `Project`（`name` 取路由建议名，去空白、≤60 字，空则用默认「未命名项目 N」；`description` 取消息内容前 4000 字；其余字段与 `POST /api/projects` 默认一致），再确保标题为「主聊天」的主会话存在。
- 行为：事务写 `messages(status=queued, queue_order)` + `message_attachments` + `inbox_events(source=home, source_id=message.id, dedupe_key=chat:{message.id})`；响应 `202`。响应结构保持 `{project_id, conversation_id, message}`。
- **幂等**：支持 `Idempotency-Key`（24h，同 owner + 路由 + key 返回首次 202 响应）。相同 key 重放直接返回首次响应，**不会再次路由、建项目、建会话或入队消息**。
- **Issue 产生**：目标项目下的显式交付请求由 Milo/领域服务在决定执行交付工作时创建 Issue（`source` 标记 home）；纯问答/解释类请求可不建 Issue。该流程是异步的，客户端通过 SSE 或 `GET /api/issues` 看到。
- 出错：422 `empty_message` / `message_too_long` / `invalid_attachment`（非 ready/跨项目/重复/超过 4 个）、404 `asset_not_found` / `conversation_not_found`、409 `message_queue_full`、429 token 预算错误。

## 4. 典型调用序列

```bash
# 1) 首次拿 Cookie（-c 保存，-b 发送）
curl -sS -c cookies.txt -X POST https://super-atoms.example.com/api/session/bootstrap

# 2) 查看首页
curl -sS -b cookies.txt https://super-atoms.example.com/api/home

# 3) 从首页发起一句话需求
curl -sS -b cookies.txt -H 'Content-Type: application/json' \
  -d '{"content":"帮我做一个待办清单网页，数据刷新后还在"}' \
  https://super-atoms.example.com/api/home/messages
```

> 所有修改类请求需带 `Origin: https://super-atoms.example.com`（浏览器自动带；服务端校验）；CLI 测试时手动加或由测试客户端配置。
