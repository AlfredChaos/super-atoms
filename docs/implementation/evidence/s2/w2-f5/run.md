# W2-F5 · 会话 / 全量卡片 / 动态头像 / 队列与附件完整化（GitHub #30）

- **分支**：`w2-f5-chat-cards`（base `main` @ `723e8d7`）
- **范围**：`frontend/**`（ChatPane、卡片、OverviewTab、附件 chips、contract/types/queries、mock server、测试）+ 本证据目录；未改 `app/`、`builder_sandbox/`、`deploy/`、CI，未改 F1 画布/文件/预览 tab、F2 项目/Issue、F3/F4 Agents/Skills/Eval/Connectors 页面。
- **日期**：2026-12-28
- **验证环境**：macOS arm64，Node v26.8.1，pnpm 10.11.0，Chromium headless（1440×900）。

## 1. 验证命令与结果

| 命令 | 结果 |
|---|---|
| `pnpm install --frozen-lockfile` | 通过（无新增依赖，lockfile 未变） |
| `pnpm typecheck` | 通过（`tsc -b --pretty false`） |
| `pnpm build` | 通过；`index-*.js` **376.49 kB / gzip 121.17 kB**（预算 ≤500 / ≤150）；`OverviewTab` 13.93 kB / 4.52 kB；`WorkspacePage` 94.82 kB / 28.20 kB；`BotAvatar` 86.80 kB / 35.76 kB |
| `pnpm test` | **13 files / 108 tests passed**（基线 12 files / 97 tests；新增 11 项，未删除/未放宽任何既有断言） |
| `pnpm lint` | 通过（仅 5 条既有 `src/components/ui/*` Fast Refresh warnings；新增/修改文件 0 warning） |

构建既有警告：`FilesTab-*.js` 518.06 kB（CodeMirror，F1 范围，既有超 500 kB 警告，未改动）。

### 构建 chunk（本次）

| 文件 | raw | gzip |
|---|---|---|
| `index-*.js`（entry） | 376.49 kB | 121.17 kB |
| `WorkspacePage-*.js` | 94.82 kB | 28.20 kB |
| `BotAvatar-*.js` | 86.80 kB | 35.76 kB |
| `OverviewTab-*.js` | 13.93 kB | 4.52 kB |
| `PreviewTab-*.js` | 15.64 kB | 5.14 kB |
| `CanvasTab-*.js` | 246.56 kB | 84.41 kB |
| `FilesTab-*.js`（既有警告） | 518.06 kB | 173.88 kB |

## 2. 实现内容（按 issue 验收项）

### 2.1 CardRegistry 全量 10 类 + SSE 去重
- 10 类全部由 `frontend/src/components/cards/registry.ts` 注册并渲染：`approval`、`question`、`connector_auth`、`tool_result`、`schedule_created`、`eval_report`、`preview`、`decision`、`system_problem`、`suggestion_chips`；未知 kind 走 `UnknownCard` 安全降级。
- `approval`：首行「影响范围」、证据折叠、可选备注、`approve / always_allow / deny` 走 `POST /api/requests/{id}/respond`，展示幂等/已回答/过期/取消结果。
- `question`：单选、多选、自由文本、必填校验；`action="answer"`。
- `connector_auth`：授权链接、状态 badge（pending/connected/error/expired/cancelled 等）、`complete/cancel`；新增 `CardActions.refreshRequest`，pending 期间每 4s 轮询 `GET /api/requests/{id}` 兜底，SSE `card.updated` / `request.updated` 仍实时合并；完成后显示「已连接」。
- `decision`：新增证据（`evidence` 字符串或数组）展示。
- `tool_result`：成功/失败、摘要、详情、错误、耗时；`schedule_created`：下次运行、`schedule_id`、暂停态、跳转 `/schedules`。
- `system_problem`：`retry`（带 `retry_target`）/`dismiss` 调用 `POST /api/cards/{id}/actions`；不可重试/终态正确隐藏。
- `suggestion_chips`：点击 chip 通过 `POST /conversations/{cid}/messages` 发送；失败显示错误。
- SSE：`message.created/updated`、`card.created/updated` 按 id upsert，payload 浅合并；补充重放同一 id 不重复渲染的测试（`events-cache.test.tsx`）。

