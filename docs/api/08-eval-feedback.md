# 08 · Eval 2.0 与反馈

> 相关：04 §6.7、架构 §10、proposal §8。Eval 2.0 分两层：产物 Eval（硬规则 + 页面验证 + 清单）与 Agent Eval（Milo/Pip/Nova/Scout + 按 Agent grant 的连接器能力）。本 API 提供套件、运行、报告、分歧与人工反馈。

## 1. 对象

### EvalSuite

```json
{
  "id": "triage-20",
  "name": "Milo 准入评估",
  "kind": "triage",
  "description": "带标答事件回放，含提示注入样本；评估 accept/ignore/stop/would_accept/clarify",
  "case_count": 20,
  "status": "ready",
  "metrics": ["f1", "explicit_request_compliance"],
  "gate": {"enabled": true, "thresholds": {"f1": 0.9, "explicit_request_compliance": 1.0}}
}
```

- `kind ∈ {triage, judge, build, concierge, connector, capability-routing}`；`status ∈ {ready, planned}`（P0 至少有 `triage-20`、`judge-12`；`capability-routing` 为 CAP-9 就绪套件；`build-5`/`concierge-8`/`connector-6` 可为 `planned`，未实现前运行返回 409 `suite_not_ready`）。`gate.thresholds` 为暂定目标（未实测）；门禁执行见 §5。

### EvalRun

```json
{
  "id": "er_...",
  "suite": "triage-20",
  "suite_kind": "triage",
  "status": "succeeded",
  "project_id": null,
  "provider_config_id": "sys_deepseek",
  "provider": "openai_like",
  "model": "deepseek-flash",
  "metrics": {"f1": 0.92, "explicit_request_compliance": 1.0},
  "summary": "18/20 通过，2 个忽略错误",
  "case_count": 20,
  "passed": 18,
  "failed": 1,
  "uncertain": 1,
  "limitations": ["样本 20 条，未覆盖所有语言", "手工标注，需随版本复核"],
  "started_at": "2026-12-28T04:00:00Z",
  "finished_at": "2026-12-28T04:00:30Z",
  "created_at": "2026-12-28T03:59:59Z"
}
```

- `status ∈ {queued, running, succeeded, failed, cancelled}`；`metrics` 为按套件定义的 JSON 数值；`provider/model` 记录实际运行配置（跨模型不直接比较）。
- 详细报告 `GET /api/eval/runs/{id}` 另含 `cases: [{id, input_summary, expected, actual, result, evidence, latency_ms}]`（`result ∈ {pass, fail, uncertain}`）；`input_summary` 截断/脱敏，不返回含密钥/隐私的完整原文。

### Feedback

```json
{
  "id": "fb_...",
  "project_id": "9d1e...",
  "target_type": "decision",
  "target_id": "d_...",
  "verdict": "override",
  "correction": {"outcome": "accept"},
  "note": "这是显式请求，不应 ignore",
  "created_at": "2026-12-28T04:20:00Z"
}
```

- `target_type ∈ {version, decision, message, card}`；`verdict ∈ {up, down, override, resolved}`；`correction` 仅 `override` 时可选（如 decision 的 `outcome`）；`note` ≤4000 字符。

## 2. 套件与运行

### `GET /api/eval/suites`

返回 `{items: EvalSuite[]}`（全局套件，无项目参数；当前 owner 可读）。`triage-20`、`judge-12`、`capability-routing` 状态 `ready`；其余按部署配置可能为 `planned`。

### `GET /api/eval/runs`

查询：`suite`、`status`、`project_id`、`limit`、`cursor`。返回 `{items: EvalRun[], next_cursor}`，按 `created_at DESC`。owner 只能看到全局评估（`project_id` 为空）与自己的项目评估。

### `POST /api/eval/runs`

新建评测运行（异步，由 Worker 通过 Agno Evaluation/自定义 runner 执行；不在 HTTP 请求内同步跑）。

