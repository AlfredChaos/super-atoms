# W10-4 pstack skills 扫描报告

> **这是什么**：用本机 pstack 技能包里的检查透镜，对 Super Atoms 的 `app/`、`frontend/src/`、`builder_sandbox/`、`tests/`、`skills/`、`docs/` 做一次静态质量扫描，产出可执行的清理清单。关联 issue `#99`。
> **口径**：只读扫描，基线 `main@f69bf9f`，worktree 分支 `w10-pstack-scan`。数字来自 `rg` 与 Python AST 统计；**本次未运行任何测试或服务**，所有修复建议的验证方式写在 Top 10 表里。
> **严重度**：`S1` 已发生契约漂移或高风险；`S2` 结构性重复/样板，会持续产生漂移；`S3` 清洁度、小范围死代码或写法问题。
> **透镜定义**：`statechart`=用状态机建模检查散落布尔/字符串状态；`blast-radius`=评估改动会波及哪里；其余透镜名称沿用 pstack skill 原名。

## 0. 结论

- 共 33 条 findings，覆盖 10 类透镜；重复定义和“手工同步的清单”是主要风险源，典型是状态枚举（4 份 `ACTIVE_TICKET_STAGES`）、前后端契约（1288 行手写 `types.ts` 无一致性检查）、错误处理样板（`milo_tools.py` 24 个工具同一段 try/except，26 处 `except AppError: rollback; raise`）。
- 代码卫生总体好：全仓库无 `TODO/FIXME/HACK`、无被注释掉的代码、前端无 `any`/`@ts-ignore`，TypeScript 开了 `strict`。
- 最便宜的一批修复集中在删除重复与样板：Top 10 合计可减少约 350–450 行，并消掉 23 个 `# type: ignore[return-value]` 和 30 个文件首行的 `# ruff: noqa`。

| 透镜 | findings 数 | 最高严重度 |
|---|---|---|
| unslop / subtract-before-you-add / laziness-protocol | 9 | S2 |
| correct / encode-lessons-in-structure | 4 | S1 |
| no-comments | 2 | S3 |
| type-system-discipline / typescript-best-practices | 6 | S2 |
| boundary-discipline / model-the-domain | 3 | S1 |
| statechart | 4 | S2 |
| make-operations-idempotent | 1 | S2 |
| test-behavior-not-implementation | 3 | S2 |
| technical-writing | 1 | S3 |
| never-block-on-the-human | 0（不适用：纯只读扫描） | — |

## 1. 按透镜的发现

