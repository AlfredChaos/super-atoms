# 入口能力路由与拒绝/替代文案（CAP-2 / #160）

> 状态：2027-01-02 已实现（CAP-5 / #163 起 Vue 3 请求路由到 `l1-vue-vite-ts`；CAP-6 / #164 起纯 PWA 路由到 `l2-pwa`，显式框架 + PWA 拒绝；不支持框架先拒绝）。对应 [ADR-0021](../adr/0021-capability-profiles.md) 的档位矩阵与 [#160](https://github.com/AlfredChaos/super-atoms/issues/160)；能力路由 Eval 由 CAP-9（#167）消费本文定义的可观测字段。文案规范遵循 #156：中文、错误码只在独立字段出现且不复述到正文、不堆叠开发者英文。

## 1. 路由入口与判定顺序

路由在 Milo 接单前执行，覆盖 `chat` / `home` 来源的对话消息（首页入口 `POST /api/home/messages` 与项目会话 `POST /api/conversations/{id}/messages` 共用同一条 Inbox → Milo 路径；因此首页入口与项目会话都经过同一门禁），以及活跃工单同线程追问（命中拒绝/澄清时不追加给 Nova；命中受支持的显式新栈时更新 `Ticket.mandate.profile_id`/`capability_route`，`unknown` 沿用既有档位）。纯函数实现：`app/domain/capability.py` 的 `route_request_capability(text)`。

判定顺序（先命中先返回；`不需要后端`、`不想要后端`、`不想做后端`、`禁止使用后端`、`不是 Vue` 以及英文 `do not use Vue` / `don't use SSR` / `never use Vue` / `avoid Vue` / `not using Vue` / `without Vue` 等否定表达先剔除，单一实现为 `app/domain/profile.py::strip_negated_unsupported`）：

| 顺序 | 类别 `category` | 识别信号（实际 token / 正则，忽略空白后匹配） | 结果 | `reason_code` |
|---|---|---|---|---|
| 1 | `native_app` | `原生App/原生应用/原生开发/原生客户端`、`手机App/手机应用/手机客户端`、`移动App`、`应用商店`、`上架`、`打包App/打包成App/打包为App`；`Flutter/Kotlin/SwiftUI/React Native/APK/IPA`；以及 `iOS/Android/安卓` 后接 `App/应用/客户端/软件/程序/开发`（可带 `手机/版本/版/的/做` 等连接词，如 `iOS App`、`Android 应用`、`安卓客户端`、`iOS 版本的 App`）。**排除** `iOS 风格/样式/风`、`适配 iOS 和安卓手机的响应式页面`、`安卓手机上正常显示` | 拒绝（明确非目标） | `reject_native_app` |
| 2 | `backend` | `Python/Node.js/NodeJS`（教程/学习/课程/文档/介绍/科普/面试题等教学语境除外）、`FastAPI/Flask/Django/Tornado/NestJS/Spring Boot/Ruby on Rails/Laravel/Fastify/Express/Koa/Next.js`、**`Nuxt` / `SSR`（ASCII 词边界，不误伤 `classroom`/`pass rate`/`class roster`/`crossroad`）/ `服务端渲染`（Vue SSR 属明确非目标，按服务端框架拒绝）**、`后端/服务端/服务器端/server-side/backend/全栈/fullstack/数据库服务/数据库后端/API 服务/REST API/接口服务/服务端接口` | 拒绝（L3/L4 计划中） | `reject_backend_planned` |
| 3 | `other_framework` | `Svelte/SvelteKit/Angular/Solid/Solid.js/Qwik/Ember/Astro/Backbone/Preact` | 拒绝（先于 PWA/Vue/React 判定） | `reject_other_framework` |
| 4 | `pwa` | `PWA`、`渐进式 Web/应用`、`Service Worker`、`离线壳`、`可安装到主屏/安装到主屏/添加到主屏/添加到主屏幕/添加到桌面`、`manifest.json`；若同时明确出现 React/Vue 等前端框架 | 纯 PWA 路由到 `l2-pwa`；显式框架 + PWA 拒绝（框架 + PWA 档位尚未开放） | `route_pwa` / `reject_pwa_framework_planned` |
| 5 | `vue` | `Vue/Vue 3/Pinia/Vuetify/Element Plus`（不含 `Nuxt` / `SSR`，见 `backend`） | 路由到 `l1-vue-vite-ts` | `route_vue` |
| 6 | `unknown` + 模糊 | 仅「做个东西」「随便做点什么」「做个网站/页面/应用吧」等无具体目标的模板句 | 澄清（不接单） | `clarify_vague_request` |
| 7 | `static_html` | `纯静态/纯 HTML/HTML/CSS/JS/HTML+CSS+JS/HTMLCSSJS/Vanilla HTML/Vanilla JS/Static HTML/无框架/不用框架/不使用框架/不用任何框架/不用 npm/无需 npm/不需要 npm/零依赖`；或 `localStorage` 且无 React/Vue/Vite/TypeScript/TSX/Svelte/Nuxt/Next.js/Tailwind/npm 提示 | 路由到 `l0-static` | `route_static_html` |
| 8 | `react` | `React/ReactJS/Vite/TypeScript/TSX/JSX/Tailwind/Lucide/npm/pnpm/yarn` | 路由到 `l1-react-vite-ts` | `route_react` |
| 9 | `unknown`（可执行请求） | 未提具体技术栈（如「做一个客户预约表单」「适配 iOS 和安卓手机的响应式页面」；裸「帮我做个 App」也走此档，不判 `native_app`） | 沿用项目现有档位；新项目默认 `l1-react-vite-ts` | `route_unknown_default` |

