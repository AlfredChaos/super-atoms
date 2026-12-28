# Super Atoms verification map

This directory is the maintained source for verifying the user-facing behavior of Super Atoms. Read this index before driving the app, then use the matching feature file as the recipe. All handles/commands below come from the repo at `HEAD af52e79` (S1) and were exercised on the real local stack (no mock backend).

## Baseline preconditions

- Launch the local stack with `.agents/skills/verify-super-atoms/scripts/launch.sh --run-id <id>` (Postgres + `app.db setup` + builder-sandbox + worker + web + real SPA at `FRONTEND_DIST_DIR=frontend/dist`).
- Run `.agents/skills/verify-super-atoms/scripts/doctor.sh --run-id <id>` and require exit 0 before driving.
- Never drive an instance that was not started by this verification run. Default ports: web `8123`, sandbox `8180`, Postgres `55433` (isolated from `5432/55432/8000/8080`).
- `SYSTEM_LLM_API_KEY` in the run env is a local placeholder. Do not call a paid LLM; journeys needing generation need a real/loopback Provider configured via `SYSTEM_LLM_*` or are reported blocked.
- Clean up with `.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id <id>` when finished. Evidence stays under `docs/implementation/evidence/<milestone>/<run>/`.

## Driving conventions

- Start every journey from the baseline state unless its Preconditions say otherwise.
- Prefer ARIA roles/accessible names and the repo's stable `data-testid` handles over CSS positions.
- Run browser journeys through `scripts/drive.sh --feature <name>` (Playwright headless Chromium) or follow the literal steps in the feature file. `drive.sh` also accepts `--evidence-dir` and `--run-id`.
- For local app subdomains (`pv-*`, `<slug>`), Playwright maps `https://*.alfred-develop.online` to the local backend with the original `Host` header; curl uses `-H 'Host: <label>.alfred-develop.online' http://127.0.0.1:<WEB_PORT>/...`. This transport mapping is a labeled local stand-in for DNS/TLS/Ingress.
- API curl is for setup/cleanup or read-only side-effect checks. A journey's main path goes through the real UI; never substitute an API call for a failing UI step.
- Take screenshots at 1280×900 plus text snapshots; record commands, exit codes, server log excerpts and DB/HTTP side-effect queries in the evidence directory.

## Proof and skip reporting

- Capture the user action and the resulting state, not only the final screen.
- Verify side effects: DB rows (`owner`, `project`, `versions`, `artifacts`, `app_state`, `requests`, `cards`), SSE events, HTTP headers (CSP/no-store), logs.
- Record the feature ID and entry point used with every artifact.
- If a precondition is missing or a journey fails (e.g. missing endpoint, no Provider), report the attempted command/selector, expected vs actual, and the reason in that feature's Gotchas. Do not weaken assertions to make a journey pass and do not call a skipped entry point verified through another path.
- Stand-ins are permitted only at existing production boundaries (external LLM, local subdomain transport) or as explicitly labeled precondition seeds (`scripts/seed_precondition.py`); label them in evidence.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior. It then uses exactly four H2 sections in this order:

1. `Sub-features` lists short IDs with one line for each behavior.
2. `How to get to it (user POV)` lists every user entry point.
3. `Driving it with verify-super-atoms` starts with `Preconditions:` and pairs each user action with exact commands/selectors and observable results.
4. `Gotchas` lists traps, current S1 gaps and known product bugs that can waste or invalidate a run.

## Features

- [Home generate → build → preview](./home-generate-preview.md) covers the home prompt, Milo decision, Nova/Pip execution, cards and preview iframe (needs a real/stand-in LLM Provider).
- [Iterate versions](./iterate-versions.md) covers follow-up messages, version history/selection, set-current and restore status in S1.
- [Publish and atomsdb](./publish-atomsdb.md) covers preview link → publish `<slug>` → app Host → atomsdb write/reload → unpublish 404. Verified end to end through the real UI on merged S1-09 (`b588728`); pre-S1-09 blocker history is in `docs/implementation/evidence/s1/verify-skill/history-pre-s1-09/`.
- [HITL approval/question](./hitl-approval-question.md) covers approval/question cards, respond actions, needs-you, STOP and HITL pause/resume.
- [Eval or canvas](./eval-or-canvas.md) covers the `/eval` page and workspace 画布 tab (both S1 placeholders; verified smoke journey) plus the in-chat `eval_report` card.
