import { apiFetch, getJson, patchJson, postJson, putJson } from "@/lib/api";
import type {
  AssetListResponse,
  AssetMutationResponse,
  CanvasGroupCreateBody,
  CanvasGroupPatch,
  CanvasGroupResponse,
  CanvasNodePatch,
  CanvasNodeResponse,
  CanvasSnapshot,
  CanvasViewport,
  CanvasViewportResponse,
  GenerateAssetBody,
  VersionDiffResponse,
  VersionEditResponse,
  VersionFileContent,
  VersionFilesResponse,
} from "@/lib/workspace-types";

/**
 * Typed client for canvas, assets and version-file endpoints (docs/api/05, 06).
 * Kept in its own module so the entry bundle does not pull W2-F1 endpoints and
 * other workspace tabs can evolve `contract.ts` independently.
 */

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/* Canvas ------------------------------------------------------------- */

export function getCanvas(projectId: string): Promise<CanvasSnapshot> {
  return getJson<CanvasSnapshot>(`/api/projects/${encodeURIComponent(projectId)}/canvas`);
}

export function patchCanvasViewport(
  projectId: string,
  body: CanvasViewport & { base_revision: number },
): Promise<CanvasViewportResponse> {
  return patchJson<CanvasViewportResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/canvas/viewport`,
    body,
  );
}

export function patchCanvasNode(
  projectId: string,
  nodeId: string,
  body: CanvasNodePatch & { base_revision: number },
): Promise<CanvasNodeResponse> {
  return patchJson<CanvasNodeResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/canvas/nodes/${encodeURIComponent(nodeId)}`,
    body,
  );
}

export function createCanvasGroup(
  projectId: string,
  body: CanvasGroupCreateBody,
): Promise<CanvasGroupResponse> {
  return postJson<CanvasGroupResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/canvas/groups`,
    body,
  );
}

export function patchCanvasGroup(
  projectId: string,
  groupId: string,
  body: CanvasGroupPatch & { base_revision: number },
): Promise<CanvasGroupResponse> {
  return patchJson<CanvasGroupResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/canvas/groups/${encodeURIComponent(groupId)}`,
    body,
  );
}

/* Assets -------------------------------------------------------------- */

export function getProjectAssets(
  projectId: string,
  params: {
    kind?: string;
    source?: string;
    status?: string;
    include_archived?: boolean;
    limit?: number;
    cursor?: string;
  } = {},
): Promise<AssetListResponse> {
  return getJson<AssetListResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/assets${query({
      ...params,
      include_archived: params.include_archived,
      limit: params.limit ?? 100,
    })}`,
  );
}

export function uploadProjectAsset(
  projectId: string,
  file: File,
  options: { placeOnCanvas?: boolean; groupId?: string | null; purpose?: string } = {},
): Promise<AssetMutationResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("place_on_canvas", options.placeOnCanvas === false ? "false" : "true");
  if (options.groupId) form.append("group_id", options.groupId);
  if (options.purpose) form.append("purpose", options.purpose);
  return apiFetch<AssetMutationResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/assets`,
    { method: "POST", body: form },
  );
}

export function generateAsset(
  projectId: string,
  body: GenerateAssetBody,
): Promise<AssetMutationResponse> {
  return postJson<AssetMutationResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/assets/generate`,
    body,
  );
}

export function retryAsset(assetId: string): Promise<AssetMutationResponse> {
  return postJson<AssetMutationResponse>(`/api/assets/${encodeURIComponent(assetId)}/retry`, {});
}

/* Version files & diff ------------------------------------------------ */

export function getVersionFiles(versionId: string): Promise<VersionFilesResponse> {
  return getJson<VersionFilesResponse>(`/api/versions/${encodeURIComponent(versionId)}/files`);
}

export function getVersionFile(versionId: string, path: string): Promise<VersionFileContent> {
  return getJson<VersionFileContent>(
    `/api/versions/${encodeURIComponent(versionId)}/files/${encodeURIComponent(path)}`,
  );
}

export function saveVersionFile(
  versionId: string,
  path: string,
  content: string,
): Promise<VersionEditResponse> {
  return putJson<VersionEditResponse>(
    `/api/versions/${encodeURIComponent(versionId)}/files/${encodeURIComponent(path)}`,
    { content },
  );
}

export function getVersionDiff(
  versionId: string,
  against?: string | null,
): Promise<VersionDiffResponse> {
  return getJson<VersionDiffResponse>(
    `/api/versions/${encodeURIComponent(versionId)}/diff${query({ against })}`,
  );
}
