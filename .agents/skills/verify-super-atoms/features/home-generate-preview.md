# Home generate → build → preview

A first-time visitor enters a product request on the dashboard home, Milo accepts it into a Ticket decision, Nova builds the multi-file app in the sandbox, Pip verifies it, and the user sees streaming steps/cards and an app preview iframe in the project workspace.

## Sub-features

- `home-open` loads `/` after anonymous owner bootstrap with default project and suggestion chips.
- `home-prompt` submits a prompt from the home textarea (Enter, Shift+Enter newline, suggestion chip fill, send button).
- `milo-decision` shows the Milo decision card and Ticket activity in the conversation (SSE `decision.created`, `card.created`, `run.step`).
- `nova-build-pip-eval` streams Nova/Pip steps and produces an `eval_report` card plus a verified version `preview` card.
- `preview-iframe` opens the version in the workspace Preview tab and loads the sandboxed `pv-*` iframe.

## How to get to it (user POV)

- Open the dashboard at `http://localhost:<WEB_PORT>/` (fresh profile bootstraps the anonymous owner).
- Type a request in the home prompt and press Enter or click the send button.
- Click a suggestion chip to fill the prompt.
- After redirect to `/projects/<project_id>?conversation=<conversation_id>`, watch Milo/Nova/Pip cards and steps in the chat, then click `预览` on the version card or the `预览` workspace tab.

## Driving it with verify-super-atoms

Preconditions:

- `doctor.sh --run-id <id>` exits 0.
- A real LLM Provider is configured, or a loopback OpenAI-compatible stand-in is set through the real `SYSTEM_LLM_*` env boundary (`SYSTEM_LLM_BASE_URL`, non-placeholder `SYSTEM_LLM_API_KEY`). The default `local-verify-placeholder-not-a-real-key` will NOT generate.
- `builder_sandbox/.cache/npm-cache` is warmed (`cd builder_sandbox && npm run warm-cache`, network) and `/healthz` reports `chromium:"ok"`.
- Worker is running (`python -m app.worker`).

- **Open home.** Go to `/`. Run `scripts/drive.sh` (Playwright) or open `http://localhost:<WEB_PORT>/`. `[data-testid="home-page"]` appears with heading `不与 Bug 鏖战，只与创意同行`, `[data-testid="home-suggestions"]`, and the default project name in `由 Milo 接待 · 默认项目：…`.
- **Submit prompt.** Fill `#home-prompt` (`aria-label="描述你想做的产品"`) with e.g. `做一个山野咖啡预约页，数据刷新后还在`, then click `aria-label="发送需求"` (or press Enter; Shift+Enter inserts newline). Expect navigation to `/projects/<project_id>?conversation=<conversation_id>` and `[data-testid="workspace-page"]`.
- **Observe decision and steps.** Wait for `[data-testid="card-decision"]` (`[data-testid="decision-outcome"]`), `[data-testid="run-steps"]` rows (`[data-testid="run-step"]` with `data-step-status`), and bot roster updates in `[data-testid="bot-milo"]` / `[data-testid="bot-nova"]` / `[data-testid="bot-pip"]` (`aria-label="<Name> 状态：<label>"`). Wait on card/step elements, not fixed sleeps.
- **Observe eval/version cards.** Wait for `[data-testid="card-eval_report"]` (`[data-testid="eval-verdict"]`, `[data-testid="eval-check"]`) and `[data-testid="card-preview"]` (`[data-testid="preview-eval-score"]`, buttons `预览` / `设为当前` / `发布` / `查看 eval_report`).
- **Open preview.** Click `预览` on the version card (`openPreview(versionId)`) or the workspace `role=tab name=预览`. Wait `[data-testid="preview-tab"]`; the version selector `[data-testid="version-selector"]` should list `V<n> · 已验证`; generate/refresh the preview link and wait for `[data-testid="preview-iframe"]` (title `应用预览`, cross-origin sandbox `allow-scripts allow-forms allow-same-origin`). Inside the frame wait for the app's heading/root content via `frameLocator('[data-testid="preview-iframe"]')`.
- **Verify side effects.** Query the DB:
  `psql -h 127.0.0.1 -p $PG_PORT -U postgres -d $PG_DB -X -A -F '|' -c "SELECT number,status,branch,summary FROM versions WHERE project_id='<pid>' ORDER BY number;"` and `SELECT type,seq FROM project_events WHERE project_id='<pid>' ORDER BY seq;`.
- **Evidence.** Capture home before/after submit, workspace streaming steps/cards, eval report card, preview iframe screenshot, `result.json`-style notes, server/worker log excerpts and the DB queries above.

## Gotchas

- **Needs an LLM Provider.** `home-generate-preview` cannot be proven with the placeholder key and must not consume a paid API key without approval. A loopback mock LLM through `SYSTEM_LLM_BASE_URL` is acceptable only if it goes through the real Provider boundary and is labeled; otherwise report the journey blocked.
- **Sandbox cache.** Missing `builder_sandbox/.cache/npm-cache` makes the sandbox return `build_failed` during offline `npm install`; run `npm run warm-cache` first.
- **S1 product bug blocks preview list.** `GET /api/projects/{id}/versions` returns 404 on merged S1; `PreviewTab` renders `版本列表加载失败 / Not Found`, so the iframe step fails even if generation produced a version. Record the failure; do not bypass with direct API calls. See `docs/implementation/evidence/s1/verify-skill/product-bug-missing-versions-api.md`.
- Preview URL is `https://pv-<hex>.alfred-develop.online`; locally only reachable through the labeled Host/route transport mapping (or `curl -H 'Host: …'`).
- The UI ignores IME composition Enter and disables send on empty/trimmed input; ensure the prompt is non-empty and wait for navigation.
- SSE snapshots and events both update cards; wait on visible card/step elements and do not assert transient step ordering across agents.
- Seed (`scripts/seed_precondition.py`) is NOT a substitute for this journey: it does not exercise home submit, Milo, Nova, Pip or the sandbox.
