# Publish and atomsdb

A user previews a verified version, publishes it to a `<slug>` subdomain, opens the published app, writes data through `window.atomsdb` that survives a page reload, and then unpublishes so the slug returns 404 while app data is retained.

## Sub-features

- `preview-link` generates the random non-enumerable `pv-*` preview link and loads the app inside the sandboxed workspace iframe.
- `publish-slug` publishes a verified version to `<slug>.<PUBLIC_APP_DOMAIN>` with an entry route; slug is optional on first publish and locked afterwards.
- `app-host` serves the published dist with `Cache-Control: no-store` on `index.html`, CSP (`connect-src 'self'`), `/sdk.js`, no owner cookie, and rejects dashboard `/api/apps/*`.
- `atomsdb-write-persist` writes a booking record from the app UI through `window.atomsdb.set` (real `PUT /api/apps/<slug>/state/<key>`), reloads, and the record is still listed.
- `unpublish-404` unpublishes via dashboard UI confirm dialog; `<slug>` immediately returns 404 `app_not_found`, while `app_state` rows remain in the DB.

## How to get to it (user POV)

- Open `/projects/<project_id>`, click the workspace `预览` tab (`role=tab name=预览`), choose a verified version, click `生成预览链接` if needed, and view the app in the iframe.
- In `[data-testid="publish-panel"]`, pick `发布版本` (verified only), `入口路由`, type a slug in `发布 slug`, and click `发布 V1` / `更新线上（V1）`.
- Click the `[data-testid="published-link"]` (`https://<slug>.<app-domain>`) or open it in a new tab.
- In the published app, fill `你的名字` / `预约时段`, click `提交预约`, reload the page, and confirm the record remains.
- Back in the dashboard panel click `下线`, then `确认下线` in the `确认下线` dialog; reopen the published link to see 404.

## Driving it with verify-super-atoms

Preconditions:

- `doctor.sh --run-id <id>` exits 0.
- A verified version with a dist artifact exists for the project. Without a paid LLM pipeline run, insert it as a clearly labeled precondition seed:
  `(source <run-dir>/env.sh && .venv/bin/python scripts/seed_precondition.py --project-id <pid> --number 1)` (writes `versions(status=verified)`, a `builds` row, an `artifacts.files` dist, and `projects.head_version_id`; it is a stand-in for Nova/Pip, not the feature under test).
- `GET /api/projects/{project_id}/versions` must exist so the S1-07 PreviewTab can list versions (**currently 404 on S1 — see Gotchas and `product-bug-missing-versions-api.md`**).
- Local transport: Playwright context routing maps `https://*.alfred-develop.online` to the local backend with the original `Host` header (stand-in for DNS/TLS/Ingress). All app HTML, `/sdk.js` and `/api/apps/*` responses come from the real backend.

Automated driver (real browser, full UI main path except the labeled seed):

```bash
.agents/skills/verify-super-atoms/scripts/drive.sh --feature publish-atomsdb --run-id <id> --evidence-dir docs/implementation/evidence/<milestone>/<run>
```

Manual equivalent:

