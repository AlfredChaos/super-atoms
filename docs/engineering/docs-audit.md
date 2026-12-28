# 文档一致性核对（W7-DOCS #72）

> **核对日期**：2026-12-28 · **范围**：`docs/architecture/01..08`、`docs/adr/0001..0016`、`docs/api/01..12`（含各自 README）、`docs/implementation/README.md`。  
> **基线**：工作树 `61613ce`（`origin/main` = `114343f` 的 W6 合并 + `61613ce` 的部署记录提交）。核对以代码为准；并发 worker 正在实现的限流/限额/TLA+ 测试**尚未合入**，本文档不按“计划”写入。  
> **约束**：只改文档（`docs/**`），不改代码、配置、迁移、测试；不写真实线上域名（新增内容统一 `*.example.com`）与部署 SHA。

## 1. 范围与方法

| 对象 | 核对依据 |
|---|---|
| API 文档（01–12、README） | 由 `app.main:app` 实际生成的 OpenAPI（109 条路径 / 198 个 schema）；`app/api/*.py` 路由签名、状态码、请求/响应模型；`app/core/errors.py` 与所有 `AppError(...)` 的 code/HTTP 状态；`app/domain/*.py` 枚举与限额常量；`app/api/events.py`、`app/domain/events.py`、`app/agent_runtime/events.py` 的 SSE 帧与事件类型 |
| 架构文档（01–08、README） | `app/` 模块清单与依赖方向、`app/worker/*` Procrastinate 任务、`app/agent_runtime/*`（含 `milo_tools.py` 24 个工具、流式事件）、`app/domain/models.py` 表清单、`alembic/`、`deploy/k8s/*.yaml`、`.github/workflows/ci.yml`、`frontend/src` 路由/导航/workspace/设置页、`builder_sandbox/lib/*` |
| ADR（0001–0016、README） | 逐条对照决策与当前实现；实现有差异的 ADR 在文末追加「实现状态补充（2026-12-28 W7 核对）」，不重写历史决策；README 索引与状态 |
| `docs/implementation/README.md` | 文件是否真实存在、过期状态描述、部署/证据目录 |

辅助校验（只读脚本）：

- 端点覆盖：把文档中的 `METHOD /path` 归一化后与 OpenAPI 比对 → 109 条 OpenAPI 路径均在 `docs/api/**` 中被记录；无“文档写了但实现没有”的端点（`P1` 预留与历史示例除外）。
- 错误码：提取 `AppError(...)` 的 code + `status_code`，与 `docs/api/12` §2 对照。
- 枚举与限额：对照 `app/domain/templates.py`（LIMITS）、`app/domain/issues.py`、`app/domain/canvas.py`、`app/domain/app_state.py`、`app/worker/naming.py`、`app/worker/auto_name`、`app/domain/watchdog.py`。
- 相对链接：扫描 `docs/**/*.md`（排除 `evidence/`）所有 Markdown 相对链接，核对目标文件存在。
- 域名脱敏：`grep -R "alfred-develop" docs`（排除 evidence 与实现目录见 §5）。

## 2. 核对结果概览

| 维度 | 结果 |
|---|---|
| 端点/路径/方法 | 无缺失端点；无文档虚构端点。修正了示例与参数/状态码细节（见 §3） |
| 字段/枚举/限额 | 修正 12 处（消息上限、Issue 描述/标签/estimate、错误码、SSE 事件说明、Provider/Connector/ Ticket 字段等） |
| 错误码表 | 补录 9 个实际存在但漏登记的 code/状态（`path_invalid`、`owner_skill_not_found`、`skill_not_found`、`range_not_satisfiable`、`asset_not_ready`、`asset_checksum_mismatch`、`asset_not_bakeable`、`invalid_oauth_callback`、`media_provider_unavailable` 状态由 503 改 409）；`rate_limited` 标注为保留未实现 |
| 架构与实现 | 修正模块清单/任务清单/表清单/前端路由与设置页/CI 与部署状态/Webhook 签名/权限与依赖/沙箱技术栈等；补 A.8 实现后补充 |
| ADR | 16 篇全部核对；13 篇追加实现状态补充（0002–0008、0011–0016；0001/0009/0010 无差异）；README 加核对说明 |
| 修改文件数 | 33 个既有 md + 新增本文件（共 34） |
| 相对链接 | 核对 292 条相对链接，0 条失效（新增本文件后复跑） |
| 真实域名 | 新增/修改内容 0 处真实域名；仓库既有 `docs/implementation/deploy.md` 与证据中的真实域名未动（见 §5） |

## 3. 已修复清单

