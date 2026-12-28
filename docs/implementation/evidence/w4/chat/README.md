# W4-3 · Chat & visual alignment evidence

- Branch: `w4-3-chat`, base `main` (merged through `d16c41f` = W4-1 `overview.run_steps` + 32k limit + W4-2 shell/layout).
- Scope: `frontend/` chat timeline, activity card, hidden admission cards, prototype avatars, overview team card, composer cleanup, mock server `run_steps`, tests and this evidence.
- Environment: local Vite dev server on `http://localhost:5174`, proxied to `frontend/mock/server.mjs` (`MOCK_SEED_DEMO=1 MOCK_PORT=18373`). This is a **mock stand-in** (simulated pipeline SSE `run.step`/`bot.status`, no real LLM/backend). Chromium driven by external Playwright at 1440×900; all pages are real rendered UI.
- Machine-readable checks: `checks.json` (includes `consoleErrors: []`).

| Screenshot | What it shows |
|---|---|
| `01-activity-working.png` | After sending a prompt in `主聊天`: prototype-style activity card (`Nova 正在工作 · 已处理 2 步`, `执行中`, indeterminate progress bar), numbered humanized steps (`读取需求与基线版本`, `写入页面与预约表单` + `文件 src/App.tsx · src/components/BookingForm.tsx`), no raw JSON/tool output. Composer footer has no top divider, only `继续和 Milo 说…` + `STOP`; `queue-hint`/queue count/char counter absent (`maxLength=32000`). |
| `02-activity-completed.png` | After mock SSE finishes the 3 Nova steps: `Nova 已完成 · 已处理 3 步`, status `已完成`, progress bar full/complete, all three steps humanized (incl. `构建产物并自检` + `命令 vite build …`). |
| `03-hidden-decision-card.png` | Milo reply is visible after a normal prompt, while the routine `decision` admission card created by the mock pipeline stays hidden (`card-decision` count 0, no `准入决策` copy in chat pane). |
| `04-overview-team-avatars.png` | Overview tab team card: `团队 / 本会话可调度`, `配置` link to `/agents`, four prototype bare glyphs (cat/rocket/shield/magnifier exact fills `#f8a01c/#1f7cf2/#1fbf68/#8b5cf6`) with prototype roles, flags `当前对话` (Milo) / `按需调度` (others). No Needs-you section, badges or counts. |
| `05-agents-avatars.png` | Agents page list with the same prototype glyphs and role labels (`管家 · 接待、调度、汇总`, `编码 · 页面与文件`, `质检 · 验收与部署`, `调研 · 资料与参考`). |
| `06-clean-composer.png` | New empty conversation: clean composer without top divider/queue text/char counter and updated empty copy describing Milo replies + live execution progress. |

## Differences vs `prototype/screenshots/`

- `apricot-paper-workbench.png` / `apricot-paper-chat-rail.png`: prototype shows a fabricated progress percentage (`62%`) and a visible `Nova 工作中 · 消息会排队` composer hint. W4-3 intentionally uses an indeterminate bar while working and a full bar on finish (no invented percentages), and removes all visible queue/char hints per owner UI review.
- Prototype agent avatars are now matched exactly (paths, eye ellipses and fills copied from `prototype/direction-g.html` `av-cat|av-rocket|av-shield|av-magnifier`); subtle CSS state motion is disabled under `prefers-reduced-motion`.
- `apricot-paper-agents.png`: prototype agents page is a 2×2 card grid with descriptions/skills; the existing `AgentsPage` list/detail architecture was kept (only avatars and roles aligned here).
- Needs-you remains only in the conversation tab `?` badge and `/console`; it is removed from the overview sidebar as requested.
- The mock server is a stand-in; browser evidence verifies UI behavior and the merged W4-1 `GET /api/projects/{pid}/overview?conversation_id=...` `run_steps` shape is covered by Vitest hydration/merge tests and against the real backend endpoint in `app/api/projects.py`.
- Activity-card done/collapsed and placeholder states not all captured as separate images are covered in `frontend/src/test/chat.test.tsx` and `run-activity.test.ts`.
