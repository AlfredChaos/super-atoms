# 教训与坑（Lessons & Pitfalls）

> **日期**：2026-12-29（W10-5，#100） · **基线**：`main@f69bf9f`（9 轮迭代 S0→W9 后）  
> **用途**：把 9 轮迭代中“能量化的 bug → 自动化回归测试”之外的**流程/设计类教训**沉淀下来，供下次开发与评审逐项自查。  
> **配套**：[`docs/quality/2026-12-29/05-assumptions.md`](../quality/2026-12-29/05-assumptions.md)（历史坑清单 + 测试映射 + 当前缺口）、[`hidden-assumptions.md`](hidden-assumptions.md)（隐含前提审计）、[`quality.md`](quality.md)（W7 静态分析/TLA+ 记录）、[`../retrospective.md`](../retrospective.md)（复盘 §5.1 事实发现）。

## 0. 怎么用这份文档

- 每条教训固定三段：**现象**（发生过什么）、**根因**（为什么会发生）、**检查项**（下次开发/评审时怎么防）。
- 可量化的坑不在这里重复展开，统一列在 §2 的“坑 → 回归测试”映射表；新测试在 `tests/regressions/test_w10_*.py`。
- 评审时优先看三类：**安全豁免/边界**（LP-04）、**幂等与一致性口径**（LP-05/06/07）、**文档与真实 LLM 口径**（LP-01/02/03）。

---

## 1. 教训清单（非量化/流程类）

### LP-01 文档先行、实现后补，导致文档与代码漂移

- **现象**：W7 文档一致性核对修了 12 处；W9 读代码又发现 3 处口径差异（`clarify` 状态、Composio 合入状态、Scout 模板未接 run）；ADR 决策原文里的历史数值（16,000 字符、8 位预览 slug、50 文件）与实现（32,000、16 位、100 文件）不一致。
- **根因**：接口/常量先在文档或计划里冻结，代码随后演进；没有“改代码的同 PR 改文档”的强制动作。
- **检查项**：
  1. 改 API 字段、错误码、限额常量、环境变量时，同 PR 更新 `docs/api/**` 与 `docs/engineering/**`（以代码为准）。
  2. 对外写“已实现”前 grep 调用点与测试；设计稿/计划单独标 `未实现/预留`（如 `awaiting_review`、`rate_limited` 保留码、Scout 模板）。
  3. 历史 ADR 不重写决策，只追加“实现状态补充”。

### LP-02 mock / 非 LLM 路径全绿不等于真实主链可用

- **现象**：W3 的 GATE-FINAL 在 mock/seed 路径全绿；W4 第一次真实 LLM 跑主链才暴露活动卡状态、刷新恢复、超时（watchdog 900s 杀 18–20 分钟真实 Nova）、Pip 非 JSON 失败等问题。
- **根因**：mock 运行时永远立即返回结构化输出，不会出现长耗时、局部 JSON、schema 漂移与工具循环；时间/时序问题只在真实模型下出现。
- **检查项**：
  1. 涉及 Milo/Nova/Pip/自动命名/工具调用的改动，至少跑一次 loopback 或真实 LLM 主链并留证据（`docs/implementation/evidence/**`）。
  2. 对真实 LLM 输出统一做**严格解析 + 有界重试 + 可观测降级**（`parse_structured_output`、Pip judge 3 次重试后 degrade，不伪造 checks）。
  3. 报告真实 LLM 结果时写明样本量（当前只有 1 次成功，不是稳定性证明）。

### LP-03 把“设计/提示词/模块存在”误写成“能力已接线”

- **现象**：W9 事实发现——项目记忆 `notes` 写入了但 Milo 提示词未注入；`Scout` 模板存在但 `run_ticket_attempt` 固定用 `nova`；`build_milo_*_prompt` 支持 `memory_notes` 参数但 worker 未传；任务描述里的“owner 级 advisory lock”实际不存在（只有 conversation/idempotency/project/run_admission 四个 namespace）。
- **根因**：只检查了“函数/模板存在 + 有参数”，没检查调用链路是否真正传参/路由。
- **检查项**：
  1. 声称一个能力“已实现”，必须指出**生产调用点**（worker/API 路径）与**端到端测试**，而不是只有函数签名或 mock 单测。
  2. 新增提示词参数（如 `memory_notes`）时补“参数真的被上游传入”的断言（W10 的 strict xfail 用例即为此类探针）。
  3. 评审清单加入“孤儿模块/未接线能力”搜索：新模块是否被 `import` 且被 worker 调用。

