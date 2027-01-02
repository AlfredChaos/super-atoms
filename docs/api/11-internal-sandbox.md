# 11 · 内部沙箱契约（Worker → builder-sandbox）

> 相关：ADR-0003、ADR-0005、03 §5.2.4、04 §6.2 / §6.9、架构 §8.2。**非公网 API**：仅集群内 NetworkPolicy 允许 Worker 访问；沙箱无数据库权限、无业务密钥、无外网、非 root；临时目录每请求清空。

## 1. 端点

### `GET /healthz`

沙箱存活探针（不返回依赖/内部路径细节）：

- **200**（Chromium 可用）：`{"status":"ok","runtime":"node","chromium":"ok"}`
- **503**（Chromium 不可用）：`{"status":"error","runtime":"node","chromium":"unavailable"}`——探针失败语义：沙箱进程存活但无法执行页面验证，不应接收构建请求（与 `builder_sandbox/README.md` 一致）。

### `POST /internal/build-and-verify`

Worker 在 `build_version` 任务中调用。只接受 `application/json`；单请求体上限 40MB（含 base64 资产；T0 校准）。

**超时分两层**：① 沙箱内构建超时 `limits.timeout_ms` 默认/最大 **120000ms**（120s，覆盖 `npm install --offline` + `npm run build`；页面验证另有固定 30s，不占用该预算）；② Worker 调用沙箱的 HTTP 客户端整体超时由环境变量 `BUILDER_SANDBOX_TIMEOUT_SECONDS` 控制，**默认 160s**（空/非法/≤0 回退内置默认；需覆盖 120s 构建 + 验证与传输余量），见 `app/worker/sandbox.py` 与 `.env.example`。

**Worker 侧生命周期（CAP-10a / #192）**：Worker 在调用沙箱前完成 owner 每日构建次数、活跃构建、排队草稿与源码/存储预检，并把 `limits.timeout_ms` 夹紧到 `min(profile, QUOTA_BUILD_TIMEOUT_MS)`（默认 120000）；预检拒绝时不调用沙箱、写入 `builds.status=failed`（`started_at=NULL`）且不消耗每日额度。沙箱返回或超时后，`builds.log` 脱敏并截断到 20,000 字符（`BUILD_LOG_LIMIT`，字节计入存储配额），`builds.duration_ms` 记录构建时长（超时也记录耗时）；`timeout` 错误带 `details.retryable=true`。沙箱每请求临时目录无论成功、构建失败、超时还是客户端断开都在 `finally` 清理并终止子进程组；残留目录由 `builder_sandbox/scripts/run-tests.mjs` 的成功/失败/超时/取消用例检查。

**请求**

```json
{
  "request_id": "bvr_...",
  "version_id": "v_...",
  "build_id": "b_...",
  "profile_id": "l0-static",
  "entry_file": "index.html",
  "files": {
    "index.html": "<!doctype html>...",
    "src/App.tsx": "export default function App() {...}",
    "package.json": "{...}"
  },
  "assets": [
    {
      "path": "public/assets/hero.jpg",
      "asset_id": "as_...",
      "mime": "image/jpeg",
      "content_base64": "/9j/4AAQ..."
    }
  ],
  "limits": {
    "max_files": 200,
    "max_source_bytes": 2097152,
    "max_dist_bytes": 10485760,
    "max_dist_files": 500,
    "timeout_ms": 120000,
    "max_assets_bytes": 20971520,
    "max_assets": 30
  },
  "options": {"capture_screenshot": true}
}
```

