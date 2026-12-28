# W2-F2 证据 · 项目列表 + Issues 看板 / 依赖 DAG / Issue 抽屉

- 基线：`main@723e8d7`（W2-01 Issues 后端已合入）
- 分支：`w2-f2-projects-issues`
- 日期：2026-12-28
- 环境：macOS arm64，Node 22 / pnpm 10.11 / Vite 8 + React 19 / `ego-browser v2.3.1`
- 后端替身：**mock server**（`frontend/mock/server.mjs`，:8791，内存状态，无 LLM）。真实 FastAPI 后端未启动；接口按 `docs/api/02-projects-issues.md` / `docs/api/10-events-sse.md` 对齐 W2-01 代码核对，但浏览器证据全部来自 mock，已标注为 stand-in。

## 浏览器证据（stand-in mock）

启动命令（唯一端口，收尾已清理）：

```bash
# 终端 1
cd frontend && MOCK_PORT=8791 node mock/server.mjs

# 终端 2
cd frontend && VITE_API_PROXY_TARGET=http://127.0.0.1:8791 pnpm dev --port 5179 --strictPort
```

浏览器用 `ego-browser` 操作 `http://localhost:5179`；页面内注入了 `error` / `unhandledrejection` / `console.error` 收集钩子，最终 `window.__errs === []`（无 console error）。

| 截图 | 操作 / 观察 |
|---|---|
| `01-projects-list.png` | `/projects` 初始：项目名称、key、状态、优先级、Issue 进度 `1/4 · 25%`、更新时间、默认徽标、Issues / 工作台入口 |
| `02-projects-created-default.png` | 新建「春山烘焙 · 新品页」（简介、优先级 P2、标签 烘焙/官网）→ 设默认；两行分别显示 `1/4` 与 `0/0`，默认徽标切到新项目，原项目出现「设为默认」 |
| `03-issues-board.png` | `/projects/p_demo/issues`：Project key/默认徽标/状态/优先级/当前分支 `main`/当前版本/Issue 分布 `1/4`；四列看板（待办 / 进行中 / 待验收 / 已完成），阻塞卡片带「阻塞」徽标 |
| `04-new-issue-validation.png` | 新建 Issue 空标题提交：Zod 校验显示「标题不能为空」，未发 POST |
| `05-new-issue-blocked-drawer.png` | 新建 SA-5「评价系统接口与列表」分配 Nova、依赖 SA-3、标签/estimate/branch/验收清单；自动打开抽屉并显示「已阻塞：等待 1 项依赖完成 SA-3」，派发按钮禁用 |
| `06-board-drag-status.png` | 真实指针拖拽 SA-3 从「待办」到「已完成」；SA-3 落入已完成列，SA-5 阻塞徽标消失（派生 blocked 更新），PATCH 持久化 |
| `07-drawer-ready.png` | 打开 SA-5：依赖全部完成，显示「依赖已全部完成，可派发。」 |
| `08-dispatch-ticket-feedback.png` | 点击派发：显示 `已派发 · 事件 ev_… · 已入队`，状态由 SSE/查询刷新为「待验收」，状态下拉同步为 `in_review` |
| `08b-dispatch-tickets-scrolled.png` | 抽屉滚动到底部：关联 Tickets 显示 `已完成 / 来源 manual / 结果 delivered` |
| `09-drawer-edited.png` | 抽屉修改 SA-2 标签（前端，表单，已评审）、工作量 5、勾选验收项 1 → 保存修改成功（「已保存」） |
| `10-issues-dag.png` | 依赖图：`@dagrejs/dagre` 分层 + `@xyflow/react`；层标 `L1 · 1 项` / `L2 · 1 项` / `L3 · 2 项可并发` / `L4 · 1 项`；进行中节点 SA-2 与相关依赖边高亮 |
| `11-narrow-board-list.png` | 760px 视口：`narrow-shell` 生效，四列降级为单列列表（四列均 `x=24, width=712`，纵向堆叠） |
| `12-sse-live-update.png` | 不经过 React 事件，直接 `PATCH /api/issues/i_demo_4 {status:"in_progress"}`；SSE `issue.updated` 到达后 SA-4 从待办列移到进行中列 |

关键浏览器观测（来自脚本 stdout）：

- 拖拽后列内容：`todo=[SA-5, SA-4]`、`in_progress=[SA-2]`、`done=[SA-1, SA-3]`，之后 SA-5 阻塞徽标消失。
- 派发后抽屉：`header: SA-5 待验收`、`statusSelect: in_review`、`tickets: 已完成 / 来源 manual / 结果 delivered`。
- DAG 层：`['L1 · 1 项', 'L2 · 1 项', 'L3 · 2 项可并发', 'L4 · 1 项']`。
- `window.__errs = []`（最终场景）。
- 备注：`ego-browser` 的 `page.dragAndDrop`（HTML5 拖放）不触发 `@dnd-kit` 的 PointerSensor；改用真实鼠标 `mouse.move → down → move(steps) → up` 完成拖拽，说明见 `06-board-drag-status.png`。

