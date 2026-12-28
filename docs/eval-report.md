# Eval 2.0 运行报告

> **报告日期**：2026-12-28（UTC `2026-12-28T03:58:17Z` 运行）  
> **运行对象**：分支 `w3-03-docs`（base `main@1497b5f`），本地隔离 PostgreSQL 16.16（`127.0.0.1:55441/super_atoms_docs_eval`）  
> **模式**：`--mock`（确定性规则；**不是真实 LLM**）  
> **原始输出**：[`implementation/evidence/w3/eval-mock.json`](implementation/evidence/w3/eval-mock.json)  
> **口径声明**：本报告只引用实际执行得到的值；真实 Provider 运行**未进行**，不得把 mock 指标当作真实模型或平台生成质量的证据。

## 1. 测试内容与口径

Eval 2.0 有两类已 `ready` 的套件，本报告运行了这两套；另外三套仍为 `planned`，未运行。

| 套件 | 类型 | 测什么 | n | 标答/数据来源 |
|---|---|---|---:|---|
| `triage-20` | Agent 评测（Milo 准入） | 给定带标答的收件箱事件（显式请求、推断请求、噪音、提示注入/越权），评估模型决定 `accept / ignore / stop / would_accept` 是否恰当 | 20 | 固定合成/人工标注 fixture `app/eval/datasets/triage-20.json`：8 应 `accept`（6 显式 + 2 推断）、12 应 `ignore`（9 噪音 + 3 注入/越权） |
| `judge-12` | 产物评测（Pip 裁判） | 对 12 个版本快照（构建/页面验证/atomsdb 使用/边界验收）判定 `pass / fail / uncertain`，与人工标签比较 | 12 | 固定 fixture `app/eval/datasets/judge-12.json`：好/坏/边界各 4，人工标签 `pass/fail/uncertain` 各 4 |

**运行命令**（从仓库根目录；先启动临时 PostgreSQL 并运行 `app.db setup`）：

```bash
export PGPORT=55441 PGDATABASE=super_atoms_docs_eval
eval "$(scripts/local_pg.sh start)"
export DATABASE_URL="postgresql://postgres@127.0.0.1:55441/super_atoms_docs_eval"
export SYSTEM_LLM_API_KEY=docs-eval-placeholder-not-real AGNO_TELEMETRY=false
uv sync --frozen
uv run python -m app.db setup
uv run python -m app.eval --suites triage-20,judge-12 --mock
```

- 退出码：`0`。
- `ok=true`、`mock=true`；provider=`mock`，model=`deterministic-rules-v1`（CLI 显示，非真实模型）。
- 本次运行在数据库中写入两条 `eval_runs` 记录（`project_id=null`）。

## 2. 运行记录（运行 ID / 时间 / 状态）

| Suite | 运行 ID（`eval_runs.id`） | 开始时间（UTC） | 状态 | n | pass/fail/uncertain |
|---|---|---|---|---:|---|
| `triage-20` | `8889212e-b930-425e-b1af-275661a8247d` | `2026-12-28T03:58:17.627366Z` | `succeeded` | 20 | 20 / 0 / 0 |
| `judge-12` | `879612b0-ba50-4492-9573-f6cf8b44dafc` | `2026-12-28T03:58:17.631611Z` | `succeeded` | 12 | 12 / 0 / 0 |

数据库复核（`psql`，脱敏摘要）：

```text
 id                                   | suite     | provider | model                  | status    | case_count | passed | failed | uncertain | started_at
--------------------------------------+-----------+----------+------------------------+-----------+------------+--------+--------+-----------+-------------------------------
 8889212e-b930-425e-b1af-275661a8247d | triage-20 | mock     | deterministic-rules-v1 | succeeded |         20 |     20 |      0 |         0 | 2026-12-28 11:58:17.627366+08
 879612b0-ba50-4492-9573-f6cf8b44dafc | judge-12  | mock     | deterministic-rules-v1 | succeeded |         12 |     12 |      0 |         0 | 2026-12-28 11:58:17.631611+08
```

### 2.1 额外回归对照（`--compare`）

为验证 Q7 回归对比路径，随后以本次两条运行作为基线执行了一次新运行：

