# W8-B 项目三页 + Issues 看板/依赖图 + Issue 抽屉证据

## 范围

- `/projects`：副标题、原型列宽 `minmax(0,1fr) 78px 86px 104px 96px 116px`、行圆角 16px / padding 13 16 / 阴影 `0 4px 14px rgba(104,62,38,.035)`，行内无 Issues/工作台按钮。
- `/projects/:id`：6 个独立浅底 stat 格（项目 KEY / 标签 / 关联会话 / 当前分支 / 当前版本 / ISSUE 分布，3×2 gap 8，移动 2 列）；项目背景白卡 r16、可折叠 + 内联编辑。
- `/projects/:id/issues`：看板列 `#F8F3ED` 无边框 r16 p10；Issue 卡 r14、标题 2 行截断、优先级条、标签、负责人、依赖/验收 meta、移除工作量 pt。依赖图铺满容器、节点 164×92、同层 >3 换子列、页面滚动可见底部节点，保留边/箭头/图例（已完成虚线）。
- Issue 抽屉：400px / max-width 92vw、无遮罩；标题双击或铅笔/F2 行内编辑（`PATCH /api/issues/{id} {title}`）；状态/优先级/负责人行内自动保存；标签/被依赖只读；描述只读；验收项可增删勾选并即时保存；底部 sticky「在工作台查看 / 关闭」。移除分支、工作量、依赖编辑、派发、关联 Tickets、表单保存按钮。

## 截图

所有截图使用 `frontend/dist` 生产构建 + `pnpm preview` 代理到本地 mock 后端 `frontend/mock/server.mjs`（`pnpm mock`），数据通过公开 API 写入（3 个项目、8 个 Issue、2 个会话），不调用真实 LLM、不改 `app/`。

| 文件 | 页面 / 状态 | 视口 |
|---|---|---|
| `01-projects-1440x900.png` / `01-projects-390x844.png` | 项目列表 | 1440×900 / 390×844 |
| `02-project-detail-1440x900.png` / `02-project-detail-390x844.png` | 项目详情（6 个 stat 格 + 背景） | 同上 |
| `03-issues-board-1440x900.png` / `03-issues-board-390x844.png` | Issues 看板 | 同上 |
| `04-issue-drawer-1440x900.png` / `04-issue-drawer-390x844.png` | Issue 抽屉（无遮罩、自动保存控件） | 同上 |
| `05-issues-dag-full-1440x900.png` / `05-issues-dag-full-390x844.png` | 依赖图全图（5 层、8 个 Issue） | 同上 |
| `06-issues-dag-scroll-1440x900.png` / `06-issues-dag-scroll-390x844.png` | 依赖图滚动到底部节点（P2-8）可见 | 同上 |

`capture-report.json` 记录视口加载的 console/page error（`console: []`）、关键计算样式与几何：行 r16 / 阴影 / padding、stat 格 r10、看板列 `rgb(248,243,237)` r16 无边框、卡 r14、抽屉 400px 无 scrim 且内容无需滚动（scrollHeight = clientHeight = 843）、DAG 容器 1040 / canvas 1006×360 / 节点高 92 / 8 个节点 / 底部节点在 900 与 844 视口内可见。

## 验证（最后编辑后运行）

```text
$ pnpm typecheck
tsc -b --pretty false
# exit 0

$ pnpm test
Test Files  40 passed (40)
Tests       300 passed (300)

$ pnpm build
✓ built in 732ms
```

浏览器证据独立于组件测试；真实后端联调与发布验收不在本目录范围内。