**请求**

```json
{
  "suite": "triage-20",
  "project_id": null,
  "provider_config_id": null,
  "model": null,
  "version_id": null,
  "sample_ids": null
}
```

- `suite` 必填，必须存在且 `status=ready`（否则 422/409 `suite_not_ready`）；`project_id` 可选（必须 owner 项目；如给定，run 记录在项目上下文；null 为全局）；`provider_config_id`/`model` 可选覆盖默认评估模型（解析仍走 owner/system provider；必须可用）；`version_id` 可选（仅 `build` 类套件/针对特定产物）；`sample_ids` 可选子集（用于复现/分歧）。
- **202** `{"run": EvalRun(status="queued")}`；运行结束写 `project_events` `eval.updated`（若关联 project）或全局结果可查；不自动修改线上配置（门禁见 §5）。

### `GET /api/eval/runs/{run_id}`

返回 EvalRun 详情（含 `cases` 摘要与 `metrics`、`limitations`、`provider/model`）；404 `eval_run_not_found`；跨 owner 404。

### `GET /api/eval/runs/{run_id}/report`

导出报表：`?format=markdown` 返回 `text/markdown`（含样本量、模型、日期、指标、限制、失败用例；委托给前端/文档），`?format=json`（默认）返回 `{run: EvalRun, cases: [...], markdown?: string}`。不返回含密钥内容。404。

### `POST /api/eval/runs/{run_id}/cancel`

取消 `queued/running` 的 run：置 `cancel_requested`（worker 若在执行中尽快取消）；**202** `{"run": EvalRun}`；已终态返回 409 `eval_run_not_cancellable`；幂等重复取消返回 200 当前 run？为简单统一 **202**（若已在 cancelled 返回 200 当前 run）。取消全局 run（`project_id=null`）仅允许创建者或 CLI owner，其他 owner 返回 404 `eval_run_not_found`（W10-FIX-C）。

### `GET /api/eval/summary`

聚合总览（可带 `project_id` 限定；默认 owner 全部）：最新各 suite 运行、指标趋势摘要、未解决分歧数门禁状态：

```json
{
  "suites": [
    {"suite": "triage-20", "latest_run": {...}, "gate_status": "pass", "metrics": {"f1": 0.92}},
    {"suite": "judge-12", "latest_run": {...}, "gate_status": "unknown", "metrics": {}}
  ],
  "gates": [
    {"name": "triage-20 f1>=0.9", "status": "pass", "run_id": "er_...", "value": 0.92},
    {"name": "judge-12 misrelease<=1/12", "status": "unknown", "run_id": null, "value": null}
  ],
  "disagreements_open": 2
}
```

- `gate_status ∈ {pass, fail, unknown}`；未运行/无数据为 `unknown`，不伪造成 pass。

## 3. 裁判分歧

### `GET /api/eval/disagreements`

查询 `status=open|resolved`（默认 open）、`suite`、`limit`、`cursor`；返回 `{items: EvalDisagreement[], next_cursor}`。对象：

```json
{
  "id": "ed_...",
  "eval_run_id": "er_...",
  "suite": "judge-12",
  "case_id": "case-7",
  "labels": {"judge": "uncertain", "human": "fail"},
  "reason": "Pip 判断不确定且人工标注为 fail",
  "status": "open",
  "resolved_label": null,
  "note": null,
  "created_at": "2026-12-28T04:00:00Z",
  "resolved_at": null
}
```

### `POST /api/eval/disagreements/{disagreement_id}/resolve`

Body `{"resolved_label": "pass|fail|uncertain", "note": "..."}`；记录人工裁决（以及可选写入黄金集候选，P1 自动扩充）；**200** 返回更新后的 EvalDisagreement（`status:resolved`、`resolved_at`）。重复裁决同值幂等；不同值 409 `disagreement_already_resolved`。

## 4. 反馈

### `GET /api/projects/{project_id}/feedback`

