# W2-F4 · 控制台 + Eval 页面证据（GitHub #29）

- 日期：2026-12-28
- 分支：`w2-f4-console-eval`（基线 `main` @ `b6d43a5`）
- 范围：只改 `frontend/**` 与本证据目录；未改后端、`builder_sandbox`、`deploy`、CI，未改 F1/F2/F3/F5 页面实现。
- 未调用任何真实 LLM / 外部付费服务；浏览器证据使用 `frontend/mock/server.mjs`（**mock stand-in**，非真实后端，结果标注 mock）。

## 1. 自动检查（最后一次改动后）

| 命令 | 结果 |
|---|---|
| `cd frontend && pnpm install --frozen-lockfile` | 通过 |
| `pnpm typecheck` | 通过（无输出） |
| `pnpm lint` | 通过（0 error；仅既有 `components/ui/{button,badge,message-scroller}.tsx` 的 5 条 Fast Refresh warning，未触碰） |
| `pnpm test` | **16 test files / 124 tests passed**（新增 4 个文件 / 27 个用例：`console-page.test.tsx` 7、`eval-page.test.tsx` 4、`console-eval-helpers.test.ts` 11、`w2-event-bridge.test.ts` 5） |
| `pnpm build` | 通过（`tsc -b && vite build`，built in ~0.35s） |

Bundle（`pnpm build` 输出要点）：

| chunk | size | gzip |
|---|---|---|
| `index-*.js`（entry） | 379.75 kB | 121.89 kB |
| `ConsolePage-*.js`（lazy） | 45.84 kB | 12.75 kB |
| `EvalPage-*.js`（lazy） | 31.68 kB | 8.89 kB |

说明：首版把 console/eval hooks 放进 `lib/queries.ts` 时 entry 为 390.25 kB / 125.23 kB gzip；随后拆到 `lib/console-queries.ts` / `lib/eval-queries.ts`（仅 lazy 页面引用），entry 回落到 379.75 kB / 121.89 kB gzip（基线约 375/120）。两个页面保持 `React.lazy` 分包。

## 2. Vitest 覆盖点

- `console-eval-helpers.test.ts`：ticket stop/retry 状态映射（terminal/blocked/waitingStop）、policy 校验（accept_mode/来源/JSON/规则类型/≤100 条/≤32 KB）、memory UTF-8 64 KB 边界、gate status 映射（仅显式 `pass`/`fail`，其余含 `unknown`/缺失/未知字符串均为 `unknown`，unknown 标签不含“通过”）、tabs 分类、feedback 校验（decision override 必填 correction）。
- `console-page.test.tsx`：health ready/not_ready；Needs you 审批 + 提问 respond（确认步骤 + `Idempotency-Key`）与跳转会话卡片链接；Inbox 来源/状态筛选与决策高亮跳转；Tickets 详情 + 按 stage 显示 stop/retry + 确认/错误文案；decision override feedback body；policy 本地校验/确认保存/服务端 422；memory 确认保存 + >64 KB 本地拦截。
- `eval-page.test.tsx`：产物/Agent tabs 与 suite 过滤；planned 按钮禁用；mock run POST body；503 `provider_not_configured` 错误提示；unknown gate 明确显示“未知”；run 详情 metrics/cases/limitations/provider/model、Markdown 导出 href + 复制、从 run/case 触发 feedback（含 decision override 校验与 body）；disagreement 409 冲突 → resolve 成功 → resolved 列表；取消运行确认。
- `w2-event-bridge.test.ts`：`ticket.*`、`inbox.created`、`decision.created`、`eval.updated`、`feedback.created`、`request.*`/`card.*`（needs-you）与 `project.updated`（memory）→ TanStack Query 精确失效。
- 既有 S1 测试断言未修改；原有 97 个用例全部保持通过。

## 3. 浏览器证据（mock stand-in）

环境：`node mock/server.mjs` @ `127.0.0.1:18791`（扩展了 W2-F4 endpoints：`/health/ready`、policy/memory/needs-you/inbox/tickets/decisions、eval suites/runs/summary/report/disagreements/feedback；eval run 仅接受 `mock:true`，500ms 后写确定性结果并标注 limitations，**不调用 LLM**）；`VITE_API_PROXY_TARGET=http://127.0.0.1:18791 pnpm dev --port 15197 --strictPort`；浏览器通过 `ego-browser` 驱动。验收后进程已关闭（端口 15197/18791 已释放）。

