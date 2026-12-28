export const SIDEBAR_MIN_WIDTH = 200;
export const SIDEBAR_MAX_WIDTH = 340;
export const SIDEBAR_DEFAULT_WIDTH = 232;
export const SIDEBAR_COLLAPSED_WIDTH = 64;

export const RIGHT_PANE_MIN_WIDTH = 360;
export const RIGHT_PANE_MAX_WIDTH = 760;
export const RIGHT_PANE_DEFAULT_WIDTH = 540;
export const RIGHT_PANE_CHAT_MIN_WIDTH = 320;

export type RightPaneState = "open" | "collapsed" | "maximized";

export const LAYOUT_STORAGE_KEYS = {
  sidebarCollapsed: "sa.layout.sidebarCollapsed",
  sidebarWidth: "sa.layout.sidebarWidth",
  rightPaneState: "sa.layout.rightPaneState",
  rightPaneWidth: "sa.layout.rightPaneWidth",
} as const;

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export function clampSidebarWidth(width: number): number {
  return clamp(width, SIDEBAR_MIN_WIDTH, SIDEBAR_MAX_WIDTH);
}

export function clampRightPaneWidth(width: number, availableWidth?: number): number {
  const max =
    availableWidth && availableWidth > 0
      ? Math.min(RIGHT_PANE_MAX_WIDTH, Math.max(RIGHT_PANE_MIN_WIDTH, availableWidth - RIGHT_PANE_CHAT_MIN_WIDTH))
      : RIGHT_PANE_MAX_WIDTH;
  return clamp(width, RIGHT_PANE_MIN_WIDTH, max);
}

export function isRightPaneState(value: unknown): value is RightPaneState {
  return value === "open" || value === "collapsed" || value === "maximized";
}
