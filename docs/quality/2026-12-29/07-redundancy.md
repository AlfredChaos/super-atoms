# W10-7 冗余削减报告：死代码 / 重复 / 未用导出

- 日期：2026-12-29
- 分支：`w10-redundancy`，基线 `main@c506df0`（本地 main；任务说明里的 `f69bf9f` 已被后续合并推进）
- 对应 issue：#102
- 约束：行为不变；未改 `docs/**`（仅新增本报告）、未改 `deploy/k8s`、CI、alembic。

## 1. 结果总览

| 指标 | 改动前 | 改动后 | 变化 |
|---|---:|---:|---:|
| `app/ frontend/src builder_sandbox scripts tests` 代码/配置行数（wc，排除 node_modules/dist） | 167,046 | 163,658 | **-3,388** |
| 其中 Python（`app/ scripts/ tests/`） | 96,166 | 95,569 | -597 |
| 其中 `frontend/src/**` | 51,193 | 48,403 | -2,790 |
| 其中 `builder_sandbox/**` | 7,847 | 7,846 | -1 |
| `git diff --numstat HEAD` 合计 | — | — | 88 文件，+235 / -3,921，**净 -3,686** |
| 删除文件 | — | 18 个 | 全部为 `frontend/src` 无引用模块 |
| 未用 npm 依赖 | 6 个 | 0 | `frontend/package.json` + `pnpm-lock.yaml` -292 行 |

按目录拆分（`git diff --numstat HEAD`）：

| 区域 | 文件数 | 新增 | 删除 | 净变化 |
|---|---:|---:|---:|---:|
| `app/**.py` | 55 | 232 | 829 | -597 |
| `frontend/src/**` | 29 | 2 | 2,792 | -2,790 |
| `frontend/package.json` | 1 | 0 | 6 | -6 |
| `frontend/pnpm-lock.yaml` | 1 | 0 | 292 | -292 |
| `builder_sandbox` | 1 | 0 | 1 | -1 |
| `tests` | 1 | 1 | 1 | 0 |

## 2. 已移除 / 已合并项

### 2.1 后端死代码（单文件、全仓零引用）

逐个用全仓标识符计数 + 检查是否被路由装饰器 / `getattr` / 测试 monkeypatch 引用后删除；所有 FastAPI 路由、Pydantic 请求/响应契约字段均保留。

- `app/agent_runtime/`：`skills._skills_base_class`、`recording.MemoryLlmCallRecorder`、`events.summarize_tool_for_audit`、`dispatch.resolve_effective_model`、`dispatch.resume`、`tools.ASSET_TOOL_NAMES` / `WHITELIST_TO_FUNCTION`、`runtime._is_uuid_text`、`runtime._placeholder_unused` 及因此不再需要的 `ALLOWED_RUNTIME_TOOLS` 导入、`errors.SkillExecutionDisabledError`、`models.ResolvedProvider.public_dict`、`types.RunResult.public_events`、`runtime.AgentRuntime.request_cancel` / `clear_cancel`、`runtime._maybe_await`（`mcp.py` 的同名 helper 保留为唯一一份）、未使用的模块 logger。
- `app/eval/`：`runner.validate_sample_ids`、`suites.dataset_counts`、`suites.suite_ids`。
- `app/domain/`：`models.ALL_MODELS`、`skills._sha256_text` / `CATALOG_ID_PREFIX` / `_SECRET_PARAM_KEYS`（`agents.py`/`providers.py` 仍有使用，保留）、`assets.EXT_MIME`、`token_usage.GLOBAL_SUBJECT`、`inbox.INFERRED_SOURCES` / 重复的 `ensure_policy`、`requests.REQUEST_KINDS`、`canvas.DEFAULT_VIEWPORT`、`console.REQUEST_CARD_KINDS`（与 `cards.REQUEST_CARD_KINDS` 重复且 console 未用）、`builds.build_summary`、`locks.lock_run_admission` / `run_admission_lock_key` / `_NAMESPACE_RUN_ADMISSION`、`templates.template_for`、`versions.update_version_files`。
- `app/api/`：`schemas_eval.EvalRunReportOut`（无路由返回该 schema）、`schemas_connectors.ToolGrantInput`（未挂到任何请求模型）、`app_host.load_app_dist`（已被 `load_app_dist_entry` 缓存路径替代）。
- `app/worker/`：`app.reset_worker_app`、`common.py` 未使用的模块 logger。
- `builder_sandbox/scripts/run-tests.mjs`：未使用的 `ERROR_KEYS` 常量（实际只用 `ERROR_KEYS_WITH_DETAILS`）。

安全性依据：全仓无运行时/动态字符串/模板/importlib 引用；路由函数与响应模型未动；`tests` 全量运行验证。

### 2.2 后端重复 helper 合并