### LP-04 安全豁免必须按“精确路由 + 方法”，不能按前缀

- **现象**：W2-S2 用前缀 `/api/webhooks/` 豁免 Origin，连 `PATCH/DELETE/rotate-secret` 都被豁免，任意同站子域可发起简单 POST 轮换 secret；W7 又收窄为只豁免 `POST /api/webhooks/{id}`。
- **根因**：为了公开入站回调方便，按路径前缀豁免；没有把“公开的只有入站 POST”写成可执行断言。
- **检查项**：
  1. 新增公开路由时，中间件用 `method + 精确 path 正则` 白名单，并补**反例测试**（trailing slash、子路径、管理端点、错误方法）。
  2. 任何豁免路径都同时验证“无 Origin 允许”与“相邻路径无 Origin 403”。
  3. 轮换密钥后立刻用旧 secret 验签失败（本次 W10 测试已覆盖）。

### LP-05 “幂等键”要定义清楚 route 粒度、TTL、指纹与前置条件顺序

- **现象**：`Idempotency-Key` 只用 `(owner, route, key)` 查第一次响应，不比较 `request_hash`——同 key 不同 body 静默返回旧响应；24h 过期后覆盖旧行不返回 409；`POST /api/issues/{id}/dispatch` 的幂等查找在前置条件检查（活跃 Ticket）之后，重试可能返回 409。
- **根因**：把“重放避免重复副作用”和“检测客户端误用 key”混为一谈；接入点各自实现顺序。
- **检查项**：
  1. 新接入 `Idempotency-Key` 时列清：route 字符串组成（含 resource id/path）、TTL（`IDEMPOTENCY_TTL_HOURS=24`）、过期行为（覆盖）、指纹是否校验。
  2. 幂等查找必须发生在**纯前置条件校验之前**，或文档明确“重放可能返回 409”。
  3. 已知取舍写入 `docs/engineering/idempotency.md` §6 与 `hidden-assumptions.md`，用 strict xfail 测试跟踪。

### LP-06 进程内锁/限流在多副本下失效；DB 约束才是最后防线

- **现象**：W7 限流（HTTP/消息/SSE/run 并发）与 worker 事件锁都在进程内存；`lock_run_admission` 只保留未启用；web/worker 当前各 1 副本。
- **根因**：单机单副本是最省事的实现；扩展副本会 N× 限流、重复执行 run、进程内锁失效。
- **检查项**：
  1. 任何并发保护先问“多进程/多副本下还成立吗？”；不成立的写进 `limits.md` §6/§7 与 `hidden-assumptions.md`。
  2. 关键唯一性落到 PostgreSQL（advisory lock / 唯一约束 / `FOR UPDATE`），进程内锁只当优化。
  3. 扩容前先落地 DB 级 run 准入与共享限流存储（P1 清单）。

### LP-07 “写库 + 入队”不是事务性 outbox

- **现象**：Web 事务提交后才 `_enqueue_*`；入队失败只记 warning，事件可能停在 `received` 无自动重扫（W9 发现 #8）。
- **根因**：Procrastinate job 与业务事务分库操作，无法同事务提交。
- **检查项**：
  1. 新增“写库后入队”流程时，明确失败补偿（重扫任务/outbox 表）或至少写进已知风险。
  2. 故障注入测试（defer 失败）写不出就明确标“未验证”，不要假设入队必成功。

### LP-08 外部依赖/非结构化输出失败要显式降级，不能伪造成功

