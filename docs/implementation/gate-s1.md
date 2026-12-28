# GATE-S1 门禁结论：S1 唯一纵向主链验收 + 集中 Code Review/QA

> **日期**：2026-12-28 · **对应 issue**：[GitHub #19](https://github.com/AlfredChaos/super-atoms/issues/19)（GATE-S1）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main@b588728`（`Merge branch 's1-09-version-apis'`；含 S1-01..S1-09 与 S1-08 verify-super-atoms skill）。**分支** `gate-s1-verify`（base `b588728`；提交见文末）。
> **基线说明**：验证期间 `origin/main` 前进到 `bd2c7ab`，差异仅在 `.agents/skills/verify-super-atoms/` 文档/脚本、`docs/implementation/{deploy,plan}.md` 与 `docs/implementation/evidence/s1/verify-skill/` 证据，**无 `app/`、`frontend/`、`builder_sandbox/`、`alembic/`、`deploy/k8s/` 代码变化**；以下结论对最新 main 代码同样适用。
> **证据**：[`evidence/s1/gate-s1-verification.md`](evidence/s1/gate-s1-verification.md) · [`evidence/s1/code-review.md`](evidence/s1/code-review.md) · 原始证据目录 [`evidence/s1/gate-s1/`](evidence/s1/gate-s1/)。
> **结论**：**PASS WITH RISK（放行 W2，附带 should-fix 跟踪）**。无 open blocker；S1-08 记录的版本读 API 缺失 blocker 已随 S1-09 关闭并在真实栈复现通过；静态/单元测试、真实本地栈（带明确标注的 precondition seed）、SSE/HITL/restore/atomsdb/Host 独立冒烟全部通过。真实 LLM 生成主链、真实 Composio MCP、真实暂停 run 的 HITL 浏览器旅程与生产部署不在本次实测范围（生产部署归 `gate-s1-deploy`，`origin/main` 已记录 `main@b588728` 部署文档）。9 项 should-fix 不阻塞 W2 启动，但建议 W2 早期优先处理 S1-1/S1-2/S1-3/S1-4/S1-5。

## 0. 门禁摘要

| 维度 | 结果 | 说明 |
|---|---|---|
| 后端静态/单元 | **PASS** | `uv sync --frozen && uv run ruff check . && uv run pytest -q`：exit 0，`All checks passed!`，**268 passed / 1 skipped**（85.08s） |
| 迁移/schema 漂移 | **PASS** | 空库 `app.db setup` 成功（`0000→0002` + queue schema + seed）；`alembic check`：`No new upgrade operations detected.`；重复 `app.db setup` 输出 `alembic: head; procrastinate: already-present` |
| 前端 | **PASS** | frozen install、typecheck、build、**12 files / 97 tests passed**；入口 375.30 kB / gzip 120.73 kB（预算 ≤500/≤150）；`FilesTab` 518.06 kB 既有 warning；`pnpm lint` exit 0（5 条既有 warning） |
| Sandbox | **PASS** | `npm test` **69 passed / 0 failed**（40.50s，离线缓存；真实构建+Chromium 验证 1.83s）；未触发网络 `warm-cache` |
| CI（main） | **PASS** | 基线 `b588728` push run [`52199079834`](https://github.com/AlfredChaos/super-atoms/actions/runs/52199079834) **success**（4m15s）；`52199645836` workflow_dispatch success；验证期间 `main@bd2c7ab` 新 push run `52201041406` 为 in_progress（非本次触发） |
| 密钥/边界扫描 | **PASS（无 secret 入库）** | 无真实 secret；`.env` 未跟踪（仅 `.env.example`）；唯一命中为日志脱敏测试夹具；证据无 Cookie/token；Host/Cookie/跨 owner/SSE 实测通过（2 项 should-fix 见下） |
| 真实本地栈（隔离端口） | **PASS** | `launch.sh`（web `8123` / sandbox `8180` / Postgres `55433`，空数据目录）→ `doctor.sh` 全 PASS；真实 SPA + worker + sandbox；清理后端口/进程/临时目录全部归零，证据保留 |
| verify-super-atoms 主链 | **PASS（带标注 seed）** | `publish-atomsdb` **12/12**（真实浏览器预览→发布→Host→atomsdb 写入/刷新持久化→下线 404 且数据保留）；`eval-or-canvas` **4/4**；`seed_precondition.py` 为 Nova/Pip precondition stand-in（明确标注） |
| 独立 API/SSE/HITL 冒烟 | **PASS（含 2 项发现）** | bootstrap/session/projects/versions/files/diff/preview-link/publish/Host/sdk/atomsdb PUT/GET/DELETE/list/batch/限额/unpublish/republish/restore/SSE/respond/过期/并发 one-shot 全通过；发现 S1-1（`_runtime` 泄漏）与 S1-2（overview 缺 `conversation_id`）及 S1-3（应用 Host `/health/ready`） |
| 集中 review/QA | **PASS WITH RISK** | 见 §3–§4：blocker 0，should-fix 9，nit 8，known-risk/未验证若干；无 auth/cookie/Host 隔离绕过、无数据损坏 |

## 1. 范围与验收 Checklist

对照 `docs/implementation/issues.md` §GATE-S1 与 `plan.md §7.2`（GATE-S1 必跑：pytest、前端 build/vitest、sandbox tests、verify-super-atoms 主链、HITL 集成测试；review 面：auth/bootstrap/Host 路由/HITL/主链数据一致性/sandbox 调用；QA：Q1、Q3、Q8、Q12、Q13）：

| 验收项 | 结果 | 证据 |
|---|---|---|
| 评论含 verify 证据路径、测试结果、reviewer/QA 结论、未关闭 blocker 列表 | **PASS** | 本文件 + `gate-s1-verification.md` + `code-review.md`；blocker 0 |
| verify-super-atoms 主链 E2E（新 profile 首页 bootstrap → 预览 → 发布 → atomsdb 持久化） | **PASS（生成环节为标注 seed）** | `gate-s1/publish-atomsdb/result.json`（12 步，真实浏览器 + 真实本地后端）；生成环节真实 LLM 未验证（Q12 真实 LLM 部分见 §5） |
| HITL 暂停恢复集成测试通过 | **PASS（集成测试）** | `pytest` 中 `tests/agent_runtime/test_hitl.py::test_hitl_pause_create_request_card_restart_resume_and_idempotency`、`test_concurrent_resume_claims_exactly_once`、`tests/test_pipeline_s1_04.py::test_hitl_pause_resume_new_pause_and_idempotent_resume`、`tests/test_pipeline_s1_05.py::test_hitl_pause_resume_same_version_and_duplicate_resume` 全通过；真实栈 API/DB/SSE respond 冒烟通过；真实暂停 run 的浏览器旅程未跑（已知限制） |
| 无开放 blocker（auth/cookie/Host/数据损坏） | **PASS** | 0 blocker；跨 owner 12 端点 404、Cookie 属性实测、Origin 403、Host/Cookie 隔离实测、atomsdb 限额与命名空间隔离实测、SSE 隔离/resync 实测 |
| 非 blocker 有 owner/处置；W2 启动清单/砍单记录 | **PASS** | §3 表给出 owner 与建议；S2/W2 放行条件 §6 |
| QA Q1 完整交付 / Q3 可恢复性 / Q8 可用性 / Q12 首访可用性 / Q13 版本边界 | **PASS WITH RISK** | §2 表（Q1/Q12 的真实 LLM 生成环节未实测；Q3 由集成测试覆盖；Q8 SSE 重连/STOP 测试+实测；Q13 restore API/发布隔离/轮换关闭实测） |

## 2. QA 主链质量场景（Q1/Q3/Q8/Q12/Q13）

| 场景 | 结论 | 已证明 | 未证明 / 风险 |
|---|---|---|---|
| **Q1 完整交付**（生成→构建→验证→预览→发布） | **组件级 PASS / 生成端到端未实测** | 版本列表/详情/预览 iframe（真实浏览器）→ 发布 → 应用 Host → atomsdb 持久化全部通过；sandbox 69 项真实构建+验证；Pip 硬规则/修复≤2/verifier 测试通过 | 真实 LLM 的 Milo→Nova→Pip 端到端未跑（未调用真实模型）；`home-generate-preview` 显式阻断 |
| **Q3 可恢复性**（HITL 暂停后 worker 崩溃重启继续） | **PASS（集成测试）** | `test_hitl.py` 重启后 `continue_run`、并发 claim 只一次；`pipeline_s1_04/05` pause/resume/duplicate resume/stop 保留 draft 通过；API 预置 request/respond 实测 | 本 worker 未在真实栈人工重启 worker 驱动真实 Agno paused run（真实栈无真实 LLM 暂停源） |
| **Q8 可用性**（队列/构建中可停止；SSE 重连补事件） | **PASS** | STOP 取消 queued/active/requests/cards、保留 draft、指针不变（测试+代码审查）；SSE `Last-Event-ID` 重放、`after_seq`、resync 关闭、gap 重取、客户端重连去重（实测+测试）；`test_sse_heartbeat_and_disconnect_leaves_pool_healthy` 通过 | 15s 心跳未在真实栈等待实测（测试覆盖）；大量 SSE 连接轮询连接池压力为 W3 性能观察 |
| **Q12 首访可用性**（无痕首次无需 key 即可生成） | **部分 PASS** | 无 Cookie 首次 `POST /api/session/bootstrap` 200 创建 owner/默认项目、`HttpOnly; Secure; SameSite=Lax; Path=/` 无 Domain；首页/默认项目/预览/发布/atomsdb 无 key 可用；bootstrap 重复幂等；无 provider 时 503 且不设 Cookie（测试） | “无需 key 即可**生成**”依赖系统默认 Provider（生产需配置真实 key）；本次未调用真实 LLM；匿名无限流/配额为已接受占位风险 |
| **Q13 版本边界**（恢复生成新版本不发布；预览可轮换/关闭） | **PASS** | restore API 产出 V2 verified、parent/restored_from 正确、files/artifact 复制、conversation current/head 更新、**`published_version_id` 保持 V1**；Idempotency-Key 重放同一 V2；preview-link rotate=true 旧 `pv-*` 404、disable 404、重发布同 slug 保留 app_state；unpublish 后 slug 仍锁定（409） | 前端 restore 入口尚未实现（S1-09 仅后端；iterate-versions UI 未跑）；restore 的 `preview_enabled=True` 语义小问题（N-5） |

## 3. Findings（按严重级）

完整条目、文件:行与复现见 [`evidence/s1/code-review.md`](evidence/s1/code-review.md)。

### 3.1 Blockers（0）

无。S1-08 记录的 `product-bug-missing-versions-api`（`GET /api/projects/{id}/versions` / `GET /api/versions/{id}` 缺失导致 PreviewTab 404）已由 `b588728`（S1-09）修复：本次真实栈 `publish-atomsdb` 12/12 通过，版本 list/tree/detail/files/diff/restore API 均实测 200/201，Preview 版本选择器显示 `V1 · 已验证` 并加载 iframe。

### 3.2 Should-fix（9 项，不阻塞 W2，建议 W2 早期处理前 5 项）

| ID | 摘要 | 位置 | Owner（建议） |
|---|---|---|---|
| **S1-1** | **`_runtime` 内部元数据泄漏**：`request_dict` 返回原始 payload；`GET /api/requests/{id}`、respond 响应、`request.updated` SSE 事件含 `_runtime`（`user_id`=`owner_token_hash`、草稿 `root` 路径、`session_id`、工具参数/调用 ID）；仅本 owner 可见且 hash 不可直接作 Cookie，但违反契约与代码注释。 | `app/domain/serialize.py:322-335`、`app/api/requests.py:40,70`、`app/domain/requests.py:184,250`、`app/domain/messages.py:533`；对照 `hitl.py:44-48` | S1-02/S1-03 |
| **S1-2** | **overview `needs_you` 缺 `conversation_id`**，前端 `ChatPane` 按该字段聚合导致会话 tab 待处理徽标恒为 0；`docs/api/02` 示例同样漏字段（16 契约点 #12 不一致）。 | `app/api/projects.py:418-427`、`frontend/src/components/ChatPane.tsx:365-373,608-612` | S1-02/S1-07 |
| **S1-3** | **应用子域暴露 `/health/ready`（及 `/health/live`）**，返回 `system_default` 等详情，违背 docs/api/01“仅工作台 Host”；现有测试只覆盖 `/health/live`。 | `app/api/app_host.py:389-397` | S1-06 |
| **S1-4** | **uvicorn access logger 每请求 `--- Logging error ---`**：`SecretRedactionFilter` 清空 `record.args` 与 uvicorn AccessFormatter 不兼容；本次短冒烟 `web.log` 4.3 MB / 51,072 行（GATE-S0 遗留、声称归 S1 修）。 | `app/core/logging.py:176,224-246` | S1-01/core logging |
| **S1-5** | **编辑 queued 消息后 Milo 处理旧文本**：`update_message` 只改 `message.content`，不更新 `inbox_events.text`；worker 用 `event.text` 构建 Milo 决策快照（Nova 用新 content），决策与执行不一致；无测试覆盖。 | `app/domain/messages.py:230-246,414`、`app/worker/inbox_processor.py:292` | S1-02/S1-04 |
| **S1-6** | **重试失败后无新 `system_problem` 卡**：retry 把卡置 completed；`create_system_problem_card` 对同 ticket 任意已有卡直接返回，不重建/不更新，用户看不到新的失败卡/重试入口。 | `app/domain/cards.py:215-217`、`app/domain/tickets.py:71-92` | S1-04/S1-05 |
| **S1-7** | **MCP/connector 待补（W2-04）**：`mcp` 依赖未安装（显式报错）；写审批 hook 的 `approved_writes` 从未由 runtime 传入，写工具始终 `approval_required` 且不创建 HITL request；async tool hook 行为未实时验证。 | `pyproject.toml`、`app/agent_runtime/mcp.py:102-111,308-365`、`app/agent_runtime/runtime.py:460-465` | W2-04 |
| **S1-8** | **配置名漂移（S0 S-3 部分关闭）**：ConfigMap 仍设被忽略的 `PUBLIC_WILDCARD_BASE`（代码用 `PUBLIC_APP_DOMAIN`，默认值掩盖）；`Settings` 无 `builder_sandbox_url` 字段（worker 直接读 env）；`.env.example` 未列新设置。 | `deploy/k8s/configmap.yaml:12,21`、`app/core/config.py`、`app/worker/sandbox.py:94-108`、`.env.example` | S1-06/S0-04 |
| **S1-9** | **verify skill/驱动文档过期**：仍称 version read/restore 后端缺失；`drive.mjs` 以旧原因阻断 `iterate-versions`（后端 201 restore 已实测）。`origin/main@bd2c7ab` 已有一轮 verify skill 更新，需以新版本为准并在下一轮维护 driver 文案。 | `.agents/skills/verify-super-atoms/scripts/drive.mjs:711-714`、`SKILL.md`、`features/*.md` | S1-08/Conductor |

### 3.3 Nits（8 项）

N-1 AgentFactory 缓存 key 缺 `output_schema/use_json_mode/tool_choice`（`factory.py:76-110`）；N-2 `ensure_main_conversation` 并发重复 + home messages idempotency 缺 `conversation_id`（`conversations.py:149`、`home.py:207-209`）；N-3 SSE `hello.replayed` 与 docs/api/10 示例不一致（`events.py:83`）；N-4 `version_diff` 父版本缺失静默按空基线；N-5 restore 版本 `preview_enabled=True` 而 `preview_slug=None`；N-6 sandbox verify 放行任意 localhost 端口（`verify.js:275`）；N-7 SSE 保留窗口口径与文档“至少 1000 条且 7 天”不一致；N-8 `public_request_payload`/`public_request_dict` 重复且前者未用于生产路径。

### 3.4 Known-risk / 未验证项（不阻塞 S1）

| 项 | 状态 | 原因 / 后续 |
|---|---|---|
| 真实 LLM/Provider（DeepSeek 或兼容 stand-in）生成主链 `home-generate-preview` | **未验证** | 约束禁止调用真实 LLM/官方余额；本地仅占位 key，未 POST 业务消息触发 worker；Milo/Nova/Pip 真实模型调用、structured output、工具循环、生成质量/延迟/修复轮次未实测。须在 W2 用真实或 loopback OpenAI-compatible stand-in 经 `SYSTEM_LLM_*` 真实边界补验（或用户批准后使用真实 key） |
| 真实 Composio MCP / OAuth 连接器 | **未验证（W2-04）** | `mcp` 依赖未安装；S1 无 connector API；mock 连接器默认关闭；见 S1-7 |
| 真实暂停 Agno run 的 HITL 浏览器旅程 + 真实栈 worker 重启恢复 | **部分未验证** | 集成测试覆盖 cross-restart `continue_run` 与并发一次性 claim；真实栈用 SQL 预置 request 验证 API/DB/SSE 与并发 respond（worker `resume_requirement` 输出 `no_ticket`，未调用 LLM）；未驱动真实 paused run 的 UI 卡片/恢复 |
| `iterate-versions` 完整 UI 旅程 | **部分未验证** | 后端 restore 实测通过；前端无 restore 入口；聊天生成 V2 需真实 LLM；driver 显式阻断 |
| 生产部署 / 线上 URL | **不在本次范围** | 由 `gate-s1-deploy` 负责（不访问 Bangkok 集群/不改生产）；`origin/main` 已记录 `main@b588728` 部署记录 `f56a6ea`，本门禁不重复验证 |
| 限流/配额执行 | **已知占位** | 按架构与 ADR-0016 仅占位不执行；匿名 bootstrap/消息无限流（接受残余风险，W3 文档/人工暂停） |
| 其他 | 未逐项实测 | 15s SSE 心跳等待（测试覆盖）；atomsdb 256 keys 逐条创建（测试覆盖）；Docker 镜像本机未重跑（CI/部署覆盖）；App Host 直接绕过 Ingress 的 Host 校验依赖部署网络边界（`_allowed_origins` 接受请求 Host 自身） |

## 4. 执行过的命令与结果速查

| 类别 | 命令 | 结果 |
|---|---|---|
| 后端 | `uv sync --frozen && uv run ruff check . && uv run pytest -q` | exit 0；ruff All checks passed；**268 passed, 1 skipped**（85.08s） |
| 迁移 | `launch.sh` 空库 `app.db setup`；`uv run alembic check`；重复 `.venv/bin/python -m app.db setup` | head `0002_idempotency_keys`；`No new upgrade operations detected.`；`alembic: head; procrastinate: already-present` |
| 前端 | `cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm test -- --run`；`pnpm lint` | exit 0；**12 files / 97 tests**；entry 375.30/120.73 kB；lint exit 0 (5 pre-existing warnings) |
| Sandbox | `cd builder_sandbox && npm test`（使用复制来的既有离线缓存，无网络） | exit 0；**69 passed / 0 failed**（40.50s） |
| CI | `gh run list --branch main --limit 6` | `52199079834`（`b588728`）success；`52199645836` success；`52201041406`（`bd2c7ab`）in_progress |
| 本地栈 | `scripts/launch.sh --run-id gate-s1-verify --web-port 8123 --sandbox-port 8180 --pg-port 55433 --pg-db super_atoms_verify`；`scripts/doctor.sh` | launch exit 0；doctor 全 PASS exit 0 |
| Journeys | `drive.sh --feature publish-atomsdb`；`drive.sh --feature eval-or-canvas`；`drive.sh --feature iterate-versions/hitl-approval-question/home-generate-preview` | publish **12/12** exit 0；eval **4/4** exit 0；其余 3 个显式阻断 exit 1（记录在 `gate-s1/blocked-journeys.txt`） |
| API/SSE/HITL 冒烟 | 临时 `.venv/bin/python .tmp/gate-s1-verify/api_smoke.py`（`httpx trust_env=False`，本地 127.0.0.1:8123） | **ALL ASSERTIONS PASSED** exit 0（10.83s）；输出 `gate-s1/api-smoke.txt` |
| 清理 | `scripts/cleanup.sh --run-id gate-s1-verify`；`lsof`/`ps`/目录复核 | exit 0；8123/8180/55433 free；无残留 web/worker/sandbox 进程；run dir 与 `.tmp/pgdata` 移除；证据保留 |

## 5. 放行 S2（W2）的条件与建议

1. **结论：放行 W2（PASS WITH RISK）**。GATE-S1 出口条件“主链 E2E 成立 + 无开放 blocker”在“带 precondition seed 的本地真实栈”口径下成立；生成链路的真实 LLM 部分作为明确未验证项带入 W2，不阻塞并行扩展。
2. **W2 第 1 个修复批次（建议 W2-01 前/并行）**：
   - **S1-1**（阻断级别优先）：`request_dict`/事件剥离 `_runtime`；补 API + SSE 测试；顺带收敛 `public_request_payload`/`public_request_dict` 重复 helper。
   - **S1-2**：overview `needs_you` 增 `conversation_id`（同步 `docs/api/02`），恢复会话 tab 待确认徽标。
   - **S1-3**：应用 Host 拒绝 `/health/*`（或按 docs 仅 dashboard 暴露），补 `/health/ready` 404 测试。
   - **S1-4**：修复 `SecretRedactionFilter` 与 uvicorn access logger 的兼容，消除每请求 traceback 日志洪泛。
   - **S1-5/S1-6**：编辑 queued 消息同步 inbox 文本（或 worker 读当前消息）；重试失败重建/更新 pending `system_problem` 卡；补对应回归测试。
3. **W2 切片必须接住的项**：
   - **W2-04**：安装 `mcp` 依赖、真实/loopback MCP 连接、写工具审批 → HITL request/card → 批准后放行、审计与 async hook 兼容验证（S1-7）。
   - **W2-05 / 配置**：`Settings` 增加 `builder_sandbox_url`，ConfigMap 从 `PUBLIC_WILDCARD_BASE` 迁移到 `PUBLIC_APP_DOMAIN`，`.env.example` 补齐新字段（S1-8）。
   - **S1-08 维护**：下一轮 `/maintain-verification-skill` 更新 `iterate-versions` 驱动阻断文案与 feature 文档（S1-9；注意 `origin/main@bd2c7ab` 已有一轮更新，合并/同步后复核）。
4. **进入 W2 前/并行必须补的真实验证**：
   - 用真实（获批准）或 loopback OpenAI-compatible stand-in 经 `SYSTEM_LLM_*` 真实 Provider 边界跑通 `home-generate-preview`（首页 → Milo structured → Nova 文件工具 → builder-sandbox 构建/Pip → Version → Preview → Publish → atomsdb 持久化），记录真实截图/DB/事件/LLM 调用审计，明确标注模型/日期/局限。
   - 真实暂停 run（tool approval/question）驱动一遍浏览器 HITL 卡片 + worker 重启恢复；保留本次 API/DB/SSE 预置证据作为补充，不替代真实 run。
5. **不阻塞但建议排期**：N-1..N-8；SSE 连接池/轮询性能在 W3 压测；大文件（models/version_pipeline/attempt/versions）在后续切片拆模块；`FilesTab` 518 kB 拆分（既有 S-9）。
6. **砍单/范围**：本次无砍单需求；S1 主链与发布/atomsdb 已验证。真实 LLM 验收与 Composio 真实接通属于 W2/W3 验收范围（按 plan §1“配置后置”）。

## 6. 提交信息

- 分支：`gate-s1-verify`（base `b588728`）
- 本次提交仅新增/更新：
  - `docs/implementation/gate-s1.md`
  - `docs/implementation/evidence/s1/gate-s1-verification.md`
  - `docs/implementation/evidence/s1/code-review.md`
  - `docs/implementation/evidence/s1/gate-s1/`（journey 证据、API 冒烟输出、blocked journey 记录、栈日志摘要、静态检查日志、清理复核）
- 未修改任何业务代码；未 push、未开 PR、未 merge。
