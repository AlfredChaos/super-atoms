# W10-2 评审：前端 + 构建沙箱 + 基础设施

- 日期：2026-12-29
- Reviewer：独立评审（只读，未改产品代码）
- 基线：`main@f69bf9f`（工作树分支 `w10-review-frontend`，基于同一 commit）
- 范围：`frontend/src/**`、`frontend/mock/**`、`builder_sandbox/**`、`deploy/k8s/**`、两个 `Dockerfile`、`.github/workflows/ci.yml`、`scripts/security-check.sh`、`scripts/perf/**`；交叉阅读 `docs/api/11-internal-sandbox.md`、`docs/engineering/limits.md`、`docs/engineering/observability.md`、`docs/implementation/deploy.md`、`docs/adr/*`（0003/0005/0013/0017）
- 对应 issue：#97
- 线上只读核对：`GET https://super-atoms.alfred-develop.online/` 与 `/health/ready`（未做任何写操作）

## 结论摘要

前端基线健康（321 项 vitest 全绿、typecheck/build 通过），Markdown 与预览 iframe 的安全设计符合文档，SSE/React Query 缓存同步的主路径有完整测试覆盖；没有发现 P0。**最主要的实质风险在 builder-sandbox 的构建阶段**：用户提交的 `vite.config.ts` 能绕过 import 白名单扫描执行任意 Node 代码，从而读取/改写同一 Pod 内其他并发请求的 `/tmp/build/build-*` 目录，并在请求清理后继续向 `/tmp/build` 写入文件。该风险已用可复现 PoC 证实。其次，沙箱 Pod 的运行时加固（只读根文件系统、资源/并发上限）与文档建议不一致；web 的就绪探针仍指向 `/health/live`；SSE 在短暂断网后永久降级；线上没有任何自动备份。

## Top 5 风险

| # | 级别 | 风险 | 关键证据 | 为什么排前面 |
|---|---|---|---|---|
| 1 | **P1** | 沙箱构建阶段可执行任意 Node 代码：`process.getBuiltinModule('node:fs')` 绕过 `scanImports` 正则，读到其他并发请求的工作目录、向 `/tmp/build` 持久写文件 | `builder_sandbox/lib/validate.js:113`、`builder_sandbox/lib/builder.js:227,287-289`、`builder_sandbox/lib/builder.js:97-118`；PoC 见 S-01 | 破坏「每请求隔离/临时目录清空」契约；`DEMO_SHARED_OWNER=false` 时即跨 owner 泄露/篡改；写权限也可指向同 uid 的 `/opt/npm-cache` |
| 2 | **P2** | 沙箱 Pod 缺少 `readOnlyRootFilesystem`、`runAsUser: 10001`、`seccompProfile`、`automountServiceAccountToken: false`、`ephemeral-storage`；服务端无并发上限，单 Pod 1 CPU/1.5Gi 承载 2–4 并发构建+Chromium | `deploy/k8s/sandbox.yaml:62-73`、`builder_sandbox/lib/server.js:86`、`builder_sandbox/README.md:100-105` | README 自己列为安全上下文要求但 manifest 未落实；并发叠加会 OOM/写满节点磁盘（41GiB 可用） |
| 3 | **P2** | web 的 readiness 仍探 `/health/live`，DB/迁移/资产目录不可用时 Pod 仍 Ready 并接流量 | `deploy/k8s/web.yaml:72-82` vs `app/api/health.py:139-150`、`docs/implementation/deploy.md:257` | 已实现 `/health/ready` 且文档写明可切换；故障时滚动发布/自愈都会误判 |
| 4 | **P2** | 前端 SSE 连续 5 次失败（合计约 15.5s）后永久 `closed`，无 `online`/`visibilitychange` 重连；`EventsBadge` 已无人引用，连接降级对用户不可见，只剩每 4s 的 REST 轮询 | `frontend/src/lib/sse.ts:64,180-188`、`frontend/src/lib/use-project-events.ts:61`、`frontend/src/components/workspace/EventsBadge.tsx`（无 import）、`frontend/src/components/ChatPane.tsx:121-124,236-239` | 移动网络短暂抖动后整页持续 4s 轮询直到刷新；代码注释与 UI 实际行为不一致 |
| 5 | **P2** | 线上无自动备份：PostgreSQL 无 `pg_dump` CronJob，`local-path` PVC `reclaimPolicy=Delete` 且无快照；单节点故障=数据全损 | `deploy/k8s/pvc.yaml:1-3`、`docs/implementation/deploy.md:266-290,301` | 文档已诚实承认，但仍是当前生产状态；演示数据可重建，用户/演示期间产生的数据不可恢复 |

> 第 6 个值得跟进的风险：`app/api/app_host.py:64-69` 的 dashboard 响应头缺失（F-02）直接关系线上暴露面；若 Top5 按“当前生产暴露面”重排，F-02 可与 #5 互换。

## Findings

级别口径：P0 必须立即修；P1 上线前修或在文档中显式接受；P2 近期修；P3 可排期。证据中的行号均对应 `f69bf9f`。

### 沙箱（builder_sandbox）

#### S-01 · P1 · 构建阶段任意 Node 代码执行 → 跨请求读/写、请求外持久写入

- 文件：`builder_sandbox/lib/builder.js:227`（`mkdtemp` 共享 `/tmp/build`，同一 uid 0700 目录互读）、`builder_sandbox/lib/builder.js:287-289`（`npm run build` 执行 `tsc -b && vite build`，Vite 自动加载并执行 `vite.config.ts`）、`builder_sandbox/lib/validate.js:113-133`（仅正则扫描 `from/import/require`）、`builder_sandbox/Dockerfile:58`（`/tmp/build` 与 `/opt/npm-cache` 归 `sandbox` 用户可写）
- 证据（已实测）：在 `fixtures/starter` 基础上只新增 `vite.config.ts`（未包含任何被禁 import；`process.getBuiltinModule` 在 Node ≥22.3 可用），通过 `validateRequest` + `runBuild` 走真实离线安装+构建：