- **现象**：T0 发现 Agno `output_schema` 静默降级；真实 LLM 偶尔返回非 JSON/少检查条数；W4 的 Pip judge 曾因一次解析失败把健康构建判失败。
- **根因**：把 LLM 输出当可信 JSON；缺少有界重试与降级口径。
- **检查项**：
  1. 结构化输出统一 `parse_structured_output` 严格校验；失败重试上限 + 明确 degrade（保留 hard checks、judge checks 置空，不编造）。
  2. 外部 key 缺失时返回显式错误（503/409 或 worker failed），不做假数据。

### LP-09 时间语义：显式 IANA 时区 + 墙钟去重；两端默认值不一致要写出来

- **现象**：秋季 DST 回拨日每日 01:30 被 croniter 展开成两个 UTC 时刻，当天触发两次（W7 follow-up 修复）；前端定时表单默认 `Asia/Shanghai`，API Schema 默认 `UTC`。
- **根因**：cron 展开按绝对时间不去重；前后端默认值各自定义。
- **检查项**：
  1. 所有计划时间用显式 IANA 时区 + `ZoneInfo`，禁止依赖宿主 `TZ`；墙钟 key 去重（保留首次 fold）。
  2. 新增时间字段时核对 API 默认值、前端默认值、文档三处一致；不一致就文档标明。
  3. 时间边界测试冻结时钟（monkeypatch `_now_utf` 等），不要用真实 `now()` 撞边界。

### LP-10 单文件编辑必须保留完整目录树（deepcopy + 只替换目标路径）

- **现象**：W8 手动编辑版本文件时只校验了新版本 `file_count` 相等；若实现改为按路径前缀重建或浅拷贝，嵌套目录/兄弟文件会被清空或扁平化，目录树会“炸”。
- **根因**：版本文件是 `files: dict[path, content]` JSONB，任何“重建”逻辑都可能丢键；前端树由扁平行列表派生，丢路径即丢目录。
- **检查项**：
  1. 单文件编辑/恢复/重命名必须 `deepcopy` 源文件字典后只改目标键；补嵌套路径全量断言（本次 `test_manual_edit_preserves_nested_directory_tree`）。
  2. Diff 只能报告实际变更的路径，不产生幻觉 added/deleted。
  3. 前端 `buildFileTree` 只做展示派生，不参与写回。

### LP-11 沙箱 SDK 契约涉及四处，改动要同步

- **现象**：W7 线上验收时沙箱页验证 `/sdk.js` 404，且 Pip 的 `find_real_atomsdb_calls` 识别不了可选链/别名/解构，导致健康应用被判失败。
- **根因**：SDK 契约散落四处：`app/static/sdk.js`、`builder_sandbox/lib/verify.js`（验证桩，不写入 dist）、`app/domain/pip.py`（语法检测）、Nova/starter 约束与模板。
- **检查项**：
  1. 改 `window.atomsdb` 方法名/语义时，四处 + 文档 + 测试（sandbox `npm test` + `tests/test_pip_rules_s1_05.py`）一起改。
  2. 验证桩只能由验证服务器内存提供，禁止写进 `dist`。
  3. 语法检测优先解析而非字符串 `contains`；至少覆盖可选链、本地别名、解构，并忽略注释/字符串。

### LP-12 渲染层按“未知形状”设计错误展示

- **现象**：W5 #54：`build.error` 实际可能是对象，前端直接按字符串渲染导致崩溃/空白。
- **根因**：后端错误字段历史上有 string/object 两种形状，前端按 string 假设。
- **检查项**：
  1. 错误渲染统一 `describeError` 取 `message/code/stderr`，其他形态安全 stringify；测试覆盖 object/string/未知结构。
  2. 后端新增结构化错误时保留 `message` 字段。

### LP-13 单机/单副本/无自动备份是运维假设，不是产品保证

- **现象**：web/worker 各 1 副本；PVC `ReadWriteOnce` 单节点；PVC 无快照；无 PostgreSQL 定时备份 CronJob；`DATA_DIR` 无清理策略（[`../implementation/deploy.md`](../implementation/deploy.md) §6/§7）。
- **根因**：24h 交付优先功能，SRE 基线记为待办。
- **检查项**：
  1. 演示前必须做一次“可恢复的”PG + `DATA_DIR` 备份演练并留记录。
  2. 扩容前完成 `limits.md` §7 与备份/配额清单；对外材料不得声称高可用/多副本。

