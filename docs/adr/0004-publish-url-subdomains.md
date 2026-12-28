# ADR-0004: 已发布应用使用单级短子域，不使用主域 path

## Status

Accepted — 2026-12-27

## Context

用户发布自己生成的应用时需要一个可分享的入口。可选方案：

1. 主域 path：`https://super-atoms.example.com/s/<slug>`；
2. 子域：`https://<slug>.example.com`。

约束与事实：

- 工作台使用 `super-atoms.example.com`，带 owner token / 认证 Cookie；用户匿名且无需注册。
- 生成应用是用户可控制的 HTML/JS，可能包含意外或恶意脚本；`window.atomsdb` 依赖 localStorage 中的匿名 `client_id`；画布 iframe 需要能运行脚本并保持可用存储。
- 已具备通配 DNS 与通配证书 `*.example.com`。**通配只覆盖一级子域**：`<slug>.example.com`、`pv-<id>.example.com` 可用；`<slug>.pub.example.com`、`<ver>.preview.example.com` 等两级子域不被覆盖。
- 曾考虑主域 path 以减少 DNS/证书依赖；实测通配证书已就绪，该理由不再存在。

## Decision

- 工作台 / API：`https://super-atoms.example.com`（host-only token/Cookie；仅此域）。
- 已发布应用：`https://<slug>.example.com`（用户可读短链；全局唯一）。
- 预览：`https://pv-<shortid>.example.com`（每版本随机 8 位不可枚举 id；独立命名空间；与发布数据隔离）。
- **不用**主域 path `/s/<slug>`（仅作为子域 TLS/Ingress 不通时的回退，并如实写明安全降级）。
- slug 规则：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 个小写字母/数字/连字符）；保留词 `www, app, api, admin, super-atoms, auth, docs, help, status, assets, static, cdn, mail, preview, pv`；`pv-` 前缀保留给预览；全局唯一；修改 slug 后旧链 404（文档写明）。
- Host 路由：主服务按 `Host` 分流：dashboard → 工作台/API/SSE；`pv-*` → 该版本 dist + 预览命名空间；`<slug>` → 已发布 dist + 同源 `/api/apps/:slug/state`。
- 隔离：应用子域不携带 owner Cookie；响应带 CSP；`window.atomsdb` 走自身 origin 的 `/api/apps/:namespace/state`（预览用 `pv-*`，发布用 `<slug>`）；iframe 中的 `allow-same-origin` 只同到自己的应用 origin。
- 公开演示边界（负责人 2026-12-27）：**连接器/Composio、定时器与 owner 设置只对 owner 生效；已发布应用/匿名访客不能使用**；匿名访客只能创建、预览和发布自己的项目。
- T0 验证：用 `hello.example.com`、`pv-test.example.com` 实测 HTTPS/TLS/Ingress 与 Host 路由。

## Consequences

**更容易**

- 生成应用的脚本运行在独立 origin：读不到工作台 localStorage/Cookie（owner token），也没有共享 Cookie 的问题。
- `atomsdb` 的 `client_id` 可以放在 localStorage；应用同源调用自己的 `/api/apps/.../state`，无需跨域 CORS 与 credentials 复杂配置。
- 发布链接更短、更像产品（例：`todo.example.com`）；与 Atoms 的发布域形态一致。
- 预览/发布共用同一套 Host 路由与静态产物服务，不需要额外的路径前缀与代理重写。

**更难 / 需承担**

- 依赖通配证书与泛解析 DNS（已具备）；每个子域首访的 TLS 握手和证书覆盖要由 T0 验证。
- 需要维护全局 slug 唯一性、保留词与改名 404 行为；旧链接不会自动重定向。
- 主服务要按 Host 分支而不是只按 path 路由，部署/本地开发的 Host 模拟（hosts 或子域解析）需要配置。
- 回退到主域 path 时存在安全降级（与工作台同源、iframe 不能带 `allow-same-origin`、atomsdb localStorage 受限），必须在文档与演示中写明。

**参考**：`docs/proposal.md` 6.9；Item #113 记录负责人对「短子域」的确认。

## 实现状态补充（2026-12-28 W7 核对）

- Host 路由已实现（`app/domain/host.py`、`app/api/app_host.py`）：`<slug>` 服务已发布版本 dist + `/api/apps/<slug>/state` + `/sdk.js`；`pv-<preview_slug>` 仅对 `status=verified` 且 `preview_enabled=true` 的版本生效；工作台域 `/api/apps/*` 返回 404 `namespace_host_mismatch`，应用域访问 owner API 返回 401。
- 预览 slug 实际为 **16 位 hex 字符**（`secrets.token_hex(8)`，≥16 字符；非早期设想的 8 位），随机且全局唯一；支持 `POST .../preview-link` 轮换与 `DELETE` 关闭。
- slug 规则实现为 `^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 字符）、保留词 + `pv-` 前缀禁止、全局唯一；**首次发布（`published_at` 非空）后 P0 锁定 slug**（`slug_locked`），需先 unpublish 才能改（与上文“修改 slug 后旧链 404”不同）。
- 应用 Host 响应带 CSP（`frame-ancestors` 允许工作台 origin）、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`；`index.html` 为 `no-store`，带哈希静态资源长缓存。

