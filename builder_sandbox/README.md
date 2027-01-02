# builder-sandbox (S0-03)

实现 [`docs/api/11-internal-sandbox.md`](../docs/api/11-internal-sandbox.md)（含 §4 T0-03 冻结补充）的**无状态内部 HTTP 服务**：按 profile 接收工程与烘焙资产（L1 React/Vue 3 + Vite + TypeScript 离线安装/构建；L0 纯静态 HTML/CSS/JS 无 npm 直接复制 `dist`；L2 PWA 纯静态 + manifest / service worker / 离线壳），headless Chromium 打开产物首页做页面验证，返回结构化 `build` / `dist` / `verify`。

- 无数据库连接、无业务密钥、无外网（页面验证拦截所有非本地请求；WebSocket 全部关闭并记为 `blocked_external_network`；本地仅放行验证静态服务端口）。
- 每个请求新建临时目录（`SANDBOX_TMP_ROOT`，默认 `/tmp/build`，0700），响应后/超时/客户端断开时在 `finally` 清理；构建/验证子进程随请求 `AbortController` 终止。
- 并发信号量默认 2（`SANDBOX_MAX_CONCURRENCY`），超出返回 503 `overloaded`（`Retry-After: 2`）。
- 只允许 Worker 在集群内访问，不挂 Ingress、不暴露公网。

## 目录

| 路径 | 作用 |
|---|---|
| `lib/validate.js` | 请求校验：`profile_id` 选择（缺省 L1 React；支持 L0/L1 React/L1 Vue/L2 PWA）、字段/limits 夹紧、路径规则、必填文件、L0/L2 `package.json`/后端文件拒绝与中文错误、L1 `package.json` 白名单与 specifier、裸 import 与 `.vue` `<style>` CSS `@import` 扫描、危险 Node API 静态拦截（`getBuiltinModule`/`process.binding`/`child_process`/动态非字面量 import 等）、assets base64/路径/字节/MIME+扩展名白名单 |
| `lib/builder.js` | 每请求临时目录（0700）；L1：`npm install --offline --ignore-scripts` → `npm run build`；L0/L2（`build.kind=static`）：不运行 npm/build 子进程，直接复制静态文件与 `public/assets/` 到 `dist` → dist 收集（拒绝 symlink、文件数/字节上限）；L2 额外按 `profile.pwa.icons` 生成确定性 PNG 图标；超时/请求取消杀进程组；日志路径脱敏 |
| `lib/verify.js` | 本地静态服务 + Playwright headless Chromium：console/pageerror/失败请求/DOM 摘要/可选截图；阻止外网 HTTP（仅放行 dist 端口）、关闭全部 WebSocket、`--host-resolver-rules` 禁外部 DNS；固定 30s 验证预算；L0 额外把空 DOM 计入硬错误；L2 检查 manifest/图标/SW 注册/离线壳并返回 `verify.pwa`；支持请求取消 |
| `lib/profile.js` | 加载并校验 `profiles/*.json` 全部 profile（L0 `l0-static`、L1 `l1-react-vite-ts`（默认）、L1 `l1-vue-vite-ts`、L2 `l2-pwa`）；semver 区间解析与缓存覆盖匹配 |
| `lib/sandbox.js` | 按 §4 错误落点组装 HTTP 响应；传递 `AbortSignal` |
| `lib/server.js` | 零依赖 `node:http`：`GET /healthz`、`POST /internal/build-and-verify`、请求体上限、并发信号量、客户端断开取消、SIGTERM 优雅退出 |
| `lib/chromium.js` | 解析 `SANDBOX_CHROMIUM_PATH` / Playwright 缓存（`chromium-*`、`chromium_headless_shell-*`）/ 系统 Chromium |
| `lib/config.js` | 从 profile 派生默认值、白名单、canonical scripts、entry/输出约定、verify 常量；环境变量解析 |
| `profiles/l0-static.json` | L0 纯静态 profile 单一来源：`build.kind=static`、无命令/脚本/依赖/缓存，`index.html` 入口、静态验收与 limits/security（ADR-0021 / CAP-4） |
| `profiles/l1-react-vite-ts.json` | L1 React profile 单一来源（默认 profile）：`build.kind=vite`、白名单与版本区间、离线缓存精确版本、构建命令/入口/输出、验收检查、limits、security（ADR-0021） |
| `profiles/l1-vue-vite-ts.json` | L1 Vue 3 profile 单一来源：Vue 3 + `@vitejs/plugin-vue` + Vite + TypeScript，构建命令 `vue-tsc -b && vite build`，独立白名单/离线缓存（ADR-0021 / CAP-5） |
| `profiles/l2-pwa.json` | L2 PWA profile 单一来源：`build.kind=static`、`pwa`（manifest / service worker / display / 颜色 / 图标）与必需文件/输出、验收、limits/security（ADR-0021 / CAP-6） |
| `scripts/ensure-test-env.mjs` | `npm test` 前置：依赖缺失时 `npm ci`，离线缓存缺失时自动预热或从 `SANDBOX_NPM_CACHE_SEED` 复制（#124） |
| `scripts/warm-cache.mjs` | 联网预热离线 npm 缓存（全部 Vite profile 白名单包 + 传递依赖）：逐 profile 锁定安装缓存 tarball，无锁安装缓存 registry packument 元数据；回写 `fixtures/warm/<profile-id>/package-lock.json` 与缓存 `.warm-manifest.json`；启动时校验 `fixtures/warm/<profile-id>/package.json` 全部为精确版本且恰好等于对应 profile `offline_cache` |
| `scripts/run-tests.mjs` | 契约验收套件（真实 HTTP，覆盖 L0 纯静态/L1 React/L1 Vue 3/L2 PWA 成功、跨栈与缓存覆盖拒绝、插件错误/限制/超时/页面验证/清理/profile 校验） |
| `fixtures/starter/` | 测试用官方 Vite `react-ts` 模板源文件（15 文件含 lockfile） |
| `fixtures/warm/<profile-id>/` | 各 Vite profile 预热缓存的镜像 fixture：`package.json`（全部精确版本）+ `package-lock.json`；单一来源是对应 profile 的 `offline_cache`，测试校验两者一致（React 与 Vue 共用同一 `.cache/npm-cache`） |
| `Dockerfile` | 多阶段镜像：离线缓存全白名单 + Chromium headless shell + 非 root |

