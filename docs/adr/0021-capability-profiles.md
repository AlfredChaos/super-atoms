# ADR-0021: 能力档位（L0–L4）与 profile 契约

## Status

Accepted — 2027-01-01（**方向决策；CAP-3 已落地 L1 React profile，CAP-4 已落地 L0 纯静态 profile，CAP-5 已落地 L1 Vue 3 profile，CAP-6 已落地 L2 PWA profile**）。当前已实现四种能力：**L0 纯静态 HTML/CSS/JS**（`builder_sandbox/profiles/l0-static.json`）、**L1 React 静态模板**（`l1-react-vite-ts.json`，默认 profile）、**L1 Vue 3 静态模板**（`l1-vue-vite-ts.json`，Vite + `@vitejs/plugin-vue` + TypeScript）与 **L2 PWA 静态模板**（`l2-pwa.json`，manifest / service worker / 离线壳校验）；沙箱、Pip、Nova/starter、worker limits 与 warm-cache 校验均读取对应 profile 文件。L3 平台动作、L4 托管后端仍为**计划，未实现**；入口能力路由（CAP-2 / #160）已实现（确定性路由 + 拒绝/替代文案，Vue 3 请求路由到 `l1-vue-vite-ts`，纯 PWA 路由到 `l2-pwa`，显式框架 + PWA 与不支持框架先拒绝，Nuxt/SSR 按非目标拒绝；见 [`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md)）。