### 1.1 unslop / subtract-before-you-add / laziness-protocol

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F1 | `app/agent_runtime/milo_tools.py`：24 个工具函数逐个重复“取 context → 判空 return→ try/except → `_fail` → `# type: ignore[return-value]`”。证据：`:163-170` `_context_session()` 返回 `(ctx, error)` 让调用方写 `return error  # type: ignore[return-value]` 共 23 处；`except Exception as exc:` 25 处；`:145-150` 已有 `_fail()` 但 `create_project`（`:451-455`）等仍内联同样的 4 行；函数体内懒导入 `from app.core.db import session_scope` 23 次 | S2 | 让 `_context_session()` 缺上下文时抛 `AppError`，用一个 `@_tool` 装饰器统一捕获并转 `_error`；`append_event`、`session_scope` 提到模块级导入。预计删 120–180 行、去掉 23 个 type ignore |
| F2 | `app/agent_runtime/milo_tools.py:1-22`：22 行模块 docstring 逐条重述 `:38-101` 的 `MILO_TOOL_NAMES`/`MILO_READ_TOOLS`/`MILO_WRITE_TOOLS` 能力清单；清单一变 docstring 就过期 | S3 | docstring 缩到 3–4 行（作用域 + 能力边界一句话），细节指向常量 | 
| F3 | 前端卡片负载“先 cast 再猜字段”：`frontend/src/components/cards/helpers.ts:10-114` 对 type 认 8 种别名、对 text 认 4 种别名；同时 9 个渲染器直接 `payload as X`（`ApprovalCards.tsx:36,156,333`、`RunStepCard.tsx:82`、`SystemCards.tsx:24,145,202`、`VersionCards.tsx:123,307`）。根因是 `Card.payload` 只声明为 `Record<string, unknown>`（`frontend/src/lib/types.ts:326`） | S2 | 在卡片入口按 `card.kind` 做一次解析/类型守卫，产出按 kind 区分的 `CardPayload` 联合类型；删除无来源证据的别名字段（保留真实后端发送的字段名，需先 grep 后端 payload 生成处） |
| F4 | `app/domain/versions.py:419-438`、`:1155-1171`、`:1412-1427` 三处复制同一段 `project.updated` 事件 payload（约 22 行 ×3）；`app/domain/memory.py:121-141` 再抄一份。`app/domain/publishing.py:312-335` 已经有 `_project_updated_event(session, project, summary)` | S2 | 把 `_project_updated_event` 提升为公共 helper（移到 `events.py` 或改为公开名），4 处调用；约删 55–65 行 |
| F5 | 同一句“只根据工具返回的真实结果、不要编造”在 `app/agent_runtime/prompts.py:189` 与 3 个内置 skill 各写一遍：`skills/builtin/project-brief/SKILL.md:38`、`project-kickoff/SKILL.md:24`、`weekly-status/SKILL.md:10` | S3 | 系统提示词保留一次总规则；skill 内只在有特殊约束时补一句，其余删掉 |
| F6 | `frontend/src/components/project/ProjectBadges.tsx:6-19` 与 `frontend/src/components/workspace/OverviewTab.tsx:39-58` 各维护一份状态色/优先级映射；`frontend/src/lib/format.ts:61-73` 还有 `PROJECT_STATUS_LABELS`/`PROJECT_PRIORITY_LABELS`。优先级标签在 `OverviewTab.tsx:39-44` 与 `format.ts:68-73` 重复 | S2 | 状态色与优先级标签只在 `lib/format.ts` 或 `ProjectBadges.tsx` 保留一份，`OverviewTab` 复用；约删 35 行 |
| F7 | 5 个模块各自定义完全相同的 `_now()`：`app/api/projects.py:37-38`、`app/domain/canvas.py:48-49`、`connectors.py:70-71`、`conversations.py:41-42`、`issues.py:76-77` | S3 | `app/domain/serialize.py` 或 `domain/clock.py` 提供一个 `utcnow()`；删 4 段、约 10 行 |
| F8 | `app/worker/home_router.py:31-58` 对 `structured_output`、`content` 的 dict/str 四种组合写了 4 个相同的 `try: model_validate... except Exception: return None` | S3 | 合并成一个 `_parse(value, model)` helper；省约 18 行 |
| F9 | 未使用的导出（rg 全仓命中数=1，仅定义处）：`frontend/src/lib/contract.ts:243 getConversation`、`:254 getConversationTeam`、`:370 getCard`、`:431 deletePreviewLink`（该文件 69 个导出函数中的 4 个）；`frontend/src/lib/console-helpers.ts:211 memoryFileLabel`；`frontend/src/lib/config-api.ts:100 getSkillCatalogItem`；Python `app/domain/versions.py:159-177 update_version_files`、`app/domain/builds.py:27 build_summary`、`app/domain/locks.py:68 lock_run_admission`、`app/domain/templates.py:134 template_for` | S2 | 先删这 10 个导出（共约 70–90 行）；若前端后续要靠 `contract.ts` 使用则只保留被调用者。删除后跑 `tsc -b` 与 `ruff check` 证明无引用 |