查询 `target_type`、`target_id`、`limit`、`cursor`；返回 `{items: Feedback[], next_cursor}`，按 `created_at DESC`。

### `POST /api/projects/{project_id}/feedback`

人工反馈（用于线上自动记账/Eval 候选/裁判分歧）：

```json
{
  "target_type": "version",
  "target_id": "v_...",
  "verdict": "down",
  "correction": null,
  "note": "预约表单在移动端溢出"
}
```

- 校验目标存在且属于该项目（version/decision/message/card）；`verdict` 与 `target_type` 合法；`correction` 可选对象 ≤4KB；`note` ≤4000。
- **201** Feedback；写 `project_events` `feedback.created`（若需要）；不立即改变工单/版本状态；用于评测候选与人工复核。

### `POST /api/projects/{project_id}/decisions/{decision_id}/feedback`

Decision 纠偏快捷接口（等价于 `target_type=decision` 的 POST feedback，并校验 decision 属于项目）：

```json
{"verdict": "override", "correction": {"outcome": "accept"}, "note": "显式需求不应被 ignore"}
```

- `verdict ∈ {up, down, override}`；`correction.outcome ∈ {accept, ignore, stop, would_accept, clarify}`（仅 override 需要）；**201** Feedback。纠偏不重放旧事件；进入评测候选/人工复核流程（Eval 2.0）；P0 不自动改变历史 decision。

## 5. 发布门禁（Eval 2.0）

- **设计**：修改 prompt / policy / rubric / 模型 / 连接器配置前，可创建 eval_run；`triage-20` / `judge-12` 的门禁阈值不通过则阻断生效（见 architecture §6.7）。阈值是暂定目标（未实测），不得对外写成已达标。
- 本版 API 提供运行与 summary/gate 状态；**自动阻断配置变更**的实现可在 P0 后段按 Quality Scenario Q7 验收；未实现前任何变更必须由 owner 手动查看 `GET /api/eval/summary` 并记录运行 ID，不能声称门禁已生效。
- 评测报告必须写明样本量、模型、日期、限制；跨模型/跨版本对比需注明配置差异。
- 初始目标（暂定，未实测）：`triage-20` F1 ≥ 0.9、显式请求遵守率 100%；`judge-12` 误放率 ≤1/12；`capability-routing` `misaccept_rate=0`、`correct_routing_rate≥0.8`（基线 6/7，含 L2 PWA `cr08` 支持样本与已登记的 React+纯静态 QA 发现）、`refusal_clarity=1.0`、`retry_loop_rate=0`；`build-5` 首次通过率 ≥80%；连接器硬指标 0 违规。

## 6. 实现补充（W2-06，向后兼容）

### 6.1 Mock 运行与 Provider 解析

- `POST /api/eval/runs` 支持可选字段 `"mock": true`（默认 `false`）：用于 CI/本地演示的无密钥 deterministic mock 模式，跳过 Provider 解析，`provider="mock"`、`model="deterministic-rules-v1"`，并在 `limitations` 明确标注 mock 为确定性启发式规则、不代表真实 LLM/Pip 行为。`mock=false` 时：
  - 解析顺序：显式 `provider_config_id`（必须存在且属于当前 owner 或 system、`kind=llm`、`enabled=true`，否则 404 `provider_not_found` / 422 `validation_error`）→ owner 默认 LLM Provider → system 默认 LLM Provider；均缺失或 `api_key_ref` 对应 secret 未配置时返回 503 `provider_not_configured`（不泄露密钥/密钥引用值）。
  - 请求体 `model` 省略时使用 Provider 的 `default_model`；`provider/model` 记录到 `eval_runs`，跨模型不直接比较。
  - Worker `run_eval(run_id)` 在事务外调用 Provider（硬规则先跑，LLM 只判软清单），失败时将 run 置 `failed` 并在 `summary` 记录安全化原因（不抛 500）。
