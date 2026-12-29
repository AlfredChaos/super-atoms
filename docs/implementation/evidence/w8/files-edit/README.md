# W8 文件编辑器真实编辑保存 — 证据

- 时间：2026-12-29；视口 1440×900；locales zh-CN。
- 前端：`frontend`（`pnpm dev --port 5199`），后端：bundled mock（`MOCK_SEED_DEMO=1 MOCK_PORT=8799 node mock/server.mjs`，不调用真实 LLM）。
- 路线：`/projects/p_demo/workspace` → 右栏「文件」→ 打开 `src/App.tsx`，通过 CodeMirror 实际键盘输入修改文件。
- 页面无横向溢出（`document.documentElement.scrollWidth - window.innerWidth = 0`）。

| 截图 | 验证点 |
|---|---|
| `01-editor-clean.png` | CodeMirror 6 可编辑态：行号、TSX 语法高亮、只读 diff 模式保留；保存/重置按钮在未修改时禁用；未保存修改前无 dirty 标记。 |
| `02-editor-dirty.png` | 输入后进入 dirty：tab 文件名旁圆点、状态栏「● 未保存」，保存/重置按钮启用。 |
| `03-save-success-v3-building.png` | 点击「保存」调用 `PUT /api/versions/v_demo_2/files/src%2FApp.tsx`，返回 202 新版本 V3；顶部 toast「已保存，正在构建新版本（V3）…」，版本选择器切到 `V3 · 构建中`，dirty 清除。 |
| `04-save-verified-v3.png` | mock 异步构建 + 自检约 2.4s 后经 SSE `version.updated` 变为 `已验证`，toast 更新为「新版本 V3 已构建完成并通过验证，可以预览。」 |
| `05-save-failed-dirty-kept.png` | 失败路径：编辑 `V3` 的 `index.html` 后，Playwright `page.route` 将该次 `PUT` 拦截为 409 `edit_in_progress`（模拟并发编辑冲突）；页面显示中文错误 banner「保存失败：当前版本已有保存操作正在进行，请稍后再试。」（`role=alert`），dirty 标记与草稿均保留，保存按钮可重试。 |

说明：`05` 的 409 由浏览器 route 拦截返回真实错误信封，其余 4 张均由 mock 后端真实路由处理；mock 的 `PUT /api/versions/:id/files/:path` 同时实现了 404/409/413/422 错误分支与异步构建、SSE 事件。