| 重复项 | 原位置 | 合并到 |
|---|---|---|
| UUID 解析（14 份局部实现） | `api/deps.py`、`agent_runtime/{milo_tools,recording,runtime}.py`、`domain/{agents,connectors,issues,publishing,token_usage}.py`、`worker/{asset_jobs,attempt,inbox_processor,naming,version_pipeline}.py` | `app/domain/ids.py::parse_uuid`（统一支持 `UUID` 直通、首尾空白、`AttributeError`；`hitl._parse_uuid` 因失败要抛 `RequestResolutionError` 保留） |
| UTC 时间归一化（6 份） | `domain/console/outbox/schedules/watchdog/token_usage._normalize_utc`、`domain/webhooks._now_utf` | `app/domain/serialize.py::normalize_utc`；回归测试 `tests/regressions/test_w10_webhooks.py` 的 monkeypatch 目标由 `_now_utf` 改为 `normalize_utc` |
| 列表 offset cursor 编解码（4 份） | `api/{issues,skills,projects,conversations}.py` | `app/domain/pagination.py::encode_offset` / `decode_offset`（复用已有 `encode_cursor`/`decode_cursor`，保持 422 `Invalid cursor` 与 offset<0 语义） |
| 默认 Policy 读取（2 份重复） | `domain/issues._ensure_policy`、`domain/inbox.ensure_policy` | `app/domain/workspace.py::ensure_policy`（`domain/policy.ensure_policy` 因带 `FOR UPDATE` 锁语义不同，保留） |
| 项目归属查询（2 份） | `api/deps.get_project_or_404`、`domain/eval.get_project_for_owner` | `app/domain/workspace.py::get_project_for_owner`；`deps.get_project_or_404` 保留 API 名称并委托 |
| `is_fresh`（2 份） | `domain/idempotency.is_fresh`、`domain/messages._is_fresh` | 统一用 `app/domain/idempotency.py::is_fresh` |
| `_job_id`（2 份） | `worker/tasks.py`、`worker/always_on.py` | `app/worker/common.py::context_job_id` |
| 画布 group 校验（2 份） | `domain/canvas._validate_group`、`domain/assets._validate_group_id` | `app/domain/canvas.py::validate_canvas_group` |

### 2.3 前端未用模块（18 个文件，约 2,600 行）

用 import 图从 `src/main.tsx` 做可达性分析，并核对 `src/test/**`、`mock/` 无引用后删除：

- `components/ai-elements/`：`chat-thread.tsx`、`confirmation.tsx`、`message.tsx`、`prompt-input.tsx`、`tool.tsx`（仅保留在用的 `file-tree.tsx`）
- `components/ui/`：`attachment.tsx`、`bubble.tsx`、`code-block.tsx`、`dropdown-menu.tsx`、`input-group.tsx`、`item.tsx`、`message-scroller.tsx`、`message.tsx`、`questionnaire.tsx`、`separator.tsx`、`trace.tsx`
- `hooks/use-highlighted-code.ts`、`lib/highlighter.tsx`

注：`lib/utils.ts`（`export { cn } from "cn"`）虽然运行时代码无引用，但 `components.json` 的 `aliases.utils` 指向 `@/lib/utils`，为避免破坏 shadcn CLI 约定保留。

### 2.4 前端未用导出（29 个）

在剔除模组后再次做「定义外引用数 = 0」扫描，删除：

- `lib/console-helpers.ts`：`DECISION_MODE_LABELS`、`DECISION_OUTCOME_TEXT`、`DECISION_CORRECTION_OPTIONS`、`MEMORY_FILE_NAMES`、`memoryFileLabel`
- `lib/eval-helpers.ts`：`suiteTabIdForKind`、`feedbackContextLabel`
- `lib/contract.ts`：`getConversation`、`getConversationTeam`、`getCard`、`deletePreviewLink`；以及级联失效的 `addIssueDependency`、`removeIssueDependency`、`dispatchIssue`
- `lib/queries.ts`：`useAddIssueDependency`、`useRemoveIssueDependency`、`useDispatchIssue`
- `lib/event-bridge.ts`：`resyncProjectSnapshots`
- `lib/types.ts`：`ErrorBody`、`SuggestionChipsPayload`、`DecisionPayload`、`IssueChecklistItem`、`SkillCatalogDetail`
- `lib/run-activity.ts`：`isActiveStepStatus`
- `lib/issue-board.ts`：`TICKET_STAGE_LABELS`
- `lib/config-api.ts`：`getSkillCatalogItem`
- `lib/query-keys.ts`：`cardsPrefix`、`messagesPrefix`
- `test/config-fixtures.ts`：`CONFIG_SESSION`

同时清掉因此不再使用的 import，保持 `tsc -b` 严格无未用变量。

### 2.5 前端未用依赖

删除 `frontend/package.json` 中已无源码/样式/配置引用的 6 个依赖，并用离线 pnpm 同步 lockfile：