### 1.2 correct / encode-lessons-in-structure

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F10 | 30 个文件首行都写 `# ruff: noqa: RUF001 - ...`（`rg -l "noqa: RUF001" app` = 30），内容是“中文文案保留本机标点”。这是项目级约定，却靠每个新文件抄一行；`pyproject.toml:54-75` 的 `[tool.ruff.lint]` 没有对应配置 | S3 | 在 `pyproject.toml` 加 `per-file-ignores`（例如 `app/**.py = ["RUF001"]`）或调整规则集；删掉 30 行头部注释。跑 `ruff check` 验证 |
| F11 | 同一份枚举值在 5 处手写、无生成或测试约束：`ProjectStatus` 在 `app/api/schemas.py:9`、`app/domain/models.py:91`、`app/agent_runtime/milo_tools.py:105`、`frontend/src/lib/types.ts:104`、`frontend/src/lib/format.ts:61`；Issue 状态同样在 `models.py:386`、`issues.py:37`、`types.ts:658`、`milo_tools.py` 工具描述 | S2 | 状态值以 Python 一处常量为准（见 F22 的 `StrEnum`）；openapi 导出枚举后，前端从生成的类型读取或用一条测试比对 |
| F12 | 26 处 handler 重复 `except AppError: session.rollback(); raise`（`app/api/canvas.py:111-113` 等，按文件：`canvas.py` 7、`assets.py` 7、`eval.py` 5、`publish.py` 4、`versions.py` 2、`apps.py` 1）。根因是 `app/core/db.py:83-89` 的 `get_db()` 只在 `finally` 关闭会话，异常时不 rollback；对比同文件 `:92-103 session_scope()` 会 rollback | S2 | 按 `principle-fix-root-causes`：在 `get_db()` 里 `except Exception: session.rollback(); raise`，删 26 个 try/except 块（约 78 行）。风险点见 §3 |
| F13 | 契约漂移未被任何检查捕获：`tests/contract/test_openapi.py:153-235` 只断言 5 个响应模型的字段子集，不读取 `frontend/src/lib/types.ts`；`types.ts` 有 150 个导出 interface/type、1288 行，全靠手抄 | S1 | 加一条契约测试（例如导出 openapi JSON 后比对 `types.ts` 字段集，或从 openapi 生成 TS 类型）；先修已发生的漂移（F16、F18） |

### 1.3 no-comments（注释卫生）

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F14 | `frontend/src/components/BotAvatar.tsx:61` 有 `// eslint-disable-next-line react-hooks/exhaustive-deps`，上一行注释解释了“只在 id 变化时挂载”，但禁用规则未给出为何无法补齐依赖；`no-comments`/correct 要求例外带原因 | S3 | 补一句为何不能加依赖（或改用 ref 存回调消除禁用）；同类项全仓仅此 1 处（`rg eslint-disable frontend/src` = 1） |
| F15 | `app/domain/tickets.py:5-9` 的模块 docstring 用文字复述 `app/domain/models.py:539-605` 的 CHECK 约束取值；状态列表改动时两处不同步，且文字没有任何代码或测试校验，容易继续腐化 | S3 | 状态值收敛到 `StrEnum`（见 F22）后，docstring 回指枚举，不再复述常量 |

> 已清空项：全仓 `TODO/FIXME/HACK/XXX` = 0；被注释掉的代码 = 0；`# noqa` 除 30 个 RUF001 外仅 2 处且都写了原因（`app/agent_runtime/models.py:633,656`）。