### LP-14 演示共享 owner 是“共享身份”，不是隐私/限流边界

- **现象**：`DEMO_SHARED_OWNER=true`（线上 configmap）下所有访客拿到同一 owner：工作区公开可读可写；owner 桶、SSE 并发桶、owner 日预算全被共享。
- **根因**：演示目标要求“打开即见数据”；匿名 owner 没有注册/团队。
- **检查项**：
  1. 涉及 owner 过滤的改动同时跑 shared 与 per-device 两套测试（`tests/test_demo_shared_owner.py`）。
  2. 文档与 UI 徽标明确“内容公开可见”；演示结束关闭开关或按备份恢复。
  3. 共享模式下依赖 IP 桶与全站 token 预算兜底，不依赖 owner 维度限流。

### LP-15 测试不稳定要治“时钟边界”，不能用重跑掩盖

- **现象**：W8 CI attempt 1 有一次时间戳边界测试失败、attempt 2 通过；前端 vitest 曾因慢 CI 提超时/等待策略；W10 全量首跑再次命中 `tests/test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted`（`assert 202 == 401`），与 `quality.md` §2 记录的 W7 同现象一致。
- **根因**：该测试用 `ts = int(time.time())` 真实时钟 + `ts ± 301` 断言 401；只要下一次请求处理已过去 >1s，`abs(now - (ts+301)) <= 300` 就会合法地接受为 202。异步 UI 则用固定 sleep 或过短默认超时。
- **检查项**：
  1. 时间窗口/过期边界测试冻结服务端时钟（monkeypatch `app.domain.webhooks._now_utf`，见 `tests/regressions/test_w10_webhooks.py::test_inbound_timestamp_window_exact_300s_boundary`）或给领域函数注入 `now` 参数。
  2. 异步渲染用 `findBy*`/条件等待，不靠调大全局超时。
  3. 记录已知 flaky 测试名（`05-assumptions.md` P2-6）并优先修根因；重跑通过不代表已修。

### LP-16 工具能力边界用白名单枚举，不用黑名单词过滤

- **现象**：Milo 有 24 个工具（13 读 + 11 低风险写）；发布/下线/OAuth/Provider/密钥/删除/文件执行等 C/D 类能力不在工具集。
- **根因**：早期靠提示词约束，后改为 `MILO_TOOL_NAMES = READ | WRITE` 显式集合。
- **检查项**：
  1. 新增 Milo 工具必须同时更新 `MILO_TOOL_NAMES`、提示词说明与 `test_w6_4_milo_tools.py::test_milo_tool_whitelist_excludes_high_risk_and_destructive_capabilities`。
  2. 高风险操作走卡片确认/专门页面，不给聊天工具。

### LP-17 已知缺口用 strict xfail 固定，修好后强制提醒

- **现象**：W9 发现的口径差距（Milo 可把 Issue 置 done、memory notes 未注入、dispatch 重放 409）在 W10-5 不改产品代码，但需要可执行记录。
- **根因**：任务边界只允许新增测试与文档；缺口不能只靠文字，否则无人回归。
- **检查项**：
  1. `tests/regressions/test_w10_known_gaps.py` 用 `@pytest.mark.xfail(strict=True)` 写“期望的正确行为”。
  2. 修复产品代码后该用例 XPASS 会让套件变红，提示移除 xfail 并转为普通回归测试。
  3. 缺口同步登记在 `docs/quality/2026-12-29/05-assumptions.md` 的 P0/P1 表。

---

## 2. 可量化坑 → 回归测试映射表

> “动作”列只区分：**既有覆盖（核对）** / **W10 新增** / **已知缺口（strict xfail）**。完整清单与轮次见 [`05-assumptions.md`](../quality/2026-12-29/05-assumptions.md)。

