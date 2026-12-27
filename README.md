# Super Atoms

**Always-on Super-agent App Studio** — an AI Coding take-home project for DeepWisdom's full-stack engineer role.

> **Status: architecture + prototype + implementation plan baseline (pre-implementation).** The static prototype, the complete design/API baseline and the implementation plan are in the repository. No runtime implementation has started; T0 spikes are still pending.

## What it is

Super Atoms is an Atoms-style app-building studio organized as an always-on Super-agent team:

- **Build** — describe an app in one sentence; get a real multi-file frontend project, built in an isolated sandbox, previewed, iterated and published to a subdomain.
- **Alive** — an inbox, schedules, webhooks, memory and an outbox keep working while the browser is closed; conversations and versions are durable.
- **Team** — Milo (concierge/router), Nova (coding/builder), Pip (verification), Scout (research). Connectors are owner-level accounts granted per agent; Scout is a research bot, not a connector bot (ADR-0008).
- **Trust** — Eval 2.0 scores both generated artifacts and the platform's own agents.
- **Connect** — Composio Session MCP brings Gmail, Google Calendar, Slack and more behind per-agent grants and approval cards; AIGC media generation is a tool capability, not a separate bot.

## Documents

| Document | What is in it |
|---|---|
| [`docs/proposal.md`](docs/proposal.md) | Product proposal: background, job description, decisions, research, scope, 24h plan, risks and open later-stage configurations |
| [`docs/architecture/README.md`](docs/architecture/README.md) | ARC42 + C4 architecture baseline (v1.4): context, containers/components, data model, runtime views, deployment, cross-cutting concepts, quality, risks, glossary |
| [`docs/adr/README.md`](docs/adr/README.md) | ADR-0001–0016: Python single service, Agno boundary, multi-file Builder, subdomains, open-source stack, provider registry, World Canvas/assets, connector grants, A2A boundary, P0 asset storage, Issues model, skills marketplace, preview/files, conversation queue/stop/attachments, version/restore/publish, anonymous owner bootstrap |
| [`docs/api/README.md`](docs/api/README.md) | Complete API contract: auth/bootstrap, projects/issues, conversations/messages/queue/attachments, agents/skills/providers, versions/preview/publish, assets/canvas, automations/connectors, eval/feedback, public app runtime/atomsdb, SSE events, errors and internal sandbox contract |
| [`prototype/`](prototype/) | Static high-fidelity prototype (`direction-g.html`, `index.html`) and design notes (`CONCEPT.md`) plus screenshots |
| [`docs/implementation/plan.md`](docs/implementation/plan.md) | Implementation plan: 24h phases (T0→S0→S1→W2→W3), slices/acceptance, DAG, verification skill (`verify-super-atoms`) and milestone gates |
| [`docs/implementation/issues.md`](docs/implementation/issues.md) | Full catalogue of 38 implementation slices with Goal / Scope / Acceptance / dependencies / parallel markers |

## Prototype

The prototype is a static, front-end-only design artifact: no backend, no persistence, and no real model calls. Open `prototype/direction-g.html` in a browser for the full workspace; `prototype/index.html` is the older entry that routes to the same prototype.

It covers the global navigation (`首页 / 项目 / 定时 / 智能体 / 技能`), the workbench (`概要 / 预览 / 画布 / 文件`), Issues board/DAG/drawer, automations, agents, skills, World Canvas with asset nodes, previews and the file viewer. Real implementation must follow the API/ADR contracts, not the prototype's static data.

## Architecture at a glance

- **Single Python service** — FastAPI + Agno SDK/AgentOS mechanisms + same-codebase Procrastinate worker; React 19 + Vite SPA.
- **Sealed build sandbox** — stateless HTTP `builder-sandbox` (Node + Vite offline deps + Chromium/Playwright), no DB, no secrets, no egress.
- **Data** — PostgreSQL for domain tables, Agno runtime tables and the queue; P0 media assets on local/shared PVC (P1 object storage).
- **Isolation** — single-level wildcard subdomains: dashboard `super-atoms.alfred-develop.online`; previews `pv-<slug>.alfred-develop.online`; publishes `<slug>.alfred-develop.online`.
- **Runtime** — Agent is configuration; every run is created on demand from events (chat, Issue, schedule, webhook, connector, manual/watchdog) and is auditable through events/cards/versions/evals.

## Planned live demo

`https://super-atoms.alfred-develop.online` — **not deployed yet**.

## License

[MIT](LICENSE) © 2026 Alfred Chaos