## 自动化验证

最后一次改动后运行（`cd frontend`）：

```bash
pnpm install          # 已添加 @dnd-kit/core@6.3.1、@dagrejs/dagre@3.1.5（lock 已更新）
pnpm typecheck        # 通过
pnpm lint             # 通过（仅 5 条既有 ui/ 组件 only-export-components warning）
pnpm test             # 19 files / 126 tests 全部通过
pnpm build            # 通过
```

### 测试覆盖（新增/相关）

- `src/test/issue-dag.test.ts`：dagre 分层输入输出、层标 `L · n 项可并发`、边方向/高亮、缺失 layers/edges 回退、空输入。
- `src/test/issue-board.test.ts`：看板拖拽 `active/over → status` 映射（列/卡片/同列/未知）、分组排序、分布计数、负责人标签。
- `src/test/issue-forms.test.ts`：Zod 项目/Issue 表单校验（标题、Agent 必选、分支、estimate、标签数/长度、验收项、create vs patch body）。
- `src/test/issues-page.test.tsx`：项目头/看板渲染、阻塞派生、抽屉保存、依赖增删、派发与 Ticket 反馈、新建 Issue 表单、DAG 分层渲染。
- `src/test/issue-move.test.tsx`：看板状态乐观更新 + API 失败回滚（board / dag / detail 三个缓存）。
- `src/test/projects-page.test.tsx`：项目列表 tags/进度、设默认、新建项目 Zod 校验与 POST body/跳转。
- `src/test/issues-sse.test.tsx`：SSE `issue.updated` / `issue.dependencies.updated` / `issue.dispatched` / `ticket.created` 缓存合并与失效。

### Bundle 数字（`pnpm build`）

- 入口 `index-*.js`：**380.91 kB raw / 122.03 kB gzip**（README 预算 ≤500 / ≤150；基线 375.30 / 120.73，增幅来自共享 queries/contract/event-bridge 的 issue 支持）
- 懒加载：`ProjectsPage` 8.69 / 3.23 kB；`ProjectIssuesPage` 80.09 / 23.11 kB；`IssueDag`（`@xyflow/react` + dagre 布局）55.32 / 18.69 kB；`issue-forms`（zod，与现有表单共享）87.44 / 25.09 kB。
- `FilesTab` 518.06 kB 超过 Vite 500 kB 提示为既有代码（W2-F1），本次未改。

## 范围 / 偏差 / 未验证

- **改动文件**：前端新增 `pages/ProjectIssuesPage.tsx`、`components/issues/{IssueBoard,IssueDag,IssueDrawer,NewIssueForm}.tsx`、`lib/{issue-board,issue-dag,issue-forms,issue-cache}.ts` 与 7 个测试；扩展 `pages/ProjectsPage.tsx`、`App.tsx` 路由、`AppShell.tsx` 窄屏（仅 `/projects` 与 `/projects/:id/issues` 显示单列 shell，其他窄屏仍保留原占位）、`GlobalNav.tsx` active 匹配、`lib/{types,contract,query-keys,queries,event-bridge,error-text}.ts`；`frontend/mock/server.mjs` 增加 issues/agents/set-default 端点与 4 条种子 Issue；`frontend/README.md`。
- **依赖**：按 issue 要求安装 `@dnd-kit/core@6.3.1` 与 `@dagrejs/dagre@3.1.5`（MIT，lock 已提交）。
- **Mock 偏差（stand-in）**：mock 的 Issue 创建不会自动派发（真实 W2-01 会在分配 Agent 且无阻塞时写 inbox → Fast Path）；mock 仅在手动 `POST /dispatch` 时创建 Ticket 并在 1.2s 后把 Ticket 标为 `done/delivered`、Issue 置 `in_review`，用于浏览器验收派发与 Ticket 反馈。这是为本地演示简化的替身行为，前端不依赖该时序。
- **未在真实后端联调**：未启动 FastAPI/Postgres，也未调用 LLM；前后端契约按 `docs/api/02` 与 W2-01 的 `app/api/issues.py`/`app/api/schemas_issues.py` 对齐。真实后端验收需在本地栈复核：Issue 创建自动派发与依赖完成后的 `issue.dispatched` 行为、SSE `issue.*` 投影、`GET /api/issues/{id}` 的 `tickets/dependencies` 字段。
- **窄屏**：仅验证了 `/projects/p_demo/issues` 760px 视口；`/projects` 列表本身为响应式单列，未单独截图。
- **人工验收建议**：桌面 4 列看板视觉、抽屉滚动与长列表、`/projects/:id/issues` 刷新后书签直达、真实后端 SSE 断线重连后的 issues 快照刷新。
