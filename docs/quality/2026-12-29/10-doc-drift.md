# W10-10 文档 vs 实现一致性核对

> **日期**：2026-12-29（UTC）  
> **基线**：`main` @ `f69bf9f`（worktree 分支 `w10-doc-drift`）  
> **对应 issue**：#105  
> **范围**：`docs/README.md`、`docs/api/*.md`、`docs/engineering/*.md`、`docs/adr/*.md`、`README.md`、`.env.example`、`deploy/k8s/*.yaml`、`docs/implementation/deploy.md`  
> **方法**：只读核对。运行 `scripts/export_openapi.py` 导出运行时 OpenAPI（109 条路径 / 200 个 schema），与文档逐项比对；用脚本核对相对链接、ADR 索引、`.env.example` 与 `Settings` 字段、`AppError` 错误码/状态码、OpenAPI 响应状态码与 media type；工程常量与配置项用 `rg` 对照代码。  
> **结论**：共发现 **26 条**差异，其中 P0 0 条、P1 4 条、P2 14 条、P3 8 条。相对链接扫描 0 失效、锚点 0 失效、ADR 索引 20/20 对应；主要问题集中在 OpenAPI 响应契约、`.env.example` 默认值、部署手册的 S0 期残留描述，以及 3 篇 ADR 的实现状态补充过期。

## 1. 差异清单

