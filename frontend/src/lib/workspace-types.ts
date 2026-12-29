/**
 * World Canvas, assets and version file/diff contract types
 * (docs/api/06-canvas-assets.md, docs/api/05-versions-preview-publish.md).
 * Kept out of the entry-loaded `types.ts` to avoid merge conflicts with other
 * workspace tabs; pure types only, erased at build time.
 */

import type { VersionDetail, VersionSummary } from "@/lib/types";

export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}

export type CanvasItemType = "version" | "preview" | "card" | "bot" | "asset" | "signal";

export interface CanvasNode {
  id: string;
  project_id?: string;
  item_type: CanvasItemType | string;
  ref_id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  z_index: number;
  group_id?: string | null;
  data?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
}

export interface CanvasGroup {
  id: string;
  project_id?: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  z_index: number;
  created_at?: string;
  updated_at?: string;
}

export interface CanvasEdgeEndpoint {
  type: string;
  id: string;
}

export interface CanvasEdge {
  id: string;
  source: CanvasEdgeEndpoint;
  target: CanvasEdgeEndpoint;
  edge_type: string;
  label?: string | null;
  derived?: boolean;
}

export interface CanvasSnapshot {
  project_id: string;
  revision: number;
  viewport: CanvasViewport;
  groups: CanvasGroup[];
  nodes: CanvasNode[];
  edges: CanvasEdge[];
}

export interface CanvasNodePatch {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  z_index?: number;
  group_id?: string | null;
  data?: Record<string, unknown>;
}

export interface CanvasGroupCreateBody {
  label: string;
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  z_index?: number;
  base_revision: number;
}

export interface CanvasGroupPatch {
  label?: string;
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  z_index?: number;
}

export interface CanvasNodeResponse {
  revision: number;
  node: CanvasNode;
}

export interface CanvasViewportResponse {
  revision: number;
  viewport: CanvasViewport;
}

export interface CanvasGroupResponse {
  revision: number;
  group: CanvasGroup;
}

export type AssetKind = "image" | "video" | "audio" | "text" | "other";
export type AssetSource = "upload" | "aigc" | "app";
export type AssetStatus = "pending" | "processing" | "ready" | "failed" | "archived";

export interface AssetReference {
  id: string;
  number?: number;
  path?: string;
  sha256?: string;
}

export interface Asset {
  id: string;
  project_id?: string;
  kind: AssetKind | string;
  source: AssetSource | string;
  status: AssetStatus | string;
  original_filename?: string | null;
  mime?: string | null;
  bytes?: number;
  sha256?: string | null;
  width?: number | null;
  height?: number | null;
  duration_ms?: number | null;
  meta?: Record<string, unknown>;
  created_by?: string;
  created_by_agent_id?: string | null;
  ticket_id?: string | null;
  run_id?: string | null;
  latest_job_id?: string | null;
  canvas_node_id?: string | null;
  referenced_by_versions?: AssetReference[];
  content_url?: string;
  thumbnail_url?: string | null;
  archived_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface AssetListResponse {
  items: Asset[];
  next_cursor: string | null;
}

export interface AssetMutationResponse {
  asset: Asset;
  job_id?: string;
}

export interface GenerateAssetBody {
  kind: "image" | "video";
  prompt: string;
  params?: Record<string, unknown>;
  provider_config_id?: string;
  place_on_canvas?: boolean;
  group_id?: string | null;
}

export interface VersionFileEntry {
  path: string;
  bytes: number;
  sha256?: string;
}

export interface VersionFilesResponse {
  version_id: string;
  items: VersionFileEntry[];
  file_count: number;
  total_bytes: number;
}

export interface VersionFileContent {
  version_id: string;
  path: string;
  content: string;
  bytes: number;
  sha256?: string;
  language?: string | null;
}

export interface VersionDiffFile {
  path: string;
  status: string;
  additions: number;
  deletions: number;
  patch?: string;
}

export interface VersionDiffResponse {
  version_id: string;
  against_version_id: string | null;
  files: VersionDiffFile[];
  additions: number;
  deletions: number;
  truncated?: boolean;
}

/**
 * `PUT /api/versions/{version_id}/files/{path}` creates a new V+1 version
 * (independent of the source version) and builds it asynchronously.
 * Response is 201/202 `{version, ...}`; the new version may still be building.
 */
export interface VersionEditResponse {
  version: VersionSummary & Partial<VersionDetail>;
  source_version_id?: string;
  path?: string;
  build_job_id?: string;
}
