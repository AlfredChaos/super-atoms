/**
 * Sandbox policy for the preview iframe (docs/api/05, docs/api/09, ADR-0013):
 * - `pv-*` / `<slug>` subdomains are cross-origin from the dashboard, so the
 *   app may run scripts + same-origin storage (atomsdb) inside its own origin.
 * - A same-origin fallback path (main-domain `/s/<slug>` deployment downgrade)
 *   MUST NOT get `allow-same-origin`, otherwise the iframe could reach the
 *   dashboard origin (owner cookie lives on the dashboard host).
 * Never grants top-navigation, popups, pointer-lock or downloads.
 */
export type PreviewDevice = "desktop" | "mobile";

/** Fixed logical viewports from ADR-0013 (CSS-scaled to fit, never changed). */
export const PREVIEW_DEVICE_DIMENSIONS = {
  desktop: { width: 1440, height: 900 },
  mobile: { width: 390, height: 844 },
} as const;

/** Max characters of a version summary shown in compact selects. */
export const VERSION_SUMMARY_MAX_CHARS = 18;

/**
 * Truncate a version summary for narrow UI (publish settings, selects).
 * Collapses whitespace and keeps the first `maxChars` code points, appending
 * an ellipsis when shortened. Callers should keep the full text as a title.
 */
export function truncateSummary(
  summary: string | null | undefined,
  maxChars = VERSION_SUMMARY_MAX_CHARS,
): string {
  const text = (summary ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  const chars = Array.from(text);
  if (chars.length <= maxChars) return text;
  return `${chars.slice(0, maxChars).join("")}…`;
}

/**
 * Resolve the iframe URL for a selected app page. Root ("/") keeps the exact
 * preview_url (subdomain root or path-based mock); other routes append the
 * server-discovered path to the preview origin/base.
 */
export function previewUrlForPage(
  previewUrl: string | null | undefined,
  path: string | null | undefined,
): string | null {
  if (!previewUrl) return null;
  const pagePath = (path ?? "/").trim();
  if (!pagePath || pagePath === "/") return previewUrl;
  const normalized = pagePath.startsWith("/") ? pagePath : `/${pagePath}`;
  try {
    const url = new URL(previewUrl);
    const base = url.pathname.replace(/\/+$/, "");
    url.pathname = `${base}${normalized}`;
    return url.toString();
  } catch {
    return `${previewUrl.replace(/\/+$/, "")}${normalized}`;
  }
}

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