约束：只放行 `builder_sandbox/profiles/*.json` 中 `status="implemented"` 的 profile；若目标 profile 变成 `planned`，返回拒绝 `reject_profile_planned`，文案由 `profile_planned_copy()` 按当前仍为 `implemented` 的档位动态生成，不会一边拒绝某档位一边宣称支持它，也不会误接受未来档位。紧急关停某档位需把对应 profile 的 `status` 改为 `planned` 并重启：入口立即拒绝该档位，但仓库内显式断言该 profile `status="implemented"` / 路由成功的测试会按预期变红，须在热修分支同步更新断言后再走 CI。支持时显式技术栈写入 `Ticket.mandate.profile_id`；`unknown` 默认不写，避免把 L0 项目的普通改动升级成 L1。`Decision.capability_route.profile_id` 记录入口判定时的目标档位；实际生成 draft 时若项目已有 L0 版本（`unknown` 沿用项目档位），`ensure_draft_version` 会把真实 profile 回写到 `Ticket.mandate.capability_route.profile_id`（例如 `l0-static`），便于 Eval 与实际产物对齐。路由与 starter 选择共用 `strip_negated_unsupported()` 否定剥离：`不要用 Vue` / `别用 vue` / `无需 Vue` 不会触发拒绝，也不会选中 Vue starter；`unknown` 路由下的 draft 保持默认 React（或沿用既有父版本档位）。活跃工单追问命中受支持的显式新栈时覆盖 `Ticket.mandate.profile_id` 并同步 `capability_route`，后续 `ensure_draft_version` 按新 profile 生成/校验草稿（父版本文件不属目标 profile 时改用目标 profile starter，不残留旧栈文件）；不支持的栈仍只回中文拒绝、不改工单。

## 2. 拒绝 / 替代文案清单（用户可见）

以下文案由 `app/domain/capability.py` 单一提供，中文、无原始错误码、无重复错误码；每条都说明支持边界与最近替代方案。Vue 3 请求不再拒绝，而是路由到 `l1-vue-vite-ts`（Vite 静态前端）；Nuxt/SSR（含裸 `SSR`、`服务端渲染` 及 `不要 SSR`、`do not use SSR` 等中英文否定用法）属于明确非目标：肯定请求命中 `backend` 拒绝，否定请求不误拒；`SSR` 按 ASCII 词边界匹配，普通英文词（`classroom`/`pass rate`/`class roster`/`crossroad`）不误拒。