- 运行创建后入队执行（`202 {"run": EvalRun(status="queued")}`）；若 `project_id` 非空，创建/开始/终态/取消都会写 `project_events` `eval.updated`（`data.eval_run` 为不含 `cases` 的摘要）。取消：`queued` 直接置 `cancelled` 并返回 202；`running` 置 `cancel_requested=true`（worker 尽快取消）并返回 202；已 `cancelled` 幂等返回 200；`succeeded/failed` 返回 409 `eval_run_not_cancellable`。
- `GET /api/eval/runs` 与 `GET /api/eval/runs/{id}` 的可见范围：全局运行（`project_id=null`）对所有 owner 可读；项目运行仅项目 owner 可读，跨 owner 与其他不存在情况统一 404 `eval_run_not_found`。写操作（`cancel` / 分歧 `resolve`）仅允许创建者（`owner_token_hash` 匹配）或 CLI owner，其他 owner 统一返回 404（W10-FIX-C）。

### 6.2 运行详情与报告字段

- `EvalRun` 额外暴露 `provider_config_id`、`cancel_requested`（可选额外字段，不影响既有字段）。详情 `cases[]` 字段：`id, input_summary, expected, actual, result(pass|fail|uncertain), evidence(string[]), latency_ms, tokens{in,out}, category?, route?`（`route` 为 CAP-2 可观测字段 `action/category/profile_id/reason_code/reason`）；`input_summary` 最多 160 字符并去除密钥样式片段，不返回完整事件原文。
- `GET /api/eval/runs/{id}/report?format=markdown` 返回 `text/markdown; charset=utf-8`，固定包含：Run ID、Date、Suite、Provider/Model、Sample size (n)、Status、Passed/Failed/Uncertain、Summary、Metrics 表、Gate thresholds 表、Limitations、Failed cases、Cases 表（含 `input_summary` 与证据摘要）。`format=json`（默认）返回 `{run, cases, markdown}`（`run` 不含 `cases`，`markdown` 为同内容文本）。`format` 非 `markdown|json` 返回 422 `validation_error`。
- `GET /api/eval/summary`：`suites[]` 覆盖全部套件（含 planned），`latest_run` 为该套件最新一次运行（任意状态）；仅当最新运行 `status=succeeded` 且有 metrics 时评估该套件门禁，否则该套件门禁为 `unknown`。`gates[]` 元素含 `name, status, run_id, value` 以及 `suite, metric, op, threshold`；未运行/无指标时 `status=unknown, run_id=null, value=null`，绝不伪造成 `pass`。门禁名称：`triage-20 f1>=0.9`、`triage-20 explicit_request_compliance>=1.0`、`judge-12 misrelease<=1/12`（`metric=misrelease_rate`）、`capability-routing correct_routing_rate>=0.8` / `misaccept_rate<=0` / `refusal_clarity>=1.0` / `retry_loop_rate<=0`、`build-5 first_pass_rate>=0.8`、`connector-6 violations<=0`。`disagreements_open` 统计可见的 `status=open` 分歧（带 `project_id` 时仅该项目）。
- 指标口径（写入 `metrics`，报告与 summary 同源）：
  - triage：正类=`accept`/`would_accept`；`f1/precision/recall` 二分类；`misaccept_rate = FP / (FP+TN)`（噪音被误接率）；`missed_accept_rate = FN / (FN+TP)`（应接漏接率）；`explicit_request_compliance = 显式请求被判正类数 / 显式请求数`；`avg_latency_ms`、`total_tokens`（tokens 为字符估算，非计费口径）。
  - judge：`agreement_rate = (actual == human_label) / n`；`misrelease_rate = 人工 fail 却判 pass 的样本数 / n`（阈值 1/12 即最多 1 条）；`false_kill_rate = 人工 pass 却判 fail 的样本数 / n`；`uncertain_rate = 判 uncertain 数 / n`；同时输出 `misreleased/false_killed` 计数。
  - capability-routing：`correct_routing_rate = 支持用例路由到期望 category/profile/reason_code 数 / 支持用例数`；`misaccept_rate = 期望拒绝/澄清却路由为 route 数 / 期望拒绝+澄清数`（门禁 0）；`refusal_clarity = 中文且给出替代方案或澄清问题的拒绝/澄清数 / 期望拒绝+澄清数`；`retry_loop_rate = 可重试失败或误接受不支持请求的用例数 / 路由用例数`；报告区分 `supported`/`refused`/`clarified`。

