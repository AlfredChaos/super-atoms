# W3-02 UX / 响应式 / 性能证据（issue #33）

> **日期**：2026-12-28 · **分支**：`w3-02-ux-fixes` · **基线**：`main@1497b5f`
> **证据脚本**：[`run_ux_evidence.cjs`](run_ux_evidence.cjs) · **原始结果**：[`result.json`](result.json) · **截图**：[`screens/`](screens/)（43 张）
> **结论**：三档视口关键页面全部可渲染、0 文档级横向溢出、0 console/page/HTTP≥400 错误；a11y 基础检查 0 未命名控件 / 0 无标签输入 / 0 缺 alt 图片；入口 390,049 B（gzip 123,399 B）≤ 500/150 kB；`FilesTab` 原 668.39 kB chunk 拆分为 15.8 kB + `CodeViewer` 67.9 kB + `editor-setup` 289.4 kB（按语言再拆），无 >500 kB chunk。

## 1. 实测口径与重要标注

- **Mock stand-in（非真实栈）**：`vite preview` 托管 `frontend/dist` 构建产物（`http://127.0.0.1:4173`），API 由 `frontend/mock/server.mjs` 提供（`http://127.0.0.1:8787`，启动参数 `MOCK_SEED_DEMO=1`）。本文所有浏览器数字来自该 mock 栈，不代表真实后端/真实 LLM/Composio 环境。
- **浏览器**：Playwright 1.63.0 + Chromium headless shell（本机缓存 1255）。
- **视口**：`1440×900`、`1280×800`、`390×844`（与 issue #33 一致）。
- **路由**：`/`、`/projects`、`/projects/p_demo/issues`、`/projects/p_demo`、`/agents`、`/skills`、`/schedules`、`/connectors`、`/console`、`/eval` × 3 视口 = 30 次页面访问；每次等待页面 testid 出现后再等 700 ms 截图并审计。
- **溢出判定**：`document.documentElement.scrollWidth > window.innerWidth + 1` 记为文档级横向溢出（内部允许横向滚动的表格/代码区不算页面溢出）。
- **a11y 审计范围**：可见且未禁用的 `button / a[href] / [role=button] / [role=tab] / summary` 必须有可访问名称（`aria-label`/`aria-labelledby`/`title`/文本/子图 alt）；可见表单控件必须有 `aria-label`/`aria-labelledby`/包裹或 for 关联 `<label>`/`title`；所有 `<img>` 必须有非空 `alt`。这是基础静态检查，不等价于完整 axe/WCAG 审计。
- **画布节点口径**：React Flow 开启了 `onlyRenderVisibleElements`；脚本在每个视口通过 mock `POST /api/projects/p_demo/canvas/nodes` 追加 20 个 `card` 节点（`base_revision` 递增），点击「画布」后桌面视口再点「适应视图」让全部节点进入视口，然后等待 `.react-flow__node` ≥ 20 才计数；`clickTo20NodesRenderedMs` 为「点击画布 → 适应视图 → 20+ 节点出现在 DOM」的墙钟耗时（含首次懒加载 `CanvasTab` chunk 与 fitView 动画），非纯渲染 benchmark，未做多次取中位数。
- **`390×844` 画布**：按既有 ADR-0007 降级为列表视图（`CanvasListView`），统计 `[data-testid="canvas-list-item"]`；mock 状态跨视口累积，故 1440 为 33 个、1280 为 53 个、390 为 72 个（初始种子 + 累计追加 20×N）。

## 2. 复现命令

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build
node mock/server.mjs &                                     # MOCK_SEED_DEMO=1 可复现文件/画布种子
VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm preview --port 4173 --host 127.0.0.1 &
NODE_PATH=/Users/alfredchaos/.local/lib/node_modules node \
  ../docs/implementation/evidence/w3/ux/run_ux_evidence.cjs
```

## 3. 结果摘要（来自 `result.json`）

### 3.1 响应式 / 控制台 / a11y

| 指标 | 结果 | 口径 |
|---|---|---|
| 页面访问 | **30** | 10 路由 × 3 视口 |
| 文档级横向溢出 | **0 / 30** | `scrollWidth > innerWidth + 1` |
| console error / pageerror / HTTP≥400 | **0** | 每次页面访问与 files/diff/canvas/窄屏导航交互期间监听 |
| 未命名可交互控件 | **0** | 30 次路由审计 + 7 次 workspace files/diff 审计合计 |
| 无标签表单控件 | **0** | 同上 |
| 缺 `alt` 图片 | **0** | 同上（含画布媒体缩略图 `loading="lazy"` 且 `alt` 非空） |
| 窄屏导航 | 通过 | `390×844`：Enter 打开抽屉（11 个链接）→ 2 次 Tab 焦点进入抽屉 → Esc 关闭 |
| reduced-motion | 通过 | `prefers-reduced-motion: reduce` 下 5 个 BotAvatar `data-still="true"`、0 个运动态；示例链接 `transition-duration = 1e-05s` |
| 错误态 + 重试 | 通过 | `/agents` 首次请求 mock 500 → 出现「无法加载智能体列表」与「重试」→ 点击后 4 个智能体加载成功；截图 `1440x900-agents-error-retry.png` |
| Console OAuth 入口 | 通过 | 3 档视口均可见 `needs-you-oauth-link`（`href=https://accounts.example.com/oauth?state=demo`）与 `needs-you-oauth-connectors`（`/connectors`） |

