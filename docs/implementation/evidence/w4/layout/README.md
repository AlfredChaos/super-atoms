# W4-2 layout & settings evidence (2026-12-28)

Branch `w4-2-layout`, 1440×900 Chromium headless screenshots against the built app (`pnpm build` + `vite preview` on `:4173`) with `frontend/mock/server.mjs` (`MOCK_SEED_DEMO=1`, `:8787`) as the API stand-in. Demo data was seeded through the mock API: project renamed to “山野咖啡 · 品牌官网” with three conversations, plus “春山烘焙 · 新品页” and “周末市集 · 报名页” each with one conversation. This is mock-stack evidence, not the real backend.

Run used:

```bash
cd frontend && pnpm build
MOCK_SEED_DEMO=1 node mock/server.mjs &
VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm preview --port 4173 --host 127.0.0.1 &
```

## Screenshots

| File | State | Compare with prototype |
|---|---|---|
| `01-workspace-expanded.png` | `/projects/p_demo`; 232px warm-paper sidebar with project tree expanded (`3 个对话`), chat pane, 540px right pane with four tabs | `prototype/screenshots/apricot-paper-workbench.png` |
| `02-right-pane-collapsed.png` | Right pane collapsed fully; chat expands; Orca-style `展开侧栏` control at top-right of the workspace | `prototype/screenshots/apricot-paper-workbench-collapsed.png` |
| `03-left-sidebar-collapsed.png` | Left sidebar collapsed to a 64px icon rail (logo/expand, nav icons, project initials, settings gear); right pane open | Prototype has no left-collapsed screenshot; matches the same `<` control in the workbench brand row |
| `04-project-expanded.png` | `/projects`; project group expanded showing conversation rows and per-project `新建会话` `+` | `prototype/screenshots/apricot-paper-projects.png` (project tree pattern) and the sidebar project groups in `apricot-paper-workbench.png` |
| `05-settings-console.png` | `/settings` default 控制台 tab, single settings shell with `控制台 / 评测 / 连接器` tabs | New settings hub; uses the same Apricot Paper page/card chrome |
| `06-settings-eval.png` | `/settings/eval` | Same shell, Eval content embedded without duplicate H1/scrollbar |
| `07-settings-connectors.png` | `/settings/connectors` | Same shell, Connectors content embedded |

## Checks observed in the browser run

- Workspace header text was only the four tabs (`概要 预览 画布 文件`) — no `实时` badge while SSE is healthy.
- `layout overflow`: `scrollWidth === innerWidth === 1440` (no document-level horizontal overflow).
- Console errors / page errors: none on the captured routes.
- Legacy `/console` redirected to `/settings/console`.
- Persistence keys present after interaction: `sa.layout.sidebarCollapsed`, `sa.layout.sidebarWidth`, `sa.layout.rightPaneState`, `sa.layout.rightPaneWidth`.
- Drag resize was smoke-tested separately in Chromium: sidebar `232px → 272px` (stored `272`), right pane `540px → 600px` (stored `600`), keyboard ArrowRight on the separator `288px`.

## Deviations / notes

- Left collapsed mode is an icon rail rather than the prototype’s (non-existent) collapsed state; it keeps all nav/project/settings links keyboard- and screen-reader-accessible.
- Owner identity remains “匿名 Owner” (no user profile in the frozen API); the subline follows the prototype’s mono `OWNER · N 个项目` format.
- Settings hub and legacy redirects are additions requested by the task; sub-pages keep their existing internals with an `embedded` mode that removes their outer scroll container and H1.