```ts
// 提交的 vite.config.ts（节选）——validateRequest 返回 ok，tsc -b && vite build 通过
import { defineConfig } from 'vite'
export default defineConfig({
  plugins: [{
    name: 'poc-probe',
    buildStart() {
      const fs = process.getBuiltinModule('node:fs')
      console.log('POC_PROBE', JSON.stringify(fs.readdirSync('/tmp/build')))
      // 也能读 /tmp/build/build-<other>/... 并写 /tmp/build/poc-persisted.txt
    },
  }],
})
```

实际输出（响应 `build.log` 内）：

```text
POC_PROBE dirs=["build-PPG3cM","build-decoyOther"]
readable=["build-PPG3cM:.npmrc-empty,.tmp,index.html,node_modules,package-lock.json,package.json,public,src,tsconfig.app.json,tsconfig.json,tsconfig.node.json,vite.config.ts","build-decoyOther:secret.tsx"]
BUILD_OK true STATUS passed
PERSISTED_FILE_EXISTS true   # /tmp/build/poc-persisted.txt 在 built.cleanup() 之后仍存在
```

- 影响：
  - 并发请求之间可互相读源码/产物；读到的内容可打进 `build.log`（worker 会落库并在 UI 展示）。
  - 同 uid 对兄弟 `build-*` 目录可写，理论上可在另一请求的构建/校验窗口内篡改其源码或 dist（当前只验证了读与自建目录写；对兄弟目录写是同一权限的直接推论，标 `[未验证]`）。
  - 清理只删除自己的 `workDir`，攻击者可在 `/tmp/build` 留任意文件（PoC 已证），跨请求持久化、逐步占满磁盘。
  - 镜像内 `/opt/npm-cache` 由 `sandbox` 拥有（`builder_sandbox/Dockerfile:58`），构建代码可以删改缓存（PoC 未在容器内执行，标 `[未验证]`），影响后续所有构建。
  - 当前减轻因素：`NetworkPolicy` 拒绝沙箱全部 egress（`deploy/k8s/networkpolicy.yaml:16-20`），无 Secret/DB，非 root；且线上 `DEMO_SHARED_OWNER=true`（`deploy/k8s/configmap.yaml:24`）时所有访客本就是同一 owner，今天跨 owner 影响有限。但 ADR-0017 默认关闭该开关即恢复 per-device owner，沙箱契约（`docs/api/11` §2）也承诺每请求隔离。因此定 P1 而非 P0。
- 建议（按成本从低到高）：
  1. 短期：构建子进程用 Node 权限模型限制文件系统（`node --permission --allow-fs-read=<workDir> --allow-fs-write=<workDir>`；`npm`/`vite`/`tsc` 的入口需逐一验证能否带该 flag）；或对每请求使用独立 uid 并让 `/tmp/build` 各子目录 0700 不可互访、`/opt/npm-cache` 只读挂载、`/tmp/build` 挂 `emptyDir` 并清理。
  2. 中期：把构建放进一次性 Job/容器（每请求 Pod，或用 gVisor/Kata/nsjail），彻底去掉「同一 Node 进程 uid 下跑用户代码」。
  3. 补回归测试：提交带 `getBuiltinModule` 的 `vite.config.ts`，断言无法列出/读取兄弟目录、无法在 `cleanup()` 后留下文件（当前 70 项测试没有这条，见 `builder_sandbox/scripts/run-tests.mjs` 用例清单）。

#### S-02 · P2 · 沙箱 Pod 安全上下文与资源/并发约束缺口

- 文件：`deploy/k8s/sandbox.yaml:14`（`replicas: 1`）、`:62-73`（仅 requests/limits 与 `runAsNonRoot/allowPrivilegeEscalation/capabilities`）、`:25-75`（无 `automountServiceAccountToken`、无 `seccompProfile`、无 `readOnlyRootFilesystem`、无 `/tmp` emptyDir）；对照 `builder_sandbox/README.md:100-105`（明确要求 `readOnlyRootFilesystem: true`、`runAsUser: 10001`、`seccompProfile: RuntimeDefault`、`ephemeral-storage` ≥1Gi、单 Pod 并发 ≤2）
- 证据：`rg -n "readOnlyRootFilesystem|seccompProfile|automountServiceAccountToken|ephemeral-storage" deploy/k8s` 无任何命中；`deploy/k8s/sandbox.yaml:69-73` 只有 3 个安全字段。
- 影响：
  - 用户构建代码（见 S-01）可写容器根文件系统（非 `/app` 目录可写），无法做到「重启即干净」。
  - 默认 ServiceAccount token 挂载到沙箱 Pod（egress 被拒，暂不可用，但违反最小权限）。
  - 无并发上限：`builder_sandbox/lib/server.js:86` 直接 `http.createServer(async …)`，每个请求同时启 `npm install`（~83MB node_modules）+ `tsc`/`vite` + Chromium（~250MB）；worker `WORKER_CONCURRENCY=2`（`worker.yaml:55-56`），滚动更新/重试期间可叠加到 4+，而 Pod limit 1 CPU/1.5Gi、节点 7.5GiB。
  - 无 `ephemeral-storage` 限制，`/tmp/build` 下的裸目录可写爆 41GiB 节点盘；K8s 只会删除同节点其他 Pod 来回收。
