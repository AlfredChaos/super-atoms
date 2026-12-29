# W10-5：历史坑回归测试 + 非量化教训 + 隐含前提审计

> **日期**：2026-12-29 · **issue**：#100（W10-5） · **基线**：`main@f69bf9f`，worktree 分支 `w10-assumptions`  
> **范围**：只新增测试（`tests/regressions/test_w10_*.py`）与文档；不改 `app/**`、`frontend/src/**`、`alembic/**` 产品代码；不 push/不合并。  
> **配套**：[`docs/engineering/lessons-and-pitfalls.md`](../../engineering/lessons-and-pitfalls.md)（非量化教训 + 坑→测试映射）、[`docs/engineering/hidden-assumptions.md`](../../engineering/hidden-assumptions.md)（隐含前提审计）。

## 0. 结论先行

- **历史坑清单**：从 `docs/retrospective.md`、`gate-s0/s1/w2.md`、`evidence/w7/live-e2e/findings.md`、`docs/engineering/quality.md`、`docs/engineering/docs-audit.md`、`git log` 与代码/测试交叉核对，共整理 **36 条**（B-01..B-36）。其中 **27 条**有确定性测试固定（18 条既有覆盖 + 9 条本次补充口径）、5 条为已知缺口（含 3 条 strict xfail 探针）、3 条为已知风险、1 条为 CI flaky 记录；本次共新增 **11 个常规回归测试**与 **3 个 strict xfail 缺口探针**。
- **新增测试暴露的当前真实 bug（未改产品代码，见 §3）**：3 个 P1 —— Milo `update_issue` 可绕过验收把 Issue 置 `done`；项目记忆 `notes` 未注入 Milo 提示词；`POST /api/issues/{id}/dispatch` 在活跃 Ticket 存在时重放幂等键返回 409 而不是首事件。
- **隐含前提审计**：`hidden-assumptions.md` 列出 **36 条**（HA-01..HA-36）：**已证明 18 条、已给反例 11 条、风险待定 7 条**。最关键的三类风险：多副本会破坏进程内限流/事件锁（HA-01/19/36）；无自动备份且演示 owner 公开可写（HA-06/08）；真实 LLM 仅 1 次样本，模型遵循度无法保证（HA-20/21）。
- **验证**：见 §5（`uv sync --frozen` / `ruff` / 全量 `pytest` / 前端 `pnpm test`）。

## 1. 任务 A：历史坑清单（B-01..B-36）

> 列定义：`ID | 现象/根因 | 发生在哪轮 | 可量化? | 现有测试? | 本次动作 | 状态`。  
> “本次动作”：`核对` = 已有测试覆盖、只读核对；`新增` = W10 新增回归测试；`xfail` = W10 新增 strict xfail 缺口探针；`文档` = 写入 lessons/hidden-assumptions。  
> “状态”：`已覆盖` / `已覆盖+补充` / `已知缺口` / `已知风险`。

