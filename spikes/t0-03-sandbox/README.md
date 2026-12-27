# T0-03 builder-sandbox spike

离线 Vite + React + TypeScript 多文件构建、无头 Chromium 页面验证、以及
`docs/api/11-internal-sandbox.md` 的 stateless HTTP 契约验证。**spike 代码，不是生产服务**
（生产实现见 S0-03）。

验收报告：[`docs/implementation/spikes/T0-03.md`](../../docs/implementation/spikes/T0-03.md)。

## 复现

需要 Node >= 22（实测 v26.8.1）与一个可用的 Chromium / Chrome for Testing（默认自动查找
Playwright 缓存 `chromium-*` 或系统 Chrome；也可用 `SANDBOX_CHROMIUM_PATH` 指定）。

```bash
cd spikes/t0-03-sandbox
npm install --ignore-scripts --no-audit --no-fund   # 仅安装 playwright-core（spike 驱动）
npm run warm-cache                                  # 一次性联网：预热 starter 依赖到 .cache/npm-cache
npm run spike                                       # 之后全离线：构建 + 验证 + 全部错误路径
```

`npm run spike` 约 20s，输出 42 个 `PASS/FAIL` 用例，原始结果写到 `.tmp/spike-results.json`。
任何断言失败会以非 0 退出。

## 目录

| 路径 | 作用 |
|---|---|
| `starter/` | 官方 Vite `react-ts` 模板（create-vite v9.4.2 派生，纯文本源文件；二进制资产走请求 `assets`） |
| `lib/validate.js` | 请求校验：路径、`package.json` 依赖白名单、import 扫描、limits 夹紧、assets base64/路径 |
| `lib/builder.js` | 临时目录写文件树 → `npm install --offline --ignore-scripts` → `npm run build` → 收集 dist；超时杀进程组 |
| `lib/verify.js` | 本地静态服务 + Playwright Chromium：console/pageerror/失败请求/DOM/可选截图；拦截外网请求 |
| `lib/sandbox.js` | 按 docs/api/11 组装 `status/build/dist/verify/error` 响应 |
| `lib/server.js` | 零依赖 `node:http` 服务：`GET /healthz`、`POST /internal/build-and-verify`、请求体上限 |
| `scripts/warm-cache.mjs` | 一次性联网预热 `.cache/npm-cache` 并回写 `starter/package-lock.json` |
| `scripts/run-spike.mjs` | 端到端验收脚本（真实 HTTP 调用） |

## 配置（环境变量，均非密钥）

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | `8080` | `npm run serve` 监听端口（仅 127.0.0.1） |
| `SANDBOX_NPM_CACHE` | `.cache/npm-cache` | 离线 npm 缓存目录 |
| `SANDBOX_CHROMIUM_PATH` | 自动查找 | Chromium/Chrome 可执行文件 |
| `SANDBOX_TMP_ROOT` | `.tmp` | 每请求临时目录根（每次 mkdtemp，响应后删除） |
| `SANDBOX_MAX_BODY_BYTES` | `41943040` | 请求体上限（40MB） |
| `SANDBOX_NPM_BIN` | `npm` | npm 可执行文件 |

## 最小服务

```bash
npm run serve
curl -s http://127.0.0.1:8080/healthz
# {"status":"ok","runtime":"node","chromium":"ok"}
```

`POST /internal/build-and-verify` 的请求/响应见 `docs/api/11-internal-sandbox.md` 与报告中的冻结补充。

## 安全边界（spike 已实现）

- 请求路径规范化：拒绝绝对路径、`..`、反斜杠、隐藏/保留段、`node_modules/`、`dist/`；资产只允许 `public/assets/...`。
- 依赖白名单：检查 `package.json` 的 dependencies/devDependencies（及其他 section）；拒绝 alias/git/file/URL specifier、`overrides`/`workspaces`；扫描裸 import（含 `node:*`）。
- `package.json` 的 `scripts` 被重写为固定脚本（`tsc -b && vite build`），不执行用户脚本；`npm install --ignore-scripts --offline`。
- 子进程只继承最小环境变量（PATH/HOME/TMPDIR/CI/NO_COLOR/FORCE_COLOR/NODE_ENV/npm_config_*），不传任何业务密钥或数据库配置。
- 超时（`limits.timeout_ms` 覆盖 install+build）杀整个进程组；临时目录 `finally` 删除；输出日志替换掉工作目录/缓存路径。
- 页面验证阻止并记录所有非 `127.0.0.1`/`localhost` 请求（`blocked_external_network`），无需外网。
