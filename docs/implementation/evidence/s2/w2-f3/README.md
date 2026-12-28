# W2-F3 · 智能体 / 技能 / 定时 / 连接器页面证据（GitHub #28）

- **日期**：2026-12-28
- **分支 / 基线**：`w2-f3-config-pages`（基于 `main@53270ed`，W2-01..06 已合入）
- **范围**：`frontend/src/pages/{AgentsPage,SkillsPage,SchedulesPage,ConnectorsPage}.tsx`、`frontend/src/components/config/**`、`frontend/src/lib/{config-api,config-queries}.ts`（新增）与 `lib/{types,api,error-text,format}.ts`（最小扩展）、`frontend/mock/server.mjs`（W2-F3 mock 端点）、Vitest 测试与本证据目录。
- **数据口径**：页面字段按 `docs/api/04-agents-skills.md`、`docs/api/07-providers-connectors-automations.md` 与后端实现（`app/api/{agents,skills,providers,schedules,connectors,tool_grants}.py`、`app/domain/{agents,skills,providers,connectors,schedules}.py`）对齐。**浏览器证据使用前端 mock 后端（stand-in），不是真实本地栈**；不调用真实 LLM、不调用真实 Composio、不做真实 GitHub 抓取、不产生真实 OAuth。

## 1. 静态检查（真实运行结果）

完整输出见 [`static-checks.txt`](static-checks.txt)。

| 命令 | 结果 |
|---|---|
| `pnpm install --frozen-lockfile` | 通过（零新增依赖） |
| `pnpm typecheck` | 通过，无错误 |
| `pnpm lint`（oxlint） | 通过（退出码 0；仅 `components/ui/{badge,button,message-scroller}.tsx` 既有 Fast Refresh warning，本次新增文件无 lint 警告） |
| `pnpm test`（vitest run） | **16 个测试文件 / 111 个测试全部通过**（新增 4 个测试文件 / 14 个用例；原 97 个用例保持通过，未改既有断言） |
| `pnpm build` | 通过；入口 `dist/assets/index-*.js` **376.27 kB / gzip 121.14 kB**（基线约 375 kB / 120 kB gzip，基本持平）。页面保持 lazy 分包：`AgentsPage` 29.70 kB（8.79 gzip）、`SkillsPage` 17.83 kB（5.53）、`SchedulesPage` 15.46 kB（5.06）、`ConnectorsPage` 14.39 kB（4.91）；共享 `config-queries` 13.00 kB（4.00）。唯一 >500 kB 警告来自既有 `FilesTab`（518 kB），与本次改动无关。 |

新增测试覆盖（`frontend/src/test/`）：

- `agents-page.test.tsx`（5 例）：roster/只读字段禁用/effective_model、PATCH 保存并刷新 revision/effective_model、只读字段不随 PATCH 发送、参数 JSON/密钥本地校验、422 `invalid_agent` / 422 `skill_not_installed` / 422 `invalid_grant` / 403 可读错误、技能绑定 PUT、连接器+媒体 grant（`write_policy`/`enabled`/工具勾选/默认拒绝提示）、以及「切换 Connectors→Agents 共享 query 缓存不崩」的回归用例在 `connectors-page.test.tsx`。
- `skills-page.test.tsx`（3 例）：市场卡片（分类/来源/许可/GitHub 外链）、分类+搜索查询、安装 loading→成功、`skill_fetch_failed`(502)/`skill_too_large`(413) 可读错误不伪造已安装、技能库详情/文件路径编码读取、卸载前提醒受影响 Agent（Nova、Pip）与 `owner_skill_not_found`(404)、卸载后列表联动与无绑定提示。
- `schedules-page.test.tsx`（3 例）：列表/停用态/Milo 默认提示、新建前预览 5 次（POST `/api/schedules/preview` `{cron,timezone,count:5}`）与创建、本地 cron 5 段校验、422 `invalid_schedule` 可读错误、编辑 PATCH、启用切换 PATCH `{enabled}`、run-now 202、停用时 run-now 409 `schedule_disabled`、两步确认删除与 404、空态。
- `connectors-page.test.tsx`（3 例）：工具包 Mock/不可用标识、账号 Mock/真实徽标与状态、mock 即时连接（201）、OAuth 模式（202）显示 `connector_auth` 卡片与授权链接、503 `connector_unavailable` 可读且不伪造 connected、verify 成功与失败（`connector_auth_failed`）、删除前列出受影响 grants（Scout/GMAIL_FETCH_EMAILS/write_policy）、删除级联与 404 可读错误。