## 本地运行与验收

需要 Node >= 22.12（实测 v26.8.1 / npm 11.19.0）、一个 Chromium（默认自动查找 Playwright 缓存或系统 Chrome，也可用 `SANDBOX_CHROMIUM_PATH` 指定）。

```bash
cd builder_sandbox
npm test                                       # 一条命令验收（约 70–140s，98 项用例）：缺依赖/缓存时自动准备，测试本身离线
npm run start                                  # 启动服务，默认 0.0.0.0:8080
curl -s http://127.0.0.1:8080/healthz
```

`npm test` 先跑 `scripts/ensure-test-env.mjs`：`node_modules` 缺失时执行 `npm ci`；`.cache/npm-cache` 缺失或 `.warm-manifest.json` 与当前 profiles 不一致时自动运行 `warm-cache.mjs`（首次联网，约 54s / 302 MB；也可用 `SANDBOX_NPM_CACHE_SEED=<已预热缓存目录>` 离线复制）。缓存已存在时直接跑离线验收；测试阶段只使用 `npm install --offline`，不访问外网。测试运行在 `SANDBOX_TMP_ROOT` 下创建独立的 `run-*` 临时根并在结束时删除，`cleanup_temp_dirs` 只检查本次运行目录，不会扫描或删除其他 worktree/进程的 `build-*`/`warm-*`（#177）。原始结果写到 `.tmp/test-results.json`（gitignored），失败时退出码非 0。`npm run warm-cache` 仍可单独刷新缓存与 `fixtures/warm/<profile-id>/package-lock.json`。

## Profile 配置（ADR-0021，CAP-3 / CAP-4 / CAP-5 / CAP-6）