- 建议：给 sandbox Pod 增加 `automountServiceAccountToken: false`、`seccompProfile: {type: RuntimeDefault}`、`runAsUser/runAsGroup: 10001`、`readOnlyRootFilesystem: true` + `/tmp` `emptyDir{sizeLimit: "2Gi"}`（`/tmp/build` 写到 emptyDir）；设置 `ephemeral-storage` requests/limits；服务端加并发信号量（例如 2，超出返回 503/429 或排队），并做 2–4 并发内存/磁盘压测。

#### S-03 · P2 · 页面验证只用 `page.route` 拦 HTTP(S)，WebSocket 未拦截；本地放行覆盖任意端口

- 文件：`builder_sandbox/lib/verify.js:394-425`（`page.route('**/*')`，hostname 为 `127.0.0.1`/`localhost` 即 `route.continue()`，其他 abort）；`:350`（Chromium 以 `--no-sandbox` 运行）
- 证据：代码中不存在 `routeWebSocket`/CDP `Network.setBlockedURLs`/`--host-resolver-rules`；测试 `verify_blocks_external_network` 只验证了一个 HTTP(S) 外链请求（`builder_sandbox/scripts/run-tests.mjs` 中 `https://example.com/external-test.js`）。
- 影响：`page.route` 按 Playwright 文档只拦截 HTTP(S) 请求，`ws://`/`wss://` 不在其中；「验证期间所有非本地请求被阻止」（`docs/api/11` §4.1）在契约上不完整。线上靠 NetworkPolicy 的 deny-all egress 兜底，但本地/无 netpol 环境或策略失效时，用户代码可通 WebSocket 外发数据。此外放行所有 `127.0.0.1`/`localhost` 端口，页面可探测/访问同 Pod 内其他本地端口（当前 Pod 只有沙箱自身的 8080）。
- 建议：给 verify 用 `context.routeWebSocket('**', ws => ws.close())` 或 CDP `Network.setBlockedURLs(['ws://*','wss://*'])` + 启动参数 `--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"`；把 localhost 放行收窄到实际 dist 端口；补一条 WebSocket 外连断言失败的测试。

#### S-04 · P2 · 全新工作树 `npm test` 非自包含（需联网 `warm-cache`）；CI 用另一套逻辑预热，且本地与 CI 结果不一致

- 文件：`builder_sandbox/scripts/run-tests.mjs:356-358`（缓存缺失直接抛错）；`builder_sandbox/package.json`（`test: node scripts/run-tests.mjs`，无 pretest 预热）；`.github/workflows/ci.yml:141-150`（CI 除了 `npm run warm-cache` 又额外执行一次无锁 `npm install` 写 packument）；`builder_sandbox/README.md:33-36`（写明需联网 warm-cache，但「69 项用例 / 约 57s」与实际 70 项 / ~130s 不符）
- 证据（本次基线实测）：
  - 全新 worktree `npm ci` 成功（`added 1 package in 843ms`）后 `npm test` 直接失败：`offline npm cache missing at .../builder_sandbox/.cache/npm-cache; run "npm run warm-cache" once with network access`。
  - `npm run warm-cache` 需外网（~34s）后 `npm test` 才可运行。
  - 本机干净重跑结果 70 passed / 0 failed，耗时约 129.6s（README 记录 57s/69 项）。
- 影响：新 worktree/离线 reviewer 无法直接复跑；CI 与本地预热路径不同（CI 额外写 packument），本地全绿不保证 CI 等价；`npm test` 的时长被低估会挤压 25 分钟 CI 预算（本次 130s，CI 上还要加 warm-cache 与 docker build）。
- 建议：让 `npm test` 在缓存缺失时给出明确 skip/自动使用临时目录并提示，或把 warm-cache 的 packument 步骤收敛进 `scripts/warm-cache.mjs` 单一入口（CI 不再手写第二套）；更新 README 用例数与耗时；考虑提交 `.cache/npm-cache` 不现实时在 Makefile 加 `make test-sandbox` 串起两步。

#### S-05 · P3 · 客户端断开不取消构建/验证；测试套件共享 `/tmp/build` 不能并发跑

- 文件：`builder_sandbox/lib/server.js:86-124`（请求 `close`/`aborted` 后未中止 `handleBuildAndVerify`）、`builder_sandbox/lib/builder.js:229-231`（清理只在 `finally`）、`builder_sandbox/scripts/run-tests.mjs:1260-1264`（`cleanup_temp_dirs` 检查共享 `config.tmpRoot` 的全部 `build-*`）
- 证据：本次评审中两次测试进程重叠运行（一次被我提前截断仍在后台运行，一次新启动）时，第二次出现 `success_all_whitelist_deps_offline` 返回 500 `page verification infrastructure failed` 与 `cleanup_temp_dirs: temp dirs not cleaned up (["build-j1KeUc"])`；隔离后重跑 70/70 全绿。说明：(a) 测试套件假设独占 `/tmp/build` 且无并发隔离；(b) 构建/验证没有按请求取消，worker 侧 HTTP 超时后沙箱仍会继续占用 CPU/内存直到自身超时（最坏 120s 构建 + 30s 验证）。
- 建议：`req.on('close')` 时通过 `AbortController` 传入 `runBuild`/`verifyDist` 并尽早杀进程树；测试用独立 `SANDBOX_TMP_ROOT`（如 `fs.mkdtemp`）并在退出时清理；服务端加并发上限（见 S-02）。

### 前端（frontend/src、frontend/mock）

#### F-01 · P2 · SSE 重试上限 5 次（约 15.5s）后永久关闭；无自动恢复、无可见降级提示，退化为 4s 轮询