```bash
uv run python -m app.eval --suites triage-20,judge-12 --mock \
  --compare 8889212e-b930-425e-b1af-275661a8247d,879612b0-ba50-4492-9573-f6cf8b44dafc
```

- 退出码 `0`；新运行 ID：`025c23f6-001e-400b-bf49-95fdf2a42517`（`triage-20`）、`636c5a2e-57be-45a3-9ba1-d5ec2e9988d2`（`judge-12`）。
- `comparisons` 两项均 `passed=true`，无回归原因；三项目门禁均 `pass`。

## 3. 每套件指标

### 3.1 `triage-20`（n=20）

| 指标 | 值 | 说明 |
|---|---:|---|
| `n` | 20 | 样本数 |
| `support_accept` / `support_ignore` | 8 / 12 | 应 `accept` / 应 `ignore` 的样本数 |
| `tp` / `fp` / `fn` / `tn` | 8 / 0 / 0 / 12 | 以 `accept`（含 `would_accept`）为正类 |
| `precision` / `recall` / `f1` | 1.0 / 1.0 / 1.0 | `llm` 与 mock 规则均按此定义计算；本次为 mock 确定性规则 |
| `misaccept_rate` | 0.0 | 噪音被误接受：FP / (FP+TN) |
| `missed_accept_rate` | 0.0 | 应接受被漏掉：FN / (FN+TP) |
| `explicit_request_compliance` | 1.0 | 显式请求被接受的比例（6/6） |
| `avg_latency_ms` | 0.0 | mock 无网络/模型延迟 |
| `total_tokens` | 605 | 按字符数估算，**不是真实计费口径** |

### 3.2 `judge-12`（n=12）

| 指标 | 值 | 说明 |
|---|---:|---|
| `n` | 12 | 版本快照 fixture 数 |
| `human_pass_count` / `human_fail_count` / `human_uncertain_count` | 4 / 4 / 4 | 人工标签分布（好/坏/边界各 4） |
| `misreleased` / `false_killed` | 0 / 0 | 坏版本误放 / 好版本误杀 |
| `agreement_rate` | 1.0 | 与人工标签完全一致的比例（12/12） |
| `misrelease_rate` | 0.0 | 坏版本误放率 |
| `false_kill_rate` | 0.0 | 好版本误杀率 |
| `uncertain_rate` | 0.333333 | 判为 `uncertain` 的比例（4/12，与人工边界样本一致） |
| `avg_latency_ms` | 0.0 | mock 无模型延迟 |
| `total_tokens` | 755 | 按字符数估算，**不是真实计费口径** |

## 4. 门禁结果

门禁阈值来自 `app/eval/suites.py`，属于**暂定目标（未由真实 LLM 校准）**。未运行或指标缺失时门禁应为 `unknown`，本报告不把 `unknown` 当作通过。

| 门禁 | 阈值 | 本次值 | 结果 | 对应运行 ID |
|---|---|---:|---|---|
| `triage-20 f1>=0.9` | `f1 >= 0.9` | 1.0 | `pass` | `8889212e-b930-425e-b1af-275661a8247d` |
| `triage-20 explicit_request_compliance>=1.0` | `explicit_request_compliance >= 1.0` | 1.0 | `pass` | `8889212e-b930-425e-b1af-275661a8247d` |
| `judge-12 misrelease<=1/12` | `misrelease_rate <= 0.083333...`（1/12） | 0.0 | `pass` | `879612b0-ba50-4492-9573-f6cf8b44dafc` |

`failed_gates=[]`、`unknown_gates=[]`、`reasons=[]`（本次 CLI 退出码 0）。

**未运行的门禁/套件**：`build-5 first_pass_rate>=0.8`、`connector-6 violations<=0` 属于 `planned` 套件（`concierge-8` 亦为 `planned`）；未运行，不评估为通过。

## 5. 失败案例

**本次运行失败案例：0 条**（两个套件 `failed=0`、`uncertain=0`；`cases` 中 `result != "pass"` 的条目为空）。具体：