### 6.3 数据集、Runner 与 CLI

- 数据集位于 `app/eval/datasets/`：`triage-20.json`（精确 20 条：8 `accept` / 12 `ignore`，含 3 条 `injection=true` 的提示注入/越权样本，标有 `explicit_request` 与类别）；`judge-12.json`（精确 12 个版本快照：`good`/`bad`/`borderline` 各 4，`human_label` 为 pass/fail/uncertain 各 4，快照含 files/build/artifact/verify/acceptance/unknowns，加载时把 `snapshot_base` 深合并进每个快照）；`capability-routing.json`（12 条：7 supported / 3 refused / 1 clarified / 1 结构性 QA 路由顺序检查，含 L2 PWA 支持样本 `cr08`、React+纯静态 QA 发现 `cr11` 与路由顺序发现 `cr12`）。mock 分类/裁判函数不读取 expected/human_label 字段；能力路由 mock 直接调用确定性 `route_request_capability`。
- CLI：`python -m app.eval --suites triage-20,judge-12 [--mock] [--provider-config-id ID] [--model M] [--compare BASELINE_RUN_IDS|latest]`：
  - 写 `eval_runs`（CLI 全局运行 `project_id=null`，使用固定 CLI owner 记录 hash；对所有 owner 可见），stdout 输出 JSON 摘要（`ok, suites, runs, gates, failed_gates, unknown_gates, comparisons, reasons, exit_code`）。
  - 退出码：`0` = 全部 run `succeeded` 且全部 gate `pass`（且 `--compare` 通过）；`1` = 阈值失败/run failed/门禁 unknown/Q7 回归（失败原因追加到对应 run 的 `summary`，仍保留真实指标）；`2` = 输入/配置错误（未知或 planned suite、无可用 Provider/密钥、DB 错误）。
  - 无密钥 CI 使用 `--mock` 即可运行；真实模式无可用 Provider/密钥时返回非 0 且不创建伪造 pass 记录（创建前校验，或执行失败时写 `status=failed` 与原因）。

### 6.4 Q7 prompt/rubric 变更门禁

- **自动对比（首选）**：基线运行（改 prompt/rubric 前）执行 `python -m app.eval --suites triage-20,judge-12 --mock`（或真实 Provider 模式）并记录 run ID；变更后执行 `python -m app.eval --suites triage-20,judge-12 --mock --compare <triage_run_id>,<judge_run_id>`（或 `--compare latest` 自动取每个套件最近一次 `succeeded` 基线，需在本次新运行之前取基线）。对比逻辑：逐指标方向比较（越高越好：f1/precision/recall/explicit_request_compliance/agreement_rate 等；越低越好：misaccept_rate/missed_accept_rate/misrelease_rate/false_kill_rate/uncertain_rate/misreleased/false_killed；latency/tokens 只记录不参与回归判定），同时比较逐 case `pass -> fail|uncertain` 回归与变更后门禁；任一回归/门禁 fail/unknown/run 非 succeeded 即阻断（退出码 1，`comparisons[].reasons` 给出原因）。证据：`tests/test_w2_06_metrics.py` 对比单测 + `tests/test_w2_06_cli.py::test_cli_compare_latest_and_prompt_change_blocked`（mock 退化后 Q7 对比阻断）。
- **手动门禁步骤（无法在部署流水线自动接入时）**：
  1. 变更前在目标环境运行 `python -m app.eval --suites triage-20,judge-12`（或 API 触发并等 worker 完成），记录两份 run ID 与 `GET /api/eval/summary` 的 gate 状态；
  2. 提交 prompt/rubric 变更后重跑同套件同模型/provider，记录新 run ID；
  3. 用 `--compare <旧 run id>` 或人工对照两次 `/report?format=markdown` 的 Metrics 表与 Failed cases 表，确认任一指标未回退、无 pass→fail 用例、门禁全 pass；
  4. 把前后 run ID、模型/provider、日期、指标 diff 与结论写入变更 PR/工单；任一条件不满足则阻断生效并回滚变更。

