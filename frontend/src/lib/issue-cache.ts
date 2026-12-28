import type { QueryClient } from "@tanstack/react-query";

import { mergeDefined } from "@/lib/cache-updates";
import { qk } from "@/lib/query-keys";
import type { Issue, IssueDagResponse, IssueDetail } from "@/lib/types";

function sortIssues(issues: Issue[]): Issue[] {
  return [...issues].sort((a, b) => a.number - b.number || a.id.localeCompare(b.id));
}

/** Patch an issue in the loaded board list, DAG projection and detail cache. */
export function patchIssueInCaches(
  queryClient: QueryClient,
  projectId: string,
  issueId: string,
  patch: Partial<Issue>,
): void {
  const boardKey = qk.issueBoard(projectId);
  const board = queryClient.getQueryData<Issue[]>(boardKey);
  if (board) {
    const index = board.findIndex((issue) => issue.id === issueId);
    if (index !== -1) {
      const next = [...board];
      next[index] = mergeDefined(board[index], patch);
      queryClient.setQueryData<Issue[]>(boardKey, sortIssues(next));
    }
  }

  const dagKey = qk.issueDag(projectId);
  const dag = queryClient.getQueryData<IssueDagResponse>(dagKey);
  if (dag) {
    const index = dag.items.findIndex((issue) => issue.id === issueId);
    if (index !== -1) {
      const nextItems = [...dag.items];
      nextItems[index] = mergeDefined(dag.items[index], patch);
      queryClient.setQueryData<IssueDagResponse>(dagKey, { ...dag, items: nextItems });
    }
  }

  const detailKey = qk.issue(projectId, issueId);
  const detail = queryClient.getQueryData<IssueDetail>(detailKey);
  if (detail) {
    queryClient.setQueryData<IssueDetail>(
      detailKey,
      mergeDefined(detail, patch as Partial<IssueDetail>),
    );
  }
}

/** Merge a full Issue returned by REST mutations into every loaded issue cache. */
export function upsertIssueInCaches(
  queryClient: QueryClient,
  projectId: string,
  issue: Issue,
): void {
  const boardKey = qk.issueBoard(projectId);
  const board = queryClient.getQueryData<Issue[]>(boardKey);
  if (board) {
    const index = board.findIndex((item) => item.id === issue.id);
    if (index === -1) {
      queryClient.setQueryData<Issue[]>(boardKey, sortIssues([...board, issue]));
    } else {
      const next = [...board];
      next[index] = mergeDefined(board[index], issue);
      queryClient.setQueryData<Issue[]>(boardKey, sortIssues(next));
    }
  }

  const dagKey = qk.issueDag(projectId);
  const dag = queryClient.getQueryData<IssueDagResponse>(dagKey);
  if (dag) {
    const index = dag.items.findIndex((item) => item.id === issue.id);
    if (index === -1) {
      queryClient.setQueryData<IssueDagResponse>(dagKey, {
        ...dag,
        items: sortIssues([...dag.items, issue]),
      });
    } else {
      const nextItems = [...dag.items];
      nextItems[index] = mergeDefined(dag.items[index], issue);
      queryClient.setQueryData<IssueDagResponse>(dagKey, {
        ...dag,
        items: sortIssues(nextItems),
      });
    }
  }

  patchIssueInCaches(queryClient, projectId, issue.id, issue);
}

export interface IssueCacheSnapshot {
  board: Issue[] | undefined;
  dag: IssueDagResponse | undefined;
  detail: IssueDetail | undefined;
}

/** Capture issue caches before an optimistic mutation so failures can roll back. */
export function snapshotIssueCaches(
  queryClient: QueryClient,
  projectId: string,
  issueId: string,
): IssueCacheSnapshot {
  return {
    board: queryClient.getQueryData<Issue[]>(qk.issueBoard(projectId)),
    dag: queryClient.getQueryData<IssueDagResponse>(qk.issueDag(projectId)),
    detail: queryClient.getQueryData<IssueDetail>(qk.issue(projectId, issueId)),
  };
}

export function restoreIssueCaches(
  queryClient: QueryClient,
  projectId: string,
  issueId: string,
  snapshot: IssueCacheSnapshot,
): void {
  if (snapshot.board !== undefined) {
    queryClient.setQueryData(qk.issueBoard(projectId), snapshot.board);
  }
  if (snapshot.dag !== undefined) {
    queryClient.setQueryData(qk.issueDag(projectId), snapshot.dag);
  }
  if (snapshot.detail !== undefined) {
    queryClient.setQueryData(qk.issue(projectId, issueId), snapshot.detail);
  }
}

/** Invalidate issue lists/details plus the project progress snapshots they feed. */
export function invalidateIssueQueries(
  queryClient: QueryClient,
  projectId: string,
  issueId?: string,
): void {
  if (!projectId) return;
  void queryClient.invalidateQueries({ queryKey: qk.issues(projectId) });
  if (issueId) {
    void queryClient.invalidateQueries({ queryKey: qk.issue(projectId, issueId) });
  } else {
    void queryClient.invalidateQueries({ queryKey: qk.issuePrefix(projectId) });
  }
  void queryClient.invalidateQueries({ queryKey: qk.projectDetail(projectId) });
  void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
  void queryClient.invalidateQueries({ queryKey: qk.projects });
  void queryClient.invalidateQueries({ queryKey: qk.home });
}
