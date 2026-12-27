# ADR-0004: 已发布应用使用单级短子域，不使用主域 path

## Status

Accepted — 2026-12-27

## Context

用户发布自己生成的应用时需要一个可分享的入口。可选方案：

1. 主域 path：`https://super-atoms.alfred-develop.online/s/<slug>`；
2. 子域：`https://<slug>.alfred-develop.online`。

约束与事实：

- 工作台使用 `super-atoms.alfred-develop.online`，带 owner token / 认证 Cookie；用户匿名且无需注册。
- 生成应用是用户可控制的 HTML/JS，可能包含意外或恶意脚本；`window.atomsdb` 依赖 localStorage 中的匿名 `client_id`；画布 iframe 需要能运行脚本并保持可用存储。
- 已具备通配 DNS 与通配证书 `*.alfred-develop.online`。**通配只覆盖一级子域**：`<slug>.alfred-develop.online`、`pv-<id>.alfred-develop.online` 可用；`<slug>.pub.alfred-develop.online`、`<ver>.preview.alfred-develop.online` 等两级子域不被覆盖。
- 曾考虑主域 path 以减少 DNS/证书依赖；实测通配证书已就绪，该理由不再存在。

## Decision

- 工作台 / API：`https://super-atoms.alfred-develop.online`（host-only token/Cookie；仅此域）。
- 已发布应用：`https://<slug>.alfred-develop.online`（用户可读短链；全局唯一）。
- 预览：`https://pv-<shortid>.alfred-develop.online`（每版本随机 8 位不可枚举 id；独立命名空间；与发布数据隔离）。
- **不用**主域 path `/s/<slug>`（仅作为子域 TLS/Ingress 不通时的回退，并如实写明安全降级）。
- slug 规则：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 个小写字母/数字/连字符）；保留词 `www, app, api, admin, super-atoms, auth, docs, help, status, assets, static, cdn, mail, preview, pv`；`pv-` 前缀保留给预览；全局唯一；修改 slug 后旧链 404（文档写明）。
- Host 路由：主服务按 `Host` 分流：dashboard → 工作台/API/SSE；`pv-*` → 该版本 dist + 预览命名空间；`<slug>` → 已发布 dist + 同源 `/api/apps/:slug/state`。
- 隔离：应用子域不携带 owner Cookie；响应带 CSP；`window.atomsdb` 走自身 origin 的 `/api/apps/:namespace/state`（预览用 `pv-*`，发布用 `<slug>`）；iframe 中的 `allow-same-origin` 只同到自己的应用 origin。
- 公开演示边界（负责人 2026-12-27）：**连接器/Composio、定时器与 owner 设置只对 owner 生效；已发布应用/匿名访客不能使用**；匿名访客只能创建、预览和发布自己的项目。
- T0 验证：用 `hello.alfred-develop.online`、`pv-test.alfred-develop.online` 实测 HTTPS/TLS/Ingress 与 Host 路由。

## Consequences

**更容易**

- 生成应用的脚本运行在独立 origin：读不到工作台 localStorage/Cookie（owner token），也没有共享 Cookie 的问题。
- `atomsdb` 的 `client_id` 可以放在 localStorage；应用同源调用自己的 `/api/apps/.../state`，无需跨域 CORS 与 credentials 复杂配置。
- 发布链接更短、更像产品（例：`todo.alfred-develop.online`）；与 Atoms 的发布域形态一致。
- 预览/发布共用同一套 Host 路由与静态产物服务，不需要额外的路径前缀与代理重写。

**更难 / 需承担**

- 依赖通配证书与泛解析 DNS（已具备）；每个子域首访的 TLS 握手和证书覆盖要由 T0 验证。
- 需要维护全局 slug 唯一性、保留词与改名 404 行为；旧链接不会自动重定向。
- 主服务要按 Host 分支而不是只按 path 路由，部署/本地开发的 Host 模拟（hosts 或子域解析）需要配置。
- 回退到主域 path 时存在安全降级（与工作台同源、iframe 不能带 `allow-same-origin`、atomsdb localStorage 受限），必须在文档与演示中写明。

**参考**：`docs/proposal.md` 6.9；Item #113 记录负责人对「短子域」的确认。