### `reject_backend_planned`（Python / FastAPI / 服务端）

> 目前不支持独立后端服务（如 Python、FastAPI 或需要服务端运行的接口），平台暂时只能生成静态网页应用。可以先用浏览器本地存储或平台数据能力（atomsdb）保存数据；需要定时或服务端动作的能力还在准备中，也可以导出源码自行部署后端。

替代：静态页面 + 浏览器本地存储或平台数据（atomsdb）；需要定时/服务端动作的后端档位（L3/L4）开放后再用；导出源码自行部署。

### `reject_native_app`（原生 / 手机 App）

> 目前不支持打包原生手机 App（iOS/Android）。可以先做适配手机的网页应用，也可以做成可安装到主屏、支持离线的 PWA 应用，或者导出源码后自行打包。

替代：响应式手机网页应用（L0/L1）；PWA 可安装应用（L2）；导出源码自行打包。

### `reject_pwa_framework_planned`（显式框架 + PWA）

> 目前 PWA 档位只支持用纯静态 HTML/CSS/JS 制作可安装到主屏、支持离线的 PWA，暂不支持 React 或 Vue 3 等前端框架搭配 PWA（框架 + PWA 档位尚未开放）。可以改用纯静态 HTML/CSS/JS 做 PWA，或者先用 React、Vue 3 做普通网页应用。

行为：纯 PWA 请求（无冲突显式框架）路由到 `l2-pwa`（`route_pwa`）；显式 React/Vue + PWA 返回拒绝 `reject_pwa_framework_planned`；Svelte/Angular 等不支持框架即使带 PWA 也先返回 `reject_other_framework`。

### `reject_other_framework`（其他前端框架）

> 目前只支持 React、Vue 3 和纯静态 HTML/CSS/JS，暂不支持 Svelte、Angular 等其他前端框架。可以改用 React、Vue 3 或纯静态 HTML/CSS/JS 实现。

替代：React（L1）、Vue 3（L1）或纯静态 HTML/CSS/JS（L0）。

### `reject_profile_planned`（目标档位未实现）

> 这个能力档位尚未开放。目前只支持 React、Vue 3、纯静态 HTML/CSS/JS 和 PWA 可安装应用四类应用，可以改用这四类方案实现。

行为：由 `profile_planned_copy()` 按当前 `implemented` 档位动态生成；全部四档可用时即上方文案，某档位置为 `planned` 时只列出其余可用档位。替代：当前已实现的 `l0-static` / `l1-react-vite-ts` / `l1-vue-vite-ts` / `l2-pwa`。

### `clarify_vague_request`（模糊 / 空请求）

> 我还需要确认一下需求：你想做什么页面或功能？希望用 React、Vue 3 还是纯静态 HTML/CSS/JS？数据需要保存在哪里（浏览器本地或平台数据）？

行为：不创建 Issue/Ticket/Assignment/Version，不进入 Nova/Pip 修复循环；Milo 用这条中文问题向用户澄清。

## 3. 可观测字段契约（供 #167 Eval）

- **Decision.capability_route**（DB `decisions.capability_route` JSONB，可空；`GET /api/projects/{project_id}/decisions` 返回 `capability_route`，`decision.created` 事件同步携带）：

```json
{
  "action": "route | reject | clarify",
  "category": "static_html | react | vue | pwa | native_app | backend | other_framework | unknown",
  "profile_id": "l0-static | l1-react-vite-ts | l1-vue-vite-ts | l2-pwa | null",
  "reason_code": "route_static_html | route_react | route_vue | route_pwa | route_unknown_default | reject_backend_planned | reject_pwa_framework_planned | reject_native_app | reject_other_framework | reject_profile_planned | clarify_vague_request",
  "reason": "中文短说明（用于控制台/评测可读性）"
}
```

