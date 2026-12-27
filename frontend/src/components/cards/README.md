# Card registry

S1 chat cards follow the frozen `Card.kind` set in `docs/api/03-conversations.md`.
All card kinds render through `CardView` (`src/components/cards/CardView.tsx`),
which looks up a renderer in the shared registry (`registry.ts`) and falls back
to `UnknownCard` for unknown kinds (safe text + `<details>` JSON, never HTML).

## Extending (W2-F5)

```ts
import { registerCard, unregisterCard } from "@/components/cards/registry";
import type { CardRenderProps } from "@/components/cards/types";

function MyToolResultCard({ card, payload, state, actions }: CardRenderProps) { ... }

registerCard("tool_result", MyToolResultCard);
```

`CardRenderProps`:

| field | meaning |
|---|---|
| `card` | full `Card` (id, `kind`, `state`, `request_id`, `conversation_id`…) |
| `payload` | card payload object (partial deltas already merged from SSE `card.updated`) |
| `state` | effective state (`card.state`, refined by SSE `request.*` status) |
| `projectId` / `conversationId` | current route context |
| `request` | latest SSE/respond `RequestSummary` when the card has `request_id` |
| `version` | matching `VersionSummary` from the project version list (if any) |
| `actions` | `respond` (`POST /requests/{id}/respond`), `cardAction` (`POST /cards/{id}/actions`), `sendMessage`, `openPreview`, `setCurrentVersion`, `publishVersion`, `fetchVersion` |

Rules:

- Payloads are bounded data; render as text, never `innerHTML`.
- Request cards (`approval` / `question` / `connector_auth`) call `actions.respond`; a
  missing/different answer or expired request surfaces the API error envelope text and
  terminal states hide the action buttons.
- All mutations are idempotency-keyed by the query layer where applicable; cards show
  pending/error/success feedback inline.