### 1.4 type-system-discipline / typescript-best-practices

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F16 | 响应模型把枚举退化成 `str`：`app/api/schemas_issues.py:60-62`（`IssueOut.status/priority/assignee_type: str`）、`app/api/schemas.py:167-168`（`ProjectOut.status/priority: str`）、`app/api/schemas_always_on.py:177`（`TicketOut.stage: str`）。`ProjectStatus`/`ProjectPriority` Literal 只用在请求体（`schemas.py:192,199-200`） | S2 | 响应模型改用同一组 Literal / StrEnum，OpenAPI 会导出 enum；前端类型与实际值对齐（相关 F11、F18） |
| F17 | TS 非 `as const` 的 `as` 断言共 299 处（`rg` 统计，含测试）；生产代码集中在 `frontend/src/lib/queries.ts` 15 处、`event-bridge.ts` 15 处、`cache-updates.ts` 12 处。典型：`queries.ts:141` `getProject(projectId as string)` 等 13 处同形（`:141,158,167,178,189,212,220,228,236,244,252,260`）；`event-bridge.ts:148` `data as unknown as Partial<PreviewLinkResponse>`；`CanvasFlow.tsx:46` `as unknown as NodeTypes` | S2 | hooks 的 `queryFn` 改为接收已窄化的 id（或 `if (!projectId) return` 后再调），删掉重复 cast；`as unknown as` 两处改成显式解析 |
| F18 | 前后端字段已漂移：后端 `VersionSummaryOut` 要求 `conversation_id` 等 12 个字段（`app/api/schemas.py:529-550`），前端 `VersionSummary`（`frontend/src/lib/types.ts:531-551`）没有 `conversation_id`，且把 `project_id/branch/source_type/summary/entry_file/pages` 都标成可选；`Project`（`types.ts:107-130`）声明 `owner_name`/`owner`（`:116-118`），但后端响应模型 `ProjectOut`（`schemas.py:162-181`）和 `serialize.py` 都不输出这两个字段（`rg owner_name app` 无业务命中） | S1 | 以 OpenAPI 为准补 `conversation_id`、收紧可选性；`owner_name/owner` 若只是演示 mock（`frontend/src/test/overview.test.tsx:320`）就删字段与 `projectOwnerName` 回退（`frontend/src/lib/format.ts:75-80`），或后端真正输出 |
| F19 | SSE/JSON 入站边界没有解析：`frontend/src/lib/event-bridge.ts:96-296` 对每个事件 `data.card as (Partial<Card> & ...)`、`data.ticket as Record<string, unknown>` 直接 cast，再逐字段 `typeof` 猜；`queries.ts` 同样只靠泛型参数相信后端 | S2 | 按 `principle-boundary-discipline`：在 `event-bridge` 入口按事件类型 `parseX(raw): X \| null`（可手写小守卫，按字段校验），下游拿类型直接信任 |
| F20 | 静默吞错的宽 `except Exception`（无日志、无说明）：`app/agent_runtime/mcp.py:95-96`（pass）、`:300-301`（return None）、`app/agent_runtime/runtime.py:1480-1481`（pass）、`app/api/app_host.py:133-134`（continue）、`app/core/logging.py:162-163`（pass）、`app/domain/skills.py:803-804`（return None）、`app/worker/home_router.py:40,45,51,56`、`app/worker/sandbox.py:103-104`（pass）、`app/worker/version_pipeline.py:189-190,271-272`（continue）。部分有注释，但多数不记录失败原因 | S2 | 逐个改为捕获具体异常类型；确实要降级的路径加 `logger.debug/warning`（含标识），不静默丢状态 |
| F21 | Python 缺返回类型注解 10 处（AST 统计：`app/api/app_host.py:287`、`skills.py:40`、`webhooks.py:223`、`publish.py:42`、`agent_runtime/models.py:617`、`runtime.py:706,1085`、`worker/attempt.py:189,1556`、`inbox_processor.py:83`）；`Any` 使用集中：`runtime.py` 85、`version_pipeline.py` 58、`domain/canvas.py` 53、`milo_tools.py` 48 | S3 | 给这 10 个函数补返回类型；`milo_tools` 的 `dict[str, Any]` 若改为 `TypedDict` 可顺带让工具契约可检查 |

### 1.5 boundary-discipline / model-the-domain

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F22 | 后端领域状态只靠数据库 CHECK 约束兜底，Python 侧全是裸字符串比较：`app/domain/models.py:542-555` 定义 7 个 stage；业务判断散在 `app/domain/tickets.py:310,378,453`、`overview.py:35`、`watchdog.py:184`、`versions.py:1250`；API schema `TicketOut.stage: str`（`schemas_always_on.py:177`） | S2 | 用 `StrEnum`（`TicketStage`、`TERMINAL_STAGES`）集中定义，DB 约束与 Pydantic 从同一枚举取值；把重复的“是否终态”判断收敛为 `ticket.is_terminal()` / 状态转换函数 |
| F23 | `app/agent_runtime/milo_tools.py` 在 23 个函数内部各自 `from app.core.db import session_scope`、3 处 `from app.domain.events import append_event`，再把 domain 函数别名导入（如 `:417-421`）；跨层依赖藏在函数体里，模块边界看不清 | S3 | 与 F1 一起修：模块顶部导入；若为规避循环依赖，应把共享依赖下沉到独立模块，而不是每个函数重复懒导入 |
| F24 | `app/core/db.py:83-89` `get_db()` 与 `:92-103 session_scope()` 两条会话生命周期规则不一致：前者异常不 rollback，后者 rollback；导致 API 层必须逐 handler 补偿（见 F12） | S2 | 与 F12 同一修复：把事务清理收口到依赖边界，handler 不再关心 rollback |

