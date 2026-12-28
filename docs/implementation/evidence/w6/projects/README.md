# W6-2 项目列表 + 项目详情页证据

## 范围

- `/projects` 列表按 `prototype/screenshots/apricot-paper-projects.png` 重排：kicker `PROJECTS`、H1 `项目`、右侧黑色胶囊 `+ 新建项目`、六列对齐网格（项目 / 状态 / 优先级 / 负责人 / 时间 / ISSUES），窄屏降级为卡片列表；移除行内 `Issues` 与 `工作台` 按钮，保留 `设为默认` 图标操作；整行点击进入项目详情。
- `/projects/:id` 为项目详情页：面包屑、项目状态/优先级/Key/标签/默认标记、`打开工作台` 链接、可展开/折叠的长文本「项目背景」及内联编辑（`PATCH /api/projects/:id {description}`）、概览 meta（当前分支、当前版本、Issue 分布、关联会话链接）以及复用的 Issues 看板 / 依赖图 / 抽屉。
- 工作台迁移至 `/projects/:id/workspace`；旧 `/projects/:id/issues` 重定向至 `/projects/:id`。侧栏项目点击进详情，会话链接进入工作台并同步高亮。
- 后端 `app/` 未改动；本次前端改动只使用现有 `PATCH /api/projects/{id}` 的 `description` 字段。

## 截图

| 文件 | 路由 | 视口 |
|---|---|---|
| `01-projects-list-1440x900.png` | `/projects` | 1440×900 |
| `02-project-detail-1440x900.png` | `/projects/p_demo` | 1440×900 |
| `03-projects-list-390x844.png` | `/projects` | 390×844 |
| `04-project-detail-390x844.png` | `/projects/p_demo` | 390×844 |

`console-check.json` 记录四次页面加载的 `consoleErrors` 与 `pageErrors`，均为 `[]`；`*.txt` 为对应页面的 `innerText` 快照。

## 环境与局限

- 截图使用 `frontend/dist` 的生产构建（`pnpm build`），通过 `pnpm preview --port 4173` 启动，`VITE_API_PROXY_TARGET=http://127.0.0.1:8787` 代理到本地 mock 后端 `frontend/mock/server.mjs`（`pnpm mock`）。
- mock 数据通过公开 API 写入（3 个项目、示例 Issue 与长文本背景），没有改 `app/`、也没有调用真实 LLM；真实后端联调与发布验收不在本证据范围内。
- 项目负责人目前前端读取可选 `owner_name` / `owner` 字段，缺省回退为 `匿名 Owner`（与侧栏身份一致）；mock 数据未提供该字段。

## 验证（最后编辑后运行）

```text
$ pnpm typecheck
tsc -b --pretty false
# exit 0

$ pnpm test
Test Files  36 passed (36)
Tests       272 passed (272)

$ pnpm build
✓ built in 388ms

$ pnpm lint
# exit 0（仅有仓库既有 warning，新改文件无新增 warning）
```