| ID | 现象/根因 | 发生在哪轮 | 可量化? | 现有测试? | 本次动作 | 状态 |
|---|---|---|---|---|---|---|
| B-01 | always-on 周期任务把 `{"created": N}` 展开进 `logging.extra`；`created` 是 `LogRecord` 保留属性 → `KeyError: Attempt to overwrite 'created'`，`schedule_scan_periodic`/`look_around_scan_periodic` 每次必失败（W2-S1） | W2 | 是 | `tests/test_w2_03_always_on_logging.py`（`created_count` + JSON 日志） | 核对 | 已覆盖 |
| B-02 | Webhook 管理写路由被 `/api/webhooks/` 前缀豁免 Origin：无 Origin 的 PATCH/DELETE/rotate-secret 返回 200（W2-S2） | W2 | 是 | `tests/test_w2_03_webhooks.py::test_webhook_management_writes_require_origin`；`tests/test_w3_security_webhooks_injection.py`；W10 `test_origin_exemption_is_only_inbound_post` | 核对 + 新增（trailing slash / query / rotate 后旧 secret） | 已覆盖+补充 |
| B-03 | 入站 webhook 先 `await request.body()` 全量缓冲再判断 64KB，超大请求可内存放大（W2-S3） | W2 | 是 | `tests/test_w2_03_webhooks.py::test_webhook_inbound_streams_body_and_rejects_oversize`；`tests/test_w3_security_webhooks_injection.py`；W10 `test_inbound_body_exact_64kb_boundary` | 核对 + 新增精确 64KB 边界 | 已覆盖+补充 |
| B-04 | 资产下载响应缺 `X-Content-Type-Options: nosniff`（W2-N3） | W2 | 是 | `tests/test_w2_02_assets.py:214-243`；`tests/test_s1_06_host.py:429` | 核对 | 已覆盖 |
| B-05 | `run.step` 步骤索引跨 run/round 冲突、草稿/终态步骤重叠（W4 D2，`7989766`） | W4 | 是 | `tests/test_projects_api.py::test_project_overview_run_steps_identity_across_nova_rounds_and_pip`；`tests/test_pipeline_s1_05.py:1280-1327`；前端 `run-activity.test.ts` | 核对 | 已覆盖 |
| B-06 | 自动命名复用 Milo 聊天 agent 缓存：缓存键未含 `output_schema`/JSON mode，命名请求被喂 `MiloDecision` schema（W7 P1-1，`5ecd179`） | W7 | 是 | `tests/agent_runtime/test_auto_naming_runtime.py::test_auto_name_after_milo_decision_run_does_not_reuse_milo_schema`；`tests/test_w5_auto_naming.py` | 核对 | 已覆盖 |
| B-07 | 沙箱页验证 `/sdk.js` 404；Pip 的 atomsdb 检测漏掉可选链/本地别名/解构 → 健康应用判失败（`db80abd`） | W7 | 是 | `builder_sandbox/scripts/run-tests.mjs::verify_serves_sdk_js_stub_without_writing_dist`（`npm test`）；`tests/test_pip_rules_s1_05.py::test_atomsdb_detection_accepts_optional_chain_alias_and_destructuring` | 核对 | 已覆盖 |
| B-08 | Pip LLM judge 返回非 JSON/检查条数不足时把健康构建判失败（W4 D1，`7989766`） | W4 | 是 | `tests/test_pip_rules_s1_05.py::test_combine_assessment_judge_fail_uncertain_and_invalid`（3 次重试后 degrade，不伪造 checks） | 核对 | 已覆盖 |
| B-09 | `build.error` 是对象时前端渲染崩溃（W5 #54，`d3bf655`） | W5 | 是 | `frontend/src/test/files-tab.test.tsx:67,87` | 核对 | 已覆盖 |
| B-10 | 预览 tab 需手动生成 preview-link、`preview_slug` 缺失时无法内嵌；未发布要能预览（W5 #55，`39ca029` + S1-06） | W5 / S1 | 是 | `tests/test_s1_06_preview_publish.py::test_preview_link_create_idempotent_rotate_disable_and_events`；`tests/test_s1_06_host.py:29,105`；`frontend/src/test/preview-publish.test.tsx` | 核对 | 已覆盖 |
| B-11 | 发布 slug 未校验保留字/非法值，首次发布后可被改 slug（ADR-0015） | S1 | 是 | `tests/test_projects_api.py:177-203`（PATCH 保留/锁定）；`tests/test_w7_quality_edges.py::test_unpublish_keeps_slug_lock_and_restore_preserves_published`；W10 `test_publish_validates_slugs_and_locks_after_first_publish` | 核对 + 新增 publish 路由校验/unpublish 后锁定 | 已覆盖+补充 |
| B-12 | restore 版本误改 `published_version_id`；并发同 key restore 建多版本 | S1 / W7 | 是 | `tests/test_versions_s1_09.py::test_restore_success_copies_data_updates_pointers_and_events`；`tests/test_w7_quality_edges.py::test_concurrent_restore_same_idempotency_key_creates_one_version` | 核对 | 已覆盖 |
| B-13 | `Idempotency-Key` 重放/24h 过期语义（同 key 返回首响应、过期覆盖旧行） | S1 / W2 | 是 | `tests/test_versions_s1_09.py::test_restore_idempotency_key_expires_after_24h`；`tests/test_conversations_api.py:1088`；W10 `test_idempotency_ttl_boundary_and_naive_timestamps`、`test_idempotency_key_validation_trims_and_bounds_length` | 核对 + 新增精确 TTL/naive/128 边界单测 | 已覆盖+补充 |
| B-14 | `Idempotency-Key` 不校验 `request_hash`：同 key 不同 body 静默返回旧响应；过期覆盖不返回 409（W9 发现 #4） | W9 | 是 | 现有测试**反断言**该行为：`tests/test_conversations_api.py`（同 key 异内容返回首响应）；无 409 测试 | 文档 + 已知缺口记录（不改产品；不新增反断言测试） | 已知缺口（P1） |
| B-15 | `POST /api/issues/{id}/dispatch` 幂等查找发生在前置条件之后：已有活跃 Ticket 时同 key 重放返回 409 `issue_has_active_ticket`（W9 发现 #7） | W9 | 是 | 独立场景有 `tests/test_w2_01_issues_api.py`（首次派发/活跃 Ticket 409）；**重放+活跃 Ticket 组合无测试** | xfail（`test_issue_dispatch_idempotent_replay_after_ticket_created`） | 已知缺口（P1） |
| B-16 | 队列上限 20 统计错误（含终态/取消消息）或并发入队 `queue_order` 重复 | S1 / W7 | 是 | `tests/test_conversations_api.py:687-725`；`tests/test_w7_quality_edges.py::test_enqueue_capacity_counts_only_active_user_messages`、`::test_concurrent_enqueue_without_key_assigns_unique_queue_orders` | 核对 | 已覆盖 |
| B-17 | STOP 取消语义：重复 stop 幂等、取消 pending 请求/卡片/排队消息、保留 draft 指针、不重复 resume | S1 / W2 | 是 | `tests/test_pipeline_s1_04.py::test_stop_cancel_ticket_is_idempotent_and_cancels_requests_cards_messages`、`::test_stop_without_active_run_is_safe`；`tests/test_conversations_api.py::test_stop_conversation_idempotency_and_state` | 核对 | 已覆盖 |
| B-18 | 演示共享 owner 开关破坏默认 per-device 隔离或缺 `features` 字段 | W7 | 是 | `tests/test_demo_shared_owner.py`（共享/默认隔离/custom token/configmap/并发 ensure_owner） | 核对 | 已覆盖 |
| B-19 | `message_chars` 32000 上限按字节而非字符计算（多字节语言会提前拒绝） | S1 / W7 | 是 | `tests/test_conversations_api.py::test_message_content_limit_is_32000`（仅 ASCII）；`tests/test_session_api.py:33`；W10 `test_message_limit_counts_characters_not_utf8_bytes`（CJK/emoji） | 核对 + 新增多字节字符边界 | 已覆盖+补充 |
| B-20 | watchdog run 超时默认 900s 误杀 18–20 分钟真实 Nova 运行（W4 #47） | W4 | 是 | `tests/test_w2_03_always_on.py::test_watchdog_run_timeout_default_1800_and_env_override`；`tests/test_config.py::test_k8s_configmap_sets_watchdog_run_timeout` | 核对 | 已覆盖 |
| B-21 | 秋季 DST 回拨日每日 01:30 计划被展开成两个 UTC 时刻、当天触发两次（W7 follow-up #2，`3e9b137`） | W7 | 是 | `tests/test_w7_quality_cron.py::test_cron_dst_fall_back_emits_one_local_wall_time`；`tests/test_w7_quality_edges.py::test_schedule_scan_dst_fall_back_triggers_once`；W10 `test_cron_next_run_is_independent_of_host_timezone`（宿主 `TZ` 无关） | 核对 + 新增宿主时区无关性 | 已覆盖+补充 |
| B-22 | Issue 依赖成环/自依赖未拒绝导致 DAG 死循环或投影崩溃 | W2 | 是 | `tests/test_w2_01_issues_api.py::test_issue_dependencies_cycle_and_dag_projection`（自依赖 + 三元环） | 核对 | 已覆盖 |
| B-23 | Milo `clarify` 仍创建 Ticket/Issue（应只提问、不建可跟踪工单） | W9 | 是 | `tests/test_w9_clarify_issue_lifecycle.py::test_clarify_creates_no_ticket_and_replies`、`::test_clarify_streaming_uses_default_reply_when_runtime_is_empty` | 核对 | 已覆盖 |
| B-24 | 失败/取消 Ticket 后 Issue 卡在 `in_progress` 而非回退 `todo` | W9 | 是 | `tests/test_w9_clarify_issue_lifecycle.py::test_issue_status_falls_back_to_todo_after_failed_ticket_and_patch_done`；`tests/test_w2_01_issue_flow.py:246-321` | 核对 | 已覆盖 |
| B-25 | Milo 暴露高风险/破坏性工具（发布、删除、Provider 密钥、文件执行等） | W6 | 是 | `tests/test_w6_4_milo_tools.py::test_milo_tool_whitelist_excludes_high_risk_and_destructive_capabilities` | 核对 | 已覆盖 |
| B-26 | 手动编辑嵌套文件时丢失目录树/兄弟文件（只按路径重建） | W8 | 是 | `tests/test_w8_manual_edit.py::test_manual_edit_api_creates_new_version`（仅断言 `file_count` 相等）；W10 `test_manual_edit_preserves_nested_directory_tree`（全部嵌套路径/内容/diff） | 核对 + 新增嵌套目录树回归 | 已覆盖+补充 |
| B-27 | 资产上传未按 MIME 白名单拒绝 SVG/HTML/JS，或未清除图片 EXIF | W2-F1 | 是 | `tests/test_w2_02_assets.py:292-308,339-359` | 核对 | 已覆盖 |
| B-28 | Webhook 精确边界（body=64KB 应接受，64KB+1 拒绝；时间戳 ±300s 接受，±301 拒绝）未被精确覆盖 | W3 / W10 | 是 | 旧测试只用 70000 字节与 -301 秒；W10 新增精确边界（冻结 `_now_utf` 时钟） | 新增（`test_inbound_body_exact_64kb_boundary`、`test_inbound_timestamp_window_exact_300s_boundary`） | 已覆盖+补充 |
| B-29 | 入站路径变体（trailing slash）或查询串绕过 Origin 精确豁免；轮换后旧 secret 未立即失效 | W2-S2 | 是 | 旧测试覆盖管理端点无 Origin 403；W10 新增 path 变体 + query + rotate 后旧 secret 验签失败 | 新增（`test_origin_exemption_is_only_inbound_post`） | 已覆盖+补充 |
| B-30 | Milo `update_issue` 可传 `status=done`，绕过“owner 明确验收才置 done”的规则（W9 发现 #3） | W9 | 是 | 无（现有 `test_w6_4_milo_tools.py` 未测试 done 禁令） | xfail（`test_milo_update_issue_cannot_mark_issue_done`） | 已知缺口（P1） |
| B-31 | 项目记忆 `notes` 写入成功但 `_build_milo_snapshot`/`_call_milo`/`_stream_milo_reply` 未读取/传参，`remember` 的事实模型看不到（W9 发现 #1） | W9 | 是 | 无（`prompts.py` 支持 `memory_notes`，但 worker 未传；`tests/agent_runtime/test_prompts_starter.py:137` 仅测提示词函数本身） | xfail（`test_milo_prompts_include_project_memory_notes`） | 已知缺口（P1） |
| B-32 | 入队非 transactional outbox：事务提交后 `_enqueue_*` 失败仅记 warning，事件可能停在 `received` 无自动重扫（W9 发现 #8） | W9 | 否（需故障注入/后台扫描，当前无机制可测） | 无 | 文档（lessons LP-07 / hidden HA 相关） | 已知风险 |
| B-33 | Scout 模板存在但 `run_ticket_attempt` 固定以 `nova` 启动，Scout/Pip 未作为独立 worker 路由（W9 发现 #6） | W9 | 否（产品口径/路由设计） | 无 | 文档（lessons LP-03 / retrospective） | 已知缺口（文档） |
| B-34 | `awaiting_review` 阶段枚举存在但主链从不进入（W9 发现 #10） | W9 | 否（预留字段） | 无 | 文档（lifecycle 文档/lessons） | 已知风险 |
| B-35 | 单进程限流/事件锁/SSE 槽位在多副本失效（`limits.md` §6/§7） | W7 | 部分（单进程可测，多副本未测） | `tests/test_platform_limits.py`（单进程）；多副本无 | 文档（hidden HA-01/19/36） | 已知风险 |
| B-36 | 时间戳边界测试不稳定（W8 CI attempt 1 失败、attempt 2 通过；W10 全量首跑再次命中）。根因：`test_w2_03_webhooks.py` 用真实时钟 `ts+301`，请求耗时 >1s 时未来时间戳差 ≤300 被正确接受 | W8 / W10 | 是 | 无专项；W10 以冻结时钟方式写边界测试（`test_inbound_timestamp_window_exact_300s_boundary`） | 文档 + 范式（lessons LP-15、P2-6） | 已记录（既有测试未改） |