### 3.1 `docs/api/*`

- **`01-auth-session.md`**：`/health/ready` 503 补 `service_unavailable` 场景；`POST /api/home/messages` 错误从 `400 empty_message` / `415/422` 修正为实际 `422 empty_message / message_too_long / invalid_attachment`、`404 asset_not_found / conversation_not_found`、`409 message_queue_full`。
- **`02-projects-issues.md`**：补 Issue 校验限额（`description ≤20,000`、`labels ≤20×32`、`estimate 0–1000`、`checklist ≤50 项`）；修正 `GET /api/issues/{id}` 自相矛盾的 JSON 示例（实际为扁平 Issue 对象 + `tickets`/`dependencies`）。
- **`03-conversations.md`**：`PATCH /api/messages/{id}` 内容上限由 `≤16k` 改为 32,000（与 POST 同校验）；新会话字段从“待定”改为实际定义（`current_branch = project.default_branch`、`current_version_id = project.head_version_id`）。
- **`04-agents-skills.md`**：Milo 工具边界由概述改为精确名单与计数（24 个 = 13 只读 + 11 低风险写，`MILO_TOOL_NAMES`）。
- **`05-versions-preview-publish.md`**：VersionSummary 示例补 `conversation_id`；补“预览 tab 前端自动调用幂等 `POST .../preview-link`（失败显示重试）”说明（自动生成的是前端行为，API 不隐式创建）。
- **`06-canvas-assets.md`**：资产 `content` 端点补 `HEAD` 与 `If-None-Match → 304`。
- **`10-events-sse.md`**：§3.2.1 中过期的“Milo 只可调用 5 个工具”更新为当前 24 个工具（含只读/低风险写/高风险不暴露）与实际领域事件副作用；保留“Milo 对话轮不写 ticket 作用域 `run.step`”的正确说明。
- **`12-errors-enums-schemas.md`**：
  - 补录 `invalid_oauth_callback`(400)、`skill_not_found`/`owner_skill_not_found`(404)、`asset_not_ready`/`asset_checksum_mismatch`(409)、`media_provider_unavailable`(409)、`range_not_satisfiable`(416)、`path_invalid`/`asset_not_bakeable`(422)；`rate_limited` 注明保留未实现；503 行移除 `media_provider_unavailable`。
  - §4 校验表：Issue description 4000 → 20,000；补 Agent instructions 32,000、AIGC prompt 4000、反馈 correction ≤4KB；明确应用层未统一强制 1MB JSON 请求体（各端点自有上限）。
- **`README.md`**：头部状态从“实现前冻结草案”改为“已实现并与代码对齐（W7-DOCS）”，架构版本引用 v1.5；§3.5 JSON 1MB 行改为“未统一强制”并列出实际端点上限；端点索引补 settings/llm、outbox-messages、look-around。

### 3.2 `docs/architecture/*`

- **`README.md`**：版本 v1.4 → v1.5；状态改为已按实现核对；补 A.8；Browser SPA 技术/职责（设置页、项目详情、多会话 tab、CodeMirror/dnd-kit/dagre 等）；Worker 职责补 Milo 决策/对话、自动命名、定时扫描/Look around；API 契约同步说明。
- **`01-introduction-constraints.md`**：工作台导航补设置页/路由；前端选型表补实际库；外部依赖状态更新（沙箱离线依赖、通配 TLS、K8s 部署已落地）。
- **`02-context-strategy.md`**：Webhook 行由“T0 细化签名方案”改为实际 HMAC-SHA256 + 时间戳 ±300s + 幂等键 + 64KB/JSON；Worker 任务框列全实际 Procrastinate 任务；Eval 选型行改为实际自建 runner + Agno Agent 真实模式。
- **`03-building-blocks.md`**：
  - 容器表：Browser SPA 导航/路由/会话 tab；builder-sandbox 实际为 Node 内置 `http` + `playwright-core`，端点 `/internal/build-and-verify`；
  - 模块表：`app/agent_runtime` 实际文件清单（含 `milo_tools.py`、`recording.py`、`skills.py` 等）；`app/worker` 实际任务清单；`app/eval` 实际实现；`app/domain` 边界补充（HTTP 探测在 services/connector_probe）；
  - Agent 模板表：Milo 改为“结构化决策 + 24 工具流式对话”，Nova Skills 改为实际内置技能 + `asset.use`；
  - 前端图/表：导航加设置入口与路由，控制台/Eval 合并为设置页行，预览补自动 preview-link；
  - 项目符号清单：删除重复的 `canvas_groups` 行，补 `owners`、`idempotency_keys` 表；
  - 状态模型：Message 补 Milo 流式例外；AssetJob 重试语义改为“重试创建新 job”。