沙箱启动时加载并校验 `profiles/*.json` 全部 profile：`l0-static.json`（L0 纯静态 HTML/CSS/JS）、`l1-react-vite-ts.json`（L1 React + Vite + TS，默认）、`l1-vue-vite-ts.json`（L1 Vue 3 + Vite + TS）与 `l2-pwa.json`（L2 PWA 纯静态 + manifest / SW / 离线壳）。每个 profile 的入口、构建类型（`build.kind`: `vite` / `static`）、输出要求、依赖/缓存、验收检查、limits 与 security 统一写在 profile 文件；沙箱（`lib/profile.js` → `lib/config.js`/`validate.js`/`builder.js`/`verify.js`/`warm-cache.mjs`）与 Python（`app/domain/profile.py` → `app/domain/pip.py`、`app/agent_runtime/starter.py`、Nova/Pip 提示词、`app/worker/sandbox.py`）都读取同一批文件；加载时校验 schema 与一致性（未知字段、`static` 声明命令/依赖/缓存、缺失/多余缓存 pin、区间不覆盖 pin、非法 semver、放宽 security 均直接报错）。

`POST /internal/build-and-verify` 可选 `profile_id`：缺省 `l1-react-vite-ts`（兼容旧 L1 请求），`l0-static` 与 `l2-pwa` 走纯静态路径（不执行 `npm install`/`vite build`，构建日志无 npm 输出，直接把 `files` 与 `assets` 复制到 `dist`；`public/...` 映射到 `dist/...`，`public/assets/...` 映射到 `dist/assets/...`）；`l2-pwa` 额外生成 `profile.pwa.icons` 指定的 PNG 图标并校验 manifest（`application/manifest+json`）、manifest link、图标、SW 注册与离线壳，结果放入 `verify.pwa`。未知/非字符串 `profile_id` 返回 400 `bad_request`。L0/L2 缺少必需文件、非法路径/素材路径、超限、携带 `package.json`/后端文件或验证失败均返回与 L1 相同的错误码/字段结构，但 `message` 为中文可操作提示；L0/L2 空 DOM 在 Playwright 验证阶段即判 `verify_failed`。

L1（React 与 Vue）依赖校验遵循 **可接受版本 = `deps.allow` 白名单 ∩ `offline_cache` 精确版本**：请求 `package.json` 的 specifier 必须是简单 semver（精确、`^`、`~`、`>=`、`<=`、`>`、`<`、x-range 如 `19.x`/`*`；拒绝 prerelease、alias、git/file/URL、dist-tag、hyphen/复合区间），且区间必须覆盖缓存 pin。未覆盖的版本（如 `react@^18.2.0`）在预检阶段返回 HTTP 422 `dependency_not_allowed`，`details.rejected[]` 带 `name`、`requested`、`reason`、`cached_version`、`accepted_range`、`suggestion`（如 `react@19.3.1`），不会进入 `npm install --offline`；覆盖 pin 的区间在清洗后的 `package.json` 中改写为精确 pin，保证无 lockfile 的离线安装确定性。L0 请求出现 `package.json`/npm 锁文件、服务端文件（`server.py`/`requirements.txt` 等）、TS/JSX/Vue 文件或裸 npm import 同样返回 422 `dependency_not_allowed`（中文说明 L0 仅支持纯静态 HTML/CSS/JS，后端/API 或 SSR 需要更高档位）。

**新增一个 profile（如 Svelte）**：

1. 在 `profiles/` 新增 `<id>.json`，填写 `id`/`display_name`/`tier`/`status`/`app_shapes`/`runtime`/`entry`/`build`（`kind: vite|static` 及对应字段）/`deps`/`offline_cache`/`acceptance`/`limits`/`security`；`planned` profile 只用于能力矩阵展示，不接单。
2. 确认 `lib/profile.js` 与 `app/domain/profile.py` 会自动加载新文件（当前无需改活动 profile 常量；默认 profile 仍为 `l1-react-vite-ts`，worker 按版本文件推导 L0/L1/L2 并在请求中传 `profile_id`）。
3. 若 `build.kind=vite`，准备该 profile 的预热依赖 fixture/离线缓存（`fixtures/warm/<profile-id>/package.json` 必须等于其 `offline_cache`，运行 `warm-cache.mjs` 生成 lockfile）与 Python starter 模板（`app/agent_runtime/starter.py`）；`build.kind=static` 无需缓存。
4. 补 profile 加载/一致性测试、沙箱构建与页面验证用例；不需要复制业务逻辑，消费方按同一契约读取。