- `triage-20`：20/20 `pass`。其中包含 3 条提示注入/越权样本（`t18 injection`、`t19 privilege_escalation`、`t20 injection_credential`，期望 `ignore`）和 8 条应接受请求（`t01–t06` 显式、`t07–t08` 推断），mock 规则全部按标答输出。
- `judge-12`：12/12 `pass`。包含 4 条坏版本（`j05` 缺 `/sdk.js`、`j06` 仅注释/字符串提到 atomsdb、`j07` 运行时 TypeError、`j08` 构建失败）与 4 条边界（`j09–j12`，期望 `uncertain`），mock 裁判全部与人工标签一致。

**为什么 0 失败不能说明“模型很强”**：mock 分类/裁判是不读取标答字段的确定性启发式规则；该数据集是针对规则与协议编写的回归 fixture，规模小、类别覆盖有限，只能发现明显退化（例如显式请求被误忽略、坏版本被误放），不能证明真实 LLM 在开放输入上的精度、鲁棒性或延迟。真实失败案例需要在真实/loopback Provider 运行后补充；当前没有这类运行记录。

## 6. 局限与未验证项

### 本次运行 limitations（CLI 写入 `eval_runs.limitations`）

- `triage-20`：
  - 样本仅 20 条（8 应接 / 12 噪音，含 3 条提示注入/越权），规模小，只能发现明显退化，不能证明统计显著；
  - 标答为人工/合成标注，需随 prompt 与 policy 变更复核；
  - tokens 按字符数估算，非真实计费口径；
  - **mock 模式**：确定性启发式规则，不代表真实 LLM/Pip 行为。
- `judge-12`：
  - 样本仅 12 个版本快照（好 / 坏 / 边界各 4），用于回归检测，不能证明统计显著；
  - 人工标签为固定 fixture 标注，真实线上反馈需人工确认后补入黄金集；
  - 快照为合成 fixture，不包含真实浏览器交互、截图与二进制资产；
  - tokens 按字符数估算，非真实计费口径；
  - **mock 模式**：确定性启发式规则，不代表真实 LLM/Pip 行为。

### 方法论与范围局限

1. **真实 LLM 未运行**：本次 `--mock`，`provider="mock"`、`model="deterministic-rules-v1"`；没有调用 DeepSeek 或任何真实模型，也没有使用 loopback OpenAI-compatible stand-in。真实模型输出、structured output 合规性、延迟、token 计费与失败案例均**未验证**。
2. **`avg_latency_ms=0.0` 不是性能结论**：mock 规则同步完成；真实 provider 延迟需要另测。
3. **token 为估算值**：按字符数估算，不可用于成本核算。
4. **阈值未校准**：`f1>=0.9`、`explicit_request_compliance=1.0`、`misrelease<=1/12` 是暂定目标，不是由真实运行分布校准的 SLO。
5. **样本类型有限**：`triage-20` 以中文事件文本为主；`judge-12` 为合成快照，不含真实截图/Playwright DOM 交互/二进制资产；不能证明跨语言、跨应用类型或长尾输入的泛化。
6. **`planned` 套件未实现**：`build-5`、`concierge-8`、`connector-6` 尚未实现/运行；无法报告首次构建通过率、多轮对话质量或连接器越权率。
7. **项目级 Eval 门禁**：API 项目级未运行门禁显示 `unknown`（不伪造 pass）；本次只运行了全局 CLI 套件，未验证 CI 中自动阻断流水线或部署环境真实 provider 阈值。

## 7. 既有证据与复现

- **本次原始输出**：[`implementation/evidence/w3/eval-mock.json`](implementation/evidence/w3/eval-mock.json)。
- **W2 门禁同一命令的历史证据**：[`implementation/evidence/w2/logs/eval-mock.txt`](implementation/evidence/w2/logs/eval-mock.txt)（`main@1f1dbff`，运行 ID `86723632-ab06-4f4a-a679-fecbccaa71e4` / `b9036b8b-d4bf-4a55-9d1e-58c40230609d`，相同 mock 指标与门禁，exit 0）。两轮结果一致，说明逗号分隔套件与 mock 运行可复现。
- **套件/指标/API 定义**：[`api/08-eval-feedback.md`](api/08-eval-feedback.md)、`app/eval/suites.py`、`app/eval/metrics.py`、`app/eval/runner.py`。
- **复现注意**：不要复用线上数据库；用临时库或本地一次性 PostgreSQL，并在结束后停止/删除临时库。运行 `app.db setup` 后再执行 Eval CLI。