> 未列入 B 表但已核对的历史项：默认项目缺 bot 节点（W2-S4，`tests/test_w2_02_canvas.py:148-267`）、内置技能为空/市场种子 404（W2-S5，`tests/test_w2_05_skills.py`）、`_runtime` 泄漏（S1-1，`tests/test_cards_requests_api.py`）、编辑 queued 消息同步 inbox（S1-5，`tests/test_pipeline_s1_04.py::test_edit_queued_message_updates_inbox_text_for_milo`）、重试失败重建卡（S1-6，`tests/test_pipeline_s1_04.py::test_retry_failure_rebuilds_pending_system_problem_card_and_success_clears_it`）、`build.error` JSON 保留（`tests/test_versions_s1_09.py::test_version_detail_build_error_json_preserved`）。

## 2. 任务 A：本次新增测试与逐文件映射

| 文件 | 用例数 | 覆盖的历史坑 | 关键断言（能抓住复发的点） |
|---|---|---|---|
| `tests/regressions/test_w10_webhooks.py` | 4 | B-02/B-03/B-28/B-29 | body 恰好 65536 接受 / 65537 拒绝；时间戳 `now±300` 接受 / `±301` 拒绝（monkeypatch `app.domain.webhooks._now_utf` 冻结时钟，避免 flaky）；无 Origin 的 `POST /api/webhooks/{id}/`（trailing slash）403、`?query` 仍 202、rotate 403、轮换后旧 secret 401；`sign_payload` 格式 = `sha256=HMAC(secret, ts + "." + body)` |
| `tests/regressions/test_w10_messages_idempotency.py` | 3 | B-13/B-19 | 32,000 个 CJK（96KB UTF-8）与 32,000 个 emoji（128KB）接受、+1 拒绝（抓“按字节算长度”回归）；`is_fresh` 恰好 24h 为过期、23h59m 为新鲜、naive 当 UTC、未来时间不误判；key 128 接受/129 `validation_error`/首尾空白 trim/空白视同无 key |
| `tests/regressions/test_w10_versions_publish.py` | 2 | B-11/B-26 | 编辑 `src/components/Header.tsx` 后新版本保留全部 6 个路径、所有兄弟/嵌套内容逐字节一致、diff 仅该路径且 additions=1/deletions=1；publish 路由拒绝 `www/api/pv-demo`（`slug_reserved`）与 `Bad_Slug/a/-leading`（`invalid_slug`）且指针不动；首次发布后改 slug 409 `slug_locked`，unpublish 后仍锁，原 slug 可重新发布 |
| `tests/regressions/test_w10_host_timezone.py` | 2 | B-21/HA-12/HA-17 | 改宿主 `TZ=America/New_York` 后 `Asia/Shanghai` 的下一条 UTC 触发点不变；naive `after` 仍按 UTC；NY 春季 DST 02:30 钳到 03:00 EDT（07:00Z）；二级子域 `a.b.<domain>` 返回 404 `app_not_found` 且不提供 `/api/session` |
| `tests/regressions/test_w10_known_gaps.py` | 3（strict xfail） | B-15/B-30/B-31 | 三个缺口探针，见 §3 |