执行过的交互（全部成功）：
1. `/console` 待你处理：点击「批准」→ 出现确认条 → 确认 → notice `已提交：批准`；会话卡片链接指向 `/projects/p_demo?conversation=…`。
2. Inbox：来源筛选 `schedule` → 列表收敛为 1 条。
3. Tickets：选择 `t_console_work` → 详情显示 assignments/requests/cards/versions → 「停止工单」确认 → notice `已请求停止；worker 收尾后工单会变为 done / stopped。`。
4. 决策 / 策略与记忆 tabs 展示 mode/outcome/reason/matched_rule/confidence、policy 表单与四文件编辑器（保存/校验由 Vitest 覆盖）。
5. `/eval`：门禁总览显示 pass/fail/unknown（未运行 = `未知`，说明“未运行或无有效结果，不能视为通过”）；勾选「使用 mock 运行」+ Agent 评测 → 运行 `triage-20` → 轮询到 `已完成`，运行详情显示 provider/model、样本量/通过/失败/不确定、limitations、metrics 表与 cases（证据/延迟/反馈按钮）；从运行详情提交版本反馈 → notice `已记录反馈 fb_…`；resolve `ed_mock_1` 后切到「已裁决」可见 resolved 项。
6. Console error 检查：新开页启用 CDP `Runtime`/`Log` 后遍历 `/console` 全部 tabs 与 `/eval`（含 tabs/run 详情），收集到 `Runtime.exceptionThrown` / console error·warning / Log error·warning 共 **0** 条（总事件 985）。

截图（`docs/implementation/evidence/s2/w2-f4/`）：

| 文件 | 内容 |
|---|---|
| `01-console-needs-you.png` | 控制台 + 系统健康（ready）+ Needs you 三类 |
| `01b-console-needs-you-confirm.png` | 审批操作确认条 |
| `02-console-inbox.png` | Inbox 来源筛选 |
| `03-console-tickets.png` | 工单详情（stop 可用） |
| `04-console-decisions.png` | 决策列表（observe / would_accept / rule / confidence） |
| `05-console-policy-memory.png` | 策略表单 + Memory 四文件 |
| `06-eval-overview.png` | Eval tabs、门禁 unknown/pass、suites、runs、feedback |
| `07-eval-run-detail.png` | mock run 详情（metrics/cases/limitations/导出/反馈） |
| `08-eval-feedback.png` | 运行触发反馈提交成功 + 反馈列表 |
| `09-eval-disagreements.png` | 已裁决分歧列表 |

## 4. 偏差 / 限制 / 未验证

- 浏览器证据为 mock stand-in；真实后端联调未在本 worker 内执行（新增字段按 `docs/api/07`/`08` 与 `app/api/schemas_always_on.py`/`schemas_eval.py` 对齐）。
- Eval run 响应不含 `version_id`（`EvalRunOut` 无此字段）；“从 runs/cases 触发 feedback 表单”实现为点击反馈按钮进入反馈区并带上运行/用例上下文、自动切到该 run 所属项目；`target_type=version` 时提供项目版本 datalist，由用户选择目标 `target_id`，不在前端臆造关联。
- OAuth 授权的完成/取消仍在会话卡片（`connector_auth` 卡）执行；控制台 Needs you 提供跳转与说明，未在控制台重复实现 OAuth 回调。
- 真实 Provider 运行失败（503 `provider_not_configured`）已用 Vitest 覆盖并在页面提示可用 mock；真实 LLM 运行未执行（按要求不调用 LLM）。
- 取消运行 UI 仅 Vitest 覆盖，未纳入浏览器脚本；真实 worker 异步 stop/retry 终态由后端事件驱动，mock 用 900ms 定时器模拟 stop 收尾。
- 窄屏沿用现有 `AppShell` 的 `<1024px` 占位提示（未改 F1/F3 共享壳层）；暗色样式未单独验收。