| ID | 类型 | 文档位置 | 代码/实际位置 | 差异（一句话+引用） | Severity(P0-P3) | 建议修 |
|---|---|---|---|---|---|---|
| D01 | API 契约 | `docs/api/07-providers-connectors-automations.md:180-181`：mock 模式 **201**、真实 OAuth **202** | `app/domain/connectors.py:264,273`（`return 201` / `return 202`）；导出 OpenAPI `POST /api/connectors/accounts/connect` 响应仅 `200/401/404/422/503` | 运行时对 mock/OAuth 分别返回 201/202，OpenAPI 只声明 200，生成的客户端会把成功码判断错。 | P1 | 给路由补 `responses={201: ..., 202: ...}` 与两个响应模型，或按实际二态拆分响应声明。 |
| D02 | API 契约 | `docs/api/07-providers-connectors-automations.md:342`：入站 webhook 首次 **202**、重复 **200** | `app/api/webhooks.py:217`（`response.status_code = 200 if outcome.duplicate else 202`）；OpenAPI 仅 `200/400/401/403/404/413/415/422` | 文档与实现都返回 202，OpenAPI 没有 202，契约不完整。 | P2 | 在 `responses` 补 202 与 `WebhookInboundResponse` 模型。 |
| D03 | API 契约 | `docs/api/07-providers-connectors-automations.md:417-418`：活跃 Ticket stop **202**、终态 **200** | `app/api/console.py:293`（`response.status_code = status_code`，`stop_ticket_api` 返回 202/200）；OpenAPI 仅 `200/401/403/404/422` | 活跃 Ticket 返回 202，OpenAPI 只声明 200。 | P2 | 给 `POST /api/tickets/{ticket_id}/stop` 补 202 响应声明。 |
| D04 | API 契约 | `docs/api/08-eval-feedback.md:109,205`：取消 `queued/running` run 返回 **202**，已 `cancelled` 返回 **200** | `app/api/eval.py:241-247`（`JSONResponse(status_code=status_code, ...)`）；OpenAPI 仅 `200/401/403/404/409/422` | 文档与实现都有 202，OpenAPI 只声明 200。 | P2 | 给 `POST /api/eval/runs/{run_id}/cancel` 补 202 响应声明。 |
| D05 | API 契约 | `docs/api/07-providers-connectors-automations.md:201`：浏览器回调返回 `302 Location: ...` | `app/api/connectors.py:111,140`（`RedirectResponse(..., status_code=302)`）；OpenAPI 响应仅 `200/400/422/503` | 文档与实现都有 302 浏览器重定向，OpenAPI 未声明 302。 | P2 | 在回调路由 `responses` 中补 302 与 `Location` 头说明，区分 JSON/HTML 两种 Accept。 |
| D06 | API 契约 | `docs/api/06-canvas-assets.md:181-187`：`/content` 返回原文件二进制、支持 206/416/304；`docs/api/10-events-sse.md:7-9`：事件流为 `text/event-stream` | `app/api/assets.py:273,333`（`Response(..., media_type=media_type)`）；`app/api/events.py:193-196`（`StreamingResponse(..., media_type="text/event-stream; charset=utf-8")`）；OpenAPI 三处 200 均声明为 `application/json` 空 schema | OpenAPI 把二进制下载与 SSE 都标成 JSON，按 OpenAPI 生成的客户端无法正确处理响应体。 | P1 | 为 assets content/thumbnail 声明 `application/octet-stream`/媒体类型与 206/304/416；为 events 声明 `text/event-stream`。 |
| D07 | API 契约 | `docs/api/06-canvas-assets.md:179`：`GET /api/assets/{asset_id}` 404 `asset_not_found`；`docs/api/10-events-sse.md:9`：需要 Cookie、跨 owner 404 | `app/domain/assets.py:1018,1025` 抛 `asset_not_found` 404；`app/api/events.py` 走 `get_project_or_404`；OpenAPI 两个端点均只有 `200/422` | OpenAPI 缺少已文档化且代码会返回的 401/403/404/409 响应；同类缺口也出现在 `/api/projects/{pid}/canvas`（OpenAPI 仅 200/422）。 | P2 | 统一为 `/api/*` 路由补公共 `401/403/404/409` 响应声明（或抽公共 responses 常量）。 |
| D08 | API 文档 | `docs/api/README.md:39`：「列表响应统一 `{"items": [...], "next_cursor": ...}`」 | OpenAPI 中 `AgentListResponse`、`WebhookListResponse`、`OwnerSkillListResponse`、`ProviderListResponse`、`NeedsYouResponse` 等只有 `items`（或 `items+count/kind/...`），无 `next_cursor`；定义见 `app/api/schemas_agents.py:66`、`app/api/schemas_always_on.py:77,264`、`app/api/schemas_skills.py:59` | 总则写“所有列表统一带 `next_cursor`”，实际至少 10 个列表端点不带该字段。 | P3 | 把 §3.1 改为“分页列表统一带 `items/next_cursor`；非分页枚举列表仅 `items`”，或统一补字段。 |
| D09 | API 文档 | `docs/api/04-agents-skills.md:68-83,227-229`：只读字段拒绝说明未列出内部字段 | `app/api/schemas_agents.py:70-92` 声明了 `owner_token_hash`、`project_id`、`is_template`、`template_key`、`created_at`、`updated_at` 等字段；OpenAPI `AgentPatchRequest` 原样暴露它们 | OpenAPI 把内部字段写进可提交 schema（仅用于触发 `readonly_field`），文档只列了常见只读字段，外部读者会误以为这些字段可写。 | P3 | 在文档列出全部只读字段，或在 schema 用 `readOnly: true`/`exclude` 说明；更彻底是 Pydantic 层拒绝未知字段并单独枚举。 |
| D10 | 工程常量 | `docs/api/11-internal-sandbox.md:13`：「超时 120s（可配置，默认 120s）」 | `app/worker/sandbox.py:26`：`DEFAULT_TIMEOUT_SECONDS = 160.0`；同文件 `:33` `timeout_ms: 120000`；`.env.example:13-14` 只写“empty = built-in default”，未给数值 | 文档把沙箱内 `timeout_ms=120s` 与 worker HTTP 客户端默认超时混为一谈；worker 实际默认 160s。 | P2 | 区分两层超时：沙箱 `timeout_ms=120s`、worker `BUILDER_SANDBOX_TIMEOUT_SECONDS` 默认 160s，并在 `.env.example` 标注默认值。 |
| D11 | 工程文档 | `docs/engineering/prompting-skills-connectors.md:20`：「Pip / 结构化 triage 不拼 Soul」 | `app/agent_runtime/factory.py:73-75,390`：`compose_instructions()` 对所有 definition 都调用 `soul_section()` 并拼进 `instructions`；`app/worker/version_pipeline.py:966-967` 以 `{"key": "pip"}` 调 `runtime.start_run`；`docs/api/04-agents-skills.md:32` 也写「对 Milo/Nova/Pip/Scout 均生效」 | 运行时代码给 Pip 拼了 Soul，文档同一主题自相矛盾；结构化 triage 是否拼 Soul 也需看实际调用。 | P2 | 把该格改为：Milo 对话、Nova、Pip 均经 `compose_instructions()` 拼 Soul；说明结构化 triage 的 `build_milo_decision_prompt()` 未拼。 |
| D12 | 工程文档 | `docs/engineering/idempotency.md:52`：`POST /api/connectors/oauth/callback` | `app/api/connectors.py:115-116` 路由声明为 `GET /api/connectors/oauth/callback`；`docs/api/07-providers-connectors-automations.md:196` 同 | 方法写错（POST → GET），按文档调用会得到 405。 | P3 | 改为 `GET /api/connectors/oauth/callback`。 |
| D13 | 工程文档 | `docs/engineering/super-agent-architecture.md:47`：`/api/console/needs-you` | 实际路由为 `GET /api/projects/{project_id}/needs-you`（`app/api/console.py:353-364`）；OpenAPI 中无 `/api/console/*` | 文档引用了不存在的 API 路径。 | P3 | 改为 `/api/projects/{project_id}/needs-you`。 |
| D14 | 工程常量 | `docs/engineering/lifecycle-state-machines.md:123`：`ACTIVE_TICKET_STAGES = (queued, working, awaiting_answer, awaiting_review)` | `app/domain/tickets.py:40` 与文档一致；但 `app/domain/canvas.py:37` 定义同名常量多了 `blocked`（`("queued","working","awaiting_answer","awaiting_review","blocked")`），用于 `bot_ticket` 派生边（`canvas.py:296`） | 文档只描述了一个“活跃阶段”常量，画布模块另有一份含 `blocked` 的同名常量，行为与口径不一致。 | P3 | 统一从 `app/domain/tickets.py` 导入；若画布确实需要含 blocked，改名为 `CANVAS_ACTIVE_TICKET_STAGES` 并在文档说明。 |
| D15 | 工程文档 | `docs/engineering/limits.md:169`：「所有字段在 `app/core/config.py:Settings` 中由 pydantic-settings 自动映射」 | 实际有多个运行参数不在 Settings：`ASSET_MAX_BYTES`（`app/domain/assets.py:473`）、`BUILDER_SANDBOX_TIMEOUT_SECONDS`（`app/worker/sandbox.py:109`）、`GITHUB_TOKEN`（`app/domain/skills.py:752`）、`WATCHDOG_*`（`app/domain/watchdog.py:436,441`）、`SSE_*`（`app/domain/events.py:62-69`） | 文档的“所有字段在 Settings”不成立，运维按 Settings 清单排查时会漏掉这些直接读 `os.environ` 的配置。 | P3 | 改为「限流/预算字段在 `Settings`；其余运行开关由 `os.environ` 直接读取」，并列出清单。 |
| D16 | API 文档 | `docs/api/11-internal-sandbox.md:9`：`GET /healthz` 200 `{"status":"ok","runtime":"node","chromium":"ok"}` | `builder_sandbox/lib/sandbox.js:109-118`：Chromium 不可用时返回 HTTP **503**、`status:"error"`、`chromium:"unavailable"`；`builder_sandbox/README.md:59` 已写明 503 | API 11 只写 200，未写 503 分支；与 sandbox 自身 README 不一致。 | P3 | 补 503 响应示例，并说明探针失败语义。 |
| D17 | 环境/部署 | `.env.example:58-64`：`SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-v4.1-flash`、`SYSTEM_LLM_BASE_URL=https://opencode.ai/inference/go/v1`、`SYSTEM_LLM_EXTRA_HEADERS='{"x-opencode-session":"!uuidgen"}'` | `app/core/config.py:154-159` 默认 `deepseek` / `deepseek-chat` / `None` / `None`；`deploy/k8s/configmap.yaml:28-30` 为 `openai_like` / `deepseek-flash` / `https://api.deepseek.com` 且无 extra headers；`docs/api/01:19`、`04:21`、`07:19` 示例为 `deepseek-chat` | 同一“系统默认 LLM”在本地示例、代码默认、生产 ConfigMap 与 API 文档中存在四套不同值；README 快速开始让用户 `cp .env.example .env`，会直接打开 opencode-go 网关与额外 header。 | P1 | 统一本地示例与当前 DeepSeek 官方配置（或把 opencode 配置标为历史注释）；同步 `Settings` 默认值/文档示例；`docs/implementation/deploy.md:71` 已说明 extra headers 不再使用。 |
| D18 | 环境/部署 | `docs/implementation/deploy.md:57-74` 的 ConfigMap 键表只列到 `WATCHDOG_RUN_TIMEOUT_SECONDS` | `deploy/k8s/configmap.yaml:40-60` 还包含 15 个 `RATE_LIMIT_*` 键与 `DEMO_DAILY_TOKEN_BUDGET: "40000000"`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET: "60000000"`；生产阈值在 `docs/engineering/limits.md:30-31,118,180-181` 有说明 | 部署手册的 ConfigMap 表漏掉全部限流/预算键，运维按 deploy.md 核对配置会漏项；也看不出生产值与代码默认不同。 | P2 | 在 deploy.md §3.1 补限流/预算键表，标注生产值 40M/60M 与代码默认 5M/50M 的差异及校准来源。 |
| D19 | 环境/部署 | `docs/implementation/deploy.md:120`：「`frontend/`（S0-02）与 `builder_sandbox/`（S0-03）尚未合入，对应 job ... 会显式输出 ::error:: 并以非零退出」 | 仓库已有 `frontend/package.json`、`frontend/pnpm-lock.yaml`、`builder_sandbox/package.json`、`builder_sandbox/package-lock.json`、`builder_sandbox/Dockerfile`；`.github/workflows/ci.yml` 的 frontend/sandbox job 实际存在；`deploy-log.md` 已记录 W9 部署 `fc27a49` | 部署手册仍停留在 S0 合并前状态，与当前仓库和已部署版本明显不符；同段 §4.3、§10 的“合并后待办”也保留旧假设。 | P2 | 删除 S0 期“尚未合入/诚实失败”段落与 §10 已完成的假设待办，改为当前 CI/镜像准入说明。 |
| D20 | 环境/部署 | `docs/implementation/deploy.md:257`：「`system_provider` 仍为 `not_implemented` 占位，不阻塞 200，S1-01 补全 provider 校验」 | `app/api/health.py:190-193`：system provider 缺失直接返回 503 `provider_not_configured`；`docs/api/01-auth-session.md:15-19` 已写 503 行为 | 部署手册对 `/health/ready` 的现状描述过期，且与 API 契约和代码相反。 | P2 | 删除“not_implemented 占位”说明，改为当前实际检查项（database/migrations/system_provider/asset_store），与 API 01 对齐。 |
| D21 | 环境/部署 | `deploy/k8s/web.yaml:71-74`：readiness 探针仍用 `/health/live`，注释「Readiness stays on /health/live until S1-01 ships /health/ready」 | `/health/ready` 已实现（`app/api/health.py:146-205`），`docs/api/01-auth-session.md:13-19` 定义 readiness 语义，`docs/implementation/deploy.md:237` 冒烟也调用 `/health/ready`；`web.yaml:83-86` liveness 同样用 `/health/live` | 生产 readiness 不检查数据库/迁移/系统 Provider，带病 Pod 仍会被判定 Ready；注释与现状不符。 | P2 | 把 readiness 切到 `/health/ready`（保留 Host 头），更新注释；liveness 可继续 `/health/live`。 |
| D22 | 环境/部署 | `deploy/k8s/ingress.yaml:4-5`：「NOTE: until T0-04 `hello-web` Ingress is removed, both Ingresses own the same hosts」 | `docs/implementation/deploy.md:8,§8` 记录 `hello-web` 等 T0-04 资源已于 2026-12-28 GATE-S0 清理；`deploy/k8s/kustomization.yaml` 只包含当前资源 | 清单注释仍描述已结束的双 Ingress 冲突状态。 | P3 | 删除过时 NOTE，或改为“T0-04 hello 资源已于 GATE-S0 清理”。 |
| D23 | ADR 状态 | `docs/adr/0018-milo-clarify-and-acceptance.md:65`：「Issue 验收：`in_review → done` 仅 owner；已实现（补 Milo 工具禁写 done）」；同文 `:95-97` 却又写「未实现 / 缺口：`update_issue` 未在代码层禁止 `status=done`」；验证清单第 5 条要求 `status=done` 被拒 | `app/agent_runtime/milo_tools.py:1274-1340` 的 `update_issue` 直接把 `status` 交给 `patch_issue`；`app/domain/issues.py:37,897-905` 接受全部 `ISSUE_STATUSES`（含 `done`），没有工具层拒绝；`docs/engineering/prompting-skills-connectors.md:32` 也承认当前可写 `done` | ADR 正文的“已实现”表格与文末补充、代码三者冲突：人工验收闸门在代码层没有禁止 Milo 置 `done`。 | P1 | 若接受“仅 owner 可 done”，在 Milo 工具层拒绝 `status=done` 并补测试，再把 ADR 标为已修正；若暂不限制，改 ADR 状态与 `docs/engineering/lifecycle-state-machines.md:153` 的口径，明确是已知缺口。 |
| D24 | ADR 状态 | `docs/adr/0016-anonymous-owner-bootstrap.md:75,80`：`limits.quota_enforcement:"placeholder"`；「限流/每日 token 配额仍未实现」 | `app/domain/templates.py:27-32`：`LIMITS["quota_enforcement"]="enforced"`；`app/core/ratelimit.py`、`app/domain/token_usage.py` 已实现限流与每日预算；`docs/api/01-auth-session.md:71,94` 与 `docs/engineering/limits.md` 同 | ADR-0016 的 W7 实现状态补充早于 W7-PLATFORM，仍写“未实现”，与当前代码和 API 响应不一致（历史决策正文可保留，但补充应标过期/追加新补充）。 | P2 | 在 ADR-0016 文末追加“后续变更（W7-PLATFORM）”，不要改历史决策原文。 |
| D25 | ADR 状态 | `docs/adr/0015-version-preview-publish.md:94`：「`versions.source_type` 实际取值为 `chat/issue/restore/system`（无 `eval`）」 | `app/domain/models.py:829-832` 约束为 `("chat","issue","restore","system","manual_edit")`；迁移 `alembic/versions/0006_manual_edit_source_type.py:20-30`；`docs/api/12:147` 已列 `manual_edit` | ADR-0015 补充漏掉 W8 新增的 `manual_edit`，与模型、迁移、API 枚举不一致。 | P2 | 在 ADR-0015 补充中追加 W8 `manual_edit` 变更（W6/W8 变更记录）。 |
| D26 | 用户可见文案 | `README.md:203`：「**无产品级限流与配额强制**：仅具备工程性请求大小/数量上限与 HMAC/Origin 校验」 | `app/core/ratelimit.py` 实现 HTTP/消息/Webhook/SSE/run 并发限流；`app/domain/token_usage.py` 实现 owner/全站每日 token 预算；`docs/engineering/limits.md:2-5,30-31` 与 `docs/api/README.md:100-105` 描述为已实现 | README 的“已知限制”仍宣称没有限流与配额，与当前实现和工程文档相反，会让评审误判平台保护缺失。 | P2 | 改为「进程内工程性限流与每日 token 预算已实现；无账号级配额/网关限流，多副本需共享存储」，并链接 limits.md。 |

## 2. Top 10 需要修的差异（P0/P1 优先）

1. **D23（P1）ADR-0018 人工验收闸门自相矛盾**：先在代码层决定是否禁止 Milo `update_issue(status="done")`，再同步 ADR-0018 状态与 `docs/engineering/prompting-skills-connectors.md:32`；这是唯一涉及验收权限边界的 P1。
2. **D17（P1）系统默认 LLM 配置四套值**：统一 `.env.example`、`Settings` 默认值、`deploy/k8s/configmap.yaml` 与 API 示例；否则按 README 快速开始会连到 opencode-go 网关并携带已废弃的 `x-opencode-session`。
3. **D01/D02/D03/D04/D05（P2，同根因）OpenAPI 漏声明动态状态码**：在 `connect`、入站 webhook、ticket stop、eval cancel、OAuth callback 路由补 201/202/302 响应，而不是让客户端按 200 判断。
4. **D06（P1）OpenAPI media type 错误**：`/assets/{id}/content`、`/thumbnails` 与 `/events` 声明 `application/json`；改为二进制/`text/event-stream`，并补 206/304/416。
5. **D11（P2）Pip Soul 文档与代码冲突**：修正 `prompting-skills-connectors.md:20`，同时核对结构化 triage 是否真的不拼 Soul。
6. **D07（P2）OpenAPI 缺公共错误响应**：为 `/api/*` 路由统一补 401/403/404/409（至少 assets/canvas/events），避免生成的契约与 docs/12 错误表脱节。
7. **D19/D20/D21（P2）部署手册与 K8s 探针过期**：删除 S0 期“frontend/sandbox 尚未合入”“system_provider not_implemented”，把 readiness 切到 `/health/ready`。
8. **D18（P2）deploy.md 漏限流/预算配置键**：补齐 ConfigMap 中 15 个 `RATE_LIMIT_*` 与两个 `DEMO_*_TOKEN_BUDGET`，标注生产 40M/60M 与代码默认 5M/50M 的差异。
9. **D24/D25（P2）ADR 实现补充过期**：为 ADR-0016 追加 W7-PLATFORM 限流/预算已实现补充；为 ADR-0015 追加 `manual_edit` source_type 补充。
10. **D26（P2）README 已知限制与实现相反**：改写“无产品级限流与配额强制”，说明已有进程内限流/每日预算及仍缺账号级配额与网关限流。

## 3. 检查方法、命令与未覆盖范围

### 3.1 实际执行的检查

```bash
# 1) 导出运行时 OpenAPI（只读；输出到 /tmp，不改仓库）
uv run python scripts/export_openapi.py -o /tmp/w10/openapi.json
jq '.paths | length' /tmp/w10/openapi.json        # 109 条路径
jq '.components.schemas | length' /tmp/w10/openapi.json  # 200 个 schema

# 2) 路径/方法/参数/请求体/响应 media type/响应状态码与 docs/api 对照（Python 脚本）
#    归一化 {pid}/{id} 后：OpenAPI 路径均在 docs/api 有记录；差异见 D01–D09

# 3) AppError code 与 docs/api/12 错误表对照
#    代码中 110 个 code 全部在 docs/api/12 出现；无未登记的代码（脚本递归解析 AppError 括号）

# 4) 工程常量/配置核对（rg）
rg -n 'MILO_TRIAGE_PROJECT_DESCRIPTION_CHARS|MILO_CHAT_PROJECT_DESCRIPTION_CHARS|MAX_DECISION_TEXT|NOVA_PROJECT_BACKGROUND_CHARS|MAX_REPAIR_ROUNDS|MAX_IDEMPOTENCY_KEY_LENGTH|IDEMPOTENCY_TTL_HOURS|MAX_WEBHOOK_BODY_BYTES|WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS|MAX_MEMORY_BYTES|DEFAULT_MAX_BYTES' app
rg -n 'WATCHDOG_RUN_TIMEOUT_SECONDS|WATCHDOG_QUEUE_TIMEOUT_SECONDS|SSE_RETENTION_EVENTS|SSE_RETENTION_DAYS|SSE_HEARTBEAT_INTERVAL' app deploy

# 5) 配置字段与 .env.example/ConfigMap 对照（Python 脚本）
#    Settings 50 个字段；.env.example 53 个键，50/50 覆盖；
#    额外 3 个键 ASSET_MAX_BYTES / BUILDER_SANDBOX_TIMEOUT_SECONDS / GITHUB_TOKEN 由 os.environ 读取；
#    ConfigMap 的 WATCHDOG_RUN_TIMEOUT_SECONDS 由 watchdog.py os.environ 读取；NODE_ENV 仅 sandbox。

# 6) 相对链接与锚点扫描（Python 脚本，docs/**/*.md + README.md）
#    相对链接 0 失效；Markdown 锚点 0 失效；docs/adr/README.md 索引 20 个文件与 20 篇 ADR 一一对应。

# 7) 状态与仓库检查
git status --short   # 干净（仅新增本报告）
```

### 3.2 未覆盖范围

- 未运行 `uv run pytest`、`ruff`、`pnpm build/test`、`npm test`、Docker 构建或真实部署；本次是文档/实现静态一致性核对，未验证运行时行为（除 OpenAPI 导出成功）。
- 未调用真实 LLM，未连接线上 PostgreSQL / Kubernetes 集群，未验证 `kubectl apply` 后的实际探针行为；D21 的探针结论来自 manifest 与 `app/api/health.py` 静态对照。
- `docs/architecture/*.md`、`docs/implementation/*`（除 deploy.md）、`docs/proposal.md`、`docs/retrospective.md`、`docs/demo-script.md` 仅做链接扫描，未逐表核对；`docs/implementation/evidence/**` 未纳入差异扫描。
- 前端 UI 文案/路由只抽查 `frontend/src/App.tsx`（`/console`、`/eval` 为旧路由重定向到 `/settings/*`），未逐屏核对。
- 历史 ADR 正文按“不改写历史”原则只检查状态与文末实现补充，不评价原决策的时效性。