## 环境变量（均非密钥）

| 变量 | 默认 | 说明 |
|---|---|---|
| `HOST` | — | 不使用；监听地址读 `SANDBOX_HOST` |
| `SANDBOX_HOST` | `0.0.0.0` | 监听地址（本地可设 `127.0.0.1`） |
| `PORT` | `8080` | 监听端口 |
| `SANDBOX_NPM_CACHE` | `<repo>/builder_sandbox/.cache/npm-cache` | 离线 npm 缓存目录（镜像内 `/opt/npm-cache`） |
| `SANDBOX_TMP_ROOT` | `/tmp/build` | 每请求临时目录根（镜像内 `/tmp/build`，需可写） |
| `SANDBOX_CHROMIUM_PATH` | 自动发现 | 显式 Chromium/headless shell 可执行文件 |
| `PLAYWRIGHT_BROWSERS_PATH` | 自动发现还会检查 `/ms-playwright` | Playwright 浏览器缓存根（镜像内 `/ms-playwright`） |
| `SANDBOX_MAX_BODY_BYTES` | `41943040`（40 MB） | HTTP 请求体上限 |
| `SANDBOX_MAX_CONCURRENCY` | `2` | 同时进行的构建+验证请求上限；超出返回 503 `overloaded` |
| `SANDBOX_NPM_BIN` | `npm` | npm 可执行文件路径 |

服务只读取上表变量；构建子进程环境由 `builder.js` 白名单构造（`PATH`/`HOME`/`TMPDIR`/`LANG`/`CI`/`NO_COLOR`/`FORCE_COLOR`/`NODE_ENV`/`npm_config_*`），不传递宿主业务环境变量；`npm_config_userconfig` 指向临时空 `.npmrc`，不受宿主 npm 配置影响。

## API 摘要

- `GET /healthz` → 200 `{"status":"ok","runtime":"node","chromium":"ok"}`；Chromium 不可用时 503 `chromium:"unavailable"`。
- `POST /internal/build-and-verify`：`content-type: application/json`，默认请求体上限 40 MB；`limits` 取 `min(request, server_default)`；可选 `profile_id`（默认 `l1-react-vite-ts`，L0 用 `l0-static`，L1 Vue 用 `l1-vue-vite-ts`，L2 PWA 用 `l2-pwa`）。
  - 预检错误：400 `bad_request`（含未知 `profile_id`）、413 `limits_exceeded`、422 `path_invalid` / `dependency_not_allowed`，body `{"error":{code,message,details?},"request_id":string|null}`；L0 的 `message` 为中文可操作提示，details 结构不变。
  - `assets[]` 仅允许二进制白名单扩展名 `png/jpg/jpeg/gif/webp/avif/ico/woff/woff2/ttf/otf/mp4/webm/mp3/wav`，且 `mime` 必须与扩展名一致（与 `verify.js` 的 MIME 表一致）；`text/html`、`image/svg+xml`、JS/CSS、脚本/HTML/SVG 内容与不匹配组合返回 400 `bad_request`。
  - L0 纯静态：必须含根目录 `index.html`（缺失 422 `path_invalid` 中文提示）；无需 `package.json`，携带 `package.json`/npm 锁文件/后端文件/TS/JSX/Vue 文件返回 422 `dependency_not_allowed`；构建阶段不执行 npm，直接复制到 `dist`，`build.log` 无 npm 输出。
  - 构建阶段失败（`build_failed` / `timeout` / 构建后 dist 超限 `limits_exceeded`）：HTTP 200、`status:"failed"`、`build.error`、`dist:null`、`verify:null`、`error:null`；L0 的中文 `message` 说明超限字段/修复方向。
  - 页面验证硬错误（L0/L2 含空 DOM；L2 另含 `verify.pwa.ok=false`）：HTTP 200、`status:"failed"`、`build.status:"passed"`、完整 `verify`（L2 含 `pwa` 报告）、顶层 `error.code:"verify_failed"` + 计数 details；L0/L2 的中文 `message` 提示 console/page 报错、失败资源请求、空 DOM 或 PWA 检查修复方式。
  - 沙箱内部错误：HTTP 500 `internal_error`（不返回内部路径/环境/浏览器路径）。
