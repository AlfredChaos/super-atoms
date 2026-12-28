# Iterate versions

Within one project conversation a user sends follow-up changes, sees new versions and cards, selects among versions in the Preview tab, can set a verified version as the conversation baseline, and (per docs/api/05) should be able to restore a historical version as a new version without publishing it.

## Sub-features

- `iterate-chat` sends a follow-up message in the same conversation; while a run is active it queues (`[data-testid="queue-order"]`), otherwise it starts a new turn.
- `version-history` lists versions in the Preview tab selector (`[data-testid="version-selector"]`, newest first, `V<n> · status · branch · summary`).
- `set-current` uses the version card's `设为当前` button to PATCH the conversation's `current_version_id` to a verified version.
- `restore-version` (docs/api/05 §3) restores a historical verified version as a new version; declared S1-09 backend, **no S1-07 frontend control** yet.
- `preview-link-lifecycle` generates/refreshes/closes preview links; rotation has no UI control in S1.

## How to get to it (user POV)

- In `/projects/<project_id>`, type into the chat composer (`#chat-composer`, label `继续和 Milo 说`) and press Enter / click `aria-label="发送消息"`.
- Switch the right pane to `role=tab name=预览` and choose a version in `aria-label="选择版本"`.
- Use `设为当前` on a version card (`[data-testid="card-preview"]`) or inspect version summaries in the Preview tab.
- Version restore has no user entry point in S1 (no button); the backend restore API exists since S1-09 (`POST /api/projects/{id}/versions/{vid}/restore`).

## Driving it with verify-super-atoms

Preconditions:

- `doctor.sh --run-id <id>` exits 0.
- At least one verified version exists (real pipeline or labeled precondition seed `scripts/seed_precondition.py --project-id <pid> --number 1`).
- For creating V2 through chat: a working real/stand-in LLM Provider + warmed sandbox cache, same as `home-generate-preview`.
- For the version selector: `GET /api/projects/{id}/versions` must exist (added in S1-09; pre-S1-09 returned 404 — see Gotchas).

- **Send follow-up.** In the workspace chat fill `#chat-composer` with `把主色改成陶土橙，预约按钮文案改成「预约到店」` and click `aria-label="发送消息"`. Expect `[data-testid="message-<id>"]` with status `排队中`/`处理中` (`[data-testid="message-status"]`), and if a run was active `[data-testid="queue-order"]` shows `队列 #<n>`. When the turn completes, a new `[data-testid="card-preview"]` for `V2` appears.
- **Inspect version list.** Open `role=tab name=预览`, wait for `[data-testid="preview-tab"]` and `[data-testid="version-selector"]`; options should include V2 and V1 with `已验证` badges. Switching the select updates `[data-testid="version-status-badge"]` and the preview stage.
- **Set current.** On a verified version card click `设为当前`. Expect status `已设为当前版本`; verify `PATCH /api/conversations/{cid}` updated `current_version_id` (read via `GET /api/conversations/{cid}` or DB `SELECT current_version_id FROM conversations WHERE id='<cid>'`). If the conversation has an active Ticket, the button is disabled/returns 409 `conversation_busy`.
- **Restore attempt.** There is still no UI restore control in S1-07. Verify backend restore with curl as an auxiliary check: `POST /api/projects/<pid>/versions/<vid>/restore` with `{"conversation_id":"<cid>"}` → expect 201 new VersionDetail (current `main` S1-09 `b588728`; pre-S1-09 was 404). Do not present the curl check as a UI journey or fake restore via DB writes.
- **Preview link lifecycle.** Use `[data-testid="generate-preview-link"]` on a verified version without a link; `[data-testid="refresh-preview"]` re-calls preview-link (`rotate:false` in the frontend) and reloads the iframe. There is no UI for `rotate:true` or `DELETE .../preview-link`; use curl only as a read-only/auxiliary check of backend behavior and label it, never as a UI substitute.
- **Evidence.** Screenshots of queue state, new version card, version selector with V1/V2, set-current status; DB/API snapshots of versions and conversation pointers; SSE/event log excerpt (`project_events` types `message.*`, `version.created`, `card.created`).

## Gotchas

- **Restore backend exists behind S1-09; UI does not.** `docs/api/05 §3` describes `POST /api/projects/{pid}/versions/{vid}/restore`; S1-09 (`b588728`) implemented it, but `frontend/src` has no restore control yet. A UI-driven restore must report the missing control as unverified, not pass on a curl substitute.
- **Version read API landed in S1-09.** `GET /api/projects/{id}/versions` returned 404 on pre-S1-09 (`af52e79`), making PreviewTab show `版本列表加载失败 / Not Found`; S1-09 (`b588728`) added list/tree/detail/files/diff/restore and PreviewTab loads versions (proven by `publish-atomsdb`). Historical evidence: `docs/implementation/evidence/s1/verify-skill/history-pre-s1-09/product-bug-missing-versions-api.md`.
- A follow-up sent while a run is active is queued, not executed immediately; it is injected at the next safe turn boundary by the worker. Waiting on a visible new version card is required before asserting V2.
- `设为当前` requires an active conversation and no active Ticket; the preview tab's fallback selection uses `project.head_version_id` when no explicit selection was made.
- Preview links (`pv-*`) and published apps (`<slug>`) use separate app-state namespaces; rotating a preview slug does not remove old data but makes the old `pv-*` host 404 immediately.
- Versions are a logical tree (`parent_version_id`/`branch` label), not real git branches; no merge/conflict semantics exist.
- The backend restore endpoint (`POST /api/projects/{pid}/versions/{vid}/restore`, S1-09) creates a new version with `restored_from_version_id` and emits `version.restored`; the S1-07 UI does not expose a trigger yet, so a UI-driven restore must report the missing control rather than substituting a curl call.