对应 [GitHub #159](https://github.com/AlfredChaos/super-atoms/issues/159)（CAP-1），隶属 [Epic #158](https://github.com/AlfredChaos/super-atoms/issues/158)。资源配额与生命周期见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)（[GitHub #168](https://github.com/AlfredChaos/super-atoms/issues/168)）。相关文档：[`../engineering/limits.md`](../engineering/limits.md)、[`../architecture/README.md`](../architecture/README.md)、[ADR 索引](README.md)。

> **CAP-10c 更新（2027-01-02，#188 / #202 / #204）**：L3/L4 运行时的生命周期治理服务层已落地（`runtime_instances` 状态机、`RuntimeAdapter` 契约/stub、`runtime_watchdog` 周期收敛、retention/cleanup 停止钩子与配置，详见 [`limits.md` §11](../engineering/limits.md)）；真实 L3 平台动作（#165）与 L4 托管后端/HTTP 路由（#166）仍未实现。

## Context

- **历史起点与当前能力**：平台生成的应用目前只有 React 19 + Vite + TypeScript 一类（`builder_sandbox` 预装 14 个白名单包，离线编译为静态 `dist`，由 app host 托管）。CAP-3 之前，沙箱依赖白名单、离线缓存、构建命令、验收规则分别写在 `app/agent_runtime/starter.py`、`app/domain/pip.py`、`builder_sandbox/` 和 Nova/Pip 提示词里，彼此靠人工同步；CAP-3 已把这些收敛为单一 profile 文件（见 Status 与 §6）。
- **接单与能力不匹配**：2026-12-30 线上调查确认，用户要 Vue、纯 HTML、Python 或移动端应用时，Milo 先接单，构建期才失败，随后进入修复/重试循环重复同一条失败路径（#154、#155）。入口没有能力识别，失败发现得太晚。
- **单节点资源有限**：web、worker、PostgreSQL、builder-sandbox 都跑在单节点 Kubernetes 上，PVC 和内存有限。引入任意运行时需要配额、休眠/唤醒、GC 等一整套生命周期治理（[#168](https://github.com/AlfredChaos/super-atoms/issues/168)），当前不具备。
- **为什么不做通用容器平台**：用户提交任意 Dockerfile / 任意包会让构建不可预测（离线缓存失效、构建时长与镜像膨胀失控）、安全边界变薄（需要每请求隔离、镜像扫描、出网策略），并拖垮单节点资源。平台要的是“少数明确档位、档位内稳定可用”，不是“什么都能跑但经常失败”。

## Decision

### 1. 应用档位（L0–L4）与能力矩阵

档位（tier）是面向用户的分类；profile 是档位对应的配置契约（见 §2）。档位只增不改语义；新增档位需要新 ADR 或修订本文。

| 档位 | 用户能做什么 | 支持的应用形态 | 运行时类型 | 依赖范围 | 当前状态 |
|---|---|---|---|---|---|
| **L0 纯静态** | HTML/CSS/JS 单页、落地页、文档、小游戏 | 静态站点 / 单页 | `static` | 不走 npm；不允许第三方包 | **已实现**（CAP-4 / #162） |
| **L1 多栈静态 SPA** | React、Vue 3；后续按需求增加 Svelte/Preact | SPA / 静态站点 | `static` | profile 白名单包 + 预热离线缓存（版本必须被缓存覆盖） | **React 与 Vue 3 已实现**（CAP-3 / #161、CAP-5 / #163） |
| **L2 PWA** | 可安装到手机主屏、离线壳的 Web 应用 | PWA | `static` | 同 L1，另加 manifest / service worker / icons 校验 | **已实现**（CAP-6 / #164） |
| **L3 平台服务端能力** | 数据 CRUD、定时、Webhook、连接器/LLM 调用 | 复用 atomsdb / schedules / inbox / Composio 的受控动作 | `function`（请求级执行） | 平台动作白名单；不运行用户任意包 | 计划（CAP-7 / #165） |
| **L4 托管后端** | 固定 FastAPI 模板的后端服务 + 持久卷 | 托管 API 服务 | `container`（平台固定镜像） | 平台模板依赖；不接受任意 Dockerfile / 任意 pip | 计划，仅需求验证后评估（CAP-8 / #166） |
| **不做** | 原生 iOS/Android 打包、任意 Docker、任意 pip/npm | — | — | — | 明确非目标 |

前置关系：L0（#162）与 Vue（#163）依赖 profile 契约与沙箱/Pip/Nova 的 profile 化（CAP-3 / #161）；L2（#164）依赖可用的 L1 档位；L3（#165）与 L4（#166）依赖配额与生命周期治理（CAP-10 / #168），L4 还需需求验证后评估。不支持的形态（原生 App、任意 Docker、任意 pip/npm、出网）见 §5。

### 2. profile 契约字段

profile 是档位的机器可读配置（当前实现为 JSON），**同一份 profile 驱动全部消费方**，不允许各组件各行其是：

| 字段 | 含义 | 约束 |
|---|---|---|
| `schema_version` | profile schema 版本（当前 `1`） | 加载时校验；不兼容变更需升版本 |
| `id` | 稳定标识，如 `l1-react-vite-ts` | 全局唯一；发布后不改语义，只能新增 `id` |
| `display_name` | 用户可见名称 | 能力矩阵、错误提示、Milo/Nova 回复使用同一文案 |
| `tier` | 所属档位 `L0`–`L4` | 必须属于已定义档位 |
| `status` | 生命周期状态：`implemented` 或 `planned` | 入口能力路由（CAP-2）只放行 `implemented` 的 profile；`planned` 只用于能力矩阵展示与拒绝/替代提示 |
| `app_shapes` | 支持的应用形态（如 `spa`、`static-site`、`pwa`、`platform-actions`、`managed-backend`） | 入口路由据此判定是否接单 |
| `runtime` | 运行时类型：`static` / `function` / `container` | 决定托管方式、生命周期与配额（见 `capability-lifecycle.md`） |
| `entry` | 入口文件（L0/L1 当前均为 `index.html`；L3/L4 为入口路由规则，计划） | 必须存在于 `acceptance.static.required_files`；沙箱要求请求 `entry_file` 等于该值 |
| `build` | 构建契约对象：`kind`（`vite` 或 `static`）、`output_dir`、`required_output`（如 `dist/index.html`）；`vite` 另有 `command`、`scripts` | `kind` 必填；`required_output` 必须在 `output_dir` 内且包含 `${output_dir}/${entry}`；`vite` 要求 `scripts.build` 等于 `command`，用户 `scripts` 被忽略并重写为 `build.scripts`；`static` 禁止声明 `command`/`scripts`，沙箱不执行 npm install/build，直接把静态文件复制到 `dist`；产物大小/文件数上限由 `limits` 控制 |
| `deps` | 依赖白名单与版本约束：`version_policy: "semver-only"`，`allow` 为 `{name, range, starter?: {section, range}}` **对象数组**（不是字符串数组）；`static` profile 的 `allow` 与 `offline_cache` 必须为空 | package.json 与裸 `import` 都在白名单内；每个 `range`（及可选 `starter.range`）必须覆盖 `offline_cache` 中同名 pin；只接受简单 semver（精确、`^`、`~`、`>=`、`<=`、`>`、`<`、x-range 如 `19.x`/`*`），拒绝 prerelease、`npm:` alias、git/file/URL、dist-tag、workspaces/overrides；**可接受版本 = 白名单 ∩ `offline_cache` pin**，未被缓存覆盖的版本在校验/预检阶段 422 `dependency_not_allowed`，覆盖 pin 的区间在清洗后的 `package.json` 中改写为精确 pin |
| `offline_cache` | 预热缓存集合：预装到沙箱的每个包与精确锁定版本（`X.Y.Z`）；**单一来源是 profile 文件的 `offline_cache`**，`builder_sandbox/fixtures/warm/<profile-id>/package.json` 与 `package-lock.json` 是镜像/测试 fixture 的镜像校验对象 | 与 `deps.allow` 的包集合必须完全一致且每个 pin 被对应 range 覆盖；一致性与 lockfile 覆盖由 Node/Python 测试校验；缓存缺包/损坏属于镜像或基础设施故障（`build_failed`，install 阶段），不属于用户错误 |
| `acceptance` | 验收检查契约（**JSON 对象，不是字符串列表**）：`static.required_files`、`static.sdk_script_in_index`、`static.atomsdb_calls_required`、`build.dist_limits`、`playwright.fail_on_console_errors` / `fail_on_page_errors` / `fail_on_failed_requests` / `require_dom_content` | 严格校验键集合与布尔类型；只保留被沙箱/Pip/verify 实际消费的字段；路径规则、白名单、危险 API、离线安装、断网/WebSocket 阻断等基线安全项是固定不变量，不作为 profile 开关；未通过的版本不能成为 `verified` |
| `limits` | 资源限制：`max_body_bytes`、`max_files`、`max_source_bytes`、`max_source_file_bytes`、`max_dist_bytes`、`max_dist_files`、`timeout_ms`、`verify_timeout_ms`、`sandbox_concurrency`、`max_assets`、`max_assets_bytes` | 取 `min(request, 全局/服务端上限)`；超限结构化拒绝；`max_source_file_bytes <= max_source_bytes` |
| `security` | 安全要求：`network: "none"`、`non_root_uid`、`read_only_rootfs: true`、`secrets_injected: false`、`tmp_size_limit`、`cache_size_limit` | 所有档位默认值相同，schema 不允许 profile 放宽（当前仅校验基线；运行隔离由镜像/K8s manifest 强制） |

消费方与读取的字段：

| 消费方 | 使用的 profile 字段 | 作用 |
|---|---|---|
| 入口能力路由（Milo，CAP-2 / #160） | `tier`、`display_name`、`app_shapes`、`status` | 接单前把请求路由到 `implemented` 的 profile；不支持时明确拒绝或给替代方案 |
| Nova / starter | `display_name`、`build.kind`、`deps`、`build`、`entry`、`limits`、`pwa` | 提示词与 starter 模板不越出白名单、入口与构建脚本约定；`l0-static` 使用无 `package.json` 的纯静态 starter 并禁止后端/SSR；`l2-pwa` 使用 PWA starter 并在提示词/约束中要求保留 manifest、SW 注册与离线壳；L1 starter 依赖范围取自 `starter.range` |
| Pip | `build.kind`、`deps`、`offline_cache`（经 pin 映射）、`build`、`entry`、`acceptance`、`limits`、`pwa` | 硬规则校验与沙箱一致：L0 要求 `index.html` 与纯静态文件并拒绝 `package.json`/后端代码；L1 校验依赖白名单/缓存覆盖；L2 PWA 额外校验 manifest/图标/SW 注册与 `verify.pwa.ok`；共用入口/必需产物、dist 限额、页面/atomsdb 验收 |
| builder-sandbox | `profiles/*.json` 全部；请求可选 `profile_id`（默认 L1） | 白名单与缓存覆盖预检、L0/L2 静态复制路径（无 npm；L2 生成图标并做 PWA 页面验证）/L1 canonical scripts、路径/大小校验、Playwright 验收标志；启动时校验全部 profile schema/一致性 |
| 验收（Playwright / PWA / API） | `acceptance` | 当前 Playwright/静态检查与 PWA 检查（manifest/图标/SW 注册/离线壳）已消费；API 检查为计划项 |
| 托管与运行宿主 | `runtime`、`limits`、`security` | 静态托管 / 函数 / 容器运行方式与生命周期 |

### 3. 入口先做能力路由

- 请求进入 Milo 后，由能力路由（CAP-2）把技术栈和产品形态映射到 profile 或判定为不支持；**不支持的请求不创建版本、不进入 Nova 构建与修复循环**。
- 支持的请求按 profile 派发（当前 `l0-static`、`l1-react-vite-ts`、`l1-vue-vite-ts`、`l2-pwa`）；显式框架 + PWA（尚未开放）与不支持框架先拒绝；对计划中但未实现的档位（如 L3、L4）和明确非目标（原生 App、Nuxt/SSR），入口明确说明尚未支持并给出可替代路径，而不是接单后失败。
- worker 按版本文件推导 profile（`.vue` 或 `package.json` 提及 Vue/Vite-Vue 工具链 → L1 Vue；其他 `package.json`/TS/Vite 标记 → L1 React；具备 manifest/SW 组合特征的纯静态文件 → L2 PWA；其余纯 HTML/CSS/JS → L0）；Nova starter 对明确要求 Vue 的任务使用 Vue starter（`src/App.vue` + `@vitejs/plugin-vue`），对明确要求纯静态/无框架/localStorage 的任务使用 L0 starter，对纯 PWA 请求使用 L2 PWA starter（含 manifest/SW）。活跃工单同线程追问命中受支持的显式新栈（`static_html`/`react`/`vue`）时更新 `Ticket.mandate.profile_id` 与 `capability_route`，后续 `ensure_draft_version` 按新 profile 生成草稿；父版本文件不属目标 profile 时 baseline 直接改用目标 profile starter（不把旧栈 `package.json`/`src/*.tsx`/`.vue` 带进新草稿）；不支持的栈仍只回中文拒绝、不改工单。
- 构建与验收都以 profile 为准（worker 侧 `SandboxClient.build_and_verify` 用请求 `profile_id` 校验返回 dist 的入口与限额，不回落 L1 默认）；**实际可接受版本 = `deps` 白名单 ∩ `offline_cache` 锁定版本**。包名不在白名单、specifier 超出简单 semver 子集、或请求范围未覆盖缓存 pin 的依赖，在校验/预检阶段（构建前）返回 422 `dependency_not_allowed`，`details.rejected[]` 给出 `name`、`requested`、`reason`、`cached_version`、`accepted_range`、`suggestion`（例如 `react@^18.2.0` → `cached_version: "19.3.1"`、`suggestion: "react@19.3.1"`）；不启动构建，不进入修复轮。覆盖 pin 的区间在清洗后的 `package.json` 中改写为精确 pin，保证无 lockfile 的离线安装确定性。`npm install --offline` 失败只用于缓存/镜像损坏等基础设施故障，不再作为版本校验手段。

### 4. 安全默认（所有档位）

- **无外网**：构建与验证阶段禁止访问外部网络；页面验证拦截非本地请求与 WebSocket。
- **非 root**：沙箱以固定非特权 uid 运行（当前 10001），每轮构建使用独立临时目录并在结束/超时后清理。
- **只读根文件系统**：可写路径仅限临时目录与每 Pod 复制的缓存；启用 seccomp `RuntimeDefault`，不挂载 ServiceAccount token。
- **密钥不下发**：沙箱与用户运行时不注入业务密钥、数据库连接与 Provider Key；平台宿主代管的连接器调用走受控动作（L3）。
- **配额与超时**：每次构建、页面验证、函数调用都有超时与输出上限；全局、owner、应用级配额与清理策略见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)。

### 5. 明确非目标

- **不做原生 App 打包**（iOS/Android 二进制、上架流程）；对应需求引导到 L2 PWA 或导出源码。
- **不做任意 Docker / 任意镜像 / 任意运行时**；L4 若落地也只接受平台固定模板镜像。
- **不做任意 pip / npm**；依赖必须在 profile 白名单内并进入预热缓存。
- **不开放出网**；需要第三方能力时通过平台连接器/受控动作。

### 6. 配置示例（当前 L0 纯静态、L1 React、L1 Vue 3 与 L2 PWA profile 已落地）

真实文件是 JSON：`builder_sandbox/profiles/l0-static.json`、`l1-react-vite-ts.json`、`l1-vue-vite-ts.json` 与 `l2-pwa.json`（加载/校验见 `builder_sandbox/lib/profile.js` 与 `app/domain/profile.py`，两个加载器启动时加载并校验 `profiles/*.json`）。

L0 纯静态 profile 的关键结构（完整文件见 `builder_sandbox/profiles/l0-static.json`）：

```json
{
  "schema_version": 1,
  "id": "l0-static",
  "display_name": "纯静态 HTML/CSS/JS",
  "tier": "L0",
  "status": "implemented",
  "app_shapes": ["static-site", "spa"],
  "runtime": "static",
  "entry": "index.html",
  "build": {
    "kind": "static",
    "output_dir": "dist",
    "required_output": ["dist/index.html"]
  },
  "deps": {"version_policy": "semver-only", "allow": []},
  "offline_cache": {},
  "acceptance": {
    "static": {
      "required_files": ["index.html"],
      "sdk_script_in_index": false,
      "atomsdb_calls_required": false
    },
    "build": {"dist_limits": true},
    "playwright": {
      "fail_on_console_errors": true,
      "fail_on_page_errors": true,
      "fail_on_failed_requests": true,
      "require_dom_content": true
    }
  },
  "limits": {"同 L1 React 默认值": "..."},
  "security": {"同 L1 React 安全默认": "..."}
}
```

L1 React profile 的完整结构（与真实文件字段一致；真实值以文件为准）：

```json
{
  "schema_version": 1,
  "id": "l1-react-vite-ts",
  "display_name": "React + Vite + TypeScript",
  "tier": "L1",
  "status": "implemented",
  "app_shapes": ["spa", "static-site"],
  "runtime": "static",
  "entry": "index.html",
  "build": {
    "kind": "vite",
    "command": "tsc -b && vite build",
    "output_dir": "dist",
    "required_output": ["dist/index.html"],
    "scripts": {
      "dev": "vite",
      "build": "tsc -b && vite build",
      "preview": "vite preview"
    }
  },
  "deps": {
    "version_policy": "semver-only",
    "allow": [
      {"name": "react", "range": "^19.3.1", "starter": {"section": "dependencies", "range": "^19.3.1"}},
      {"name": "react-dom", "range": "^19.3.1", "starter": {"section": "dependencies", "range": "^19.3.1"}},
      {"name": "vite", "range": "^8.4.6", "starter": {"section": "devDependencies", "range": "^8.4.5"}},
      {"name": "@vitejs/plugin-react", "range": "^6.4.0", "starter": {"section": "devDependencies", "range": "^6.3.1"}},
      {"name": "typescript", "range": "~7.1.2", "starter": {"section": "devDependencies", "range": "~7.1.2"}},
      {"name": "@types/react", "range": "^19.3.4", "starter": {"section": "devDependencies", "range": "^19.3.4"}},
      {"name": "@types/react-dom", "range": "^19.3.0", "starter": {"section": "devDependencies", "range": "^19.3.0"}},
      {"name": "@types/node", "range": "^26.6.12", "starter": {"section": "devDependencies", "range": "^26.6.12"}},
      {"name": "tailwindcss", "range": "^4.3.5"},
      {"name": "@tailwindcss/vite", "range": "^4.3.5"},
      {"name": "postcss", "range": "^8.5.35"},
      {"name": "autoprefixer", "range": "^10.7.1"},
      {"name": "lucide-react", "range": "^1.96.0"},
      {"name": "clsx", "range": "^2.1.1"}
    ]
  },
  "offline_cache": {
    "react": "19.3.1",
    "react-dom": "19.3.1",
    "vite": "8.4.6",
    "@vitejs/plugin-react": "6.4.0",
    "typescript": "7.1.2",
    "@types/react": "19.3.4",
    "@types/react-dom": "19.3.0",
    "@types/node": "26.6.12",
    "tailwindcss": "4.3.5",
    "@tailwindcss/vite": "4.3.5",
    "postcss": "8.5.35",
    "autoprefixer": "10.7.1",
    "lucide-react": "1.96.0",
    "clsx": "2.1.1"
  },
  "acceptance": {
    "static": {
      "required_files": ["package.json", "index.html"],
      "sdk_script_in_index": true,
      "atomsdb_calls_required": true
    },
    "build": {
      "dist_limits": true
    },
    "playwright": {
      "fail_on_console_errors": true,
      "fail_on_page_errors": true,
      "fail_on_failed_requests": true,
      "require_dom_content": true
    }
  },
  "limits": {
    "max_body_bytes": 41943040,
    "max_files": 200,
    "max_source_bytes": 2097152,
    "max_source_file_bytes": 2097152,
    "max_dist_bytes": 10485760,
    "max_dist_files": 500,
    "timeout_ms": 120000,
    "verify_timeout_ms": 30000,
    "sandbox_concurrency": 2,
    "max_assets": 30,
    "max_assets_bytes": 20971520
  },
  "security": {
    "network": "none",
    "non_root_uid": 10001,
    "read_only_rootfs": true,
    "secrets_injected": false,
    "tmp_size_limit": "2Gi",
    "cache_size_limit": "1Gi"
  }
}
```

**Vue profile（CAP-5 / #163 已实现）**：完整文件见 `builder_sandbox/profiles/l1-vue-vite-ts.json`，字段结构同 L1 React；固定版本如下：

```json
{
  "id": "l1-vue-vite-ts",
  "display_name": "Vue 3 + Vite + TypeScript",
  "tier": "L1",
  "status": "implemented",
  "build": {
    "kind": "vite",
    "command": "vue-tsc -b && vite build",
    "output_dir": "dist",
    "required_output": ["dist/index.html"],
    "scripts": {"dev": "vite", "build": "vue-tsc -b && vite build", "preview": "vite preview"}
  },
  "deps": {"version_policy": "semver-only", "allow": [
    {"name": "vue", "range": "^3.5.49"},
    {"name": "@vitejs/plugin-vue", "range": "^6.1.2"},
    {"name": "vite", "range": "^8.4.6"},
    {"name": "typescript", "range": "~6.0.3"},
    {"name": "vue-tsc", "range": "^3.4.5"},
    {"name": "@types/node", "range": "^26.6.12"}
  ]},
  "offline_cache": {
    "vue": "3.5.49", "@vitejs/plugin-vue": "6.1.2", "vite": "8.4.6",
    "typescript": "6.0.3", "vue-tsc": "3.4.5", "@types/node": "26.6.12"
  }
}
```

说明：Vue profile 的 `typescript` 固定为 `6.0.3`（实测 `vue-tsc@3.4.5` 需要 TypeScript 6.x 的包布局，无法加载 TS 7 的 `typescript/lib/tsc`）；每个 Vite profile 使用独立的 `fixtures/warm/<profile-id>/` 预热 fixture 与 lockfile（共享 `fixtures/warm/` 缓存目录），因此 React 与 Vue 可使用不同的 TS pin。Vue starter 包含 `src/App.vue` 与 `@vitejs/plugin-vue`；React/Vue 白名单互不包含对方框架，跨栈依赖或 `.vue`（含 `<style>` 的 CSS `@import`）导入另一框架在预检阶段返回 422 `dependency_not_allowed`。Nuxt/SSR 不在支持范围，入口按 `backend` 拒绝（含裸 `SSR` 与 `服务端渲染`；`SSR` 按 ASCII 词边界匹配，不误伤 `classroom`/`pass rate`/`class roster`/`crossroad`；否定措辞不误拒）。请求文本中的否定栈提及（如 `不要用 Vue`、`do not use Vue`、`never use SSR`）由 `strip_negated_unsupported()` 统一剥离，不会误选 Vue starter。

> **实现状态（CAP-3 / #161、CAP-4 / #162、CAP-5 / #163 与 CAP-6 / #164）**：`builder_sandbox/profiles/l1-react-vite-ts.json` 与 `l1-vue-vite-ts.json` 分别驱动各自档位的沙箱预检/安装/构建/验证、Pip 硬规则、Nova/starter 与 warm-cache 校验；请求范围未覆盖缓存 pin 时在预检阶段返回 422 `dependency_not_allowed`（`details.rejected[]` 含 `cached_version`/`accepted_range`/`suggestion`），覆盖 pin 的区间改写为精确 pin。`builder_sandbox/profiles/l0-static.json` 驱动 L0 纯静态路径：沙箱跳过 `npm install`/`vite build` 直接复制静态文件到 `dist`，Pip/Nova 按 `build.kind=static` 使用纯静态验收/提示词/无 `package.json` starter，并对 `package.json`、npm 依赖与后端/SSR 代码给出中文可操作拒绝。`builder_sandbox/profiles/l2-pwa.json` 驱动 L2 PWA（见下段）。L3/L4 仍未实现；入口能力路由（CAP-2）已实现（拒绝/替代文案与字段契约见 [`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md)）。

**L2 PWA profile（CAP-6 / #164 已实现）**：完整文件见 `builder_sandbox/profiles/l2-pwa.json`——`build.kind=static`（直接复制 `dist`）、必需 `index.html`/`manifest.webmanifest`/`sw.js`、`pwa` 字段定义 manifest/SW/display/颜色与 192/512/maskable 图标。沙箱生成确定性 PNG 图标并在页面验证中检查 manifest、图标、SW 注册与离线壳（`verify.pwa`）；Nova/Pip 提示词与硬规则按 `profile.pwa` 区分 PWA；app host 对预览/发布的 manifest/SW 返回 `no-cache`（图标/非哈希静态 300s、`assets/*` immutable），安装与更新说明见 [`../engineering/pwa.md`](../engineering/pwa.md)。

## Consequences

**更容易**

- 接单前就能判断“能不能做”，不支持的请求不再进入构建与修复死循环（直接对应 #154、#155）。
- 依赖白名单、离线缓存、构建、验收、提示词只有一个来源，改档位只改 profile；新增栈（Svelte、Preact）按同一模板接入。
- 能力边界公开可读（§1 表格即可回答“支持什么、不支持什么”）；Eval 可对能力路由正确率和误接受率做评测（CAP-9 / #167）。

**更难 / 需承担**

- CAP-3 已完成 L1 React 的收敛，CAP-4 已按同一契约接入 L0 纯静态（`build.kind=static`），CAP-5 已按同一契约接入 L1 Vue 3（独立 warm fixture 与 `vue-tsc` 构建链），CAP-6 已按同一契约接入 L2 PWA（静态 PWA + manifest/SW/离线壳校验）；CAP-2 已实现入口能力路由与拒绝/替代文案（[`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md)）；新增带 npm 依赖的 profile 仍须准备离线缓存/fixture 并回归验证。
- 每个新 profile 都要准备离线缓存并随镜像发布，镜像体积与构建时间上升；缓存版本升级需要回归验收。
- 能力路由本身可能误判（把支持栈拒掉或把不支持栈放进来），需要 Eval 覆盖与可回退的拒绝文案。
- profile 与资源配额耦合：L3/L4 的 `function`/`container` 档位必须先有配额、休眠/唤醒与 GC（[#168](https://github.com/AlfredChaos/super-atoms/issues/168)），否则不能开放。

**被否决的方案**

| 方案 | 否决原因 |
|---|---|
| 通用容器平台（任意 Docker / 任意依赖） | 单节点资源与隔离能力不足；构建不可预测；需要镜像扫描、出网策略与每请求隔离，超出当前阶段目标 |
| 继续在现有 React 白名单上按栈打补丁 | 白名单、缓存、验收仍分散，各处不同步正是 #154/#155 的成因 |
| 原生 App 打包 | 需要 macOS/Linux 构建机、签名与商店流程，与 Web 应用主线无关；由 PWA 与导出源码覆盖需求 |
| 接单后按失败提示引导用户 | 发现太晚，产生版本草稿与修复轮浪费，且用户无法预知能力边界 |

**实现状态（2027-01-01）**

| 项 | 状态 |
|---|---|
| L1 React（默认 profile） | 已实现；单一来源 profile `builder_sandbox/profiles/l1-react-vite-ts.json`（web/worker 与 sandbox 镜像均内置该文件） |
| L1 Vue 3（CAP-5 / #163） | 已实现；单一来源 profile `builder_sandbox/profiles/l1-vue-vite-ts.json`（Vue 3 + `@vitejs/plugin-vue` + Vite + TS 6，`vue-tsc -b && vite build`，独立 warm fixture，入口路由 `route_vue`） |
| 入口能力路由（CAP-2 / #160） | 已实现：Milo 接单前确定性路由（chat/home + 项目会话）；未开放档位不建 Ticket/Version；`Decision.capability_route` / `Ticket.mandate.capability_route` 可观测；活跃工单追问的受支持显式切栈更新 mandate 并在下一 draft 生效，跨 profile baseline 使用目标 starter（#178）；文案见 [`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md) |
| 缓存覆盖校验（校验/预检阶段拒绝未缓存版本） | 已实现：预检阶段 422 `dependency_not_allowed`（`cached_version`/`accepted_range`/`suggestion`），覆盖 pin 的区间改写为精确 pin，见 [`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md) §4.2 |
| 沙箱与验收 profile 化（CAP-3 / #161） | 已实现（沙箱、Pip 硬规则、Nova/Starter、worker limits、warm 缓存与测试均按 profile 加载） |
| L0 纯静态（CAP-4 / #162） | 已实现；单一来源 profile `builder_sandbox/profiles/l0-static.json`（无 npm 静态构建/验证、Pip/Nova 规则、中文错误提示与 starter） |
| L2 PWA（CAP-6 / #164） | 已实现；单一来源 profile `builder_sandbox/profiles/l2-pwa.json`（静态构建 + 确定性图标 + `verify.pwa` + Pip/Nova PWA 规则 + app host manifest/SW `no-cache` + 安装文档 [`../engineering/pwa.md`](../engineering/pwa.md)） |
| L3 平台服务端动作（CAP-7 / #165） | 未实现 |
| L4 托管后端（CAP-8 / #166） | 未实现；需求验证后再评估 |
| 配额与生命周期（CAP-10 / #168） | CAP-10a 配额（#186）、CAP-10b 保留/GC（#187）、CAP-10c 运行时生命周期服务层（#188 / #202 / #204：状态机、适配契约/stub、`runtime_watchdog`、retention/cleanup 钩子、配置与文档）已实现；真实 L3/L4 运行时与 HTTP 路由仍属 #165 / #166；见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)、[`../engineering/limits.md`](../engineering/limits.md) §11 |
| 能力路由 Eval（CAP-9 / #167） | 已实现；`capability-routing` 套件（12 用例，mock 可跑，门禁 `misaccept_rate=0` 等），基线见 [`../eval-report.md`](../eval-report.md) §9；新增 profile 须补样本 |

**参考**：Epic [#158](https://github.com/AlfredChaos/super-atoms/issues/158)、CAP-1 [#159](https://github.com/AlfredChaos/super-atoms/issues/159)、CAP-10 [#168](https://github.com/AlfredChaos/super-atoms/issues/168)；[`../engineering/limits.md`](../engineering/limits.md)、[`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)、[`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md)、[`../architecture/README.md`](../architecture/README.md)、[ADR 索引](README.md)、[ADR-0003](0003-multifile-builder-pipeline.md)、[ADR-0005](0005-open-source-stack.md)。
