# ADR-0021: 能力档位（L0–L4）与 profile 契约

## Status

Accepted — 2027-01-01（**方向决策**）。当前只实现 **L1 React 静态模板** 一种运行时；L0、Vue、L2 PWA、L3 平台动作、L4 托管后端均为**计划，未实现**。CAP-3（#161）已把现有 React 行为收敛为单一配置 `builder_sandbox/profiles/l1-react-vite-ts.json`，沙箱、Pip、Nova/starter 与缓存预热均读取该文件；其余档位仍为计划。

对应 [GitHub #159](https://github.com/AlfredChaos/super-atoms/issues/159)（CAP-1），隶属 [Epic #158](https://github.com/AlfredChaos/super-atoms/issues/158)。资源配额与生命周期见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)（[GitHub #168](https://github.com/AlfredChaos/super-atoms/issues/168)）。相关文档：[`../engineering/limits.md`](../engineering/limits.md)、[`../architecture/README.md`](../architecture/README.md)、[ADR 索引](README.md)。

## Context

- **现状只有一种能力**：平台生成的应用只有 React 19 + Vite + TypeScript 一类（`builder_sandbox` 预装 14 个白名单包，离线编译为静态 `dist`，由 app host 托管）。沙箱依赖白名单、离线缓存、构建命令、验收规则分别写在 `app/agent_runtime/starter.py`、`app/domain/pip.py`、`builder_sandbox/` 和 Nova/Pip 提示词里，彼此靠人工同步。
- **接单与能力不匹配**：2026-12-30 线上调查确认，用户要 Vue、纯 HTML、Python 或移动端应用时，Milo 先接单，构建期才失败，随后进入修复/重试循环重复同一条失败路径（#154、#155）。入口没有能力识别，失败发现得太晚。
- **单节点资源有限**：web、worker、PostgreSQL、builder-sandbox 都跑在单节点 Kubernetes 上，PVC 和内存有限。引入任意运行时需要配额、休眠/唤醒、GC 等一整套生命周期治理（[#168](https://github.com/AlfredChaos/super-atoms/issues/168)），当前不具备。
- **为什么不做通用容器平台**：用户提交任意 Dockerfile / 任意包会让构建不可预测（离线缓存失效、构建时长与镜像膨胀失控）、安全边界变薄（需要每请求隔离、镜像扫描、出网策略），并拖垮单节点资源。平台要的是“少数明确档位、档位内稳定可用”，不是“什么都能跑但经常失败”。

## Decision

### 1. 应用档位（L0–L4）与能力矩阵

档位（tier）是面向用户的分类；profile 是档位对应的配置契约（见 §2）。档位只增不改语义；新增档位需要新 ADR 或修订本文。

| 档位 | 用户能做什么 | 支持的应用形态 | 运行时类型 | 依赖范围 | 当前状态 |
|---|---|---|---|---|---|
| **L0 纯静态** | HTML/CSS/JS 单页、落地页、文档、小游戏 | 静态站点 / 单页 | `static` | 不走 npm；不允许第三方包 | 计划（CAP-4 / #162） |
| **L1 多栈静态 SPA** | React（现可用）、Vue 3；后续按需求增加 Svelte/Preact | SPA / 静态站点 | `static` | profile 白名单包 + 预热离线缓存（版本必须被缓存覆盖） | **React 已实现**；Vue 计划（CAP-5 / #163） |
| **L2 PWA** | 可安装到手机主屏、离线壳的 Web 应用 | PWA | `static` | 同 L1，另加 manifest / service worker / icons 校验 | 计划（CAP-6 / #164） |
| **L3 平台服务端能力** | 数据 CRUD、定时、Webhook、连接器/LLM 调用 | 复用 atomsdb / schedules / inbox / Composio 的受控动作 | `function`（请求级执行） | 平台动作白名单；不运行用户任意包 | 计划（CAP-7 / #165） |
| **L4 托管后端** | 固定 FastAPI 模板的后端服务 + 持久卷 | 托管 API 服务 | `container`（平台固定镜像） | 平台模板依赖；不接受任意 Dockerfile / 任意 pip | 计划，仅需求验证后评估（CAP-8 / #166） |
| **不做** | 原生 iOS/Android 打包、任意 Docker、任意 pip/npm | — | — | — | 明确非目标 |

前置关系：L0（#162）与 Vue（#163）依赖 profile 契约与沙箱/Pip/Nova 的 profile 化（CAP-3 / #161）；L2（#164）依赖可用的 L1 档位；L3（#165）与 L4（#166）依赖配额与生命周期治理（CAP-10 / #168），L4 还需需求验证后评估。不支持的形态（原生 App、任意 Docker、任意 pip/npm、出网）见 §5。

### 2. profile 契约字段

profile 是档位的机器可读配置，**同一份 profile 驱动全部消费方**，不允许各组件各行其是：

| 字段 | 含义 | 约束 |
|---|---|---|
| `id` | 稳定标识，如 `l1-react-vite-ts` | 全局唯一；发布后不改语义，只能新增 `id` |
| `display_name` | 用户可见名称 | 能力矩阵、错误提示、Milo 回复使用同一文案 |
| `tier` | 所属档位 `L0`–`L4` | 必须属于已定义档位 |
| `status` | 生命周期状态：`implemented` 或 `planned` | 入口能力路由（CAP-2）只放行 `implemented` 的 profile；`planned` 只用于能力矩阵展示与拒绝/替代提示 |
| `app_shapes` | 支持的应用形态（如 `spa`、`static-site`、`pwa`、`platform-actions`、`managed-backend`） | 入口路由据此判定是否接单 |
| `deps` | 依赖白名单与版本约束：允许的包名、简单 semver 范围、拒绝项（`npm:` alias、git/file/URL、dist-tag、workspaces/overrides 等） | package.json 与裸 `import` 都在白名单内；允许范围必须被 `offline_cache` 的锁定版本覆盖，未被缓存覆盖的版本在校验/预检阶段拒绝（422，带缺失包名与建议版本），不允许联网补齐 |
| `offline_cache` | 预热缓存集合：预装到沙箱的每个包与精确锁定版本；当前唯一来源是 `builder_sandbox/fixtures/warm/package.json` | 与 `deps` 求交集得到实际可接受版本；缓存缺包属于镜像/基础设施故障（`build_failed`，install 阶段），不属于用户错误 |
| `build` | 构建命令、输出目录、必需产物（如 `dist/index.html`）、产物大小/文件数上限 | 命令固定由 profile 给定；用户 `scripts` 被忽略并重写 |
| `entry` | 入口文件或入口路由（静态档位为 `index.html`，L3/L4 为入口路由规则） | 必须存在；P0 固定 `index.html` |
| `acceptance` | 验收检查清单：静态规则、构建检查、Playwright 页面验证、PWA 检查、后续 API 契约测试 | 每项检查必须有明确失败信号；未通过的版本不能成为 `verified` |
| `runtime` | 运行时类型：`static` / `function` / `container` | 决定托管方式、生命周期与配额（见 `capability-lifecycle.md`） |
| `limits` | 资源限制：文件数、源码字节数、产物字节数、超时、并发、预留 CPU/内存、资产数量与大小 | 取 `min(profile, 全局上限)`；超限结构化拒绝 |
| `security` | 安全要求：无外网、非 root、只读根文件系统、不注入密钥、临时目录与缓存大小上限 | 所有档位默认值相同，不允许 profile 放宽 |

消费方与读取的字段：

| 消费方 | 使用的 profile 字段 | 作用 |
|---|---|---|
| 入口能力路由（Milo，CAP-2 / #160） | `tier`、`display_name`、`app_shapes`、`status` | 接单前把请求路由到 `implemented` 的 profile；不支持时明确拒绝或给替代方案 |
| Nova | `deps`、`build`、`entry`、`limits` | 生成文件不越出白名单与入口约定 |
| Pip | `deps`、`acceptance` | 硬规则与验收清单与沙箱一致 |
| builder-sandbox | `deps`、`offline_cache`、`build`、`entry`、`limits`、`security` | 白名单、离线缓存、构建命令、路径与大小校验 |
| 验收（Playwright / PWA / API） | `acceptance` | 静态、页面、PWA、API 检查统一口径 |
| 托管与运行宿主 | `runtime`、`limits`、`security` | 静态托管 / 函数 / 容器运行方式与生命周期 |

### 3. 入口先做能力路由

- 请求进入 Milo 后，由能力路由（CAP-2）把技术栈和产品形态映射到 profile 或判定为不支持；**不支持的请求不创建版本、不进入 Nova 构建与修复循环**。
- 支持的请求按 profile 派发；对计划中但未实现的档位（如当前 Vue、PWA、L3、L4），入口明确说明尚未支持并给出可替代路径（如用 L1 静态实现、导出源码），而不是接单后失败。
- 构建与验收都以 profile 为准；**实际可接受版本 = `deps` 白名单 ∩ `offline_cache` 锁定版本**。包名不在白名单、版本不被缓存覆盖、或不在 `deps` 范围内的依赖，在校验/预检阶段（构建前）拒绝为 422 `dependency_not_allowed`，details 给出缺失包名与建议版本；不启动构建，不进入修复轮。`npm install --offline` 失败只用于缓存/镜像损坏等基础设施故障，不再作为版本校验手段。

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

### 6. 配置示例（契约目标形态，不是现有代码）

以下为 profile 的配置形态示例，仓库当前没有对应配置文件，用于统一后续实现口径（CAP-3 可用作实现依据）。

**现有 React profile（已实现行为，常量分散在 `app/domain/pip.py`、`app/agent_runtime/starter.py`、`builder_sandbox/`）：**

```yaml
id: l1-react-vite-ts
display_name: React + Vite + TypeScript
tier: L1
status: implemented            # 当前唯一已实现的 profile
app_shapes: [spa, static-site]
runtime: static
entry: index.html
build:
  command: "tsc -b && vite build"
  output_dir: dist
  required_output: [dist/index.html]
deps:
  # allow：允许的包名；template_range：starter 模板生成 package.json 时写出的范围；
  # 实际可接受版本 = allow ∩ template_range ∩ offline_cache（缓存锁定版本），范围外在校验/预检阶段拒绝
  allow:
    - react                      # template_range ^19.3.1
    - react-dom                  # template_range ^19.3.1
    - vite                       # template_range ^8.4.5
    - "@vitejs/plugin-react"     # template_range ^6.3.1
    - typescript                 # template_range ~7.1.2
    - "@types/react"             # template_range ^19.3.4
    - "@types/react-dom"         # template_range ^19.3.0
    - "@types/node"              # template_range ^26.6.12
    - tailwindcss                # 仅白名单与缓存，starter 不默认声明
    - "@tailwindcss/vite"
    - postcss
    - autoprefixer
    - lucide-react
    - clsx
  version_policy: semver-only    # 拒绝 npm:/git/file/URL/dist-tag/workspaces/overrides
offline_cache:                    # 精确锁定版本，来自 builder_sandbox/fixtures/warm/package.json
  react: 19.3.1
  react-dom: 19.3.1
  vite: 8.4.6
  "@vitejs/plugin-react": 6.4.0
  typescript: 7.1.2
  "@types/react": 19.3.4
  "@types/react-dom": 19.3.0
  "@types/node": 26.6.12
  tailwindcss: 4.3.5
  "@tailwindcss/vite": 4.3.5
  postcss: 8.5.35
  autoprefixer: 10.7.1
  lucide-react: 1.96.0
  clsx: 2.1.1
acceptance:
  - static: 路径与保留名校验；package.json 白名单；危险 API 与 node:* 扫描
  - build: npm install --offline --ignore-scripts && npm run build（≤120 s）
  - playwright: 加载首页无 console/page error、无失败请求，DOM 有可见内容
limits:
  max_files: 200
  max_source_bytes: 2097152        # 2 MiB
  max_dist_bytes: 10485760         # 10 MiB
  max_dist_files: 500
  timeout_ms: 120000               # 构建 120 s
  verify_timeout_ms: 30000         # 页面验证 30 s
  sandbox_concurrency: 2
  max_assets: 30                   # 单请求资产数上限
  max_assets_bytes: 20971520       # 20 MiB，单请求资产总量上限
security:
  network: none
  non_root_uid: 10001
  read_only_rootfs: true
  secrets_injected: false
  tmp_size_limit: 2Gi
  cache_size_limit: 1Gi
```

**Vue profile（占位，计划 CAP-5 / #163，未实现）：**

```yaml
id: l1-vue-vite-ts
display_name: Vue 3 + Vite + TypeScript
tier: L1
status: planned
app_shapes: [spa, static-site]
runtime: static
entry: index.html
build:
  command: "vue-tsc -b && vite build"   # 待定：与预热缓存和工具链版本一起冻结
  output_dir: dist
  required_output: [dist/index.html]
deps:
  allow:
    - vue
    - "@vitejs/plugin-vue"
    - vite
    - typescript
    - vue-tsc
    - "@types/node"
  version_policy: semver-only
offline_cache: 上述包的精确锁定版本（待随沙箱镜像冻结；版本不在缓存内同样在校验/预检阶段拒绝）
acceptance:
  - static: 路径、package.json 白名单、危险 API 扫描
  - build: 离线安装 + 构建，超时与产物上限同 L1 React
  - playwright: 加载首页无硬错误、无失败请求
limits: 同 L1 React 默认值
security: 同 L1 React 安全默认
```

> **现状与契约差异**：当前沙箱（`builder_sandbox/lib/validate.js`）只校验包名白名单与简单 semver 语法，未校验版本是否被离线缓存覆盖；未被缓存覆盖的版本会在 `npm install --offline` 阶段以 `build_failed`（`ENOTCACHED`）失败，这正是 #155 的成因。按缓存覆盖范围做校验/预检拒绝属于 CAP-3（#161）的落地内容，本 ADR 固定其口径。

## Consequences

**更容易**

- 接单前就能判断“能不能做”，不支持的请求不再进入构建与修复死循环（直接对应 #154、#155）。
- 依赖白名单、离线缓存、构建、验收、提示词只有一个来源，改档位只改 profile；新增栈（Vue、Svelte）按同一模板接入。
- 能力边界公开可读（§1 表格即可回答“支持什么、不支持什么”）；Eval 可对能力路由正确率和误接受率做评测（CAP-9 / #167）。

**更难 / 需承担**

- 需要把现有分散常量收敛成 profile 并同步改 sandbox、Pip、Nova、Pip 提示词与入口路由（CAP-2、CAP-3）；收敛前存在两份口径不一致的风险。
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
| L1 React（当前唯一实现） | 已实现；单一来源 profile `builder_sandbox/profiles/l1-react-vite-ts.json` |
| 入口能力路由（CAP-2 / #160） | 未实现 |
| 缓存覆盖校验（校验/预检阶段拒绝未缓存版本） | 已实现：预检阶段 422 `dependency_not_allowed`（`cached_version`/`accepted_range`/`suggestion`），见 [`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md) §4.2 |
| 沙箱与验收 profile 化（CAP-3 / #161） | 已实现（沙箱、Pip 硬规则、Nova/Starter、warm 缓存与测试均按 profile 加载） |
| L0 纯静态（CAP-4 / #162） | 未实现 |
| L1 Vue 3（CAP-5 / #163） | 未实现 |
| L2 PWA（CAP-6 / #164） | 未实现 |
| L3 平台服务端动作（CAP-7 / #165） | 未实现 |
| L4 托管后端（CAP-8 / #166） | 未实现；需求验证后再评估 |
| 配额与生命周期（CAP-10 / #168） | 未实现；见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md) |
| 能力路由 Eval（CAP-9 / #167） | 未实现 |

**参考**：Epic [#158](https://github.com/AlfredChaos/super-atoms/issues/158)、CAP-1 [#159](https://github.com/AlfredChaos/super-atoms/issues/159)、CAP-10 [#168](https://github.com/AlfredChaos/super-atoms/issues/168)；[`../engineering/limits.md`](../engineering/limits.md)、[`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md)、[`../api/11-internal-sandbox.md`](../api/11-internal-sandbox.md)、[`../architecture/README.md`](../architecture/README.md)、[ADR 索引](README.md)、[ADR-0003](0003-multifile-builder-pipeline.md)、[ADR-0005](0005-open-source-stack.md)。