## 2. 浏览器证据（mock stand-in）

### 2.1 运行环境（stand-in 声明）

- 构建产物：`pnpm build` → `vite preview --host 127.0.0.1 --port 5193`（`VITE_API_PROXY_TARGET=http://127.0.0.1:8791`）。
- API：`frontend/mock/server.mjs` 在既有 S1 mock 基础上新增 W2-F3 有状态接口（agents/skills/providers/schedules/connectors/tool-grants），文件开头注释与页面均标注不含真实 LLM/真实 OAuth/真实密钥；`PORT=8791`。
- 浏览器：本机 Google Chrome（headless，Playwright 1.63.0 驱动），视口 1440×1000。
- 原始结果：[`result.json`](result.json)（14 个 happy-flow 步骤全部通过；`happyFlowConsoleErrors=[]`、`happyFlowPageErrors=[]`）。
- 未调用真实 LLM/Composio；Mock 连接器账号始终 `is_mock=true`；Mock 安装不做真实 GitHub 抓取；Mock 定时预览返回固定 +1 天间隔（仅用于验证 UI 状态流，真实下次运行由后端 croniter 计算）。

### 2.2 Happy flow 截图

| 截图 | 验证点 |
|---|---|
| `01-connectors-initial.png` | 工具包列表：Gmail Mock 模式可用、Slack 可连接、Google Calendar 未配置；写工具「写 · 需审批」标识 |
| `03-connectors-mock-connected.png` | Mock 连接（201）成功：账号显示「Mock 账号（非真实）」+「已连接」，提示 `is_mock=true` |
| `04-connectors-oauth-card.png` | OAuth 模式（202）显示 `connector_auth` 卡片、授权链接（新标签页）、request_id/card_id、Mock 提供方提示 |
| `05-agents-config-saved.png` | Milo 修改 instructions/provider/model/params 保存成功（revision 3→4），effective_model 从 `deepseek-chat` 刷新为 `deepseek-reasoner`，source=`agent_config`；只读字段禁用；Provider 仅显示 Secret 引用名 |
| `06-agents-skill-bound.png` | 绑定已安装技能到 Milo 并保存（revision→5） |
| `07-agents-grants-edit.png` | 添加 Gmail 连接器授权（GMAIL_FETCH_EMAILS 只读 / GMAIL_SEND_EMAIL 写）+ 媒体授权（generate_image）；默认拒绝提示；写策略 `deny` 下拉与 enabled 勾选；写工具标识随策略变为「写 · deny 禁止」 |
| `08-agents-grants-saved.png` | 保存工具授权成功（revision 6，2 条） |
| `09-skills-market.png` | 技能市场卡片：官方/社区、分类、许可、GitHub 来源链接、已安装状态 |
| `10-skills-installed.png` | 安装 Frontend Design Review 成功并刷新为已安装 |
| `11-skills-library-file.png` | 我的技能库详情、元数据、文件列表；点击文件加载快照内容 |
| `12-skills-uninstall-confirm.png` | 卸载确认提醒受影响智能体：Milo（来自服务端绑定后的列表） |
| `13-skills-uninstalled.png` | 卸载成功并显示受影响智能体 |
| `14-schedules-list.png` | 定时列表（名称/cron+时区/下次运行/最近运行/启用）+ Milo 默认执行者提示 |
| `15-schedules-preview.png` | 新建表单与 cron 预览 5 次 |
| `16-schedules-created-run-now.png` | 创建定时并立即运行：写入收件箱（event id）并提示默认由 Milo 接手 |
| `17-connectors-verified.png` | 连接器账号验证通过 |
| `18-connectors-delete-confirm.png` | 删除账号前列出受影响 grants：Milo / GMAIL_FETCH_EMAILS, GMAIL_SEND_EMAIL / write_policy deny；说明不撤销外部平台 |
| `19-connectors-deleted.png` | 删除成功并显示被级联移除授权的智能体：Milo |
| `20-agents-grant-cascade.png` | 回到智能体配置：Gmail 连接器授权已随账号删除而移除，媒体授权保留（grant 与 Agent 配置联动） |

