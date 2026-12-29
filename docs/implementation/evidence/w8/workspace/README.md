# W8-A workspace evidence (1440×900)

Stack: `frontend/mock/server.mjs` (`MOCK_SEED_DEMO=1`, port 8797) + Vite dev (`127.0.0.1:5180`, proxy → 8797), Playwright Chromium headless, viewport 1440×900, deviceScaleFactor 1. No real LLM calls.

## Screenshots

| File | What it proves |
| --- | --- |
| `01-home-1440.png` | Home input card 760px / radius 22px; title 36px/800/1.18/-0.028em; greeter row only「由 Milo 接待」with Milo avatar (19px), no project name text; disabled send button stays solid (`opacity: 1`). |
| `02-right-collapsed-1440.png` | Right pane collapsed: chat column fills 1208px, timeline/composer inner width 1134/1164px (no 640px cap); expand icon is 28×28 with transparent bg, 0 border, no shadow. |
| `03-preview-1440.png` | Preview card: single 16px rounded window (`#EDE4DA`, shadow 0 10px 28px rgba(104,62,38,.06)); 34px chrome with dots/URL/LIVE/open/refresh; iframe gaps all 0px (fills 509×714 body); short version label `V2 · 已验证`; device toggle/page/size + small publish button kept; verified version auto-loads preview. |
| `04-overview-git-1440.png` | Overview Git tree: three 30px rows, 34×26 lane SVG, side branch accent lane + fork curve, HEAD accent ring/solid + `HEAD` badge `#FBEDE1/#B04619`, current message bold, right-side time, dashed legend `● main · ● feat/booking-form`; project description clamped to 2 lines so recent activity is visible in the 900px viewport. |
| `05-canvas-1440.png` | Canvas after emulating the live backend overlap bug (all versions/preview/cards PATCHed onto shared anchors): 12 nodes (4 bot / 2 version / 1 preview / 4 card / 1 asset), all 12 visible, 0 pairwise overlaps, initial fitView at 62%. |
| `06-team-config-1440.png` | 团队「配置」opens an in-page dialog (no `/agents` navigation): 4 agent checkboxes, Milo checked + disabled (固定), save keeps working via `PUT /api/conversations/{id}/team`. |

`metrics.json` contains the measured DOM numbers and console/page errors (`errors: []`).

## Notes / limits

- The mock seed produces V1/V2 on `main`; for the Git-tree screenshot the `/overview` response was intercepted to add a branchy V3/V2 (`feat/booking-form`) + V1 (`main`) tree, so the side lane and fork curve are visibly exercised. All other responses are the real mock server.
- Canvas overlap: mock `ensureCanvas` spaces auto nodes; the script PATCHed all version/preview/card canvas nodes back to the shared backend anchors (`version 60,80`, `preview 300,80`, `card 60,260`) to reproduce the P1 finding before capturing the fixed frontend layout.
- Preview page inside the iframe is the mock `/preview/pv-demo0002d4e5f/` stand-in; its own page background below the short mock content is part of the app page, not a preview-window gap (measured iframe gaps = 0 on all four sides).
- Team dialog save is covered by `frontend/src/test/overview.test.tsx` (PUT body + overview refetch); the screenshot covers the open/disabled-Milo state.

## Checks run (after last edit)

- `cd frontend && pnpm typecheck` — ok
- `cd frontend && pnpm test` — 40 files / 301 tests passed
- `cd frontend && pnpm build` — ok
