/**
 * Sandbox policy for the preview iframe (docs/api/05, docs/api/09, ADR-0013):
 * - `pv-*` / `<slug>` subdomains are cross-origin from the dashboard, so the
 *   app may run scripts + same-origin storage (atomsdb) inside its own origin.
 * - A same-origin fallback path (main-domain `/s/<slug>` deployment downgrade)
 *   MUST NOT get `allow-same-origin`, otherwise the iframe could reach the
 *   dashboard origin (owner cookie lives on the dashboard host).
 * Never grants top-navigation, popups, pointer-lock or downloads.
 */
export function previewSandboxFor(
  previewUrl: string | null | undefined,
  dashboardOrigin = typeof window !== "undefined" ? window.location.origin : "",
): string {
  const base = "allow-scripts allow-forms";
  if (!previewUrl) return base;
  let sameOrigin = true;
  try {
    sameOrigin = new URL(previewUrl, dashboardOrigin).origin === dashboardOrigin;
  } catch {
    sameOrigin = true;
  }
  return sameOrigin ? base : `${base} allow-same-origin`;
}