- **Ticket.mandate.capability_route**：被接受的请求在 `Ticket.mandate` 保存同一结构；显式技术栈同时写入 `Ticket.mandate.profile_id`（`l0-static`、`l1-react-vite-ts`、`l1-vue-vite-ts` 或 `l2-pwa`），驱动 draft 版本的 profile（`pipeline.profile_id`）。入口阶段 `unknown` 路由默认记 `l1-react-vite-ts`，实际 draft 落地时若沿用已有 L0 父版本，`Ticket.mandate.capability_route.profile_id` 会回写为实际 `l0-static`（`Decision` 保留入口判定结果）。活跃工单追问命中受支持的显式新栈时同上覆盖 `mandate.profile_id` 与 `capability_route`（`unknown` 不改既有 profile）；父版本与目标 profile 不一致时 `ensure_draft_version` 以目标 profile starter 作为 baseline。`GET /api/tickets/{ticket_id}` 可直接读取。
- **拒绝的 Decision.outcome**：保持现有枚举不变；能力拒绝记录为 `outcome="ignore"`、`matched_rule` 等于 `reason_code`、`reason` 为中文边界说明，`capability_route.action="reject"` 区分「能力不匹配」与普通闲聊忽略。Eval 统计误接受率时：`capability_route.action="route"` 且最终创建了 Ticket/Version 视为接受；`action="reject"`/`"clarify"` 不产生 Ticket/Version。
- **模糊/未知请求**：路由命中模糊模板时 `capability_route.action="clarify"`、`outcome="clarify"`；Milo 自己判定 `clarify` 的请求同样记录 `capability_route`（不改变既有行为）。
- **重试策略（单一来源）**：`fail_attempt` 用 `app/domain/capability.py::failure_is_retryable` 一次计算 `retryable`，同时写入 `Message.error.retryable`、`Ticket.mandate.error.retryable` 与 `system_problem.payload.retryable`。当前不可恢复码为 `dependency_not_allowed`（由沙箱/版本流水线真实产出，表示使用了档位不支持的依赖或文件）与 `source_limits_exceeded`（worker 构建前源码预检拒绝，调整文件前原样重试无意义）；`capability_not_supported` 没有产出方，已从错误码清单/文案/测试中移除（入口能力不匹配不会进入失败态，而是正常拒绝回复；未来若新增能力类失败，需同时提供产出方并加入 `NON_RETRYABLE_FAILURE_CODES`）。
  前端不维护不可重试错误码清单：`ChatPane` 的 `isMessageRetryable` 只看 `error.retryable === false`；控制台 `ticketActions` 直接读 `mandate.error.retryable`；`SystemProblemCard` 读 `payload.retryable`（见 `SystemCards.tsx`）。不可恢复失败时聊天失败条/工单按钮隐藏「重试」，改为提示修改需求或更换技术栈；后端 `POST /api/tickets/{id}/retry` 返回 409 `ticket_not_retryable`（`details.reason="error_not_retryable"`），worker `retry_card_action` 对失败工单返回 `not_retryable`。能力不匹配的入口拒绝是正常 Milo 回复（消息 `completed`、无 `error`），不出现失败红条，因此不会提供原样重试，也不会创建版本或进入 2 轮自动修复（#154 复现路径不再死循环）。

## 4. 验收样本与期望

