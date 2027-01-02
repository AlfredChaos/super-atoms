# L2 PWA：安装、离线壳与缓存策略

> 对应 [#164](https://github.com/AlfredChaos/super-atoms/issues/164)（CAP-6）与 [#189](https://github.com/AlfredChaos/super-atoms/issues/189)（CAP-6b）。**当前实现范围**：纯静态 HTML/CSS/JS PWA（`l2-pwa` profile）；不新增原生打包、商店上架、推送服务端或后端运行时。

## 1. 结构与能力边界

- **profile**：`builder_sandbox/profiles/l2-pwa.json`（单一来源）。`build.kind=static`，与 L0 一样直接把文件复制到 `dist`（不执行 npm/构建）；额外要求 `index.html`、`manifest.webmanifest`、`sw.js`，并按 `pwa.icons` 生成确定性 PNG 图标。
- **starter**：`index.html`（`<link rel="manifest">`、主题色、`#install-app` 按钮）、`styles.css`、`app.js`（`navigator.serviceWorker.register('./sw.js')` + `beforeinstallprompt`）、`manifest.webmanifest`、`sw.js`（离线壳缓存）。
- **图标**：构建时按 profile 的 `theme_color`/`background_color` 生成 `icons/icon-192.png`、`icons/icon-512.png`、`icons/icon-maskable-512.png`；草稿里不需要也不应提交二进制图标。
- **明确不支持**：React/Vue 等框架 + PWA（入口路由 `reject_pwa_framework_planned`）；`package.json`/npm 依赖、后端/API/SSR、原生 iOS/Android 构建与上架、推送服务端。`l2-pwa` 离线范围只有**应用壳**（HTML/CSS/JS/manifest/图标），atomsdb/API 数据不缓存；需要离线本地状态请用 `localStorage`。

## 2. 安装前置条件

| 条件 | 说明 |
|---|---|
| 安全上下文 | `https://` 或本机 `http://localhost` / `127.0.0.1`（`window.isSecureContext === true`）；普通局域网 `http://<ip>` 不可注册 SW |
| manifest | 页面含 `<link rel="manifest" href="./manifest.webmanifest">`；HTTP `Content-Type: application/manifest+json`；字段 `name`/`short_name`/`start_url`/`scope`/`display=standalone`/`theme_color`/`background_color` 与 `icons`（192、512 及 maskable）齐全 |
| service worker | `sw.js` 可访问且 `Content-Type` 为 JS，页面在安全上下文注册成功并激活；`fetch` 处理器存在且能离线返回应用壳 |
| origin | 预览 `https://pv-<preview_slug>.<PUBLIC_APP_DOMAIN>` 与发布 `https://<slug>.<PUBLIC_APP_DOMAIN>` 是不同 origin，SW/缓存/localStorage/atomsdb 命名空间互不共享；安装验证请用**已发布**子域（预览链接关闭或轮换后该 origin 立即 404） |

生产环境由 Ingress 通配 DNS + TLS 覆盖 `*.<PUBLIC_APP_DOMAIN>`；本地验证可用 `localhost` 或验证脚本的 Host 路由映射。

## 3. 安装步骤

### Android Chrome（人工验证）

1. 版本通过构建与 Pip 验收并**发布**后，在 Android Chrome（非无痕/WebView）打开 `https://<slug>.<PUBLIC_APP_DOMAIN>`。
2. 等待页面加载完成（应用显示「安装到主屏」按钮时点击；按钮未出现也可用 Chrome 右上角菜单 →「安装应用」/「添加到主屏幕」）。
3. 确认安装；从主屏幕启动应进入 standalone 窗口。
4. 打开飞行模式后重新启动，应用壳与静态文件应仍可显示（数据读写需要网络）。

> 未在真实 Android 设备上由 CI 自动验证；自动化覆盖见 §5（Playwright 检查 manifest/图标/SW 注册/离线壳）。本地调试可用 `chrome://inspect` 连接设备确认 Secure Context、SW 状态与缓存。

### iOS Safari / 桌面浏览器

- **iOS Safari**：分享菜单 →「添加到主屏幕」。iOS 对 manifest 字段支持不完整、没有 `beforeinstallprompt`；SW 在安全上下文可用，但系统可能回收站点存储。
- **桌面 Chrome/Edge**：地址栏安装图标或菜单 →「安装 Super Atoms…」；同样要求安全上下文与有效 manifest/SW。

## 4. 离线壳、更新与缓存头

**离线壳行为（starter `sw.js`）**：`install` 预缓存 shell（`./`、`./index.html`、`./styles.css`、`./app.js`、`./manifest.webmanifest` 与全部图标）并 `skipWaiting`；`activate` 清理旧 cache 并 `clients.claim`；`fetch` 仅处理同源 GET，导航请求回退到缓存的 `./index.html`，其余缓存优先、未命中再联网。`CACHE` 常量标识壳版本（starter 为 `super-atoms-pwa-shell-v1`）。

**静态资源缓存头**（预览 `pv-*` 与发布 `<slug>` 两条路径一致，见 `app/api/app_host.py`）：

| 资源 | `Cache-Control` | 理由 |
|---|---|---|
| `index.html` / SPA fallback | `no-store` | 入口 HTML 必须拿到最新 manifest/SW 引用 |
| `manifest.webmanifest`（任意 `*.webmanifest`） | `no-cache` | 固定入口；每次协商重取，名称/主题色/图标变化立即生效 |
| `sw.js`、`service-worker.js` 等 SW 文件（含子目录 basename） | `no-cache` | SW 不可被 immutable/长缓存；浏览器更新检查应拿到最新脚本 |
| `assets/*`（内容哈希） | `public, max-age=31536000, immutable` | Vite 哈希静态资源可长期缓存 |
| `icons/*` 与其他非哈希静态文件 | `public, max-age=300` | 固定文件名（图标由 profile 颜色生成），短缓存而非 immutable |

- `no-cache` 表示可存储但每次使用前必须重新验证，不是“禁止缓存”。manifest 响应 `Content-Type: application/manifest+json`；SW 为 `text/javascript; charset=utf-8`；图标为 `image/png`。
- 非 PWA 的 L0/L1 应用沿用同一 app-host 策略（`index.html` `no-store`、`assets/*` immutable、其他非哈希文件 300s），行为不变。

**更新方式**

- 发布新版本后，浏览器再次访问时因 `sw.js` 为 `no-cache` 会重新校验脚本。**只要壳文件内容变化，必须同时修改 `sw.js`（递增 `CACHE` 版本，如 `super-atoms-pwa-shell-v2`）**，否则已安装客户端可能继续从旧 cache 提供 `index.html`/脚本。
- 新 SW 安装后 `skipWaiting` + `clients.claim` 接管；用户刷新一次（必要时关闭后重新打开 PWA）即可看到新壳。
- manifest/图标更新受 `no-cache`（manifest）与 300s 短缓存（图标）影响；立刻验证可清除站点数据或等待 5 分钟。
- 预览链接按版本生成；切换版本会得到新 `pv-*` origin，旧安装不会复用新预览。

## 5. 验证与限制

- **沙箱页面验证**：`verify.pwa` 返回 `{ok, secure_context, manifest_linked, manifest_ok, icons_ok, service_worker_registered, offline_shell_ok, errors[]}`；失败时 `status:"failed"`、`error.code="verify_failed"`，worker 记录 failed Build 并进入修复轮。
- **Pip 硬规则**：检查草稿 manifest 路径与字段、图标（源码 manifest + 构建产物图标）、`serviceWorker.register('./sw.js')`、`verify.pwa.ok`；任一缺失/失败即不通过，版本不会进入 `verified`。
- **自动化**：`tests/test_l2_pwa_profile.py`（profile/starter/Pip/路由）、`tests/test_pipeline_s1_05.py`（离线验证失败进入修复轮）、`tests/test_s1_06_host.py`（预览/发布缓存头与 Content-Type）、`builder_sandbox/scripts/run-tests.mjs`（真实构建 + Playwright PWA 验证）。
- **未自动化**：真实 Android Chrome / iOS Safari 设备安装与断网打开为人工验收项（`[未验证]` in CI）；无推送、无后台同步、无 API 数据离线缓存。

## 6. 故障排查

| 现象 | 排查与处理 |
|---|---|
| 不出现安装按钮/菜单 | 确认 HTTPS 或 localhost、`<link rel="manifest">` href 正确、manifest JSON 合法且字段/192/512/maskable 图标齐全、SW 已注册并激活、不是无痕模式、未重复安装；按钮依赖 `beforeinstallprompt`，不触发时用浏览器菜单安装 |
| 无法离线打开 | 确认 SW `ready`/active（首次安装后需再加载一次）、DevTools → Application → Cache Storage 有 shell 缓存、`sw.js` 的 `SHELL` 包含所有入口文件；无痕模式或清除站点数据会移除缓存 |
| 发布后页面仍是旧内容 | 旧 SW 缓存优先返回壳；递增 `sw.js` 的 `CACHE` 并发布新版本，刷新/重开 PWA；检查 `manifest.webmanifest`/`sw.js` 响应为 `no-cache` |
| 图标/主题色未更新 | 图标短缓存最多 5 分钟；manifest 为 `no-cache`；清理站点数据或重新安装可立即刷新 |
| 离线时数据保存失败 | 预期行为：离线条只提供应用壳，`/api/apps/*`（atomsdb）不可用；请改用 `localStorage` 保存离线可接受的本地状态，并在联网后同步 |
| 访问 `pv-*`/`<slug>` 返回 404 `app_not_found` | 版本未 `verified`、预览被关闭/轮换、项目已 unpublish 或字面 slug 未发布；重新生成预览/发布 |
| 构建/验收报 `verify_failed`（PWA） | 查看 `verify.pwa.errors`：manifest 字段/图标/Content-Type、`serviceWorker.register('./sw.js')` 注册、离线壳缓存、空 DOM、console/page 报错；修复后再构建 |

## 7. 下线与回滚

- **下线发布应用**：`POST /api/projects/{project_id}/unpublish` → `<slug>` 立即 404（新访问失败）；**已安装 PWA 在用户设备上可能继续从 SW 缓存打开旧壳**，直到用户重新联网并清缓存/卸载——这是 PWA 的浏览器端特性，不是服务端可控开关。
- **关闭预览**：`DELETE /api/projects/{project_id}/versions/{version_id}/preview-link` → `pv-*` 立即 404（同样受已安装客户端缓存影响）。
- **回滚内容**：`POST /api/projects/{project_id}/publish` 重新发布已验证的旧版本（slug 不变）；如涉及壳文件变化，递增 `sw.js` 的 `CACHE` 以促使已安装客户端更新。
- **用户侧解除**：Android 长按主屏图标 → 卸载应用，或 Chrome 站点设置 → 清除站点数据；桌面在应用菜单卸载或 DevTools → Application → Storage → Clear site data。
- **能力关停**：将 `l2-pwa` profile 的 `status` 改为 `planned` 只影响入口能力路由（需重启与按测试约定同步断言）；已有已发布静态资源仍由 app host 托管，需配合 unpublish 下线。