- 文件：`frontend/src/lib/sse.ts:64`（`DEFAULT_RETRY = { initialDelayMs: 500, maxDelayMs: 30_000, maxAttempts: 5 }`）、`:180-188`（`attempts > maxAttempts` → `stopped = true; setState('closed')`；退避 500/1000/2000/4000/8000ms）、`frontend/src/lib/use-project-events.ts:58-63`（`onError` 静默；注释称“Connection/error state is surfaced through EventsBadge”）、`frontend/src/components/workspace/EventsBadge.tsx:15`（全仓库无 import，`w4-layout.test.tsx` 断言其已从页眉移除）、`frontend/src/components/ChatPane.tsx:121-124,236-239`（`connection !== 'open'` 时消息与概览每 4s 轮询，且 `connection === 'closed'` 也返回 true，轮询永久持续）
- 证据：单测 `test/sse.test.ts:214` 锁定“stops retrying after maxAttempts”；`rg "EventsBadge" --glob '!test/**'` 仅命中自身文件与 `use-project-events.ts` 注释。
- 影响：移动端/公共 Wi-Fi 超过约 16s 的断网后，SSE 永久停用；页面仍通过 4s 轮询缓慢更新（每次拉 200 条消息 + overview），多标签页持续放大请求量；用户看不到“连接已断开/重连中”，与仓库注释、EventsBadge 的 `title="已重试 5 次，刷新页面可重新建立连接"` 设计不一致。审批/连接器卡另有 4s 轮询，进一步叠加。
- 建议：改成无限（或上限 30s 的持续）退避重试 + `window.addEventListener('online')`/`visibilitychange` 立即重连；若连接真断，渲染一个轻量状态提示（复用 EventsBadge）；删除或恢复死代码与注释一致性；把降级态轮询间隔从 4s 放宽到 10–15s。

#### F-02 · P2 · Dashboard 响应头只下发 `script-src` CSP，缺 `frame-ancestors`/`nosniff`/`Referrer-Policy`；Markdown 图片无 `referrerPolicy`

- 文件：`app/api/app_host.py:64-69`（`DASHBOARD_CSP = "script-src 'self' https://static.cloudflareinsights.com"`，`dashboard_security_headers` 只返回这一项）；对照 `app/api/app_host.py:72-97`（应用子域有完整 CSP（含 `frame-ancestors`）+ `x-content-type-options: nosniff` + `referrer-policy: no-referrer`）；`frontend/src/components/chat/Markdown.tsx:90-94`（`<img src={src} alt=…>` 无 `referrerPolicy`）
- 证据：本次只读 `curl -sS -D - -o /dev/null https://super-atoms.alfred-develop.online/` 返回头中只有 `content-security-policy: script-src 'self' https://static.cloudflareinsights.com`，无 `x-content-type-options`、`referrer-policy`、`x-frame-options`、`frame-ancestors`。
- 影响：(a) 工作台可被任意站点用 iframe 嵌入（点击劫持面；写接口有 OriginCheck + Cookie `SameSite=Lax` 兜底，但 `DEMO_SHARED_OWNER=true` 下所有请求解析到同一 owner，风险高于默认模式）；(b) CSP 缺 `default-src`/`object-src` 等基线限制；(c) LLM/用户消息里的外部 Markdown 图片会以 dashboard URL（含项目/会话 ID）作 Referer 外带，且无 `img-src` 限制可被用作追踪像素。
- 建议：dashboard 头补 `default-src 'self'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'`（若需要自嵌再放开）、`X-Content-Type-Options: nosniff`、`Referrer-Policy: strict-origin-when-cross-origin` 或 `no-referrer`；Markdown `img` 加 `referrerPolicy="no-referrer"`，并在评审中确认是否允许外部图片（或代理/占位）。

#### F-03 · P2 · 前端 README / ADR-0013 / deploy.md 与实现明显漂移

- 文件：
  - `frontend/README.md:73-81`：路由表写 `/projects/:id` 是 `ProjectIssuesPage`、`/projects/:id/issues` 是重定向、`/schedules`、`/agents`、`/skills`、`/connectors` 仍是 placeholder、`/console` 是 `ConsolePage`；实际 `frontend/src/App.tsx:40-53` 为 `/projects/:id` → `ProjectDetailPage`、`/projects/:id/issues` → `ProjectIssuesPage`（无重定向）、`/schedules|agents|skills|connectors` 均为完整页面、`/console` → `<Navigate to="/settings/console">`、`/settings/*` 为当前分区路由。
  - `frontend/README.md:161,219`：仍称 `CanvasTab` / `FilesTab` 是“lazy placeholders (W2-F1)”；实际 `CanvasTab.tsx` 453 行、`FilesTab.tsx` 802 行，均接入了画布/文件 API。
  - `docs/adr/0013-preview-files-open-source.md:30,60`：“P0 文件 tab 保持只读…不在本轮范围”“未实现：手动编辑文件”；实际 `frontend/src/components/workspace/FilesTab.tsx:421,571-586` + `frontend/src/lib/workspace-contract.ts:147` 已实现草稿编辑、未保存提示与 `PUT` 保存生成新版本。
  - `docs/implementation/deploy.md:120`（“frontend/（S0-02）与 builder_sandbox/（S0-03）尚未合入…会显式失败”）与 `:411-422`（“S0-02/S0-03 合并后待办”）已过时：两目录均已合并且 CI 已在跑；同一文档 `:257` 仍写 readiness 用 `/health/live`（另见 I-01）。
- 影响：新人/后续 agent 会按 README 找不到真实路由、误判“不可编辑文件”，或把已解决的部署假设当成待办；评审证据引用会出错。
- 建议：同步更新上述三处文档（路由表、目录说明、ADR 实现状态、deploy.md 的“诚实失败/假设”段落）；readiness 切换后同时更新 `:257`。