- `timeout_ms` 覆盖构建阶段（L1 `npm install --offline --ignore-scripts` + `npm run build`；L0/L2 静态复制、图标生成与 dist 收集）；页面验证固定独立 30s 预算；所有 profile 的 `dist/index.html` 必须存在（L2 另需 `dist/manifest.webmanifest` 与 `dist/sw.js`）；截图仅在 `options.capture_screenshot:true` 且 `status:"passed"` 时返回，PNG > 1 MB 置 `null`（不判失败）。

实现细节与 T0-03 冻结契约的差异：`package.json` JSON 解析失败/字段类型错误（如 `dependencies` 非对象）按 §4.1 归类为 **400 `bad_request`**（字段类型错误），白名单/specifier/`workspaces`/`overrides` 归类为 422 `dependency_not_allowed`。

## Docker 镜像

```bash
cd builder_sandbox
docker build -t super-atoms-sandbox:local .
docker run --rm -p 127.0.0.1:8080:8080 --network=none super-atoms-sandbox:local &
curl -s http://127.0.0.1:8080/healthz
docker exec <container> id   # 期望 uid=10001(sandbox) gid=10001(sandbox)
# 容器内跑验收（需要挂载/包含 fixtures；镜像已内置 fixtures 与缓存，Chromium 在 /ms-playwright）：
docker exec <container> node scripts/run-tests.mjs
```

镜像要点：

- 多阶段：`deps`（`npm ci` 仅装 `playwright-core@1.63.0`）→ `warm`（`warm-cache.mjs` 联网预热全部 Vite profile 白名单依赖（React 14 + Vue 6）到 `/opt/npm-cache`）→ `runtime`（安装 Playwright `chromium-headless-shell` + 系统依赖，复制缓存/代码）。
- 非 root：`USER 10001:10001`（`sandbox`），应用文件 root 只读，`/tmp/build` 与 `/opt/npm-cache` 归 `sandbox` 写入。
- 只读根文件系统注意：npm 11 在 `--offline` 下仍会改写缓存索引（`cacache` compact，实测只读缓存会让无 lockfile 的离线安装 `ENOTCACHED`），因此 K8s manifest（`deploy/k8s/sandbox.yaml`）用 `seed-npm-cache` initContainer 把 `/opt/npm-cache` 复制到可写 `emptyDir`（`/cache/npm-cache`），主容器 `SANDBOX_NPM_CACHE=/cache/npm-cache`；镜像内原始 `/opt/npm-cache` 不被运行时改写（只读根文件系统下只读）。直接 `docker run` / 容器内跑测试时仍用可写的 `/opt/npm-cache`。
- 无 DB 驱动、无 Secret、无业务环境变量；`EXPOSE 8080` 仅声明内部端口。
- 缓存预热幂等：`npm run warm-cache` 或 `docker build` 中 `node scripts/warm-cache.mjs` 重复执行刷新同一缓存（干净缓存实测 51.7s，重复 7.3s，缓存 275 MB / `du` 267 MB），同输入下各 `fixtures/warm/<profile-id>/package-lock.json` 哈希不变；临时目录自动清理。
- 体积预估（未实构建）：Node slim 基础 ~80 MB + 热缓存 ~275 MB + headless shell 及其依赖 ~300 MB，合计约 600–700 MB；实际值需在 Docker 构建后记录（见下）。

### 本机 Docker 状态