- **`04-runtime-views.md`**：
  - §6.1 显式 chat/home 路径补 Milo triage + 流式对话轮 + 24 工具 + 项目描述注入；Issue 事件表述改为 `inbox_events(source=issue|dependency|manual)` + `issue.dispatched`；
  - §6.2 去掉不实的“verifying 写 `eval_runs`”，补 `auto_name` 与预览链接（不自动创建、前端幂等调用）；阶段表补自动命名行与版本行说明；
  - §6.4 Look around 改为确定性本地只读（不调 LLM）；
  - §6.6 预览动作补前端自动 preview-link；
  - §6.8 `since_seq` → `after_seq`；
  - §6.9 上传返回码 202（非 201/202），补 `ASSET_MAX_BYTES`；
  - §6.11 会话 stop 响应从错误形态改为 `{stopped, ticket_id, cancelled_message_ids, preserved_draft_version_id}`；消息状态补 Milo 流式例外。
- **`05-deployment-crosscutting.md`**：Worker 当前副本/并发/单队列说明；§7.4 从“尚未实现 CI/CD”改为实际 CI 四类 job + 手动部署/迁移 Job + 未覆盖项；§7.5 补运行开关/超时/保留窗口配置行与当前部署说明；§7.6 备份/迁移/镜像回滚状态；§8.1 记忆命名空间说明为项目级（Bot 级 P1）；§8.2 提示注入缓解、Webhook HMAC、SSE seq、幂等键、资产限制、前端依赖（Shiki 仅聊天高亮）与许可登记（`THIRD_PARTY_NOTICES` 已存在）；§7.3 slug 锁定与已验证说明。
- **`06-decisions-quality.md`**：把 Q1–Q14 与 §10.3 指标从“待实现验证/未实测”更新为“已有测试/门禁证据”或“仍未验证/未测”（真实 HITL、真实 Composio/AIGC、build-5/connector-6、性能 p50/p95 均明确未测）。
- **`07-risks-glossary.md`**：R6 缓解更新为 Milo 低风险工具白名单；D3 补真实 LLM E2E 已完成、Composio/AIGC 待验收；D7 改自建 runner；D8/D9 标记已关闭；D14 改为 4 个/项目；术语表更新 Milo、Nova、Issue 示例/枚举、默认项目（无删除接口）、App/工作区、去重 HITL 行，并新增设置页/会话 tab/自动命名/预览内嵌与自动 preview-link/Watchdog 条目。
- **`08-prototype-v03-review.md`**：G3 去除不存在的内部事件名；新增 A.8「实现后补充」（设置页路由、Milo 对话与 24 工具、项目背景注入、自动命名、预览内嵌+自动 preview-link、共享 Select、`run_steps` 快照、watchdog 1800/900s、消息上限 32,000、限流仍占位、沙箱+CI）。

### 3.3 `docs/adr/*`

- **README**：加实现核对说明（13 篇有文末补充，不改写原始决策）。
- **0002–0008、0011–0016**：各追加 `## 实现状态补充（2026-12-28 W7 核对）`，列明实际实现与决策草稿的差异：
  - 0002：SDK-only、门面文件、Milo 24 工具、内置技能物化/SafeSkills；
  - 0003：沙箱路径、Nova 工具与内置技能名、Pip 重试/降级与恢复不重建；
  - 0004：Host 路由细节、预览 slug 实际 16 位 hex、slug 首次发布后锁定、CSP/缓存头；
  - 0005：实际前端依赖、沙箱 Node 内置 http + playwright-core、无 `verifications` 表、自建 Eval runner、LICENSE/THIRD_PARTY_NOTICES/CI；
  - 0006：`provider_configs` 实际字段、实际 API 路径（PATCH 非 PUT）、system/owner 默认、`extra_headers`、adapter 白名单；
  - 0007：设置页、Shiki 用途、画布/资产/预览实现细节；
  - 0008：`connector_accounts.status`、`agent_tool_grants` 结构、`CONNECTOR_PROVIDER`、`tool_calls` 字段、toolkits/verify 响应；
  - 0011：Issue priority/限额、Ticket stage 无 `cancelled`、自动派发与 Idempotency-Key、无删除接口、状态投影；
  - 0012：安装边界 100 文件/2MB、4 个内置技能、目录 files_preview、物化/SafeSkills；
  - 0013：预览 iframe/手机框/自动 preview-link/CodeMirror 实现与 Shiki 用途；
  - 0014：32,000 字符上限、409 队列满、会话 stop 响应、Milo 流式 Bot 回复例外、Worker 任务与编辑上限；
  - 0015：`source_type` 实际枚举、默认 slug `app-<8 hex>`、entry_route 409、slug 锁定、前端自动 preview-link、恢复细节；
  - 0016：bootstrap response 增补 `limits`、4 个内置技能、home 聚合、自动命名、`/health/ready` 检查项、限流未实现。