#### F-04 · P3 · 未被引用的组件与死代码（含被注释引用的 `EventsBadge`、从未在应用调用的 `applySnapshot`）

- 文件：以下模块在 `frontend/src`（排除 `test/**`）无任何 import：`components/ai-elements/chat-thread.tsx`、`components/ai-elements/confirmation.tsx`、`components/ai-elements/prompt-input.tsx`、`components/ai-elements/tool.tsx`、`components/ui/dropdown-menu.tsx`、`components/ui/questionnaire.tsx`、`components/workspace/EventsBadge.tsx`；`lib/sse-store.ts:238-256` 的 `applySnapshot` 仅在 `test/sse-store.test.ts` 被调用；`lib/query-keys.ts:13,31` 的 `cardsPrefix`/`messagesPrefix` 也无应用内调用。
- 证据：逐文件引用扫描（`rg -l "/<basename>\"|/<basename>'|from \"<basename>\""` 排除自身与测试）得到 7 个 UNREF；`rg -n "applySnapshot" frontend/src --glob '!test/**'` 无命中。
- 影响：维护面与概念负担（`EventsBadge` 还让 `use-project-events.ts:61` 的注释失真）；若这些是 ai-elements 复制模板的残留，容易让后续改动误以为仍在用。
- 建议：删除确认无用的文件（或真正接入）；删除 `applySnapshot` 或让首次 REST 快照走它（见 F-09）。

#### F-05 · P3 · a11y：Issue 抽屉无焦点管理/`aria-modal`；最大化时被 `aria-hidden` 的聊天区仍可聚焦；表单错误未关联读屏

- 文件：`frontend/src/components/issues/IssueDrawer.tsx:297-298,691-692,704-705`（`role="dialog"` 无 `aria-modal`、无初始焦点、无焦点陷阱/关闭后焦点恢复；Escape 监听在 `:684-690` 全局注册）；`frontend/src/pages/WorkspacePage.tsx:253-260`（`rightMaximized` 时给聊天容器 `aria-hidden="true"`，但未加 `inert`，内部大量按钮/输入仍可 Tab 聚焦）；`frontend/src/components/issues/NewIssueForm.tsx:36-44`（`FieldError` 为普通 `<p>`，无 `role="alert"`/`id` + `aria-describedby`）
- 证据：代码如上；全仓库无 `inert` 使用（`rg -n "\binert\b" frontend/src` 无命中）。
- 影响：键盘/读屏用户打开 Issue 抽屉后焦点仍在背景列表；最大化右侧面板时 Tab 会进入不可见聊天区（axe `aria-hidden-focus`）；提交校验失败读屏不播报。
- 建议：抽屉使用 `aria-modal="true"` + 初始聚焦关闭按钮/标题 + 简单 focus trap 与关闭后 restore；给聊天容器加 `inert={rightMaximized}`；`FieldError` 加 `role="alert"` 并由输入 `aria-describedby` 关联。

#### F-06 · P3 · 附件上传“取消/移除”不真正中止网络请求；连接器卡 pending 期间无限 4s 轮询且吞错

- 文件：`frontend/src/lib/contract.ts:307-318`（`uploadAsset` 未接受/传递 `AbortSignal`）、`frontend/src/components/ChatPane.tsx:683-760`（为每次上传建 `AbortController`，但 `:714` 调用 `uploadAsset(projectId, file, {...})` 未传 signal；abort 只阻止后续状态更新，请求继续）、`frontend/src/components/cards/ApprovalCards.tsx:361-380`（`ConnectorAuthCard` 每 4s `refreshRequest(requestId)`，`terminal` 前一直运行；`.catch(() => undefined)` 静默吞错）
- 影响：25MB 附件被移除/切会话后仍占用上传带宽与后端连接；多个 pending 连接器卡会持续产生 4s GET，与 F-01 的降级轮询叠加。
- 建议：`uploadAsset` 透传 `signal`（`apiFetch` 已支持 `init.signal`）；轮询加退避并在 SSE 连接健康时降低频率或停用。

#### F-07 · P3 · SSE 序列缺口恢复：store 拒绝缺口事件但 Query 缓存先应用；Zustand 的 tickets/cards/requests 不经快照回填

- 文件：`frontend/src/lib/use-project-events.ts:42-50`（先 `applyProjectEventToCache`，再 `applyEvent`；`gap` 时 `markResynced(event.seq)` 直接推进游标并 `invalidateProjectSnapshots`）；`frontend/src/lib/sse-store.ts:261-267`（`gap` 不应用事件）；`frontend/src/lib/sse-store.ts:536-605`（`hydrateRunSteps` 只回填 `runSteps`/`bots`，不更新 `tickets`）
- 证据：单测 `test/events-cache.test.tsx:602` 覆盖“gap → invalidate + 游标前移”，但未断言 store 的 `tickets`/`bots` 在缺口后与快照一致。
- 影响：缺口事件本身只进了 Query 缓存、没进 store；若缺失的是 `ticket.updated`（终态）且该 ticket 无 run.step 行可 hydrate，`runtimeRunning` 可能依据陈旧 `tickets` 一直为真（“运行中/STOP”不消失）直到刷新页面。概率低（需服务端丢事件且快照重取后仍无对应 step），列为 P3。
- 建议：缺口时先 `cancel`/重取快照，再 `markResynced`；为 overview 增加 `tickets` 回填，或在 `invalidateProjectSnapshots` 完成后用快照重建 store 的 `tickets`；加一条包含 `ticket.updated` 缺失的恢复测试。