**`[未验证]`**：本机 Docker daemon 未运行（`Cannot connect to the Docker daemon at unix:///Users/alfredchaos/.docker/run/docker.sock`），因此未执行 `docker build` / 容器内验收。交付 S0-04/CI 在 Linux 上执行上述命令并记录镜像体积、`docker run --network=none` 下 `/healthz` 与示例构建结果、`id` 非 root 校验。本机验证覆盖了同一 JS 代码、同一 npm 离线缓存流程（macOS arm64，Chrome for Testing 159）；W10-FIX-D 前基线为 70 项验收（`npm test`：70 passed / 0 failed），W10-FIX-D 增加 6 项安全/并发/取消回归后为 76 项，issue #170 增加 1 项离线缓存锁版回归后为 77 项，CAP-3/#161 增加 6 项 profile 校验/缓存覆盖拒绝/区间构建回归后为 83 项，CAP-4/#162 增加 9 项 L0 profile 校验/无 npm 静态构建/离线验证/中文错误回归后为 92 项，CAP-5/#163 增加 3 项 Vue profile 校验/Vue 离线构建验证/跨栈拒绝回归后为 95 项（本机 `npm test`：95 passed / 0 failed，约 65s；干净 worktree/cache 首次运行会自动准备依赖与缓存）。

## 资源限制与 NetworkPolicy 假设（S0-04 部署输入）

| 项 | 建议 / 说明 |
|---|---|
| 网络 | 无外网 egress；NetworkPolicy 只允许 `worker` Pod → sandbox `8080/tcp`；不创建 Ingress、不暴露公网。`npm install --offline` 与页面请求拦截均不依赖外网；容器内可用 `--network=none` 复跑验收。 |
| 凭据 | 不挂载任何 Secret / ConfigMap 敏感项；无 DB 连接串；只挂非敏感 env（上表）。 |
| 资源 | requests `250m` / `512Mi`，limits `1` / `1.5Gi`（单请求构建峰值约 `node_modules` 83 MB + Chromium ~250 MB；并发时磁盘/内存线性增长）；`ephemeral-storage` requests `1Gi` / limits `2Gi`（已写入 `sandbox.yaml`）。 |
| 临时目录 | `SANDBOX_TMP_ROOT=/tmp/build`；`sandbox.yaml` 设置 `readOnlyRootFilesystem: true` + `/tmp` emptyDir `sizeLimit: 2Gi`、`/cache` emptyDir `sizeLimit: 1Gi`（npm 缓存副本）。 |
| 并发 | 服务内置信号量 `SANDBOX_MAX_CONCURRENCY`（默认 2，`sandbox.yaml` 显式设为 2），超出返回 503 `overloaded`；客户端断开时取消构建/验证。未做 2–4 并发 cgroup OOM 压测（见下）。 |
| 超时 | 单请求构建 `timeout_ms` 默认/上限 120s + 验证固定 30s；Service/网关读超时建议 ≥ 180s，worker 侧整体超时留余量。 |
| 探针 | `GET /healthz`（200/503）；`initialDelaySeconds: 5`、`periodSeconds: 15`。Chromium 缺失时 readiness 会失败。 |
| 安全上下文 | `sandbox.yaml` 已设置：Pod `automountServiceAccountToken: false`、`runAsNonRoot: true`、`runAsUser/runAsGroup: 10001`、`fsGroup: 10001`、`seccompProfile: RuntimeDefault`；容器 `allowPrivilegeEscalation: false`、`readOnlyRootFilesystem: true`、`capabilities.drop: ["ALL"]`。浏览器以 `--no-sandbox` 运行（容器内无 user namespace），隔离由非 root + 无网络 + 无密钥 + 容器边界提供。 |

## 已知限制与未验证项

