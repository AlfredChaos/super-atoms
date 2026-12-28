import type {
  Asset,
  CanvasGroup,
  CanvasNode,
  CanvasSnapshot,
  VersionDiffResponse,
  VersionFilesResponse,
} from "@/lib/workspace-types";

export const CANVAS_GROUP: CanvasGroup = {
  id: "cg_material",
  project_id: "demo",
  label: "素材",
  x: 40,
  y: 280,
  width: 620,
  height: 300,
  z_index: 0,
  created_at: "2026-12-28T04:00:00Z",
  updated_at: "2026-12-28T04:00:00Z",
};

export const CANVAS_NODE_VERSION_V1: CanvasNode = {
  id: "cn_version_v1",
  project_id: "demo",
  item_type: "version",
  ref_id: "v_1",
  x: 40,
  y: 130,
  width: 180,
  height: 110,
  z_index: 1,
  group_id: null,
  data: {},
  created_at: "2026-12-28T04:00:00Z",
  updated_at: "2026-12-28T04:00:00Z",
};

export const CANVAS_NODE_VERSION_V2: CanvasNode = {
  ...CANVAS_NODE_VERSION_V1,
  id: "cn_version_v2",
  ref_id: "v_2",
  x: 260,
  y: 130,
};

export const CANVAS_NODE_PREVIEW: CanvasNode = {
  ...CANVAS_NODE_VERSION_V1,
  id: "cn_preview",
  item_type: "preview",
  ref_id: "v_2",
  x: 540,
  y: 130,
  width: 200,
  height: 140,
  z_index: 2,
};

export const CANVAS_NODE_ASSET: CanvasNode = {
  ...CANVAS_NODE_VERSION_V1,
  id: "cn_asset_hero",
  item_type: "asset",
  ref_id: "as_hero",
  x: 60,
  y: 316,
  group_id: "cg_material",
  z_index: 2,
};

export const CANVAS_NODE_CARD: CanvasNode = {
  ...CANVAS_NODE_VERSION_V1,
  id: "cn_card_preview",
  item_type: "card",
  ref_id: "card_preview",
  x: 40,
  y: 610,
  z_index: 2,
};

export const CANVAS_NODE_BOT: CanvasNode = {
  ...CANVAS_NODE_VERSION_V1,
  id: "cn_bot_nova",
  item_type: "bot",
  ref_id: "a_nova",
  x: 40,
  y: 20,
  height: 80,
};

export const CANVAS_SNAPSHOT: CanvasSnapshot = {
  project_id: "demo",
  revision: 3,
  viewport: { x: 0, y: 0, zoom: 1 },
  groups: [CANVAS_GROUP],
  nodes: [
    CANVAS_NODE_VERSION_V1,
    CANVAS_NODE_VERSION_V2,
    CANVAS_NODE_PREVIEW,
    CANVAS_NODE_ASSET,
    CANVAS_NODE_CARD,
    CANVAS_NODE_BOT,
  ],
  edges: [
    {
      id: "e:version_parent:v_2:v_1",
      source: { type: "version", id: "v_2" },
      target: { type: "version", id: "v_1" },
      edge_type: "version_parent",
      label: null,
      derived: true,
    },
    {
      id: "e:preview_version:v_2:v_2",
      source: { type: "preview", id: "v_2" },
      target: { type: "version", id: "v_2" },
      edge_type: "preview_version",
      label: null,
      derived: true,
    },
    {
      id: "e:asset_version:as_hero:v_2",
      source: { type: "asset", id: "as_hero" },
      target: { type: "version", id: "v_2" },
      edge_type: "asset_version",
      label: "用于 V2",
      derived: true,
    },
    {
      id: "e:card_ticket:card_preview:t_1",
      source: { type: "card", id: "card_preview" },
      target: { type: "ticket", id: "t_1" },
      edge_type: "card_ticket",
      label: null,
      derived: true,
    },
  ],
};

export const ASSET_HERO: Asset = {
  id: "as_hero",
  project_id: "demo",
  kind: "image",
  source: "upload",
  status: "ready",
  original_filename: "hero.png",
  mime: "image/png",
  bytes: 2048,
  width: 640,
  height: 420,
  meta: { purpose: "canvas", place_on_canvas: true },
  latest_job_id: "aj_hero",
  canvas_node_id: "cn_asset_hero",
  referenced_by_versions: [{ id: "v_2", number: 2, path: "public/assets/hero.png" }],
  content_url: "/api/assets/as_hero/content",
  thumbnail_url: "/api/assets/as_hero/thumbnail",
  created_at: "2026-12-28T04:00:00Z",
  updated_at: "2026-12-28T04:00:00Z",
};

export const ASSET_FAILED: Asset = {
  id: "as_failed",
  project_id: "demo",
  kind: "image",
  source: "aigc",
  status: "failed",
  original_filename: null,
  mime: null,
  bytes: 0,
  meta: {
    purpose: "canvas",
    place_on_canvas: true,
    prompt: "fail test image",
    provider: "mock",
    model: "mock-media-v1",
  },
  latest_job_id: "aj_failed",
  canvas_node_id: null,
  referenced_by_versions: [],
  content_url: "/api/assets/as_failed/content",
  thumbnail_url: null,
  created_at: "2026-12-28T04:05:00Z",
  updated_at: "2026-12-28T04:06:00Z",
};

export const ASSET_PENDING: Asset = {
  ...ASSET_FAILED,
  id: "as_pending",
  status: "processing",
  meta: { purpose: "canvas", place_on_canvas: true, prompt: "正在生成的山景" },
  latest_job_id: "aj_pending",
};

export const VERSION_FILES: VersionFilesResponse = {
  version_id: "v_2",
  file_count: 4,
  total_bytes: 1200,
  items: [
    { path: "README.md", bytes: 80 },
    { path: "index.html", bytes: 200 },
    { path: "src/App.tsx", bytes: 700 },
    { path: "src/components/BookingForm.tsx", bytes: 220 },
  ],
};

export const VERSION_DIFF: VersionDiffResponse = {
  version_id: "v_2",
  against_version_id: "v_1",
  files: [
    {
      path: "src/App.tsx",
      status: "modified",
      additions: 12,
      deletions: 4,
      patch: "--- a/src/App.tsx\n+++ b/src/App.tsx\n",
    },
    {
      path: "src/components/BookingForm.tsx",
      status: "added",
      additions: 38,
      deletions: 0,
      patch: "--- a/src/components/BookingForm.tsx\n+++ b/src/components/BookingForm.tsx\n",
    },
    {
      path: "src/legacy/OldForm.tsx",
      status: "deleted",
      additions: 0,
      deletions: 21,
      patch: "--- a/src/legacy/OldForm.tsx\n+++ b/src/legacy/OldForm.tsx\n",
    },
  ],
  additions: 50,
  deletions: 25,
  truncated: false,
};