### 6.5 分歧与反馈的校验/错误码

- 分歧：`GET /api/eval/disagreements?status=open|resolved&suite=&limit=&cursor=`（默认 open，非法 status 422）；项目分歧仅项目 owner 可见，全局（`project_id=null`）分歧所有 owner 可读；**resolve 全局分歧仅允许创建者或 CLI owner**，其他 owner 统一 404 `disagreement_not_found`；跨 owner/不存在统一 404 `disagreement_not_found`。resolved 同值重复裁决幂等返回当前对象（不改 note/resolved_at），不同值 409 `disagreement_already_resolved`。judge 运行中 `actual != human_label` 的用例会自动生成 open 分歧。
- 反馈：`target_id` 不存在或不属于该项目按类型返回 404 `version_not_found` / `decision_not_found` / `message_not_found` / `card_not_found`；`verdict`/`target_type` 非法、`note > 4000`、`correction` 非对象或 JSON 字节数 `> 4096` 返回 422 `validation_error`（`details.field` 指明字段）；decision 快捷端点 `verdict ∈ {up,down,override}`，`override` 必须带 `correction.outcome ∈ {accept,ignore,stop,would_accept,clarify}`（否则 422）。成功创建写 `project_events` `feedback.created`（`data.feedback` 为反馈摘要），不改变工单/版本/decision 状态。
- 门禁阈值仍为暂定目标（未实测），任何文档/页面不得在未跑门禁前声称已达标。

### 6.6 产物验收 Pip judge 重试与降级（W4-FIX #50）

- 版本验收的 `_run_pip_judge` 最多尝试 `MAX_JUDGE_ATTEMPTS = 3` 次（有界重试；每次调用前检查取消，取消即停止重试）。第 2/3 次在原始 prompt 后追加格式修复指令：必须输出 `PipVerdict` JSON（`verdict ∈ {pass, fail, uncertain}`，`checks` 为 3–5 条且不得为空，每条含非空 `item`/`result`/`evidence`，无 markdown 代码围栏或额外文本）。
- 结构化输出校验失败使运行时返回 `status=error` 时，运行时会保留原始模型输出在 `content`；`parse_judge_result` 会尝试从 `content` 解析合法 JSON。成功恢复时不消耗额外重试。
- 3 次尝试仍无合法输出（或运行时异常/错误）：judge 结果记录为 `status=degraded`、`verdict=uncertain`、`checks=[]`（不伪造 judge 检查项）、`attempts=3` 与最后一次错误，并写入 `limitations`。硬规则结果保持权威：
  - 硬规则 `all_passed=true`：验收仍判定 `pass`，版本可被 verified；`eval_score` 仅按硬规则检查项计算（如 `6/6`），`eval_detail.judge.status=degraded` 与限制说明保留，`eval_report` 如实展示，不产生重复卡片/事件。
  - 硬规则 `all_passed=false`：最终判定仍为 `fail`，版本/工单失败，行为与之前一致。
- 相关测试：`tests/test_pipeline_s1_05.py`（重试恢复、`status=error` 重试与 `content` 回退、持久非法 + 硬规则通过降级 verified、持久非法 + 硬规则失败保持 failed、尝试次数有界、judge 步骤同索引更新）与 `tests/test_pip_rules_s1_05.py`（degraded 聚合、无伪造检查项、eval_score 口径）。