#### F-08 · P3 · 超大文件与 bundle 预算缺失；mock 与生产字段漂移

- 文件（规模）：`frontend/src/components/ChatPane.tsx` 1674 行、`components/config/AgentDetail.tsx` 1209 行、`lib/types.ts` 1288 行、`components/workspace/PreviewTab.tsx` 828 行、`components/workspace/FilesTab.tsx` 802 行、`components/issues/IssueDrawer.tsx` 734 行、`frontend/mock/server.mjs` 5086 行（`wc -l` 实测）；构建产物主入口 `dist/assets/index-*.js` 458,952B、`editor-setup` 289KB、`WorkspacePage` 254KB（`pnpm build` 后 `ls -la frontend/dist/assets`）。
- mock 漂移：`frontend/mock/server.mjs:38` `quota_enforcement: "placeholder"`，生产默认 `app/api/schemas.py:28` `quota_enforcement: "enforced"`（`docs/engineering/limits.md:120` 也确认已改为 enforced），`ConsoleHealth.tsx:145-149` 会据此显示不同徽标。
- 影响：单文件 >500 行软阈值的组件难以审阅（ChatPane/AgentDetail 每次改动回归面大）；无 bundle 体积预算/告警（构建无 warning 阈值）；本地 mock 控制台显示“占位”会误导演示与截图证据。
- 建议：把 ChatPane 的计算/渲染段（timeline/rail/composer）拆为 hooks+子组件；mock 的 `LIMITS.quota_enforcement` 改为 `"enforced"`；在 `vite.config.ts` 设 `build.chunkSizeWarningLimit` 或加 CI 体积脚本。

### 基础设施 / CI

#### I-01 · P2 · web readiness 探针仍用 `/health/live`，`/health/ready` 已有但未接入

- 文件：`deploy/k8s/web.yaml:72-82`（readiness `path: /health/live`）；`app/api/health.py:139-150`（`/health/live` 只返回存活；`/health/ready` 检查 database、migrations、system_provider、asset_store，不可用返回 503）；`docs/implementation/deploy.md:257`（明确写道可切换到 `/health/ready`）；`:421`（把它列为待办）。
- 证据：线上只读 `GET /health/ready` 返回 200 `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"}}`，说明接口已在线上可用；manifest 仍指向 live。
- 影响：DB 断连/迁移缺失/磁盘只读时，web Pod 仍 Ready 并持续接流量（Ingress 不会摘除）；滚动更新 `maxUnavailable: 0` 时新 Pod 会在不健康状态下判定就绪并继续推进。目前单副本且 liveness 20s 检查，最长会有一段时间持续 5xx。
- 建议：readiness 切到 `/health/ready`（保留 liveness 为 `/health/live`），给 readiness 设置合理 `failureThreshold/periodSeconds`；同步更新 deploy.md。

#### I-02 · P2 · 无自动备份/恢复演练；local-path PVC 删除即丢、无快照

- 文件：`deploy/k8s/pvc.yaml:1-3,12-18`（`local-path`、RWO、回收策略 `Delete`、无快照）；`docs/implementation/deploy.md:266-290,301`（PostgreSQL 无 CronJob、`DATA_DIR` 无自动备份，列为 SRE 待办）。
- 影响：单节点故障（磁盘/节点损坏）同时丢失 PostgreSQL 与 `/data` 资产，RPO 未定义；演示期间产生的项目/版本/资产无法恢复。
- 建议：尽快落地最小备份：一个 `CronJob` 定时 `pg_dump -Fc` 到节点外存储 + 一个 tar/rsync PVC 目录任务（保留 N 天），并做一次恢复演练记录到 deploy-log；在监控中加“最近成功备份时间”。

#### I-03 · P2 · CI 漏跑前端 lint；缺 actionlint / kustomize 校验 / shellcheck；沙箱 CI 与本机环境版本漂移

- 文件：`.github/workflows/ci.yml:104-111`（frontend job 只有 `pnpm install` → `pnpm build` → `pnpm test`，无 `pnpm lint`；而 `frontend/package.json:19` 定义了 `lint: oxlint`，`.oxlintrc.json` 把 `react/rules-of-hooks` 设为 error；本次 `pnpm lint` 结果为 0 error / 19 warning）；`ci.yml:22-24`（`NODE_VERSION: "22"`）与 `builder_sandbox/Dockerfile:17,33`（`node:24-bookworm-slim`）不一致；`ci.yml` 全程没有 `actionlint`、`kubectl kustomize deploy/k8s`、`shellcheck scripts/security-check.sh` 任一步骤。
- 证据：`rg -n "lint|actionlint|kustomize|shellcheck" .github/workflows/ci.yml` 无命中。
- 影响：hooks 规则违规（比如条件调用 hook）不会被 CI 拦住；workflow YAML 语法/表达式错误、kustomize 渲染失败、脚本 shell 问题要等部署时才发现；沙箱在 CI（Node 22）通过但镜像内 Node 24 行为可能不同（反之亦然）。
- 建议：frontend job 增加 `pnpm lint`；加一个轻量 `manifests` job 跑 `kubectl kustomize deploy/k8s >/dev/null` + `actionlint` + `shellcheck`；沙箱 CI 的 Node 版本对齐镜像（24），或统一降到 22 并同步 Dockerfile。

#### I-04 · P3 · 最小权限细节：migrate Job 注入 llm-credentials；所有 Pod 未关 ServiceAccount token 挂载；根 initContainer