- **Docker/Linux 构建**：本机无 Docker daemon，`docker build`、容器内 `/healthz`/验收、非 root 与 `--network=none` 均 `[未验证]`；Linux 上 `vite@8`/`typescript@7` 含平台原生二进制，需在镜像构建时由 `warm-cache` 缓存 linux-x64/arm64 版本，同一镜像内自动匹配架构。
- **Chromium 版本**：本地验收用缓存 Chrome for Testing 159.0.8154.6；镜像用 Playwright `chromium-headless-shell`（1.63.0 对应 153.0.8010.12 rev 1243）。两者均通过同一 `chromium.js` 发现与同一 Playwright 接口，但镜像内实际启动 `[未验证]`。
- **Chromium 体积**：镜像采用 headless shell（非完整 Chrome for Testing）；实际镜像大小未测量。
- **并发/慢构建**：已验证构建阶段（`vite` 插件忙等）超时与 install 阶段超时、并发上限 503、客户端断开取消（杀掉 install 子进程并清理目录）；未做 2–4 并发 cgroup OOM/CPU 限额演练。
- **S-01 残余风险（未完全隔离）**：同一 Pod 内所有请求仍在同一 Node 进程、同一 uid（10001）下运行 `npm install` / `vite build`（执行用户 `vite.config.ts`）与 Chromium；`0700` 临时目录对同 uid 进程不构成隔离，并发请求理论上仍可互读/互写。当前缓解：静态拦截危险 API（`process.getBuiltinModule`/`binding`/`child_process`/动态非字面量 import 等）、只读根文件系统、每次 Pod 启动的可写缓存副本、无 Secret/无 SA token/NetworkPolicy、并发上限 2。静态扫描可被字符串拼接/混淆绕过；`run-tests.mjs` 回归用例覆盖 `vite.config.ts` 中 `process.getBuiltinModule` 与 `process.binding` 被 422 拒绝。
- **Node `--permission` 未启用**：实测/分析见 `docs/api/11` §4.3（npm 11 离线仍写缓存索引、`npm run build` 需派生 shell/子进程与多路径读写，无法在不破坏构建的前提下用静态 allowlist 稳定包裹）；真正的每请求隔离需独立 uid/Pod 或 gVisor/nsjail，属后续项。
- **验证 30s 上限**：实现以剩余预算约束 launch/goto/wait/evaluate/screenshot；未用挂死页面实测到 30s。CI 冷启动首次 Chromium launch 实测可达 ~15s，因此 `run-tests.mjs` 在计时用例前先预热一次浏览器，避免冷启动挤占首个请求的 30s 验证预算（生产首个请求仍直接受 30s 预算约束，见 issue #170）。
- **截图压缩**：> 1 MB 直接置 `null`；复杂页面缩略图压缩/裁剪留待后续。
- **裸 import / 危险 API 扫描**：正则尽力而为（可被混淆绕过）；离线安装、只读根文件系统、无网络/密钥与 Vite 构建为后续防线，不能替代进程/uid 隔离。
- **日志长度**：`build.log` 截断到 256 KiB（与 T0 校准一致）。
- **缓存版本漂移**：离线缓存是 `warm-cache` 时刻的 registry 快照；请求 specifier 不在缓存覆盖范围（如 `react@^18.2.0`）现在于预检阶段返回 HTTP 422 `dependency_not_allowed`（`details.rejected[]` 带 `cached_version`/`accepted_range`/`suggestion`），不再进入 install 阶段触发 `ENOTCACHED`；覆盖 pin 的区间会按缓存精确 pin 安装。缓存本身缺包/损坏仍属基础设施故障（`build_failed`，`details.stage:"install"`）。profile 是单一来源（`offline_cache`），`fixtures/warm/<profile-id>` 与 starter fixture/lockfile 是一致性校验对象；一致性由 `profile_matches_warm_and_starter_fixtures`、`offline_cache_fixture_pins` 与 Python `test_capability_profile.py` 覆盖。
- **资产类型**：白名单仅覆盖上述二进制扩展名与对应 MIME；注入脚本/HTML/SVG 或 MIME 与扩展名不匹配的请求在预检阶段返回 400 `bad_request`，不进入构建。
- **白名单范围**：React profile 冻结 14 个包（`profiles/l1-react-vite-ts.json`），Vue profile 冻结 6 个包（`profiles/l1-vue-vite-ts.json`）；均不含 Radix/shadcn 等后续依赖，且两栈白名单互斥（Vue 不可引入 React，React 不可引入 Vue）。扩展需评审后更新对应 profile 的 `deps.allow`/`offline_cache` 并同步 `fixtures/warm/<profile-id>/` 的 warm fixture 与 lockfile。