### 2.2 会话输入
- **附件上传**：恢复回形针按钮，隐藏 `<input type="file" multiple accept=…>`；白名单 PNG/JPEG/WebP/GIF + text/plain + text/markdown（25MB/个），最多 4 个（取 `session.limits.message_attachments` 与 4 的最小值）。
- 上传流程：`POST /api/projects/{pid}/assets`（multipart：`file`、`purpose=message`、`place_on_canvas=false`）→ 202 pending/processing → 轮询 `GET /api/assets/{id}`（350ms 间隔、25s 超时，有 AbortController 可移除取消）直到 `status=ready`；失败 chip 可移除。
- **预览 chip**：图片用本地 blob 预览（不可用时回退缩略图/图标）、文本/文件显示文件名与就绪状态；支持移除；发送中/未就绪禁用发送。
- **vision=false 提示**：当前会话未声明 `model_capabilities.vision=true` 时，附图片会显示「当前模型不支持图片理解（vision=false）…」提示（文案说明按元数据引用，不伪装图像理解）。
- 发送携带 `attachment_ids`（无附件时不带字段，兼容既有契约测试）；消息展示图片缩略图 + 文本附件 chip，可点开 `/api/assets/{id}/content`。
- **queued 编辑/取消**：仅 queued 显示编辑/删除；编辑器可改内容并移除/新增附件（仅变更或原有附件时发送 `attachment_ids`）；取消走 `DELETE /api/messages/{id}`。
- **STOP / 正在停止**：点击后按钮、页头与 composer 提示进入「正在停止…」且禁用；收到响应且运行结束（或排队消息取消）后恢复/隐藏；保留草稿版本时在通知与持久 banner 显示 `已停止：草稿版本 Vn 已保留（id）`。
- **运行中追问提示排队**：`运行中 · 新消息会排队`（`data-testid="queue-hint"`），发送后排队消息显示 `队列 #n`、编辑/删除。
- **失败重试**：`failed` 用户消息重试会保留原 `attachment_ids` 重新入队。

### 2.3 名册与概要 tab
- 会话团队：优先 `overview.team`（后端按 `conversation_id` 返回会话团队），**Milo 固定**（缺失时自动补在首位，标记「固定」）；队列表为空时回退四 Bot。
- 六状态：继续用 `open-bot-avatar` + `avatarState` 映射（`idle/thinking/working/waiting/blocked/done`），reduced-motion 下 `still/reducedMotion` 静态 SVG（既有单测覆盖并保留）。
- 每行 `<a href="/agents?agent=<key>">` 点击进入配置入口；`title` + 悬浮/聚焦详情卡（角色、状态、可调度、待你处理数量）；头像角标 +「Needs you」标签（由 `overview.needs_you` 结合 SSE `ticket/request/run.step` 映射到 agent；刷新无 SSE 历史时保守归属 Milo）。
- 概要 tab：当前分支/当前版本（优先会话 `current.version_id`，否则 head 回退）、**逻辑版本树**（按 `version_tree.nodes/edges`，父版本缩进/父版本号、当前基线标记、状态/分支/摘要）、会话团队、Needs you（可点击跳转对应会话）、最近动态；发布状态保留。
- 会话 tab 既有 Needs you `?` 角标保留。

### 2.4 测试
新增/更新测试：
- `frontend/src/test/chat.test.tsx`：附件上传→chip→发送 `attachment_ids`→消息缩略图；pending→ready 轮询与禁用发送；不支持类型与 4 个上限；STOP 进行中「正在停止」+ 草稿保留；带附件重试；queued 消息附件编辑；运行中排队提示。
- `frontend/src/test/cards.test.tsx`：10 类卡片注册与渲染冒烟；decision 证据；connector_auth 轮询 + 回调完成状态；tool_result 详情/错误/耗时；schedule 链接。
- `frontend/src/test/overview.test.tsx`（新增）：会话团队 Milo 固定、六状态随 SSE、Needs you 角标、hover 详情、配置链接、版本树/当前分支/版本、此需求链接、reload 归属 Milo 回退。
- `frontend/src/test/avatar.test.tsx`：SSE 驱动 `idle→thinking→working→waiting→done` 与重复 seq 忽略。
- `frontend/src/test/events-cache.test.tsx`：消息/卡片重放同 id 不重复、payload 增量保留。
- `frontend/src/test/fixtures.ts`：`SESSION.model_capabilities = { vision: false }`；`frontend/src/test/mock-api.ts`：MockRequest 支持 `FormData` body。

## 3. 浏览器证据（mock stand-in）