- **Bootstrap + open project.** Fresh browser context opens `/`; `BootstrapGate` calls `POST /api/session/bootstrap` and sets HttpOnly `sa_owner` cookie; home renders. Click `[data-testid="nav-project-list"] a[data-project-id]` → `/projects/<pid>`.
- **Preview tab.** Click `role=tab name=预览`; wait `[data-testid="version-selector"]`; selected option must be `V1 · 已验证`. If `[data-testid="preview-placeholder"]` is shown click `[data-testid="generate-preview-link"]`; wait `[data-testid="preview-iframe"]` with `src` matching `https://pv-<hex>.<app-domain>` and sandbox `allow-scripts allow-forms allow-same-origin`; wait the iframe heading `山野咖啡 · 本地验证应用`.
- **Publish.** Fill `[data-testid="slug-input"]` (`aria-label="发布 slug"`, e.g. `shanye-verify`; 3–24 chars `[a-z0-9-]`, not reserved, not `pv-`), ensure `[data-testid="publish-version-select"]` is `V1`, click `[data-testid="publish-submit"]`. Wait `[data-testid="published-link"]` with `href="https://<slug>.<app-domain>"`, `[data-testid="published-state"]` = `已发布`, and panel `role="status"` containing `发布成功`.
- **App Host checks (curl auxiliary).** `curl -sS -H 'Host: <slug>.alfred-develop.online' http://127.0.0.1:$WEB_PORT/` → 200 app HTML, `cache-control: no-store`, CSP has `connect-src 'self'`, no `set-cookie`; `/sdk.js` → 200 `application/javascript`; dashboard Host `GET /api/apps/<slug>/state` → 404 `namespace_host_mismatch`.
- **Atomsdb UI write.** Open the published URL in a page (or `context.route` local mapping), wait heading, confirm `typeof window.atomsdb === 'object'` and `window.atomsdb.list("booking:")` is empty. Fill `aria-label="你的名字"` = `林小满`, `aria-label="预约时段"` = `19:30`, click `button name=提交预约`. Wait `#status` text `预约已保存` and `#records li` text `林小满 · 19:30`; `window.atomsdb.list("booking:")` has 1 item.
- **Reload persistence.** `page.reload()`; wait the heading and `#records li` containing `林小满 · 19:30`; `atomsdb.clientId` is unchanged (localStorage) and `list("booking:")` still returns the item.
- **DB proof.** `SELECT namespace,key,value FROM app_state WHERE namespace='<slug>';` shows the booking JSON; `SELECT slug,published_version_id FROM projects WHERE id='<pid>';` shows the published pointer.
- **Unpublish.** Click `[data-testid="unpublish-button"]`, wait `role=alertdialog name=确认下线`, click `[data-testid="confirm-unpublish"]`. Wait `[data-testid="published-state"]` = `未发布`, notice contains `已下线`, `[data-testid="published-link"]` count 0. App Host `GET /` → 404 `app_not_found`; DB `app_state` row still present.
- **Evidence.** Screenshots of preview iframe, published panel, published app before/after reload, unpublish panel, 404; text dumps; `result.json`; `http-*.txt`; `db-after-publish.txt` / `db-after-unpublish.txt`; log excerpts.

Current S1 proof status (2026-12-28, `HEAD af52e79`): **blocked** at the Preview tab because the backend lacks `GET /api/projects/{id}/versions` (PreviewTab shows `版本列表加载失败 / Not Found`). Backend preview-link, publish, app Host, `/sdk.js`, atomsdb PUT/GET and unpublish/404/data-retention were verified directly via curl on the same seeded version (`docs/implementation/evidence/s1/verify-skill/blocked-publish-atomsdb-api-check.txt`); full reproduction and impact in `docs/implementation/evidence/s1/verify-skill/product-bug-missing-versions-api.md`.

## Gotchas

- **S1 blocker:** `GET /api/projects/{project_id}/versions` and `GET /api/versions/{version_id}` return 404 on merged S1. The S1-07 PreviewTab calls the list endpoint and renders an error state, so the publish panel cannot be reached through the UI. Do not modify `app/`/`frontend/` from this skill and do not mock the endpoint inside the browser route — record the failure and re-run `scripts/drive.sh --feature publish-atomsdb` after the backend fix.
- The local `*.alfred-develop.online` route mapping is a transport stand-in for deployed wildcard DNS/TLS; app logic/state is real. Label it in evidence. On local curl use `-H 'Host: <slug>.alfred-develop.online'`.
- Curl does not send the `Secure` `sa_owner` cookie over plain HTTP; pass `-H "Cookie: sa_owner=$TOKEN"` extracted from the run cookie jar. `POST` owner APIs also need `-H "Origin: http://localhost:<WEB_PORT>"` (or `127.0.0.1`); `/api/apps/*` is Origin-exempt.
- Slug rules: `^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`, reserved words (`www,app,api,admin,super-atoms,...`), no `pv-` prefix, globally unique; slug is locked after first publish (changing requires unpublish then republish with a new slug; `app_state` is not migrated).
- App CSP is `script-src 'self'` (no inline scripts). The seeded app therefore puts its JS in `/assets/app.js`, not inline `<script>`. App Host strips `Set-Cookie` and does not serve dashboard `/api/apps/*` (404 `namespace_host_mismatch`); preview (`pv-*`) and published (`<slug>`) namespaces do not share data.
- `app_state` is partitioned by anonymous `localStorage["atomsdb:client_id"]` (not auth); a new browser context sees an empty namespace. Unpublish keeps `app_state` and `published_at` (slug lock), while `published_url` becomes null.
- The UI has `刷新` (preview-link `rotate:false`) but no rotate/disable preview-link control; test those via curl only as auxiliary and label them.
- Recommended seeding uses the explicit `scripts/seed_precondition.py` (labeled stand-in). Never call test-only HTTP endpoints or insert fake `app_state` rows to pass the persistence assertion.