`@dagrejs/dagre`、`@hookform/resolvers`、`@shadcn/react`（其 `message-scroller`/`questionnaire` 仅被已删除模块使用）、`codemirror`（实际只用 `@codemirror/*` 与 `@uiw/react-codemirror`）、`react-hook-form`、`shiki`（仅 `lib/highlighter.tsx` 使用）。

`@fontsource-*`、`tw-animate-css`、`shadcn` 被 `src/index.css` 引用，保留。

## 3. 验证结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端 lint | `uv run ruff check .` | 通过（All checks passed） |
| 后端测试 | `uv run pytest -q` | **632 passed, 1 skipped, 2 failed**（见下，均为基线既有失败） |
| 前端类型检查 | `cd frontend && pnpm typecheck` | 通过 |
| 前端单测 | `cd frontend && pnpm test` | 43 文件 / **331 项全过** |
| 前端构建 | `cd frontend && pnpm build` | 通过（vite 产物生成成功） |
| 沙箱测试 | `cd builder_sandbox && npm test` | **76 passed, 0 failed**（worktree 无 node_modules/.cache，临时软链主仓缓存后运行，已清理软链） |

后端 2 项失败与本次改动无关，属基线已有问题（未修改 `deploy/k8s`、`builder_sandbox/lib`）：

- `tests/test_w3_security_sandbox_upload.py::test_sandbox_has_no_db_secrets_or_egress_in_manifests`：`deploy/k8s/sandbox.yaml` 已有 `volumes` 字段，测试仍断言不存在。
- `tests/test_w3_security_sandbox_upload.py::test_sandbox_runtime_image_and_source_have_no_secret_env`：`builder_sandbox/lib` 已读取 `SANDBOX_MAX_CONCURRENCY`，测试 env 白名单未同步。

## 4. 候选但未做（风险 / 需人判断）

1. **API enqueue 包装函数重复**：`_enqueue_process_inbox` 在 `issues/home/messages/webhooks/schedules` 各有一份，`_enqueue_cancel_ticket` 在 `console/messages` 各一份，其余 `_enqueue_*` 亦为薄包装。**未合并**：40+ 测试用 `monkeypatch.setattr("app.api.<mod>._enqueue_*", ...)` 绑定模块局部名，合并需同步改大量测试；行为无风险后再做。
2. **前端重复类型**：`types.ts` 与 `workspace-types.ts` 各定义 `Asset` / `AssetKind` / `AssetStatus`（字段不完全一致）；`contract.ts` 与 `config-api.ts` 各定义 `getProjectAgents`（返回 `AgentSummary[]` vs `AgentListResponse`），`queries.ts` 与 `config-queries.ts` 各定义 `useProjectAgents`。字段/缓存语义有差异，未合并。
3. **`asRecord` 3 份**：`sse-store.ts` 与 `event-bridge.ts` 实现相同（`object -> {}` 兜底），`run-activity.ts` 返回 `null` 且排除数组；可抽公共 helper，改动面小但收益低，未做。
4. **仅测试/文档使用的导出**：前端 `components/cards/registry.ts::unregisterCard` / `listRegisteredCardKinds`（`cards.test.tsx` + README）、`lib/issue-forms.ts::issueToFormState` / `validateIssuePatchForm`（`issue-forms.test.ts`）；后端 `app_host.clear_app_asset_cache`（`docs/engineering/performance-round2.md` 提及）——保留。
5. **后端 `_SECRET_PARAM_KEYS` 2 份**：`domain/agents.py` 与 `domain/providers.py` 字面量相同，可提取到共享模块；两处语义独立，未动。
6. **测试辅助重复**：`tests/` 中 `_out`、`_bootstrap`、`_rows`、`_scalar`、`_create_conversation`、`make_png`、`bootstrap_owner_cookie` 等存在跨文件重复，合并会触碰大量测试文件，未做。
7. **文档口径更新（需 W10-10 或后续处理）**：`docs/engineering/idempotency.md`、`limits.md`、`lessons-and-pitfalls.md`、`super-agent-architecture.md` 仍提到已删除的 `lock_run_admission` / `_now_utf`；`docs/engineering/performance-round2.md` 历史基线部分提到 `load_app_dist`。本次按约束未改 `docs/**`。
8. **`sse-store.ts::applySnapshot`** 仅被 `sse-store.test.ts` 调用；删掉会丢失对应覆盖，保留。
9. **`@testing-library/user-event`** 当前源码/测试无引用，属测试工具依赖，保守保留。
10. **`frontend/mock/server.mjs::projectAgents`** 为未使用函数（既有 oxlint warning），不在本次范围（`frontend/src` 外），保留。
11. **`domain/policy.ensure_policy` 与 `workspace.ensure_policy`** 同名但前者带行锁（`FOR UPDATE` + `populate_existing`），语义不同，保留两份。