- **说明**：以下全部基于 `frontend/mock/server.mjs`（内存 mock API/SSE，无真实 LLM、无真实后端/外部付费服务），是 stand-in 证据，不是真实后端联调。
- 运行：`MOCK_PORT=8901 node frontend/mock/server.mjs` + `VITE_API_PROXY_TARGET=http://127.0.0.1:8901 pnpm dev --port 5191 --strictPort`；oms headless Chromium 1440×900。
- 种子：`POST /api/mock/demo-cards`（mock-only）在打开的 SSE 连接期间创建「全量卡片演示」会话，返回 10 类卡片；随后通过 UI 真实点击操作。
- 截图位于本目录（`01`–`11`），机器结果 `result.json`。

| 文件 | 场景 |
|---|---|
| `01-overview.png` | 概要 tab：会话团队（Milo 固定、Nova waiting + Needs you 3 角标）、版本树 V1、Needs you 3、最近动态 |
| `02-cards-top.png` / `03-cards-bottom.png` | 全量 10 类卡片渲染（时间线顶部/底部，各卡片 id 唯一） |
| `04-cards-interacted-top.png` / `05-cards-interacted-bottom.png` | 批准、回答问题（单选+多选+自由文本）、连接器完成、system_problem 重试后的状态 |
| `06-attachments-vision.png` | 图片 + 文本附件 chip 已就绪（2/4）、vision=false 提示 |
| `07-attachment-sent.png` | 发送后消息展示图片缩略图 + 文本附件引用 |
| `08-queued.png` | 运行中追问排队：`队列 #2`、排队中、编辑/删除、`运行中 · 新消息会排队`、STOP |
| `09-stopping.png` | 点击 STOP 后 350ms mock 异步窗口内：「正在停止…」按钮/页头/composer 提示 |
| `10-stopped-draft.png` | STOP 完成：两条用户消息已取消、系统提示、`已停止：草稿版本 V3 已保留` banner、版本树 V2 当前 + V3 草稿 |
| `11-overview-draft.png` | STOP 后概要 tab 版本树含 V3 草稿（head/current 仍为 V2） |

**机器断言（`result.json`）**：
- `consoleErrorsExcludingAbortedSse = 0`、`failedHttpRequests = 0`（仅 1 条导航/热更新时的 SSE `ERR_ABORTED`，已按既有口径排除）、页面 `pageerror = 0`。
- DOM 唯一卡片 id 14 个（10 类演示卡 + 流水线新增 decision/eval_report/preview/approval），10 个 frozen `card-kind` 全部出现。
- 消息：2 条用户消息均 `cancelled`，bot 消息 `completed`，系统消息渲染；`stoppedDraft` 文本含 `草稿版本 V3 已保留`；版本节点 3 个（V1 verified、V2 verified current、V3 draft）。
- 1440×900 下无横向溢出（`bodyScrollWidth <= viewportWidth`）。

## 4. 偏差 / 未验证项

1. **vision 能力字段**：冻结的 `GET /api/session` 未返回模型能力；前端新增可选类型 `model_capabilities?: { vision?: boolean }`，缺省按 `false` 显示提示（与 docs/api/07 示例默认 `vision:false` 一致）。若后端后续返回 `vision:true` 即自动隐藏提示；需后端确认字段名。
2. **附件就绪等待**：前端对上传后的 `pending/processing` 采用有界轮询（350ms，25s 上限），未把 SSE `asset.updated` 合并进草稿 chip；服务端需保证上传 job 会推进到 `ready`（mock 用 150ms 定时器模拟）。
3. **点击进入配置**：名册链接指向 `/agents?agent=<key>`（AgentsPage 归 F3/F4，未修改页面；当前占位页可打开，尚不消费 `agent` 参数）。
4. **Needs you 归属**：实时链路用 SSE `ticket.updated.agent_key` / `run.step.agent_key` 映射；刷新后无 SSE 历史时无法从 `overview.needs_you` 得知 agent，保守归属 Milo（管家/接待）。服务端若在 `needs_you` 增加 `agent_key` 可消除该回退。
5. **mock 行为**：`POST /api/mock/demo-cards` 与 STOP 路由 350ms 延迟仅用于演示/证据；mock 在 STOP 时创建一个 `draft` 版本用于展示「保留草稿版本可见」，真实后端由 ADR-0014 的 Worker 取消语义决定（接口字段一致）。
6. **reduced motion**：由 `avatar.test.tsx` 单测验证（`prefers-reduced-motion` 变化触发 `still/reducedMotion`），未单独截浏览器静图。
7. **真实后端**：未启动真实 FastAPI/Worker 栈联调（任务不要求调用 LLM）；所有浏览器断言基于 mock stand-in。
8. **既有测试断言**：未修改/删除任何既有断言；`fixtures.ts` 仅追加 `model_capabilities` 字段。