| 字段 | 说明 |
|---|---|
| `profile_id` | 可选；`l0-static`（L0 纯静态 HTML/CSS/JS，无 npm）、`l1-react-vite-ts`（默认，L1 React + Vite + TS）、`l1-vue-vite-ts`（L1 Vue 3 + Vite + TS）或 `l2-pwa`（L2 PWA 纯静态 HTML/CSS/JS + manifest / service worker / 离线壳）；非字符串/未知值返回 400 `bad_request`（`details.supported` 列出可用 profile） |
| `files` | 文本源文件 `path → utf8 content`；路径必须相对、规范化（禁止 `..`、绝对路径、空/反斜杠、隐藏保留路径）；≤200 文件、总量 ≤2MB（按 limits 可收紧）；L1 必须含 `package.json`/`index.html`，L0 必须含 `index.html`，L2 PWA 必须含 `index.html`、`manifest.webmanifest`、`sw.js`（L0/L2 不含 `package.json`、npm 依赖或后端/构建文件）；二进制不可放 `files` |
| `assets` | 已烘焙进构建的二进制资产（Worker 从 AssetStore 读出）；`path` 在 `public/assets/...` 下；base64 编码；总数/总量按 limits；**不信任文件名**，由沙箱重新规范化；L0 构建映射到 `dist/assets/...` |
| `limits` | 可选；不得超过沙箱内置上限（取 `min(request, server_default)`）；`timeout_ms` 最大 120000 |
| `options.capture_screenshot` | 是否返回首页截图（base64 PNG）；默认 false；worker 可按需开启 |
| `package.json` | 仅 L1：依赖必须在白名单且版本被离线缓存覆盖；`npm install --offline --ignore-scripts` 只使用预装缓存；禁止 postinstall/任意脚本；禁止未授权依赖；未缓存版本在预检阶段 422 `dependency_not_allowed` |

