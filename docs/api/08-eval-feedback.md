# 08 · Eval 2.0 与反馈

> 相关：04 §6.7、架构 §10、proposal §8。Eval 2.0 分两层：产物 Eval（硬规则 + 页面验证 + 清单）与 Agent Eval（Milo/Pip/Nova/Scout + 按 Agent grant 的连接器能力）。本 API 提供套件、运行、报告、分歧与人工反馈。

## 1. 对象

### EvalSuite

```json
{
  "id": "triage-20",
  "name": "Milo 准入评估",
  "kind": "triage",
  "description": "带标答事件回放，含提示注入样本；评估 accept/ignore/stop/would_accept",
  "case_count": 20,
  "status": "ready",
  "metrics": ["f1", "explicit_request_compliance"],
  "gate": {"enabled": true, "thresholds": {"f1": 0.9, "explicit_request_compliance": 1.0}}
}
```

- `kind ∈ {triage, judge, build, concierge, connector}`；`status ∈ {ready, planned}`（P0 至少有 `triage-20`、`judge-12`；`build-5`/`concierge-8`/`connector-6` 可为 `planned`，未实现前运行返回 409 `suite_not_ready`）。`gate.thresholds` 为暂定目标（未实测）；门禁执行见 §5。

### EvalRun

```json
{
  "id": "er_...",
  "suite": "triage-20",
  "suite_kind": "triage",
  "status": "succeeded",
  "project_id": null,
  "provider_config_id": "sys_deepseek",
  "provider": "deepseek",
  "model": "deepseek-chat",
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

返回 `{items: EvalSuite[]}`（全局套件，无项目参数；当前 owner 可读）。`triage-20`、`judge-12` 状态 `ready`；其余按部署配置可能为 `planned`。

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

取消 `queued/running` 的 run：置 `cancel_requested`（worker 若在执行中尽快取消）；**202** `{"run": EvalRun}`；已终态返回 409 `eval_run_not_cancellable`；幂等重复取消返回 200 当前 run？为简单统一 **202**（若已在 cancelled 返回 200 当前 run）。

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

- `verdict ∈ {up, down, override}`；`correction.outcome ∈ {accept, ignore, stop, would_accept}`（仅 override 需要）；**201** Feedback。纠偏不重放旧事件；进入评测候选/人工复核流程（Eval 2.0）；P0 不自动改变历史 decision。

## 5. 发布门禁（Eval 2.0）

- **设计**：修改 prompt / policy / rubric / 模型 / 连接器配置前，可创建 eval_run；`triage-20` / `judge-12` 的门禁阈值不通过则阻断生效（见 architecture §6.7）。阈值是暂定目标（未实测），不得对外写成已达标。
- 本版 API 提供运行与 summary/gate 状态；**自动阻断配置变更**的实现可在 P0 后段按 Quality Scenario Q7 验收；未实现前任何变更必须由 owner 手动查看 `GET /api/eval/summary` 并记录运行 ID，不能声称门禁已生效。
- 评测报告必须写明样本量、模型、日期、限制；跨模型/跨版本对比需注明配置差异。
- 初始目标（暂定，未实测）：`triage-20` F1 ≥ 0.9、显式请求遵守率 100%；`judge-12` 误放率 ≤1/12；`build-5` 首次通过率 ≥80%；连接器硬指标 0 违规。
