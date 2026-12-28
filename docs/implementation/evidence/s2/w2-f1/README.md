# W2-F1 · World Canvas + 文件/预览 tab 证据（GitHub #26）

- 基线：`main` @ `723e8d7`（含 W2-01/02/04）。
- 分支：`w2-f1-canvas-files`。
- 范围：`frontend/`（画布 / 文件 / 预览 tab、对应 API client 与 hooks、Vitest、mock server 扩展）+ 本目录证据。
- 新增依赖：无（`pnpm-lock.yaml` 未改；使用已安装的 `@xyflow/react`、`@uiw/react-codemirror`、`@codemirror/merge`、CodeMirror 语言包）。

## 1. 自动化验证

在 `frontend/` 执行：

```text
pnpm install --frozen-lockfile   # lockfile 未变更，通过
pnpm typecheck                   # 通过（tsc -b --pretty false）
pnpm build                       # 通过（vite 8.4.6）
pnpm test                        # 16 test files / 123 tests 全部通过（基线 12 / 97，新增 4 文件 / 26 测试）
pnpm lint                        # 仅剩 5 条既有 warning（button/badge/message-scroller）；本次新增文件 0 warning
```

构建产物（gzip）：

| chunk | 大小 | 说明 |
|---|---|---|
| `index-*.js`（entry） | 375.68 kB / 120.82 kB | 基线 375.30 kB / 120.73 kB；几乎无变化（entry 未引入 canvas/files/merge） |
| `CanvasTab-*.js` | 285.32 kB / 96.02 kB | 懒加载：React Flow + canvas 节点/store |
| `FilesTab-*.js` | 668.39 kB / 229.32 kB | 懒加载：CodeMirror + 语言包 + @codemirror/merge（基线占位已 518 kB） |
| `PreviewTab-*.js` | 20.95 kB / 6.57 kB | 懒加载：设备框/CSS 手机框 |
| `workspace-queries-*.js` | 3.63 kB / 1.57 kB | 新 API/hook 独立 chunk，避免进入 entry |

### 新增测试覆盖

- `frontend/src/test/canvas-store.test.ts`
  - 画布图映射：节点/分组/派生边按 `(item_type, ref_id)` 映射、未上画布 ticket 边计数跳过；
  - 资产占位节点：pending/processing/failed 无 canvas_item 时投射到「素材」分组，资产节点出现后占位消失；
  - `CanvasSyncController`：409 冲突 → GET /canvas 重取（保留外部改动）→ 用新 `base_revision` 重试一次；连续冲突两次停止重试并提示；并发拖动按队列串行使用返回的新 revision；viewport 缩放 clamp 到 200%；分组创建/拖动；非冲突错误可见并回滚 pending；
  - SSE `asset.updated` / `asset_job.updated` 失效 assets 查询；`refreshIfStale` 只在服务端 revision 领先时重取。
- `frontend/src/test/canvas-tab.test.tsx`
  - `<1024px` 列表降级（matchMedia stub）：版本/预览/卡片/Bot 点击分别回调打开预览/会话/智能体配置；
  - 失败资产占位重试、mock AIGC 提交（kind/prompt）后占位出现；
  - 上传返回 415 `unsupported_media_type` 时展示可读错误（不吞错）。
- `frontend/src/test/files.test.ts`
  - 文件树嵌套/排序/路径；语言映射（与后端 `file_language` 对齐）；面包屑/默认打开文件；
  - diff 数据映射：status 标签、增删计数、truncated、null 处理；基线选项（父版本优先、仅在无父版本时提供空基线）。
- `frontend/src/test/preview-devices.test.tsx`
  - 桌面 1440×900 / 手机 390×844 切换 + 纯 CSS 手机框（DOM 尺寸属性、手机框存在/移除）；
  - 页面选择（`/`、`/menu`）改变 iframe/new-tab URL，分享仍复制 `preview_url`；
  - 未 verified 项目：预览禁用并说明原因、发布按钮 disabled + `title` + 原因文本且不发 POST；
  - 发布按钮状态机：`发布 V1` → 请求中 `发布中…` disabled → 成功 `更新线上（V1）`。

## 2. 浏览器证据（stand-in 标注）

**环境**：本地 dev server `http://127.0.0.1:15373`（Vite）+ `frontend/mock/server.mjs`（`MOCK_SEED_DEMO=1 MOCK_PORT=18373`）。这是 **mock stand-in**，不是真实后端/真实 LLM：
- mock 预置 V1/V2 两版 24 个文本源文件、素材分组、一张已引用的 `hero.png`、一个预览卡片；AIGC 使用 mock provider，`fail/失败` 提示词走失败分支，重试成功；媒体字节是生成的 PNG stand-in（视频也用 PNG 占位）；预览/发布 URL 是路径式 stand-in（真实环境为 `pv-*` / `<slug>` 子域）；
- 浏览器操作通过 ego-browser 真实 Chromium 完成，截图为实际页面（未修改页面脚本伪造状态）。