| 坑 | 测试位置 | 动作 |
|---|---|---|
| always-on 日志 `created` 与 LogRecord 保留键冲突（`created_count`） | `tests/test_w2_03_always_on_logging.py` | 既有覆盖 |
| webhook Origin 仅豁免入站 POST；管理写需 Origin | `tests/test_w2_03_webhooks.py::test_webhook_management_writes_require_origin`、`tests/test_w3_security_webhooks_injection.py` | 既有覆盖 |
| 入站 body 64KB 流式 413 / 精确边界 | `tests/test_w2_03_webhooks.py::test_webhook_inbound_streams_body_and_rejects_oversize`、`tests/regressions/test_w10_webhooks.py::test_inbound_body_exact_64kb_boundary` | 既有 + W10 新增 |
| webhook ±300s 时间戳精确边界 | `tests/test_w3_security_webhooks_injection.py`、`tests/regressions/test_w10_webhooks.py::test_inbound_timestamp_window_exact_300s_boundary` | 既有 + W10 新增 |
| Origin 豁免路径变体绕过 / 轮换后旧 secret 立即失效 | `tests/regressions/test_w10_webhooks.py::test_origin_exemption_is_only_inbound_post` | W10 新增 |
| 资产响应 nosniff | `tests/test_w2_02_assets.py`、`tests/test_s1_06_host.py` | 既有覆盖 |
| `run_steps` 按 run/round/agent 唯一样本与终态收敛 | `tests/test_projects_api.py::test_project_overview_run_steps_identity_across_nova_rounds_and_pip`、`tests/test_pipeline_s1_05.py` | 既有覆盖 |
| auto-naming 复用 Milo schema 缓存冲突 | `tests/agent_runtime/test_auto_naming_runtime.py::test_auto_name_after_milo_decision_run_does_not_reuse_milo_schema`、`tests/test_w5_auto_naming.py` | 既有覆盖 |
| sandbox `/sdk.js` 验证桩不写 dist；atomsdb 可选链/别名/解构检测 | `builder_sandbox/scripts/run-tests.mjs::verify_serves_sdk_js_stub_without_writing_dist`（`npm test`）、`tests/test_pip_rules_s1_05.py::test_atomsdb_detection_accepts_optional_chain_alias_and_destructuring` | 既有覆盖 |
| Pip judge 非 JSON 重试后 degrade | `tests/test_pip_rules_s1_05.py::test_combine_assessment_judge_fail_uncertain_and_invalid` | 既有覆盖 |
| 构建错误对象渲染不崩 | `frontend/src/test/files-tab.test.tsx` | 既有覆盖 |
| preview-link 幂等/旋转/关闭；未发布即可内嵌预览 | `tests/test_s1_06_preview_publish.py`、`tests/test_s1_06_host.py`、`frontend/src/test/preview-publish.test.tsx` | 既有覆盖 |
| 发布 slug 保留/校验/锁定（含 unpublish 后） | `tests/test_projects_api.py`、`tests/test_w7_quality_edges.py`、`tests/regressions/test_w10_versions_publish.py::test_publish_validates_slugs_and_locks_after_first_publish` | 既有 + W10 新增 |
| restore 不改 `published_version_id`；restore 幂等与 24h 过期 | `tests/test_versions_s1_09.py`、`tests/test_w7_quality_edges.py` | 既有覆盖 |
| 消息/restore 幂等重放与过期；`is_fresh` 精确边界/naive/128 长度 | `tests/test_conversations_api.py`、`tests/test_versions_s1_09.py::test_restore_idempotency_key_expires_after_24h`、`tests/regressions/test_w10_messages_idempotency.py` | 既有 + W10 新增 |
| `message_chars` 32000 按字符而非 UTF-8 字节 | `tests/test_conversations_api.py::test_message_content_limit_is_32000`、`tests/regressions/test_w10_messages_idempotency.py::test_message_limit_counts_characters_not_utf8_bytes` | 既有 + W10 新增 |
| 队列上限 20 / 只计 active / 并发 `queue_order` / 锁顺序 | `tests/test_conversations_api.py`、`tests/test_w7_quality_edges.py` | 既有覆盖 |
| STOP 取消语义（幂等、取消卡/请求/消息、保留草稿指针） | `tests/test_pipeline_s1_04.py::test_stop_cancel_ticket_is_idempotent_and_cancels_requests_cards_messages`、`tests/test_conversations_api.py` | 既有覆盖 |
| 演示共享 owner 隔离（per-device 不变、feature 字段、configmap） | `tests/test_demo_shared_owner.py` | 既有覆盖 |
| watchdog 1800s 默认与 env 覆盖 | `tests/test_w2_03_always_on.py::test_watchdog_run_timeout_default_1800_and_env_override`、`tests/test_config.py` | 既有覆盖 |
| DST fall-back 不重复触发；宿主 TZ 无关 | `tests/test_w7_quality_cron.py`、`tests/test_w7_quality_edges.py`、`tests/regressions/test_w10_host_timezone.py` | 既有 + W10 新增 |
| 二级子域不解析为应用 Host | `tests/regressions/test_w10_host_timezone.py::test_multi_level_subdomain_never_resolves_to_an_app` | W10 新增 |
| Issue DAG 成环/自依赖拒绝 | `tests/test_w2_01_issues_api.py::test_issue_dependencies_cycle_and_dag_projection` | 既有覆盖 |
| Milo clarify 不建 ticket/issue | `tests/test_w9_clarify_issue_lifecycle.py` | 既有覆盖 |
| 失败/取消工单回退 Issue `todo` | `tests/test_w9_clarify_issue_lifecycle.py::test_issue_status_falls_back_to_todo_after_failed_ticket_and_patch_done` | 既有覆盖 |
| Milo 工具白名单（C/D 类不暴露） | `tests/test_w6_4_milo_tools.py::test_milo_tool_whitelist_excludes_high_risk_and_destructive_capabilities` | 既有覆盖 |
| 手动编辑单文件保留嵌套目录树/兄弟文件 | `tests/test_w8_manual_edit.py`、`tests/regressions/test_w10_versions_publish.py::test_manual_edit_preserves_nested_directory_tree` | 既有 + W10 新增 |
| 资产 EXIF 清除/上传白名单 | `tests/test_w2_02_assets.py` | 既有覆盖 |
| **已知缺口** Milo `update_issue` 可绕过验收置 done | `tests/regressions/test_w10_known_gaps.py::test_milo_update_issue_cannot_mark_issue_done`（strict xfail） | 已知缺口 |
| **已知缺口** 项目记忆 notes 未注入 Milo 提示词 | `tests/regressions/test_w10_known_gaps.py::test_milo_prompts_include_project_memory_notes`（strict xfail） | 已知缺口 |
| **已知缺口** dispatch 幂等重放在活跃 Ticket 存在时返回 409 | `tests/regressions/test_w10_known_gaps.py::test_issue_dispatch_idempotent_replay_after_ticket_created`（strict xfail） | 已知缺口 |

---

## 3. 本次新增测试文件

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/regressions/test_w10_webhooks.py` | 4 | 64KB 精确边界、±300s 精确边界（冻结时钟）、Origin 仅入站 POST（含 trailing slash/query/管理端点/轮换后旧 secret）、`sign_payload` 签名格式 |
| `tests/regressions/test_w10_messages_idempotency.py` | 3 | 32000 字符上限（CJK/emoji 按字符）、`is_fresh` 24h 边界与 naive UTC、`Idempotency-Key` 128 边界与 trim |
| `tests/regressions/test_w10_versions_publish.py` | 2 | 手动编辑保留嵌套目录树、publish slug 校验与永久锁定 |
| `tests/regressions/test_w10_host_timezone.py` | 2 | 调度与宿主 `TZ` 无关（含 DST 钳制）、二级子域不解析为应用 |
| `tests/regressions/test_w10_known_gaps.py` | 3 | 三个已知缺口的 strict xfail 探针（不计入“已有覆盖”） |

合计 **11 个常规回归测试 + 3 个 strict xfail 缺口探针**。
