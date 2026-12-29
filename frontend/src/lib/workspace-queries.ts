import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { upsertVersionInCache } from "@/lib/cache-updates";
import { qk } from "@/lib/query-keys";
import type { VersionDetail } from "@/lib/types";
import type {
  Asset,
  AssetMutationResponse,
  GenerateAssetBody,
  VersionDiffResponse,
  VersionEditResponse,
  VersionFileContent,
  VersionFilesResponse,
} from "@/lib/workspace-types";
import {
  generateAsset,
  getProjectAssets,
  getVersionDiff,
  getVersionFile,
  getVersionFiles,
  retryAsset,
  saveVersionFile,
  uploadProjectAsset,
} from "@/lib/workspace-contract";

/**
 * TanStack Query hooks for canvas assets + version files/diff. Kept in the
 * lazy workspace chunks so entry-loaded `queries.ts` stays small.
 */

export function useProjectAssets(projectId: string | undefined) {
  return useQuery<Asset[]>({
    queryKey: qk.assets(projectId ?? ""),
    queryFn: async () => (await getProjectAssets(projectId as string, { limit: 100 })).items,
    enabled: Boolean(projectId),
  });
}

export function useVersionFiles(versionId: string | null | undefined) {
  return useQuery<VersionFilesResponse>({
    queryKey: qk.versionFiles(versionId ?? ""),
    queryFn: () => getVersionFiles(versionId as string),
    enabled: Boolean(versionId),
  });
}

export function useVersionFile(
  versionId: string | null | undefined,
  path: string | null | undefined,
  enabled = true,
) {
  return useQuery<VersionFileContent>({
    queryKey: qk.versionFile(versionId ?? "", path ?? ""),
    queryFn: () => getVersionFile(versionId as string, path as string),
    enabled: Boolean(versionId && path) && enabled,
    staleTime: Infinity,
  });
}

/**
 * Save an edited file: creates a new V+1 version asynchronously. On success the
 * new version is merged into the versions list/detail caches and project
 * overview queries are invalidated so the UI switches to the new version.
 */
export function useSaveVersionFile() {
  const queryClient = useQueryClient();
  return useMutation<
    VersionEditResponse,
    Error,
    { projectId: string; versionId: string; path: string; content: string }
  >({
    mutationFn: ({ versionId, path, content }) => saveVersionFile(versionId, path, content),
    onSuccess: (response, { projectId }) => {
      const version = response.version;
      if (version?.id) {
        upsertVersionInCache(queryClient, projectId, version);
        const detail = queryClient.getQueryData<VersionDetail>(qk.version(version.id));
        if (detail) {
          queryClient.setQueryData<VersionDetail>(qk.version(version.id), { ...detail, ...version });
        }
        void queryClient.invalidateQueries({ queryKey: qk.version(version.id) });
      }
      void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.projectDetail(projectId) });
    },
  });
}

export function useVersionDiff(
  versionId: string | null | undefined,
  against?: string | null,
  enabled = true,
) {
  return useQuery<VersionDiffResponse>({
    queryKey: qk.versionDiff(versionId ?? "", against),
    queryFn: () => getVersionDiff(versionId as string, against ?? undefined),
    enabled: Boolean(versionId) && enabled,
  });
}

function upsertAssetInCache(queryClient: QueryClient, projectId: string, incoming: Asset) {
  const key = qk.assets(projectId);
  const existing = queryClient.getQueryData<Asset[]>(key);
  if (!existing) return;
  const index = existing.findIndex((asset) => asset.id === incoming.id);
  if (index === -1) {
    queryClient.setQueryData<Asset[]>(key, [incoming, ...existing]);
    return;
  }
  const next = [...existing];
  next[index] = { ...next[index], ...incoming };
  queryClient.setQueryData<Asset[]>(key, next);
}

export function useUploadAsset(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<AssetMutationResponse, Error, { file: File; groupId?: string | null }>({
    mutationFn: ({ file, groupId }) => uploadProjectAsset(projectId, file, { groupId }),
    onSuccess: (response) => {
      upsertAssetInCache(queryClient, projectId, response.asset);
      void queryClient.invalidateQueries({ queryKey: qk.assets(projectId) });
    },
  });
}

export function useGenerateAsset(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<AssetMutationResponse, Error, GenerateAssetBody>({
    mutationFn: (body) => generateAsset(projectId, body),
    onSuccess: (response) => {
      upsertAssetInCache(queryClient, projectId, response.asset);
      void queryClient.invalidateQueries({ queryKey: qk.assets(projectId) });
    },
  });
}

export function useRetryAsset(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<AssetMutationResponse, Error, string>({
    mutationFn: (assetId) => retryAsset(assetId),
    onSuccess: (response) => {
      upsertAssetInCache(queryClient, projectId, response.asset);
      void queryClient.invalidateQueries({ queryKey: qk.assets(projectId) });
    },
  });
}