### 1.6 statechart / model-the-domain

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F25 | 同一份“活跃 Ticket 阶段”定义 4 份且内容已经分叉：`app/domain/tickets.py:40`（不含 blocked）、`conversations.py:33-38`（不含）、`messages.py:46`（不含）、`app/domain/canvas.py:37`（**含 blocked**）。分叉会让“阻塞中的 Ticket 是否算活跃”在不同入口给出不同答案（如画布/会话查询与派发检查）。前端终态表也另写一份：`frontend/src/lib/console-helpers.ts:80` 对比 `app/domain/tickets.py:41` | S2 | 统一从 `tickets.py` 或新枚举模块导入；明确 `blocked` 归属并用一条 statechart/单测断言各查询口径 |
| F26 | `app/domain/tickets.py:64-99` `create_system_problem_card` 自己实现了“同 ticket 只留一张 pending 卡”的 upsert（查 pending → 更新 payload → otherwise 新建），这是隐式状态收敛；逻辑正确但和 `Card.state` 生命周期耦合，散在函数里 | S3 | 保留行为，给这张卡的状态迁移补一条单测（重复调用、已完成卡不受影响）；后续可归到卡片 upsert helper |
| F27 | `frontend/src/components/ChatPane.tsx:270-272` 用 3 个变量（`stopRequested`、`stopConfirmed`、`stoppedDraftVersionId`）加 `runtimeRunning` 推导停止流程，写点散在 `:573,762-763,820-831,850-851,1564`；组合出的状态有“请求中/已确认/失败重置/无运行可停”，类型上无法阻止 `stopConfirmed=true && stopRequested=false` 这类矛盾 | S3 | 用一个判别联合 `stopState: {kind:"idle"} \| {kind:"requesting"} \| {kind:"confirmed", draftVersionId: string \| null}` 替代布尔组合 |
| F28 | `docs/engineering/lifecycle-state-machines.md` 已画出状态机并声明“以代码与 CheckConstraint 为准”，但截图发现代码侧没有可执行的转换表（见 F22）；文档与代码之间没有验证手段（`principle-prove-it-works`） | S3 | 状态机图对应的关键不变量落成 `tests/` 里的域测试（非法转换抛错、终态不可逆），文档链接到测试 |

### 1.7 make-operations-idempotent

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F29 | `app/domain/idempotency.py:64-86` `find_replayed_response` 只按 `(owner, route, key)` 查行并返回首次响应，**不比较 `request_hash`**。同一 `Idempotency-Key` 配不同请求体会静默拿到旧响应（含旧状态码）。文档已承认：`docs/engineering/idempotency.md:36,147` 建议不一致返回 `409 idempotency_key_conflict`。`request_hash` 在 `:105,115` 有存但从不读 | S2 | 在 `:79-86` 命中行后比较 `existing.request_hash != idempotency.request_hash` → 抛 `AppError("idempotency_key_conflict", ..., status_code=409)`；同步 `docs/api/12` 与测试。改前确认现有测试：`tests/test_w7_quality_edges.py:236` 直接构造 `IdempotencyKey(request_hash=...)`，`tests/test_w3_security_webhooks_injection.py:232` 测的是 webhook 去重而非此表 |

### 1.8 test-behavior-not-implementation

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F30 | 测试直接 patch API 模块私有函数：`tests/s1_02_helpers.py:52-60` patch `app.api.messages._enqueue_process_inbox` 等 5 个 `_` 前缀函数；全仓同类 monkeypatch 30+ 处（如 `tests/test_w2_06_api.py:31` `_enqueue_run_eval`、`tests/test_w2_01_issue_flow.py:113` `_enqueue_process_inbox`、`:576` `_route_home_message`）。内部改名即大面积红，且测不到队列真正入参 | S2 | 把入队入口收口成一个可注入的 queue 对象/模块（由依赖或 fixture 提供），测试替换这一个 seam；断言队列调用记录的是队列收到的任务载荷（属外部副作用，是行为） |
| F31 | `tests/test_w3_security_sandbox_upload.py:156-206` 用字符串方式断言配置：`dockerfile.split("AS runtime", 1)[1]`、遍历 `lib/*.js` 正则找 `process.env.*`、断言 `"USER 10001:10001" in dockerfile`。Dockerfile 注释/多阶段重排会误红，也不会发现运行时真的读到新密钥 | S3 | 把允许的环境变量名导出成测试可 import 的常量（同时用于运行时读取校验），或起容器跑一次 `env` 校验 |
| F32 | `tests/agent_runtime/test_prompts_starter.py:185-238` 断言提示词的整句中文/英文（如 `"不要向用户提问等待回答"`、`"State the assumption you adopted"`）；措辞一改就红，语义不变也会失败 | S3 | 把提示词里真正要保证的规则抽成常量或小函数再断言其包含；纯文案句子只做冒烟检查（非空、长度、关键变量未被截断） |

