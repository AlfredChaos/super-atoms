/**
 * Card kinds that stay in audit/console APIs but must never render in the
 * conversation timeline or canvas. Routine Milo admission decisions are
 * background telemetry (owner UI review 2026-12-28).
 */
export function isHiddenChatCardKind(kind: string | null | undefined): boolean {
  return kind === "decision";
}
