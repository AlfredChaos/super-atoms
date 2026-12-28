# W6-1a design tokens & brand-mark evidence (2026-12-28)

Branch `w6-1a-tokens-brand`. Chromium 158.0.8127.88 headless at 1440×900 against the built app (`pnpm build` + `vite preview`) with `frontend/mock/server.mjs` (`MOCK_SEED_DEMO=1`, seeded demo project `p_demo`) as the API stand-in. `before-*` screenshots are the existing `main` build (`frontend/dist` in the main checkout) served with the same mock; `after-*` are this branch's build. This is mock-stack evidence, not the real backend.

## Screenshots

| Route | Before | After | Prototype anchor |
|---|---|---|---|
| `/` | `before-home.png` | `after-home.png` | `prototype/screenshots/apricot-paper-home.png` |
| `/projects` | `before-projects.png` | `after-projects.png` | `prototype/screenshots/apricot-paper-projects.png` |
| `/projects/p_demo` | `before-project.png` | `after-project.png` | `prototype/screenshots/apricot-paper-workbench.png` |

What changed visually: global font stack Figtree + IBM Plex Mono (Geist removed), porcelain background `#FDFBF8` with warm-paper sidebar `#FAF6F1`, 232px sidebar with brand row (new atomic-orbit brand-mark), 34px/12px nav items, active `#EEE9E3` + semibold, `#E8DFD4` sidebar rule, `#2A2320` pill primary buttons, 21px prototype pills/badges, `#2A2320`/`#5D534D`/`#70665D` text hierarchy, and `#B04619` focus rings. Container radii follow the prototype scale (`--radius-sm/md/lg` = 12/16/20px).

## Token comparison

Source of truth: `prototype/direction-g.html` inlined `shared/base.css` + `shared/themes/g.css` (the built prototype replaces the `prototype/super-atoms-v03/` source tree mentioned in `CONCEPT.md`).

| Token | Before | After | Prototype |
|---|---|---|---|
| `--bg` / background | `#faf6f1` | `#FDFBF8` | `#FDFBF8` |
| `--panel` / card | `#ffffff` | `#FFFFFF` | `#FFFFFF` |
| `--panel2` / muted surface | `#f2ece5` | `#F8F3ED` | `#F8F3ED` |
| `--line` / border | `#e3dad0` | `#EDE5DC` | `#EDE5DC` |
| `--ink` / foreground | `#2a2320` | `#2A2320` | `#2A2320` |
| `--body` | `#5d534d` | `#5D534D` | `#5D534D` |
| `--muted` | `#f2ece5` (surface) | `#70665D` (text) | `#70665D` |
| `--accent` | `#eee9e3` | `#B04619` | `#B04619` |
| `--ok` / `--ok-soft` | `#2a6e52` / `#e7f3ec` | `#2A6E52` / `#E7F3EC` | `#2A6E52` / `#E7F3EC` |
| `--warn` / `--warn-soft` | `#855800` / `#fbf1dd` | `#855800` / `#FBF1DD` | `#855800` / `#FBF1DD` |
| `--sidebar-bg` | `#faf6f1` | `#FAF6F1` | `#FAF6F1` |
| `--sidebar-line` | `#e3dad0` | `#EDE4DA` | `#EDE4DA` |
| sidebar rule | `border-border` | `#E8DFD4` | `#E8DFD4` |
| `--selected-bg` | `#eee9e3` | `#EEE9E3` | `#EEE9E3` |
| `--card-border` | `#e3dad0` | `#EDE4DA` | `#EDE4DA` |
| `--card-shadow` | none | `0 10px 28px rgba(104,62,38,.07)` | `0 10px 28px rgba(104,62,38,.07)` |
| `--bubble-user-bg` | — | `#F8ECE2` | `#F8ECE2` |
| `--btn-primary` | `#B04619` | `#2A2320` | `#2A2320` |
| `--radius-lg` | 12px (`--radius`) | `20px` | `20px` |
| `--radius-md` | 9.6px | `16px` | `16px` |
| `--radius-sm` | 7.2px | `12px` | `12px` |
| `--pill` / `--btn-radius` | — | `999px` | `999px` |
| `--font-sans` | `'Geist Variable', sans-serif` | `"Figtree Variable","Noto Sans SC","PingFang SC",system-ui,sans-serif` | `"Figtree","Noto Sans SC",…` |
| `--font-display` | — | `"Figtree Variable","Noto Sans SC",sans-serif` | `"Figtree","Noto Sans SC",sans-serif` |
| `--font-mono` | Tailwind default | `"IBM Plex Mono",ui-monospace,…` | `"IBM Plex Mono",ui-monospace,monospace` |
| body | 16px / 24px Geist | 13px / 19.5px Figtree | 13px / 1.5 |
| focus ring | `--ring:#b04619` | `2px solid var(--accent)` | `2px solid var(--accent)` |
| favicon / sidebar brand | Anthropic-style 8-spoke sparkle | atomic flower: 3 ellipses + centre dot, `#B04619`, viewBox 24 | same brand-mark (`direction-g.html`) |

The shadcn semantic aliases now derive from the prototype tokens; two names that collide with shadcn expectations are isolated: Tailwind `bg-accent` maps to `--selected-bg` (hover/selected surface) and `bg-muted` maps to `--panel2`, while `--accent` and `--muted` keep the prototype values.

## Checks observed in the browser run

From `checks.json` (same run as the screenshots):

- Console errors / page errors: `[]` on `/`, `/projects`, `/projects/p_demo` for both before and after.
- Horizontal overflow: `document.documentElement.scrollWidth === innerWidth === 1440` on all six captures.
- Loaded font faces after: `Figtree Variable`, `IBM Plex Mono`; before: `Geist Variable`.
- Body computed: `13px` / `19.5px`; after font-family matches the Figtree stack.
- Sidebar: `width 232px`, `padding 14px 12px 12px`, `background rgb(250,246,241)`, `border-right 1px solid rgb(237,228,218)`.
- Nav item: `34px` high, `12px` radius, `13px` semibold when active.
- Primary `Button` default size: `32px` high, full-pill radius, `13px`, background `rgb(42,35,32)` / ink `rgb(255,248,242)`.
- Badge/pill: `21px` high, pill radius, `10.5px`, background `rgb(245,239,232)` / text `rgb(93,83,77)`.
- Sidebar brand SVG: `viewBox="0 0 24 24"`, 3 ellipses; favicon link `/favicon.svg`.
- Served `/favicon.svg` matches `frontend/public/favicon.svg` (three `#B04619` ellipses + dot, no `<path>`).

## Notes / deviations

- `ProjectsPage` renders its “新建项目” button with `size="sm"` (28px / 12px, matching prototype `.btn.sm` 27px / 11.5px); default `Button` is 32px / 13px. `ProjectsPage` is owned by another worker and was not edited.
- `Noto Sans SC` is kept in the stack as the CJK fallback but is not bundled by `@fontsource`; it resolves from the local system when available. Figtree and IBM Plex Mono are bundled and loaded.
- Mock seed data names the demo project “未命名项目”; the prototype screenshots show the demo fixture “山野咖啡 · 品牌官网”. This is fixture data, not a styling difference.
- `--radius-sm/md/lg` remap to 12/16/20px, so shared shadcn radii on small controls grow; pill buttons use `rounded-full` explicitly and become pill regardless.