**合计新增 14 个测试函数（11 个常规 + 3 个 strict xfail）**；常规用例均针对“该 bug 复发”写断言（不是 wiring 或恒真断言）。

## 3. 暴露的当前真实 bug / 缺口（P0/P1）

> 按要求：测试暴露的真实 bug **不改产品代码**，记录在此并在 commit message 指出。3 条均有 `@pytest.mark.xfail(strict=True)` 探针：修复后 XPASS 会让套件变红，提醒移除探针并转普通回归。

| 级别 | 发现 | 证据（复现测试） | 现状 / 影响 | 修复建议 |
|---|---|---|---|---|
| **P1-1** | Milo `update_issue` 工具允许 `status="done"`，没有“owner 明确验收才可 done”的守卫（retrospective §5.1 #3） | `tests/regressions/test_w10_known_gaps.py::test_milo_update_issue_cannot_mark_issue_done`（当前 `update_issue(...)["ok"] is True`，Issue 变 `done`） | 与提示词里的验收规则（“只有 owner 明确说验收通过才置 done”）不一致；模型可自行把 Issue 关闭，绕过人工验收闸门 | 在 `milo_tools.update_issue`（或 domain `patch_issue` 的工具调用路径）拒绝 `status=done`，返回 `validation_error` + 提示走 owner 验收；补正向测试 |
| **P1-2** | 项目记忆 `notes` 未注入 Milo 提示词：`build_milo_decision_prompt`/`build_milo_chat_prompt` 有 `memory_notes` 参数，但 `_build_milo_snapshot` 不读 `memory_files`，`_call_milo`/`_stream_milo_reply` 不传参（retrospective §5.1 #1） | `tests/regressions/test_w10_known_gaps.py::test_milo_prompts_include_project_memory_notes`（`memory_files` 有 1 行含 sentinel，但 `runtime.prompts` 均不含 sentinel） | `remember(fact)` 返回成功、记忆文件落库且事件可见，但模型永远看不到；功能“已实现”口径不成立 | 在 `_build_milo_snapshot` 读取 `notes`（有长度上限）并放入 snapshot；`_call_milo` 与 `_stream_milo_reply` 把 `memory_notes` 传入两个 prompt builder；补同理测试 |
| **P1-3** | `POST /api/issues/{id}/dispatch` 幂等重放在 Issue 已有活跃 Ticket 时返回 409，而非重放首次 202 事件（retrospective §5.1 #7） | `tests/regressions/test_w10_known_gaps.py::test_issue_dispatch_idempotent_replay_after_ticket_created`（首次 202，建 Ticket 后同 key 重试 → 409 `issue_has_active_ticket`） | 客户端超时重试同一请求会拿到错误，可能误以为派发失败并换 key 重复派发；违背 `idempotency.md` “同 key 返回同 `event_id`”的表述（文档同时注明前置条件顺序） | 在 `dispatch_issue` 里把 `dedupe_key` 查找提到活跃 Ticket/依赖/策略检查之前（仍需先校验归属/assignee 形状）；更新 `docs/engineering/idempotency.md` §1.1 |
| P2-1 | `Idempotency-Key` 不比较 `request_hash`（同 key 不同 body 静默重放首响应；过期覆盖不 409） | `app/domain/idempotency.py:59-81`；现有 `tests/test_conversations_api.py` 反断言旧行为；`docs/engineering/idempotency.md` §6 | 客户端误用 key 会静默拿到旧响应；不影响服务端重复副作用（仍只执行一次） | 按 retrospective P0 建议增加 `request_hash` 比对与 `409 idempotency_key_conflict`，同步改测试与 API 文档（本轮范围不允许改产品代码） |
| P2-2 | 调度默认时区两端不一致：API `timezone` 默认 `UTC`，前端表单默认 `Asia/Shanghai` | `app/api/schemas_always_on.py:34,49`、`frontend/src/components/config/ScheduleForm.tsx:19` | API 直接调用方不传 timezone 会得到 UTC 计划（比预期少/多 8 小时） | 文档显式写明两端默认；或统一默认值（需评估已有调用方） |
| P2-3 | Webhook secret 未设 `WEBHOOK_SECRET_KEY` 时由 `DATABASE_URL` 派生 | `app/domain/webhooks.py:50-60` | 换库/改连接串/跨环境会导致既有 webhook secret 静默变化、全部 401 | 生产/演示固定 `WEBHOOK_SECRET_KEY` Secret；并在部署文档列为必配 |
| P2-4 | 生产代码 5 处 `assert` 作为不变量；`python -O` 会移除 | `docs/engineering/quality.md` §2（bandit B101）；`app/domain/pip.py:412` 等 | 当前 Dockerfile/命令无 `-O`，但开启优化后会静默失去检查 | 改为显式 `if not ...: raise`（沿用 quality.md 建议） |
| P2-5 | 本地 macOS 直接跑 sandbox 时大小写不敏感 FS 与 Linux 容器行为不同 | `builder_sandbox/lib/builder.js:227`、`app/domain/versions.py::_is_safe_file_path` | 同版本内 `src/App.tsx` 与 `src/app.tsx` 合法但本地构建可能互相覆盖 | 构建前检测大小写折叠冲突，或在文档声明本地构建需容器/lowercase 规范 |
| P2-6 | **既有测试 flaky**：`tests/test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted` 用真实时钟 `ts=int(time.time())` 加 `ts±301` 断言 401；若 `future_ts` 请求到达时已过 >1s，则 `now-(ts+301) <= 300`，未来时间戳被**正确**接受为 202，测试偶发失败 | `tests/test_w2_03_webhooks.py:164,185`；`docs/engineering/quality.md` §2 已记录 W7 一次相同现象（“期望 401 实际 202，隔离重跑通过”） | 本次全量首跑命中一次（`assert 202 == 401`，见 §5）；单独重跑通过；是测试时钟写法问题，不是产品 bug | 用冻结时钟（monkeypatch `app.domain.webhooks._now_utf`，参考 W10 `test_inbound_timestamp_window_exact_300s_boundary`）或给 `receive_webhook` 注入 `now` 重写该断言（本轮只允许新增测试文件，未改既有测试） |