### 1.9 technical-writing

| ID | 发现（file:line + 证据） | 严重度 | 建议修复 |
|---|---|---|---|
| F33 | `builder_sandbox/README.md:57-68` 的“API 摘要”重复 `docs/api/11-internal-sandbox.md:137-150` 的错误落点表（错误码、状态码、body 形状、verify_failed 计数），两处需同步；`docs/README.md` 明确约定“接口契约以 `docs/api/` 为唯一事实来源，不手写第二份” | S3 | README 只保留端点列表 + 指向 `docs/api/11` 的链接；删约 10 行重复描述 |

## 2. Top 10 便宜修复（cheap wins）

| # | 改哪里 | 预计减少行数 | 风险 | 是否需要测试 |
|---|---|---|---|---|
| 1 | `app/agent_runtime/milo_tools.py`：`_context_session` 改抛错 + 装饰器统一错误处理；懒导入上移（F1/F2/F23） | 120–180 行，去 23 个 type ignore | 中：24 个工具返回值契约要逐一对齐 | 需要：`tests/test_w6_4_milo_tools.py`、`tests/agent_runtime/` 相关用例 |
| 2 | `app/domain/versions.py:419,1155,1412` 与 `memory.py:121` 复用 `publishing.py:312` 的 `project.updated` helper（F4） | 55–65 行 | 低：payload 字段逐项相同（diff 后确认） | 需要：`tests/test_versions_s1_09.py` 等 9 个引用 `project.updated` 的测试文件抽跑 |
| 3 | `app/core/db.py:83-89` `get_db` 异常 rollback，删除 6 个 API 文件 26 处 `except AppError: rollback; raise`（F12/F24） | 78 行 | 中：影响全部 147 个 handler；只多一次无害 rollback | 需要：`canvas/assets/eval/publish/versions/apps` 对应 API 测试 |
| 4 | `ACTIVE_TICKET_STAGES` 4 处合并到 `tickets.py` 单一来源，明确 `blocked` 归属（F25） | 10–12 行 | 中：`canvas.py` 当前包含 blocked，合并需确认语义（改后行为变化或统一为不含再单独加） | 需要：`tests/test_w2_02_canvas.py`、会话/消息相关域测试 |
| 5 | 把 30 个文件首行 `# ruff: noqa: RUF001` 收进 `pyproject.toml` per-file-ignores（F10） | 30 行 | 低：仅 lint 配置 | 需要：`ruff check app` 静态验证即可 |
| 6 | 合并前端状态色/优先级标签映射（`ProjectBadges.tsx`/`OverviewTab.tsx`/`format.ts`）（F6） | 约 35 行 | 低：纯展示映射 | 需要：`project`/`overview` 相关 vitest |
| 7 | 删除 10 个未用导出（F9） | 70–90 行 | 低：rg 全仓命中=1 已确认；注意保留测试对 `contract.ts` 其余函数的调用 | 需要：`tsc -b` + `vitest run`（前端）、`ruff check` + 相关测试（后端） |
| 8 | 响应模型枚举类型化：`IssueOut`/`ProjectOut`/`TicketOut` 用 Literal/StrEnum；同步修 `types.ts` 缺 `conversation_id`、可选性与 `owner_name/owner` 幻影字段（F16/F18/F11） | 净删约 15 行，主要是防漂移 | 中：OpenAPI 输出会变（enum + 新字段），可能影响快照/文档 | 需要：`tests/contract/test_openapi.py`、前端 `typecheck`、`vitest` |
| 9 | 卡片 payload 在入口按 kind 解析一次，替换 9 处 `payload as X` 与别名猜测（F3/F19） | 约 20–40 行（取决于保留哪些兼容字段） | 中：渲染分支最多，需覆盖每类卡片 | 需要：`frontend/src/test/cards.test.tsx`、`chat.test.tsx` |
| 10 | `app/domain/idempotency.py:64-86` 命中时比较 `request_hash`，不一致返回 409（F29） | 约 6 行（+1 条测试） | 中：改变重放语义，需同步 API 文档 | 需要：新增测试（同 key 同 body 重放、同 key 异 body 409）并回归 `test_w7_quality_edges.py` |