### 3.2 性能 / 包体

| 项 | 实测值 | 口径 |
|---|---|---|
| 入口 `index-nHXdp7Cn.js` | **390,049 B / gzip 123,399 B** | `frontend/dist/assets` 原始大小与 Node `zlib.gzipSync`；预算 ≤500,000 B / ≤150,000 B → **通过** |
| >500 kB chunk | **0 个** | `pnpm build` 构建产物统计；构建不再输出 chunk-size warning |
| `FilesTab` chunk | **15,814 B / gzip 5,864 B** | 拆分前基线 668.39 kB / 229.31 kB（`gate-w2.md`） |
| `CodeViewer` chunk | **67,857 B / gzip 22,587 B** | 打开文件 tab 后才加载 |
| `DiffPanel` chunk | **27,632 B / gzip 9,966 B** | 切到 Diff tab 后才加载 |
| `editor-setup` 共享 chunk | **289,392 B / gzip 92,246 B** | CodeMirror 核心；语言包拆成独立动态 chunk（`lang-javascript/lang-css/lang-markdown` 按路径加载） |
| 懒加载验证 | 通过 | 打开文件 tab 前无 `FilesTab/CodeViewer/editor-setup` 资源；打开后新增上述 chunk，`.cm-editor` 渲染；1440 切 Diff 后 `.cm-mergeView` 渲染 |
| 画布 20+ 节点（1440） | 33 个 DOM 节点，click→可见 **965 ms** | mock 追加 20 节点 + `适应视图`；含首次懒加载 |
| 画布 20+ 节点（1280） | 53 个 DOM 节点，click→可见 **887 ms** | 同上 |
| 画布列表（390） | 72 个列表项，click→可见 **349 ms** | 窄屏列表降级 |
| 画布内活 iframe / video | **0 / 0**（三档视口） | `[data-testid="canvas-tab"]` 内 `iframe`/`video` 计数；媒体仅 `<img loading="lazy" alt="...">` |

### 3.3 自动化测试与构建（本次分支最终状态）

| 命令 | 结果 |
|---|---|
| `cd frontend && pnpm typecheck` | exit 0 |
| `cd frontend && pnpm test` | **32 files / 207 tests passed**（基线 32/204；新增 3 个用例：窄屏 AppShell 导航、Console OAuth 直达按钮、窄屏 Workspace 切换） |
| `cd frontend && pnpm build` | exit 0；无 >500 kB chunk warning |
| `uv run ruff check .` | `All checks passed!` |
| `uv run pytest -q tests/test_projects_api.py tests/contract/test_openapi.py tests/test_w2_05_providers.py tests/test_w2_04_connectors_api.py tests/test_w2_03_console.py` | **22 passed**（含新增 N1 mock media 省略/空 `api_key_ref` 用例，以及 N2 OAuth needs-you `auth_url` 断言） |

## 4. 截图索引（`screens/`，共 43 张）

- 30 张主页面：`<视口>-<路由>.png`（`1440x900`/`1280x800`/`390x844` × home/projects/issues/workspace/agents/skills/schedules/connectors/console/eval）。
- 每视口 Workspace 扩展：`<视口>-workspace-files.png`、`<视口>-workspace-canvas.png`；另有 `1440x900-workspace-diff.png`、`390x844-workspace-workspace-tab.png`。
- 窄屏交互：`390x844-console-nav-drawer.png`。
- Console OAuth 项：`1440x900-console-oauth.png`、`1280x800-console-oauth.png`、`390x844-console-oauth.png`。
- 错误态重试：`1440x900-agents-error-retry.png`。

## 5. 已知限制 / 未测项

- 未在真实本地栈（Postgres + uvicorn + worker）重跑浏览器旅程；本次为 mock stand-in，N1/N2 的后端行为由 pytest 覆盖。
- 未测真实 LLM/Composio 场景、真实移动设备/触屏、完整 axe/WCAG 审计。
- 后端 p95 延迟未测量（不编造）；`canvas` 耗时含 chunk 加载与 fitView，非纯渲染 benchmark。
- **未修的已知项（按范围留出）**：W2-N3 资产响应缺少 `X-Content-Type-Options: nosniff`（安全响应头/中间件，按任务要求不改安全 middleware/webhook 区域，留给 W3-01 或后续）；W2-S1/S2/S3/S4/S5 归其他 W3 worker。
- Mock 侧修复（非生产代码）：移除 `mock/server.mjs` 中重复的 `GET /api/projects/:id/agents` 旧分支（缺少 `skills` 字段导致 Agents 页在 mock 下崩溃），现在走配置路由返回与真实 API 一致的 `skills: []` 等字段；mock needs-you 补 `auth_url` 并给 OAuth 种子加演示链接。