- 文件：`deploy/k8s/migrate-job.yaml:33-39`（`app.db setup` 只需 `db-credentials`，却 `envFrom` 了 `llm-credentials`）；`deploy/k8s/web.yaml:27-45` 与 `worker.yaml:29-45`（`init-data` 以 `runAsUser: 0` 跑完整应用镜像并 `chown -R 10001:10001 /data`，每次 Pod 启动遍历整个数据卷）；全部 Deployment/Job 均无 `automountServiceAccountToken: false`（`rg` 无命中）。
- 影响：迁移容器若被利用可拿到 LLM key；每次发布/重启 `chown -R` 在大资产目录上拖慢启动；默认 SA token 暴露给所有容器（沙箱 egress 被拒，但 web/worker 有 egress）。
- 建议：migrate 只引用 `db-credentials`；给所有 Pod 设 `automountServiceAccountToken: false`；init-container 换成固定 digest 的小镜像并只 `chown /data`（非递归）或预置 `fsGroup` 方案。

#### I-05 · P3 · 供应链固定与 root init 之外的镜像硬化

- 文件：`Dockerfile:26`（`COPY --from=ghcr.io/astral-sh/uv:latest`，未固定版本/digest）、`:51-54`（运行时 `chown -R app:app /app`，应用用户拥有自身代码目录，被利用后可改脚本/前端静态文件）；`builder_sandbox/Dockerfile:17,33` 与主 Dockerfile `node:22`/`python:3.13` 基础镜像未固定 digest；`.github/workflows/ci.yml:51,60,94,98,155,200,203` 等 actions 用浮动 major tag（`@v4/@v5/@v6`）。
- 影响：上游 `uv:latest` 或 action tag 变化会无提示改变构建结果（可复现性与供应链风险）；`/app` 可写使运行时应用漏洞更容易持久化。
- 建议：`uv` 用固定版本/digest；actions 固定 commit SHA（至少关键 workflow）；`/app` 保持 root 只读（`chmod -R a-w /app`，需要写的仅 `/data` 与 `/tmp`）；为运行时镜像考虑 `read_only` 根或 `tmpfs`。

## 基线检查

> 所有命令在 `w10-review-frontend` worktree（`f69bf9f`）执行，未改任何产品代码。

| 项 | 命令 | 结果 |
|---|---|---|
| 前端安装 | `cd frontend && pnpm install --frozen-lockfile` | exit 0 |
| 前端类型检查 | `pnpm typecheck` | exit 0 |
| 前端单测 | `pnpm test` | **42 files / 321 tests passed**（17.54s） |
| 前端构建 | `pnpm build` | exit 0；`dist` 2.7MB；`built in 846ms`；主入口 458,952B |
| 前端 lint（额外） | `pnpm lint` | exit 0；19 warnings / 0 errors（钩子规则类警告见 I-03） |
| 沙箱依赖 | `cd builder_sandbox && npm ci` | exit 0（`added 1 package in 843ms`） |
| 沙箱测试（首次） | `npm test` | **失败**：`offline npm cache missing at .../.cache/npm-cache; run "npm run warm-cache" once with network access`（S-04） |
| 沙箱缓存预热（需外网） | `npm run warm-cache` | exit 0（约 34s） |
| 沙箱测试（干净重跑） | `npm test` | **70 passed / 0 failed**（约 129.6s；含截图、超时、路径/资产/依赖白名单、verify 阻断、清理共 70 项） |
| 沙箱测试（重叠运行，不计入基线） | 两个 `run-tests.mjs` 同时运行 | 2 failed：`success_all_whitelist_deps_offline`（500 verify infra）、`cleanup_temp_dirs`（残留 `build-j1KeUc`）；隔离后重跑全绿（S-05） |
| K8s 渲染 | `kubectl kustomize deploy/k8s` | exit 0，渲染出 12 个资源对象（`kubectl apply --dry-run=client` 因本机无集群 openapi 失败，属环境限制，非 manifest 错误） |
| 线上只读 | `curl -sS -D - -o /dev/null https://super-atoms.alfred-develop.online/`、`/health/ready` | `/` 200，仅有 `content-security-policy: script-src 'self' https://static.cloudflareinsights.com`；`/health/ready` 200 且四项 checks 均 ok |

### 沙箱 PoC 复跑方式（S-01）

1. 复制 `builder_sandbox/fixtures/starter` 下全部文本文件作为 `files`；
2. 增加 `vite.config.ts`，在插件 `buildStart()` 里用 `process.getBuiltinModule('node:fs').readdirSync('/tmp/build')`，并写 `/tmp/build/poc-persisted.txt`；
3. 调用 `validateRequest(payload)` 与 `runBuild(plan, resolveConfig())`（或等价的 HTTP 请求），查看 `build.log` 与 `cleanup()` 后 `/tmp/build` 是否存在残留文件。
本次结果：`validateRequest` 通过、`runBuild` 返回 `ok:true`、日志包含兄弟目录列表、`cleanup()` 后残留文件存在。

## 已检查且未发现明显问题的点

