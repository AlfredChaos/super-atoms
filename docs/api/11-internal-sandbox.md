# 11 · 内部沙箱契约（Worker → builder-sandbox）

> 相关：ADR-0003、ADR-0005、03 §5.2.4、04 §6.2 / §6.9、架构 §8.2。**非公网 API**：仅集群内 NetworkPolicy 允许 Worker 访问；沙箱无数据库权限、无业务密钥、无外网、非 root；临时目录每请求清空。

## 1. 端点

### `GET /healthz`

沙箱存活探针；200 `{"status":"ok","runtime":"node","chromium":"ok"}`（不返回依赖/内部路径细节）。

### `POST /internal/build-and-verify`

Worker 在 `build_version` 任务中调用。只接受 `application/json`；单请求体上限由部署配置（建议 40MB，含 base64 资产；T0 校准）；超时 120s（可配置，默认 120s）。

**请求**

```json
{
  "request_id": "bvr_...",
  "version_id": "v_...",
  "build_id": "b_...",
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
| `files` | 文本源文件 `path → utf8 content`；路径必须相对、规范化（禁止 `..`、绝对路径、空/反斜杠、隐藏保留路径）；≤200 文件、总量 ≤2MB（按 limits 可收紧）；必须含 `package.json`/`index.html`（starter 提供默认，Nova 可修改）；二进制不可放 `files` |
| `assets` | 已烘焙进构建的二进制资产（Worker 从 AssetStore 读出）；`path` 在 `public/assets/...` 下；base64 编码；总数/总量按 limits；**不信任文件名**，由沙箱重新规范化 |
| `limits` | 可选；不得超过沙箱内置上限（取 `min(request, server_default)`）；`timeout_ms` 最大 120000 |
| `options.capture_screenshot` | 是否返回首页截图（base64 PNG）；默认 false；worker 可按需开启 |
| `package.json` | 依赖必须在白名单；`npm install --offline --ignore-scripts` 只使用预装缓存；禁止 postinstall/任意脚本；禁止未授权依赖 |

允许依赖白名单（ADR-0003/0005，T0 校准）：`react`、`react-dom`、`vite`、`@vitejs/plugin-react`、`typescript`、`tailwindcss`、`postcss`、`autoprefixer`、`lucide-react`、`clsx` 等 starter 白名单；沙箱/Worker 拒绝白名单外的 dependencies/import。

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
- `build.status ∈ {passed, failed, error}`；`build.error` 对象：`{code, message, details?}`；错误码至少：`dependency_not_allowed`、`path_invalid`、`limits_exceeded`、`build_failed`、`timeout`、`verify_failed`、`internal_error`。
- `dist.files` 每个 `{path, encoding: "utf8"|"base64", content}`；总大小/文件数不超过 limits；`dist` 由 Worker 写 `artifacts`（不落沙箱持久存储）。
- `verify`：Playwright/Chromium 打开 dist 首页（本地静态服务）捕获 console/pageerror/failed_requests、DOM 摘要、可选截图；**P0 只做加载/console/DOM 验证，交互冒烟/截图对比 P1**（ADR-0005/0011）；`verify` 失败时 `status=failed`，worker 回喂 Nova（≤2 轮）。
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