## 4. 任务 B：隐含前提审计摘要

完整 36 条（含代码/部署位置、状态与证据、影响）在 [`docs/engineering/hidden-assumptions.md`](../../engineering/hidden-assumptions.md)。分布：

| 状态 | 条数 | 条目 |
|---|---|---|
| 已证明 | 18 | HA-02、04、05、08、09、10、12、13、14、15、17、18、20、23、26、27、29、30 |
| 已给反例 | 11 | HA-06、11、16、21、22、24、25、28、33、34、36 |
| 风险待定 | 7 | HA-01、03、07、19、31、32、35 |

**最需要负责人知道的 5 条**：
1. **HA-01（风险待定）** web=1/worker=1 是进程内限流、事件锁、SSE 槽位、run 并发信号量成立的前提；多副本会 N× 限流并绕过 run 准入。
2. **HA-06（已给反例）** 没有自动备份、`local-path` 无快照，演示 owner 公开可写——误删/节点故障可能不可恢复。
3. **HA-11（已给反例）** atomsdb 的 `client_id` 只是 localStorage 里的分区键，不是鉴权；同应用访客可互改数据。
4. **HA-21（已给反例）** 模型不会保证遵循提示/结构化输出：T0 曾发现 Agno `output_schema` 静默降级、W7 曾因 schema 缓存错配导致命名失败；真实 LLM 主链仅 1 次样本。
5. **HA-25 / HA-24（已给反例）** `Idempotency-Key` 不校验请求指纹；`queueing_lock` 不是业务幂等——两者都不能当作 exactly-once 保证。