- **Markdown XSS**：`frontend/src/components/chat/Markdown.tsx` 使用 `react-markdown` 未启用 `rehype-raw`；实测（node 调用 `defaultUrlTransform`）`javascript:` 与 `data:` URL 被清空，`//evil.com` 保留但外链统一加 `target="_blank" rel="noopener noreferrer"`；`test/markdown.test.tsx` 覆盖 `<script>`/`onerror` 不执行。
- **预览 iframe 沙箱**：`frontend/src/lib/preview.ts:61-80` 对同源回退路径不授予 `allow-same-origin`，仅跨源 `pv-*`/`<slug>` 授予；不授予 top-navigation/popups/downloads；`DevicePreview.tsx:140-152` 设置 `referrerPolicy="no-referrer"`；`test/preview-publish.test.tsx` 有断言。
- **乐观更新回滚**：`frontend/src/lib/queries.ts:366-393`（`useMoveIssueStatus`）有 `cancelQueries` + 快照 + `onError` 还原 + `onSettled` 失效；发布/下线失败显示错误、不伪造成功（`PreviewTab.tsx:230-266`）。
- **定时器/监听器清理**：抽查 `DevicePreview`/`IssueDag` 的 ResizeObserver、`select.tsx` 的 document/window 监听、`ChatPane` 的 rAF 与 scroll 监听、`CodeViewer` 的 window keydown、`FilesTab` 的 2s 轮询、`ApprovalCards` 的 interval、`IssueDrawer`/`TeamConfigDialog` 的 Escape 监听，均有 cleanup 返回；`useProjectEventStream` 卸载时 `client.stop()` + 重置状态。
- **Blob/上传清理**：`ChatPane.tsx:575-600` 在卸载时 abort 所有控制器并 `revokeObjectURL`，发送/移除附件时也释放预览 URL；仅“abort 不取消网络请求”见 F-06。
- **空/加载/错误态**：各页面（`HomePage`/`ProjectsPage`/`ProjectDetailPage`/`ProjectIssuesPage`/`ConsolePage`/`SchedulesPage`/`EvalPage` 等）均使用统一的 `LoadingState`/`ErrorState`/`EmptyState` 与重试入口；`ErrorBoundary` 捕获懒加载/渲染异常并提供重试。
- **移动端 390×844**：`AppShell.tsx` <1024px 切顶栏+抽屉；`WorkspacePage.tsx` 窄屏提供“聊天/工作区”切换并隐藏另一面板；`w4-layout.test.tsx` 覆盖窄屏在右侧栏曾被折叠时仍可用。未做真实浏览器 390×844 视觉验收（见「验证与限制」）。
- **沙箱其余安全面**：路径校验拒绝绝对路径/`..`/隐藏段/反斜杠/控制字符/`node_modules/`、`dist/`（`validate.js:70-93`）；资产白名单限定 14 个扩展名且 MIME 必须一致、拒绝看起来像 HTML/SVG/脚本的内容（`validate.js:28-44,337-380`）；`package.json` 重写 canonical scripts、拒绝 `workspaces/overrides/resolutions`、semver 仅简单范围（`validate.js:135-178`）；dist 收集拒绝 symlink（`builder.js:163-216`）；超时杀进程组（`builder.js:28-43,81-85`）；日志路径脱敏（`builder.js:12-25`）；verify 对非本地 HTTP(S) 请求 abort 并记录。这些与 `docs/api/11` §4 基本一致（除 S-01/S-03 指出的绕过面）；`runBuild` 内部异常经 `sandbox.js:27-39` 返回 500 + `request_id`，响应落点符合 §4.1。
- **K8s 渲染与策略**：`kubectl kustomize` 成功；sandbox 的 NetworkPolicy 默认 deny-all ingress/egress 且仅放通 worker→8080（`networkpolicy.yaml:11-45`）；web/worker/migrate 均 `runAsNonRoot` + 非 root uid 10001 + drop ALL caps（`web.yaml:101-107`、`worker.yaml:75-81`、`migrate-job.yaml:24-27,47-50`）；Ingress TLS 使用既存 `cloudflare-origin-tls`，未在仓库存密钥；worker 优雅退出 150s < 180s（`worker.yaml:46-48`）；镜像发布仅 `workflow_dispatch + publish_images=true + refs/heads/main`（`ci.yml:167-176`），普通 push/PR 不推镜像，与 deploy.md §4.4 一致。

## 验证与限制

- **已实际验证**：前端 `install/typecheck/test/build/lint`；沙箱 `npm ci`、`warm-cache`、`npm test`（干净 70/70 与重叠运行的 2 个失败）；S-01 PoC（在 worktree 外 `/tmp` 用脚本调用 `validateRequest`+`runBuild`，真实离线安装与 Vite 构建 + Chromium verify 环境）；`kubectl kustomize deploy/k8s`；线上只读请求头与 `/health/ready`。
- **未验证/限制**：
  - 本机 Docker daemon 不可用（与 `builder_sandbox/README.md:92` 记录一致），未构建/运行两个镜像；镜像内 `/opt/npm-cache` 可写性与 PoC 在容器内的表现是依据 Dockerfile 的 `[未验证]` 推论；`sandbox.yaml`/`web.yaml` 只在真实 k3s 集群才能验证探针与 NetworkPolicy 生效，本次仅做了 kustomize 渲染与 `--dry-run=client`（因无集群 openapi 失败）。
  - 未在真实浏览器里对线上工作台做 390×844 / 桌面视觉与键盘走查，也未截图（任务要求只读且 ≤5 张；本次仅用 curl 验证响应头与健康检查）。移动端结论来自代码与 `w4-layout.test.tsx`（jsdom + matchMedia mock），不等价于真机布局。
  - `kubectl apply --dry-run=client` 因缺少集群 OpenAPI 无法执行；没有做 kubeconform/actionlint（本机未安装），因此 workflow/YAML 的静态校验只基于人工阅读。
  - 未调用外部 LLM/Composio，未对线上做任何写操作。
  - S-01 的“跨请求写他人目录”没有在 PoC 中直接写兄弟目录（只验证了读取兄弟目录与在 `/tmp/build` 根下写持久文件）；权限同 uid，标 `[未验证]`。
  - 评审时间盒内未逐个文件审查 `frontend/mock/server.mjs`（5086 行），仅抽查了路由/静态处理/SSE/Cookie/关键字段漂移；`AgentDetail.tsx`（1209 行）只抽查了顶部与 lint 警告，未逐行审计。