允许依赖白名单由各 profile 单一来源定义（ADR-0021 / CAP-3、CAP-5；新增 profile 步骤见 [`../../builder_sandbox/README.md`](../../builder_sandbox/README.md#profile-配置adr-0021cap-3)）：
- `l1-react-vite-ts`：`react`、`react-dom`、`vite`、`@vitejs/plugin-react`、`typescript`、`@types/react`、`@types/react-dom`、`@types/node`、`tailwindcss`、`@tailwindcss/vite`、`postcss`、`autoprefixer`、`lucide-react`、`clsx`。
- `l1-vue-vite-ts`：`vue`、`@vitejs/plugin-vue`、`vite`、`typescript`、`vue-tsc`、`@types/node`（Vue 3 + Vite + TypeScript；`typescript` 固定在 6.0.3 以兼容 `vue-tsc`）。

沙箱/Worker 按请求 `profile_id` 拒绝白名单外的 dependencies/import（例如 Vue profile 里的 React 或 React profile 里的 Vue），并拒绝未被该 profile `offline_cache` pin 覆盖的版本（React 18、`vue@^3.6.0` 等）；`.vue` 源文件同样参与裸 import、危险 API 静态扫描以及 `<style>` 块中的 CSS `@import`（含 `@import url("pkg")`）扫描。

**Profile 选择（ADR-0021 / CAP-3、CAP-4、CAP-5、CAP-6）**

| `profile_id` | 档位/形态 | 必需文件 | 构建行为 |
|---|---|---|---|
| `l0-static` | L0 纯静态 HTML/CSS/JS | `index.html` | **不执行 `npm install` / `vite build`**；直接复制静态文件到 `dist`（`public/...` 映射到 `dist/...`，`assets` 的 `public/assets/...` 映射到 `dist/assets/...`）；构建日志无 npm 输出 |
| `l1-react-vite-ts`（默认） | L1 React + Vite + TS | `package.json`、`index.html` | 离线安装 + `tsc -b && vite build`（原有行为不变） |
| `l1-vue-vite-ts` | L1 Vue 3 + Vite + TS | `package.json`、`index.html` | 离线安装 + `vue-tsc -b && vite build`（Vue SFC + `@vitejs/plugin-vue`） |
| `l2-pwa` | L2 PWA 纯静态 | `index.html`、`manifest.webmanifest`、`sw.js` | 同 L0 静态复制（无 npm/build），并按 `profile.pwa.icons` 生成确定性 PNG 图标；页面验证增加 manifest / 图标 / SW / 离线壳检查 |

L2 PWA 契约（`l2-pwa`，完整说明见 [`../engineering/pwa.md`](../engineering/pwa.md)）：

- `profile.pwa` 必填 `manifest`（`.webmanifest`）、`service_worker`（`.js`）、`display ∈ {standalone, fullscreen, minimal-ui}`、`theme_color`/`background_color`（`#RRGGBB`）与 `icons`（至少含 `192x192`、`512x512` 与 `maskable`）；manifest 与 SW 必须同时出现在 `acceptance.static.required_files` 与 `build.required_output`。
- 沙箱在静态复制后生成图标（默认 `icons/icon-192.png`、`icons/icon-512.png`、`icons/icon-maskable-512.png`），源草稿无需提交二进制图标；L2 请求携带 `package.json`、npm 锁文件、后端或 TS/JSX/Vue 文件时与 L0 一样返回 422 `dependency_not_allowed`。
- 页面验证在 console/page/failed_requests/DOM 之外检查 `window.isSecureContext`、`<link rel="manifest">` 的 href、manifest 字段与 `Content-Type`（`application/manifest+json`）、图标、service worker 注册/激活、离线壳，并返回 `verify.pwa = {ok, secure_context, manifest_linked, manifest_ok, icons_ok, service_worker_registered, offline_shell_ok, errors[]}`；任一项失败即 `status:"failed"`、`error.code:"verify_failed"`、中文 `message` 说明 PWA 检查未通过（`details` 仍为 console/page/failed_requests 计数）。
- 页面验证失败时沙箱响应的 `build.status` 仍为 `passed`；Worker 在 `verify_failed` 时把 `builds.status` 记为 `failed` 并进入修复轮；Pip 硬规则把 `verify.pwa.ok != true` 或缺失 PWA 报告判为失败，版本不会进入 `verified`。

L0 纯静态契约与中文可操作错误（错误码与字段结构保持不变）：

- 缺少根目录 `index.html`：422 `path_invalid`，`message` 提示在根目录添加 `index.html` 并用相对路径引用本地 CSS/JS，`details.missing` 列出缺失文件。
- 非法文件/素材路径（路径穿越、绝对路径、隐藏路径、`node_modules/`、`dist/`、素材不在 `public/assets/` 下）：422 `path_invalid`，中文 `message` 说明原因与修正方式，`details = {path, reason}`。
- 文件数/源码大小/素材数/素材大小超限（请求预检）：413 `limits_exceeded`，中文 `message` + `details = {actual?, limit, field}`；L0 `dist` 文件数/大小超限：HTTP 200 `status:"failed"`、`build.error.code:"limits_exceeded"`、`details = {field, actual, limit, stage:"dist"}`。
- 整个 HTTP 请求体超过服务器级 `max_body_bytes`：413 `limits_exceeded`，英文 `message`（`request body exceeds N bytes`），与档位无关。该检查在解析请求体、读取 `profile_id` 之前执行，因此无法按档位给中文文案；当前两档位的 `max_body_bytes` 相同（40 MiB）。
- L0 请求携带 `package.json`/npm 锁文件、后端/服务端文件（如 `server.py`/`requirements.txt`）、TS/JSX/Vue 文件，或导入非白名单/Node 内置模块：422 `dependency_not_allowed`，中文 `message` 说明 L0 仅支持纯静态 HTML/CSS/JS、后端/API 或 SSR 需要更高档位；`details` 保持 `{rejected, allowed}` 或 `{path, reason, allowed}` / `{disallowed, allowed}`。
- 页面验证硬错误：HTTP 200 `status:"failed"`、`error.code:"verify_failed"`、`details:{console_errors,page_errors,failed_requests}`（计数不变）；L0 的中文 `message` 会给出 console/page 报错、失败资源请求与空 DOM 的可操作修复提示。L0 的 `acceptance.playwright.require_dom_content=true` 在沙箱阶段生效：DOM 标题或正文为空也计为硬错误（`status:"failed"`）；L1 仍保持原有沙箱契约（空 DOM 由 Pip 硬规则拦截）。
- L0 不要求 `/sdk.js` 或 `window.atomsdb` 调用（可使用 `localStorage`，也可按需通过平台宿主 `/sdk.js` 使用 atomsdb）；`verify` 的 `/sdk.js` stub 规则对 L0 同样适用。

**成功响应（200；即使构建失败也返回结构化结果）**

```json
{
  "request_id": "bvr_...",
  "version_id": "v_...",
  "build_id": "b_...",
  "status": "passed",
  "build": {
    "status": "passed",
    "duration_ms": 18320,
    "log": "vite v... building for production...\n...",
    "error": null
  },
  "dist": {
    "files": [
      {"path": "index.html", "encoding": "utf8", "content": "<!doctype html>..."},
      {"path": "assets/index-abc123.js", "encoding": "utf8", "content": "..."},
      {"path": "assets/hero-xyz.jpg", "encoding": "base64", "content": "/9j/4AAQ..."}
    ],
    "file_count": 5,
    "total_bytes": 234567
  },
  "verify": {
    "console_errors": [{"type": "error", "text": "...", "location": "..."}],
    "page_errors": [],
    "failed_requests": [],
    "dom": {"title": "山野咖啡", "text_excerpt": "山野咖啡 首页..."},
    "screenshot_png_base64": null
  },
  "error": null
}
```

- `status ∈ {passed, failed, error}`：`passed` = 构建成功 + 页面验证无硬错误；`failed` = 构建失败/白名单/页面硬错误（结构化）；`error` = 沙箱内部错误（500/可用性）。
- `build.status ∈ {passed, failed, error}`；`build.error` 对象：`{code, message, details?}`；错误码至少：`dependency_not_allowed`、`path_invalid`、`limits_exceeded`、`build_failed`、`timeout`、`verify_failed`、`internal_error`。沙箱内构建超时的 `timeout.details` 含 `stage`、`timeout_ms` 与 `retryable: true`；worker HTTP 超时分支含 `retryable: true`（不含 `stage`/`timeout_ms`）；客户端 `normalize_error` 对所有 `code="timeout"` 统一补 `retryable: true`。
- `dist.files` 每个 `{path, encoding: "utf8"|"base64", content}`；总大小/文件数不超过 limits；`dist` 由 Worker 写 `artifacts`（不落沙箱持久存储）。
- `verify`：Playwright/Chromium 打开 dist 首页（本地静态服务）捕获 console/pageerror/failed_requests、DOM 摘要、可选截图；**P0 只做加载/console/DOM 验证，交互冒烟/截图对比 P1**（ADR-0005/0011）；`verify` 失败时 `status=failed`，worker 回喂 Nova（≤2 轮）；L2 PWA 额外返回 `verify.pwa`（见上）。
- `verify` 的本地静态服务在 dist 根目录没有 `/sdk.js` 时，于 `/sdk.js` 提供平台 SDK 的内存 stub（与 `app/static/sdk.js` 同契约：`get(key)`/`set(key, value)`/`remove(key)`/`list(prefix)`/`batch(ops)` + `clientId`，基于 localStorage/内存；**不写入 dist、不进入响应**），使依赖平台宿主 `/sdk.js` 的应用可通过页面验证；dist 自带 `/sdk.js` 时仍以 dist 文件为准。
- `screenshot_png_base64` 仅在 `capture_screenshot:true` 且成功时返回（<1MB，T0 校准）；Worker 用作版本缩略图/画布预览（可存 artifact 元数据；不入 PostgreSQL 大字段）。

**HTTP 错误（结构化）**

| HTTP | 场景 | Body |
|---|---|---|
| 400 | JSON 缺失/非法/字段类型错误 | `{"error":{"code":"bad_request","message":"..."},"request_id":"..."}` |
| 413 | 请求体/文件/资产/dist 超限（可提前拒绝） | `{"error":{"code":"limits_exceeded","message":"..."},...}` 或 200 + `status:"failed"` + `build.error` |
| 422 | 路径/依赖校验等可在执行前判定 | 同 error 对象 |
| 500 | 沙箱内部错误 | `{"error":{"code":"internal_error",...}}` |
| 504/超时 | 超时（由 worker/网关判定） | worker 记录 `build.error.code="timeout"` |

**幂等/重试**：沙箱无状态；同一请求重复调用应得到同一构建结果（文件树/依赖确定性；随机 chunk hash 允许）；Worker 以 `(version_id, build_id)` 幂等写 `builds`/`artifacts`，5xx/超时可重试一次，结构化构建失败不自动重试（由 Nova 修复轮处理）。

## 2. 隔离与安全要求（实现验收）

- 独立 Deployment，**无数据库连接/无业务密钥/无外网**；NetworkPolicy 只允许 Worker → sandbox 端口；非 root；临时目录 `/tmp/build/<request_id>` 每次创建并在响应后/超时清理；
- `npm install --offline --ignore-scripts`；禁止访问 registry/网络；禁止执行 `package.json` 任意脚本；只使用预装依赖缓存；
- 文件路径校验（`..`、绝对路径、符号链接、隐藏系统路径）；输出文件数量/大小/超时限制；CPU/内存（cgroup）可配置上限；
- 不把生成代码的日志/输出直接当 HTML 渲染到工作台；Worker 只信任结构化字段并写 DB；
- 返回结果不包含沙箱环境变量/路径/密钥；不返回完整 DOM 截图给公网（仅 owner 通过版本缩略图 API 访问）。

## 3. Worker 侧映射

| 沙箱返回 | Worker 写入 |
|---|---|
| `build.status/log/error/duration_ms` | `builds.status/log/error/started_at/finished_at` |
| `dist.files` | `artifacts.files/total_bytes`（后写 `versions.artifact_id`；总大小上限内） |
| `verify` | `eval_check` / `cards(kind=eval_report)` / `versions.eval_detail` 摘要；截图/缩略图存版本预览资源（按存储策略） |
| `status != passed` | 不把版本置 verified；修复轮 ≤2；仍失败出 `system_problem` 卡并记录 Eval；版本 `failed` |

> 沙箱不读写领域表；`builds`/`artifacts`/`versions` 仅由 Worker 写。完整运行流程见架构 04 §6.2；实现后由集成测试验证无 DB/外网访问与超时/恶意路径样本。

## 4. T0-03 校准与冻结补充（2026-12-28）

> 本节由 T0-03 spike（`spikes/t0-03-sandbox/`、[`docs/implementation/spikes/T0-03.md`](../implementation/spikes/T0-03.md)）实测确认，补齐前文的歧义与默认值，不改变前文字段与语义。S0-03 按本节实现并由测试覆盖。

### 4.1 响应与错误落点

- 请求级预检错误返回 HTTP 4xx，body 为 `{"error":{"code","message","details"?},"request_id": string|null}`：400 `bad_request`（JSON 非法、字段类型错误、`content-type` 非 `application/json`）、413 `limits_exceeded`（请求体/files/assets 超限）、422 `path_invalid` / `dependency_not_allowed`（路径、必填文件、依赖校验）。
- 构建阶段失败（`build_failed`、`timeout`、构建后 `dist` 超限 `limits_exceeded`）返回 HTTP 200：`status:"failed"`，`build.status:"failed"`，`build.error:{code,message,details}`，`dist:null`，`verify:null`，顶层 `error:null`。
- 页面验证硬错误（`console_errors`、`page_errors`、`failed_requests` 任一非空；L0 静态 profile 另含 DOM 标题/正文为空；L2 PWA 另含 `verify.pwa.ok=false`）返回 HTTP 200：`status:"failed"`，`build.status:"passed"` 且 `build.error:null`，`verify` 完整返回，顶层 `error:{code:"verify_failed",message,details:{console_errors,page_errors,failed_requests}}`（数字为计数；L0/L2 的 `message` 为中文可操作提示，L2 指出 PWA 检查项）。
- 沙箱内部错误返回 HTTP 500：`{"error":{"code":"internal_error","message",...},"request_id"}`。
- `timeout_ms` 覆盖沙箱内构建阶段（L1 的 `npm install --offline --ignore-scripts` + `npm run build`；L0 的静态文件复制与 dist 收集）；页面验证有独立的固定 30s 上限，不占用 `timeout_ms`。worker/网关侧的整体超时（`BUILDER_SANDBOX_TIMEOUT_SECONDS`，默认 160s）与 504 仍按前文规则判定。
- `verify` 条目形态：
  - `console_errors[]`：`{type:"error", text, location}`。
  - `page_errors[]`：`{message, stack|null}`（`stack` 去掉本地 `http://127.0.0.1:<port>` 前缀）。
  - `failed_requests[]`：`{url, method, failure}`；`failure` 为 `HTTP <status>`、`blocked_external_network` 或浏览器错误文本；本地 URL 只保留 path。
  - `dom`：`{title, text_excerpt}`，`text_excerpt` 最长 500 字符。
  - 验证期间所有非本地请求被阻止并记入 `failed_requests`，因此验证不需要外网。本地仅放行验证静态服务的实际端口（`127.0.0.1`/`localhost:<dist-port>`），其他本地端口按外部请求处理；WebSocket（`ws:`/`wss:`）由 Playwright `routeWebSocket('**')` 一律关闭并记为 `{method:"GET", failure:"blocked_external_network"}`（静态 dist 服务没有 WS 端点）；Chromium 另加 `--host-resolver-rules` 禁止解析外部主机（W10-FIX-D / S-03）。
  - 响应中不出现沙箱临时目录、依赖缓存路径或环境变量；`build.log` 中工作目录替换为 `<workdir>`，缓存目录替换为 `<npm-cache>`。
  - **并发与取消（W10-FIX-D / S-02、S-05）**：服务端并发信号量默认上限 2（`SANDBOX_MAX_CONCURRENCY`），超出时返回 HTTP 503 `{"error":{"code":"overloaded","message":"..."},"request_id":null}` 与 `Retry-After: 2`（worker 按 5xx 可重试一次）。客户端断开连接（`res` close 且响应未完成）时，服务端用 `AbortController` 终止 `npm install`/`vite build` 进程组与 Chromium 验证，并在 `finally` 清理临时目录；不再写响应。

### 4.2 请求校验、白名单与默认值（T0 冻结）

- `profile_id` 可选，缺省 `l1-react-vite-ts`；沙箱启动时加载并校验 `profiles/*.json` 全部 profile（`build.kind` 为 `vite` 或 `static`，L0 与 L2 PWA 无 `command`/`scripts`/依赖/缓存，L1 React/Vue 各有独立白名单、`offline_cache` 与 `build.command`）。未知或非字符串 `profile_id` 返回 400 `bad_request` 并在 `details.supported` 列出可用 profile。
- `entry_file` 取自 profile 的 `entry`（L0/L1/L2 均为 `index.html`）；`files` 必须包含 profile `acceptance.static.required_files`（L1 为 `package.json` + `index.html`，L0 仅 `index.html`，L2 PWA 为 `index.html` + `manifest.webmanifest` + `sw.js`）；构建产物必须包含 profile `build.required_output`（含 `dist/index.html`；L2 另含 `dist/manifest.webmanifest` 与 `dist/sw.js`）。L0 或 L2 若出现 `package.json`/npm 锁文件、服务端/构建配置文件或 TS/JSX/Vue 文件，在预检阶段返回 422 `dependency_not_allowed`。
- `files` 路径拒绝绝对路径、`.`、`..`、反斜杠、控制字符、空段、隐藏段（`.` 开头）、`node_modules/`、`dist/`；`public/assets/...` 只能通过 `assets` 数组提交。
- `assets[].path` 必须位于 `public/assets/...`；base64 严格校验；解码后字节数计入 `max_assets_bytes`；路径穿越、路径冲突或越界返回 422 `path_invalid`。
- `package.json` 校验（profile 驱动）：dependencies/devDependencies/optionalDependencies/peerDependencies 的包名必须在白名单内；版本 specifier 只接受简单 semver（精确、`^`、`~`、`>=`、`<=`、`>`、`<`、x-range 如 `19.x`/`*`；拒绝 prerelease、`npm:` alias、git/file/http URL、dist-tag、hyphen/复合区间）；**请求区间必须覆盖缓存中的精确 pin**（可接受版本 = 白名单 ∩ `offline_cache`），否则预检阶段返回 HTTP 422 `dependency_not_allowed`，`details = {rejected:[{name, requested, reason, cached_version, accepted_range, suggestion}], allowed:[...]}`（例如 `react@^18.2.0` → `cached_version:"19.3.1"`、`suggestion:"react@19.3.1"`），不进入 `npm install --offline`；通过校验的依赖在清洗后的 `package.json` 中改写为缓存精确 pin，保证无 lockfile 的离线解析确定性。拒绝 `workspaces`、`overrides`、`resolutions`、`bundleDependencies`/`bundledDependencies`；`scripts` 被忽略并重写为 profile 的固定脚本（React 为 `tsc -b && vite build`，Vue 为 `vue-tsc -b && vite build`；均由 profile `build.scripts` 定义），不执行请求自带脚本。
- 源文件裸 import 扫描：非相对/非绝对 specifier（含 `node:*`）的包名必须在白名单（L0 白名单为空，任何裸 import 都返回 422 `dependency_not_allowed`）。该扫描是尽力而为，离线安装与 Vite 构建是第二道防线。
- 源文件（JS/TS/Vue，含 `vite.config.ts` 等构建配置）静态危险 API 拦截（W10-FIX-D / S-01）：`process.getBuiltinModule`（`getBuiltin*`/`BuiltinModule`）、`process.binding`/`_linkedBinding`/`dlopen`/`mainModule`、`createRequire`、`child_process`、非字面量动态 `import()`/`require()`、`node:*` 字面量 → HTTP 422 `dependency_not_allowed`，`details.disallowed_apis` 列出 `{file, api}`。这是尽力而为的纵深防御（字符串拼接/混淆仍可能绕过），不能替代进程/uid 隔离。
- 冻结白名单（在 ADR-0003/0005 基础上补齐官方 react-ts 模板与 Tailwind CSS 4 所需）：`react`、`react-dom`、`vite`、`@vitejs/plugin-react`、`typescript`、`@types/react`、`@types/react-dom`、`@types/node`、`tailwindcss`、`@tailwindcss/vite`、`postcss`、`autoprefixer`、`lucide-react`、`clsx`，以及 `offline_cache` 定义的精确缓存版本；全部单一来源定义在 `builder_sandbox/profiles/l1-react-vite-ts.json`（沙箱、Pip、Nova prompt/starter、worker、warm-cache 校验共用；`fixtures/warm/<profile-id>/package.json` 与 `package-lock.json` 是预热/测试锁版的镜像 fixture，与 profile 的一致性由测试保证）。L0 纯静态 profile 为 `builder_sandbox/profiles/l0-static.json`（`deps.allow=[]`、`offline_cache={}`、`build.kind=static`）。离线缓存应包含白名单内全部依赖；**用户请求了缓存未覆盖的版本**在预检阶段 422 `dependency_not_allowed`（`details.rejected[]` 带 `name`/`requested`/`cached_version`/`accepted_range`/`suggestion`），只有缓存/镜像本身缺包或损坏才在 `npm install --offline` 失败并返回 `build_failed`（`details.stage:"install"`）。
- Vue 3 profile 冻结白名单：`vue`、`@vitejs/plugin-vue`、`vite`、`typescript`、`vue-tsc`、`@types/node`，精确 pin 为 `builder_sandbox/profiles/l1-vue-vite-ts.json` 的 `offline_cache`；预热与锁版 fixture 为 `fixtures/warm/l1-vue-vite-ts/package.json` 与 `package-lock.json`（与 React fixture 并列，共用离线缓存目录）。
- L2 PWA profile：`builder_sandbox/profiles/l2-pwa.json`（`pwa` 字段与静态复制/图标生成/页面验证由 `lib/profile.js`、`lib/builder.js`、`lib/verify.js` 与 Python `app/domain/profile.py`/`pip.py` 共用）；`verify.pwa` 报告中的 `errors[]` 会出现在 `verify_failed` 中文 message 与 Pip 失败详情中，不写入 `verified`。
- `limits` 取 `min(request, server_default)`；默认值：`max_files=200`、`max_source_bytes=2097152`、`max_dist_bytes=10485760`、`max_dist_files=500`、`timeout_ms=120000`、`max_assets_bytes=20971520`、`max_assets=30`、请求体上限 `41943040` 字节（40MB）。`dist` 文件数与总大小在构建完成后收集产物时校验。
- 截图仅在 `options.capture_screenshot:true` 且 `status:"passed"` 时返回 `screenshot_png_base64`；PNG 超过 1MB 时置 `null`，不判失败。

### 4.3 已知残余风险（W10-FIX-D）

- builder-sandbox 仍在**单个 Node 进程、同一 uid（10001）**下执行 `npm install --offline`、`vite build`（含用户 `vite.config.ts`）与 Chromium；同一 Pod 内并发请求的临时目录虽然都是 0700，但对同 uid 进程仍可互读/互写。静态扫描（§4.2）与只读根文件系统、禁止 ServiceAccount token、NetworkPolicy、无 Secret 是当前缓解；真正的每请求隔离（独立 uid/Pod、gVisor/Kata、nsjail）是后续项。
- 未启用 Node `--permission`：实测 npm 11 在离线模式仍会改写缓存索引（cacache compact），且 `tsc`/`vite`/`npm run build` 需要跨多个路径读写并派生 shell/子进程，逐路径 `--allow-fs-*` 组合在不同 Node/npm 版本与镜像内未验证稳定；错误的 allowlist 会直接破坏构建。K8s 侧改用只读根文件系统 + 每次 Pod 启动复制一份可写 npm 缓存（`/cache` emptyDir）来降低缓存被篡改的影响。
- 沙箱 manifest（`deploy/k8s/sandbox.yaml`）已设置：`automountServiceAccountToken: false`、`seccompProfile: RuntimeDefault`、`runAsUser/runAsGroup: 10001`、`readOnlyRootFilesystem: true`、`/tmp` emptyDir `sizeLimit: 2Gi`（`/tmp/build`）、`/cache` emptyDir `sizeLimit: 1Gi`、`ephemeral-storage` requests 1Gi/limits 2Gi。真实集群下的读写与 OOM/并发表现需部署后验证（`[未验证]`）。