## 5. 验证记录

- `uv sync --frozen`：通过（exit 0）。
- `uv run ruff check .`：`All checks passed!`（含 `tests/regressions/*.py`）。
- `uv run pytest -q`（全量）：**610 passed, 1 skipped, 3 xfailed in 217.48s**（第二次运行，exit 0）。
  - 说明：第一次全量运行是 `609 passed, 1 failed, 1 skipped, 3 xfailed in 280.71s`，唯一失败是既有 flaky 用例 `tests/test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted`（`assert 202 == 401`）；单测重跑 `1 passed`，原因与修复建议见 §3 P2-6（真实时钟 `ts+301` 在请求耗时 >1s 时合法落入 ±300 窗口）与 `docs/engineering/quality.md` §2 的 W7 同现象记录。不是本次新增测试或产品代码回归。
- 新增测试专项：`uv run pytest -q tests/regressions`：**11 passed, 3 xfailed in 4.79s**（14 个新增测试函数中 11 个常规全过；3 个 strict xfail 是 §3 的 P1 缺口探针）。
- 前端：`cd frontend && pnpm install --frozen-lockfile`（exit 0）→ `pnpm test`：**42 test files / 321 tests passed**（exit 0）。
- 说明：`tests/regressions/test_w10_known_gaps.py` 的 3 个 strict xfail 在 pytest 汇总中显示为 `xfailed`（非 failure）；用 `--runxfail` 验证过它们都因目标断言失败（准确对应 §3 的 3 个 P1），不是因为 setup 错误。

## 6. 未解决 / 范围外

- 3 个 P1 缺口未修（任务约束不改 `app/**`）；已用 strict xfail 固定，并在 commit message 指出。
- 多副本、备份恢复演练、真实 LLM 多次稳定性、真实浏览器 OAuth 同意往返、真实 AIGC/GitHub 技能安装均不在本次范围（详见 retrospective §5 与 hidden-assumptions）。
- 沙箱 `npm test` 未在本次重跑（未改 `builder_sandbox/**`）；相关坑已有 `builder_sandbox/scripts/run-tests.mjs` 用例。