| 截图 | 实测结果（来自页面 DOM / 接口响应） |
|---|---|
| `01-canvas.png` | 画布加载 GET /canvas：修订 1、3 条派生边（版本谱系 / 预览→版本 / 资产→版本）、1 条未绘制 ticket 派生边；「素材」分组框与 Bot/版本/预览/资产节点渲染；`onlyRenderVisibleElements` 下可见节点少于总节点数 |
| `02-canvas-fit-dragged-reloaded.png` | 适应视图后 zoom 78%；拖动 V1 节点 `translate(40px,130px)` → `translate(78.63px,153.53px)`（PATCH + `base_revision`，revision 1→3）；`page.reload()` 后重新打开画布，节点 transform 与 revision 保持 |
| `03-canvas-aigc-failed.png` | mock AIGC 提示词 `fail 山间晨雾生成测试`：先出现「生成处理中…」占位节点，随后变为失败卡片并显示重试按钮 `asset-retry-as_6505315ed36f` |
| `04-canvas-aigc-retry-ready.png` | 点击重试：占位→pending→ready；生成资产节点进入「素材」分组（`图片 · AIGC / fail 山间晨雾生成测试 / 就绪`），revision 4，无残留占位/重试按钮 |
| `05-canvas-upload-ready.png` | 通过上传入口选择一个 PNG：返回 202 → 占位处理中 → 就绪节点 `图片 · 上传 / 01-canvas.png / 就绪` 出现在「素材」分组，revision 5 |
| `06-files-code.png` | 文件 tab：V2 · 24 个文件 · 10.1 KB；构建通过 18.4s、验收通过 5/5、入口路由提示含 `index.html`、`/`、`/menu`；文件树只读、tab `index.html`、面包屑 `index.html`、语言 `HTML`、只读状态栏 13 行/299 字符；切到 `App.tsx` 后 tab 变为 `[index.html, App.tsx]`、语言 `TSX` |
| `07-files-diff.png` | Diff 模式：默认基线 `父版本 · V1`；14 个文件、`+62 -11`；@codemirror/merge 渲染双栏编辑器并高亮 `index.html` title 改动；文件列表显示修改/新增状态与逐文件增删计数 |
| `08-preview-desktop.png` | 预览 tab：版本 V2、页面 `/`；iframe `data-device=desktop`、`data-preview-width=1440`、`data-preview-height=900`，舞台 541×333 等比缩放；sandbox 含 `allow-scripts allow-forms allow-same-origin`；mock 预览页真实渲染 |
| `09-preview-mobile.png` | 切到手机：纯 CSS 手机框 422×914（状态栏/灵动岛/底部横条），iframe 固定 `390×844`（`data-preview-width=390` `data-preview-height=844`）；mock 页面在 390px 真实响应式单列布局 |
| `10-preview-mobile-menu-page.png` | 页面选择 `/menu`：手机模式 iframe src 变为 `.../preview/pv-demo0002d4e5f/menu`，新标签 href 同步 |
| `11-preview-published.png` | 发布按钮：点击后 mock `POST /publish` 返回发布状态，显示已发布链接（`http://localhost:18373/app/app-2965/`，路径式 stand-in），按钮变为 `更新线上（V2）`；确认下线后回到未发布 |
| `12-canvas-409-conflict-retry.png` | 两页面并发：p2 通过 CDP 阻断 SSE 连接以保留旧 revision 5；p1 用真实 PATCH 将服务端画布推进到 revision 6；p2 拖动节点触发 409 → 自动 GET /canvas 重取 → 用 revision 6 重试成功 → 修订 7，页面提示「画布已被其他操作更新，已重新同步并保存你的调整。」，服务端持久化节点坐标 x=115.24 y=171.11 |

补充浏览器检查（同一真实页面）：
- 画布内 `iframe`/`video` 数量 = 0（无活 iframe/视频节点）；
- 点击画布版本节点会切到预览 tab 并选中对应版本（`version-selector = v_demo_1`）；点击 Bot 节点跳转 `/agents?agent=nova`；
- 点击「新建分组」：分组数 1→2，revision 7→8，无错误提示；
- 在首次加载后的画布/文件/Diff/预览（桌面+手机）流程中注入 `console.error` / `window.error` / `unhandledrejection` 捕获，结果为 `[]`（无 console error）。

## 3. 实现说明与偏差 / 未验证项

- **共享文件改动**：`lib/types.ts`、`lib/contract.ts`、`lib/queries.ts`、`lib/api.ts` 保持原样；W2-F1 类型/client/hooks 放在独立模块 `lib/workspace-types.ts`、`lib/workspace-contract.ts`、`lib/workspace-queries.ts`，避免与并行 W2 前端冲突并把 entry 维持基线。`App.tsx`/`GlobalNav.tsx`/`AppShell.tsx` 未改；`WorkspacePage.tsx`/`WorkspacePane.tsx` 仅加画布节点跳转回调。
- **窄屏降级**：`CanvasTab` 用 `useNarrowViewport()`（`max-width: 1023px`）切换为列表视图，已用 Vitest（matchMedia stub）验证；但现有 `AppShell` 在 `<1024px` 仍显示既有的「需要更宽窗口」占位（该全局窄屏重排不在本任务范围），所以真实浏览器 `<1024px` 看到的是 AppShell 占位而非 CanvasTab 列表。若后续替换 AppShell 窄屏布局，CanvasTab 列表会直接生效。
- **文件语言高亮**：仓库现有 CodeMirror 语言包为 JS/TS/JSX/TSX、CSS/SCSS、Markdown；HTML/JSON 等显示语言徽标与只读纯文本（不新增依赖）。Diff MergeView 只读、不提供 accept/reject（ADR-0013）。
- **真实后端未在浏览器验证**：浏览器证据全部基于 mock server；真实后端 API 形状按 `docs/api/05/06` 对齐，但画布写操作/资产 worker 的真实 DB/队列路径未通过本证据执行（由现有后端测试覆盖）。Mock 的 AIGC 媒体字节、预览/发布子域均为 stand-in。
- **CodeMirror / MergeView 体积**：`FilesTab` 懒 chunk 668 kB（gzip 229 kB），超过 Vite 500 kB 提示阈值，但不在 entry；如需进一步压缩可拆分语言包，非本任务范围。