### 2.3 错误流（与 happy flow 分开录制）

这两步故意触发 4xx/5xx；浏览器 DevTools/Playwright 会把失败的网络响应记为 console error（这是浏览器行为，不是前端未捕获异常；`pageErrors=[]`）。

| 截图 | 验证点 |
|---|---|
| `21-error-503-connector-unavailable.png` | 不可用工具包连接返回 503 `connector_unavailable`，显示中文可读提示 + HTTP 503 + code，不创建账号、不伪造 connected |
| `22-error-409-schedule-disabled.png` | 停用定时任务 run-now 返回 409 `schedule_disabled`，行内显示「该定时任务已停用，请先启用后再立即运行。」+ HTTP 409 + code |

`result.json` 记录：

- `happyFlowConsoleErrors: []`、`happyFlowPageErrors: []`
- `deliberateErrorConsoleErrors`: 两条 `Failed to load resource: ... 503/409`（仅上述故意错误流产生）
- `errorFlows`: 503/409 实际渲染文本。

## 3. 验收对照（issue #28）

| 验收项 | 状态 | 依据 |
|---|---|---|
| 修改 Agent instructions/model → 保存成功并刷新 effective_model | 通过（mock 浏览器 + 单测） | `05-agents-config-saved.png`、`agents-page.test.tsx` |
| 绑定技能 / 添加 grant | 通过（mock 浏览器 + 单测） | `06`、`07`、`08`、`20`；grants 默认拒绝 / approval / deny / enabled 标识 |
| 安装/卸载技能联动（提醒受影响 Agent） | 通过（mock 浏览器 + 单测） | `10`–`13`；Catalog 与已安装状态刷新、卸载级联移除绑定 |
| 创建 schedule 并 run-now（cron+timezone 预览 5 次） | 通过（mock 浏览器 + 单测） | `14`–`16`；Milo 默认提示；run-now 202/409 |
| 连接 mock 连接器、verify、删除账号显示受影响 Agent | 通过（mock 浏览器 + 单测） | `03`、`17`–`20`；OAuth 链接卡片 `04`；503 不伪造连接 `21` |
| 错误（422/403/409/503）有可读提示 | 通过（单测覆盖 422/403/409/413/502/503；浏览器覆盖 503/409） | `error-text.ts` 映射 + 各页面 ErrorBanner/ErrorNote；`agents-page.test.tsx`、`skills-page.test.tsx`、`schedules-page.test.tsx`、`connectors-page.test.tsx`、截图 `21`/`22` |
| 密钥从不显示/禁止输入明文；system provider 只读 | 通过（代码 + 单测 + 浏览器） | 无明文 key 输入框；Provider 仅显示 `api_key_ref` 引用名；模型参数本地拒绝 `api_key/secret` 字段；system Provider 在选择器标注「系统 · 只读配置」且无编辑入口 |
| API 字段严格按 docs/api/04/07 | 通过（字段按契约与后端 schema 核对） | `config-api.ts` / `types.ts`；后端 `schemas_agents.py`、`schemas_skills.py`、`schemas_always_on.py`、`schemas_connectors.py` 字段一致 |
| `pnpm build` / `pnpm test` 通过；无 console error | 通过 | `static-checks.txt`；`result.json` happy flow console/page errors 为空 |

## 4. 已知边界 / 未验证项

- 未在真实本地后端栈（FastAPI + PostgreSQL + worker）上跑本页浏览器流程；字段/端点按 `docs/api/04/07` 与后端源码核对，并用 Vitest mock 精确断言请求路径与 body。需要真实后端联调时可直接复用 `frontend/src/lib/config-api.ts`。
- 真实 Composio/OAuth、真实 GitHub 技能抓取、真实 LLM 调用均未触发（任务约束禁止）；mock 流程只验证 UI 与契约交互。
- 定时预览在 mock 中为固定 +1 天占位；真实 cron/timezone 计算由后端 `app/domain/schedules.py` 提供（既有 W2-03 后端测试覆盖）。
- Provider 的创建/编辑/测试/设默认页面不在 W2-F3 范围（任务未要求 Provider 管理页），本页只读消费 `GET /api/providers` 并展示 system Provider 只读标识。
- `pnpm build` 的 >500 kB chunk 警告来自既有 `FilesTab`（F1 范围），本次未改。