### 3.4 `docs/implementation/README.md`

- `deploy.md` 行从“待创建”改为已存在并说明内容；新增 `gate-*.md` 索引；`evidence/` 目录列表改为实际 `s0/s1/s2/w2/w3/w4/w6/final`；plan 行阶段补 W4–W6；底部“尚未开始运行时实现”更新为已完成/GATE-FINAL/核对记录链接。

## 4. 待确认 / 未覆盖项

| # | 项 | 证据 / 说明 | 建议 |
|---|---|---|---|
| 1 | 全局 JSON 请求体 1MB 上限未在应用层强制执行 | `app/api/middleware.py` 无 body 大小检查；仅 webhook（64KB）、app state（64KB/值）、assets（默认 25MB）等端点有各自上限 | 文档已改为“未统一强制”；若产品要求 1MB 上限，需后端补统一中间件后再写入文档 |
| 2 | `rate_limited`(429) / `upstream_error`(502) / `connector_auth_failed`(502) 语义 | 代码中 `rate_limited` 未触发；`upstream_error` 未见抛出；`connector_auth_failed` 出现在 connector verify 的 200 body 中（`{ok:false,error:{code}}`），不是 HTTP 502 信封 | 保留在 12 §2 作为保留/领域 payload 码；后续要么实现，要么从 HTTP 表移出 |
| 3 | ADR 决策原文中的历史数值与实际不同 | ADR-0004 预览 slug “8 位” vs 实现 16 位 hex；ADR-0014 消息 16,000 vs 32,000；ADR-0011 priority/stage 列表；ADR-0012 50 文件/1MB vs 100/2MB；ADR-0015 `source_type` 含 `eval` 与 entry_route 422 | 按“不重写历史”原则只在文末「实现状态补充」写明实际；如需单一真相，另开修订 ADR |
| 4 | 限流/限额/每日 token 配额 | 核对时 `main` 上仍为占位（`quota_enforcement:"placeholder"`、`daily_token_budget` 不执行）；并发 worker 的新实现尚未合入 | 本次未按计划写文档；合入后需再核对 `docs/api/07/12`、`docs/architecture/05/07` |
| 5 | 质量场景/指标状态基于已有测试与 GATE-FINAL 记录 | 本次未重跑 pytest/vitest/sandbox 套件；真实暂停 run HITL、真实 Composio、真实 AIGC、真实 LLM V2/restore 未验证（GATE-FINAL §9.6 同口径） | 真实环境验证完成后更新 06 §10 与 `gate-final.md` |
| 6 | 前端交互/视觉细节未逐个核对 | 只核对了路由、导航、workspace tab、组件文件、依赖与预览自动链接逻辑；未逐屏验证样式/交互 | 属 UI 验收范围，非本次架构/API 一致性范围 |
| 7 | `docs/implementation/deploy.md` 与证据含真实生产域名 | `grep -rn "alfred-develop" docs` 共 290 处，其中排除 `evidence/` 为 104 处，全部位于 `docs/implementation/`（deploy.md 等）；`docs/architecture`、`docs/adr`、`docs/api` 新增/修改内容为 0 处 | 属既有运维记录，本次未改（范围外）；如需全仓脱敏另行处理 |
| 8 | 工作树未跟踪目录 | `docs/implementation/evidence/final/real-llm-e2e/` 为其他会话/用户遗留未跟踪目录 | 未触碰；提交时排除 |

## 5. 校验记录

- 相对链接检查：`docs/**/*.md`（排除 `evidence/`）共 292 条相对链接，**0 失效**（含新增本文件）。
- 域名检查：`grep -rn "alfred-develop" docs` = 290 处（均为既有）；排除 `evidence/` = 104 处，全部在 `docs/implementation/`；`docs/api`、`docs/architecture`、`docs/adr` 内 0 处。
- 端点检查：OpenAPI 109 条路径全部在 `docs/api/**` 有记录；无未记录端点的实现新增。
- `git diff --stat`：33 files changed（+ 新增 `docs/engineering/docs-audit.md`）；只改 `docs/**/*.md`，无代码/配置/测试改动。
- 未运行测试套件（本次仅文档改动，且任务约束只改文档）。