## 3. blast-radius 与已排除项

- **改动波及面（静态证据，未运行代码）**：`project.updated` 被 9 个测试文件引用（`rg -l project.updated tests`）；删除未用导出已通过全仓 `rg` 命中数=1 确认（`contract.ts` 的 4 个函数名、`memoryFileLabel`、`getSkillCatalogItem` 与 4 个 Python 函数），但这只到 blast-radius 的第 2 级“指到行”，合并前仍需 `tsc` 与测试实跑（第 4 级）。
- **`get_db` 加 rollback**：所有 handler 都经此依赖；目前只在 `except AppError` 时 rollback，其他异常由会话关闭丢弃。加全局 rollback 是根因修复，但需确认 `get_db` 的会话在测试中的复用/注入方式（测试直接覆盖 `app.api.deps.get_db` 时也生效）。
- **`request_hash` 比对**：`tests/test_w3_security_webhooks_injection.py:232` 明确测试“同 key 不同 body 被去重”，那是 webhook `inbox_events.dedupe_key` 路径，不经过 `idempotency_keys`；修改前仍需读这两个入口确认没共用 `find_replayed_response`。
- **已排除（cleared）**：
  - `TODO/FIXME/HACK/XXX`、注释掉的代码：0。
  - 前端显式 `any` 类型、`@ts-ignore`、`@ts-expect-error`：0（`any` 仅出现在注释英文单词里）；`tsconfig.app.json` 开启 `strict`、`noUnusedLocals`、`noUnusedParameters`。
  - 裸 `except:`（无类型）：0。
  - 标点/文案重复：用脚本比对 `skills/**/*.md` 与 `docs/demo-script.md`、`docs/README.md` 中长度 ≥30 的非表格整行，无跨文件重复。
  - `# ruff: noqa` 除 RUF001 外仅 2 处，均带原因；`app/api/*.py` 已有全局 `register_exception_handlers`（`app/main.py:105`），错误信封实现集中。
  - `create_system_problem_card` 的 upsert 与 `session_scope` 的 rollback 是正面样例（幂等/边界纪律），未列为问题。

## 4. 读过的 skill 列表

- 文本/清扫：`unslop`、`correct`、`no-comments`、`technical-writing`
- 类型：`typescript-best-practices`、`principle-type-system-discipline`
- 结构/边界/状态：`statechart`、`principle-boundary-discipline`、`principle-model-the-domain`、`principle-fix-root-causes`、`principle-subtract-before-you-add`、`principle-encode-lessons-in-structure`、`principle-laziness-protocol`
- 运维/验证：`blast-radius`、`principle-make-operations-idempotent`、`principle-test-behavior-not-implementation`、`principle-prove-it-works`、`principle-never-block-on-the-human`

## 5. 扫描命令与未验证项

- 扫描方法：`rg`（模式计数、multiline 匹配、P 正则）、AST 脚本（统计缺返回注解的 Python 函数）、脚本比对 markdown 重复行；范围 `app/**`、`frontend/src/**`、`builder_sandbox/{lib,scripts}/**`、`tests/**`、`skills/**`、`docs/{README.md,demo-script.md,api/11-internal-sandbox.md,engineering/idempotency.md,engineering/lifecycle-state-machines.md}`。
- `[未验证]`：本任务只读，未运行任何测试、构建、lint；行号与计数基于当前 worktree 的静态文本，修复前应以最新代码重跑对应命令确认。
- `[未验证]`：F18 的 `VersionSummary` 漂移是字段集对比结论；运行时是否实际依赖缺失的 `conversation_id` 未查调用点（前端 `rg conversation_id` 未见在 `VersionSummary` 上直接使用，故按契约不一致而非线上 bug 处理）。
- 扫描范围外的 `docs/implementation/`、`formal/`、`prototype/`、`spikes/` 未纳入本次计数。