| 样本 | `category` | 结果 | 版本 |
|---|---|---|---|
| Vue 3 可交互任务清单 | `vue` | 路由 `l1-vue-vite-ts` | 创建 L1 Vue draft（`src/App.vue`） |
| 纯 HTML 计数器 | `static_html` | 路由 `l0-static` | 创建 L0 draft |
| Python FastAPI 记账服务 | `backend` | 拒绝 + 替代文案 | 不创建 |
| Nuxt 3 官网（Vue SSR） | `backend` | 拒绝 + 替代文案 | 不创建 |
| 用 Vue 3 做 SSR 网站 / Vue SSR 应用 | `backend` | 拒绝 + 替代文案 | 不创建 |
| 用 Vue 3 做一个任务清单，不要 SSR / do not use SSR | `vue` | 路由 `l1-vue-vite-ts`（中英文否定词剥离，不误拒） | 创建 L1 Vue draft |
| 用 React 做一个 classroom 管理页面 | `react` | 路由 `l1-react-vite-ts`（`SSR` 词边界，不误拒） | 创建 L1 draft |
| 做一个项目管理看板，不要用 Vue / build a dashboard, do not use Vue | `unknown` | 默认 React，不选 Vue starter | 创建 L1 React draft |
| 手机 App 请求 | `native_app` | 拒绝 + 替代文案 | 不创建 |
| React 应用 | `react` | 路由 `l1-react-vite-ts` | 创建 L1 draft |
| 模糊请求 | `unknown` | `clarify` + 澄清问题 | 不创建 |
| 纯 PWA（可安装到主屏/离线壳） | `pwa` | 路由 `l2-pwa` | 创建 L2 PWA draft（`manifest.webmanifest`、`sw.js`） |
| React/Vue + PWA | `pwa` | 拒绝 + 替代文案（框架 + PWA 尚未开放） | 不创建 |
| Svelte/Angular + PWA | `other_framework` | 拒绝 + 替代文案（不支持框架优先） | 不创建 |

对应测试：`tests/test_cap2_entry_routing.py`（路由分类、文案、可观测字段、chat/home 与项目会话、活跃工单追问、Vue 路由成功、SSR 拒绝与否定不误拒、否定 Vue 不选 Vue starter 且 `ensure_draft_version` 的 `pipeline.profile_id` 保持 React、不建版本/不进入修复、可重试性、`Ticket.mandate.error.retryable`、`POST /api/tickets/{id}/retry` 409 与 `retry_card_action`、`_record_route_profile` 回写、活跃工单追问切换 profile/跨 profile baseline 替换、不支持栈不改工单）与 `tests/test_cap_vue_profile.py`（Vue profile/starter/Pip/提示词、否定 Vue 不选 Vue starter）以及 `frontend/src/test/chat.test.tsx` / `frontend/src/test/console-eval-helpers.test.ts`（能力不匹配失败不显示重试、错误码只显示一次、工单重试读 `mandate.error.retryable`）。

## 5. 能力路由 Eval（CAP-9 / #167）

- 套件：`capability-routing`（`app/eval/datasets/capability-routing.json`），mock 可运行：`uv run python -m app.eval --suites capability-routing --mock`；基线记录见 [`../eval-report.md`](../eval-report.md) §9。
- 输出字段对齐 CAP-2 `route_request_capability` 的 `action` / `category` / `profile_id` / `reason_code` / `reason`（`cases[].route` 可观测）；报告区分 `supported` / `refused` / `clarified` 三类结果；门禁为 `correct_routing_rate`、`misaccept_rate`（必须为 0）、`refusal_clarity`、`retry_loop_rate`。
- 2027-01-02 CAP-6 合入后：`cr08` 更新为 `supported / pwa / l2-pwa / route_pwa`（支持样本 7、拒绝 3、澄清 1、结构性 QA 1）；`correct_routing_rate=6/7≈0.857143`，门禁保持 pass。仍有两项未关闭 QA 发现：React+纯静态被归类为 `static_html`（`cr11`）；确定性路由位于 `_call_milo` 之后（`cr12`）。修复后对应用例应转 pass，并收紧 `correct_routing_rate` 阈值至 1.0。
- **新增 profile 时必须补样本**：在 `app/eval/datasets/capability-routing.json` 增加支持样本（期望 profile/原因码）及必要拒绝/澄清样本，重跑套件并更新基线。
