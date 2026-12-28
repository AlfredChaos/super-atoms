# Product bug found during S1-08 verification: Version read APIs missing (blocks Preview/Publish UI)

- **Found**: 2026-12-28, S1-08 `verify-super-atoms` real-stack run (`HEAD af52e79`, branch `s1-08-verify-skill`).
- **Severity**: GATE-S1 main-chain blocker (Preview/Publish/atomsdb UI journey cannot run).
- **Area**: backend S1-06 vs `docs/api/05-versions-preview-publish.md` / S1-07 `frontend/src/components/workspace/PreviewTab.tsx`.
- **Not fixed here**: per S1-08 task boundary, `app/**` and `frontend/**` were not modified; this is a triage finding for GATE-S1.

## What fails

The S1-07 workspace Preview tab calls `GET /api/projects/{project_id}/versions` through `frontend/src/lib/contract.ts:224` and `useVersions()`. On the merged S1 stack (`af52e79`) that endpoint does not exist, so the Preview tab renders **版本列表加载失败 / Not Found** and never shows the version selector, preview iframe, or publish panel.

The same gap blocks the main-chain dependency on version detail:

- `GET /api/projects/{project_id}/versions` → **404 `not_found`** (expected `200 {items, next_cursor}` per `docs/api/05 §2`).
- `GET /api/versions/{version_id}` → **404 `not_found`** (expected `200 VersionDetail` per `docs/api/05 §2`).
- `POST /api/projects/{project_id}/versions/{version_id}/restore` → absent (expected by `docs/api/05 §3`; also no UI control in S1-07, relevant to `iterate-versions`).

Registered routes touching versions/publish (from `app.openapi()['paths']`):

```
get,post /api/projects/{project_id}/publish
post /api/projects/{project_id}/unpublish
delete,post /api/projects/{project_id}/versions/{version_id}/preview-link
restore route present: False
```

## Reproduction (real local stack)

Run from the repo after `scripts/launch.sh` (details in `SKILL.md`), with a verified version row inserted for a project (precondition seed, `scripts/seed_precondition.py`):

1. Open the dashboard in a fresh browser context and let `BootstrapGate` create the owner/default project (succeeds).
2. Navigate to `/projects/<default_project_id>` via the nav project list (succeeds; `/overview` and `/conversations` return 200).
3. Click the `预览` tab (`role=tab name=预览`).
   - **Expected**: version selector lists `V1 · 已验证`, preview iframe can be generated, publish panel usable.
   - **Actual**: `[data-testid="preview-tab"]` shows `版本列表加载失败 / Not Found`; UI network log shows `GET /api/projects/<id>/versions?limit=200 → 404`. Screenshot: `blocked-publish-atomsdb-preview-tab.png`; page text: `blocked-publish-atomsdb-preview-tab.txt`; driver log: `blocked-publish-atomsdb-drive.txt`.
4. Direct curl confirmation (`Cookie: sa_owner=...`):
   - `GET /api/projects/<id>/versions?limit=200` → HTTP 404 `{"error":{"code":"not_found","message":"Not Found"},...}`
   - `GET /api/versions/<vid>` → HTTP 404 `{"error":{"code":"not_found","message":"Not Found"},...}`

Full transcript: `blocked-publish-atomsdb-api-check.txt`.

## Blast radius (verified)

- Backend preview/publish/atomsdb **does work** when called directly on the same seeded verified version (step 4–8 of `blocked-publish-atomsdb-api-check.txt`):
  - `POST .../preview-link` → 200 `https://pv-<hex>.alfred-develop.online`
  - `POST .../publish` → 200 `https://shanye-verify.alfred-develop.online`
  - app Host `/` and `/sdk.js` → 200; `PUT/GET /api/apps/shanye-verify/state/...` → 200; `POST .../unpublish` → 200 and app Host → 404 `app_not_found` with `app_state` retained.
- Therefore the blocker is specifically the missing **version read/list (and restore) endpoints**, not Host routing, preview-link, publish, or atomsdb.
- User-facing journeys blocked by this bug: `features/publish-atomsdb.md` (cannot reach publish panel), `features/home-generate-preview.md` (cannot show version list/iframe), `features/iterate-versions.md` (no list + no restore API/UI).
- `GET /api/projects/{id}/overview` includes `version_tree`, but `PreviewTab` does not use it.

## Suggested triage

Add the `docs/api/05 §2` read endpoints (`GET /projects/{id}/versions`, `/versions/tree`, `GET /versions/{id}`, optional `/files`/`/diff`) and `POST .../restore`, or explicitly re-scope S1-07 PreviewTab. Re-run `scripts/drive.sh --feature publish-atomsdb` after the backend lands to complete the main-chain proof.
