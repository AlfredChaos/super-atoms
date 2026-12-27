# Super Atoms

**Always-on Super-agent App Studio** — an AI Coding take-home project for DeepWisdom's full-stack engineer role.

> **Status: proposal stage.** No implementation yet. The plan is being reviewed first.

## What it is

Super Atoms is an Atoms-style app-building studio organized as an always-on Super-agent team:

- **Build** — describe an app in one sentence; get a running, previewable, publishable web app.
- **Alive** — an inbox, schedules, webhooks, memory, and an outbox keep working while your browser is closed.
- **Team** — a roster of bots with stateful animated avatars: Milo (concierge/router), Nova (coding/builder), Pip (verification/deploy), Scout (research). Connectors are owner-level accounts granted per agent; Scout is not a connector bot (see ADR-0008).
- **Trust** — Eval 2.0 scores both the generated artifacts and the platform's own agents.
- **Connect** — Composio MCP brings Gmail, Google Calendar, Slack and more behind approval cards and an audit log.

## Why the name

**Super Atoms** = **Super-agent** architecture (an always-on Router/Worker design) × an **Atoms-style** app-building experience. This is an independent take-home project and is not affiliated with DeepWisdom or Atoms; the name is a nod to the product it learns from.

## Documents

- **[Project proposal (Chinese)](docs/proposal.md)** — background, job description, confirmed decisions, research notes, product & architecture design, scope, timeline, risks and decision status.
- **[Architecture documentation (Chinese)](docs/architecture/README.md)** — ARC42 + C4 architecture views: goals, context, building blocks, runtime flows, deployment, cross-cutting concepts, quality, risks and glossary; includes static SVG diagrams.
- **[Architecture Decision Records](docs/adr/README.md)** — ADR-0001 Python single service; ADR-0002 Agno adoption boundary; ADR-0003 multi-file Builder pipeline; ADR-0004 publish URL subdomains; ADR-0005 open-source stack; ADR-0006 provider registry; ADR-0007 world canvas and assets; ADR-0008 connector grants (Scout retained as research bot, no connector role); ADR-0009 A2A boundary (Proposed; internal events, external A2A optional).
- Brief (owner's copy): <https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>
- Planned live demo: `https://super-atoms.alfred-develop.online` (not deployed yet)
- Linear project: [Super Atoms](https://linear.app/alfred-office/project/super-atoms-b3e18eb79f38)

## License

[MIT](LICENSE) © 2026 Alfred Chaos
