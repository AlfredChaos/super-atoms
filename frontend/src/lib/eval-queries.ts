import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  cancelEvalRun,
  createDecisionFeedback,
  createEvalRun,
  createProjectFeedback,
  getEvalDisagreements,
  getEvalRun,
  getEvalRuns,
  getEvalSuites,
  getEvalSummary,
  getProjectFeedback,
  resolveEvalDisagreement,
} from "@/lib/contract";
import { isRunActive } from "@/lib/eval-helpers";
import { qk } from "@/lib/query-keys";
import type {
  EvalDisagreement,
  EvalRun,
  EvalRunDetail,
  EvalSuite,
  EvalSummary,
  Feedback,
} from "@/lib/types";

/** Eval console-only query hooks (kept out of queries.ts so the entry chunk stays small). */

export function useEvalSuites() {
  return useQuery<EvalSuite[]>({
    queryKey: qk.evalSuites,
    queryFn: async () => (await getEvalSuites()).items,
  });
}

export function useEvalSummary() {
  return useQuery<EvalSummary>({
    queryKey: qk.evalSummary(null),
    queryFn: () => getEvalSummary(null),
  });
}

export function useEvalRuns(suite?: string) {
  return useQuery<EvalRun[]>({
    queryKey: qk.evalRuns(suite ?? null),
    queryFn: async () => (await getEvalRuns({ suite: suite || undefined, limit: 50 })).items,
    refetchInterval: (query) =>
      query.state.data?.some((run) => isRunActive(run)) ? 3000 : false,
  });
}

export function useEvalRun(runId: string | null | undefined) {
  return useQuery<EvalRunDetail>({
    queryKey: qk.evalRun(runId ?? ""),
    queryFn: () => getEvalRun(runId as string),
    enabled: Boolean(runId),
    refetchInterval: (query) => (isRunActive(query.state.data) ? 3000 : false),
  });
}

export function useCreateEvalRun() {
  const queryClient = useQueryClient();
  return useMutation<{ run: EvalRun }, Error, Parameters<typeof createEvalRun>[0]>({
    mutationFn: (body) => createEvalRun(body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.evalRunsPrefix() });
      void queryClient.invalidateQueries({ queryKey: qk.evalSummaryAll() });
    },
  });
}

export function useCancelEvalRun() {
  const queryClient = useQueryClient();
  return useMutation<{ run: EvalRun }, Error, { runId: string }>({
    mutationFn: ({ runId }) => cancelEvalRun(runId),
    onSuccess: (_result, variables) => {
      void queryClient.invalidateQueries({ queryKey: qk.evalRun(variables.runId) });
      void queryClient.invalidateQueries({ queryKey: qk.evalRunsPrefix() });
      void queryClient.invalidateQueries({ queryKey: qk.evalSummaryAll() });
    },
  });
}

export function useResolveDisagreement() {
  const queryClient = useQueryClient();
  return useMutation<
    EvalDisagreement,
    Error,
    { disagreementId: string; resolvedLabel: string; note?: string | null }
  >({
    mutationFn: ({ disagreementId, resolvedLabel, note }) =>
      resolveEvalDisagreement(disagreementId, {
        resolved_label: resolvedLabel,
        note: note ?? null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.evalDisagreementsPrefix() });
      void queryClient.invalidateQueries({ queryKey: qk.evalSummaryAll() });
    },
  });
}

export function useEvalDisagreements(status: "open" | "resolved") {
  return useQuery<EvalDisagreement[]>({
    queryKey: qk.evalDisagreements(status),
    queryFn: async () => (await getEvalDisagreements({ status, limit: 50 })).items,
  });
}

export function useProjectFeedback(projectId: string | undefined) {
  return useQuery<Feedback[]>({
    queryKey: qk.feedback(projectId ?? ""),
    queryFn: async () => (await getProjectFeedback(projectId as string, { limit: 50 })).items,
    enabled: Boolean(projectId),
  });
}

export function useCreateFeedback() {
  const queryClient = useQueryClient();
  return useMutation<
    Feedback,
    Error,
    {
      projectId: string;
      body: {
        target_type: string;
        target_id: string;
        verdict: string;
        correction?: { outcome: string } | null;
        note?: string | null;
      };
    }
  >({
    mutationFn: ({ projectId, body }) => createProjectFeedback(projectId, body),
    onSuccess: (_feedback, variables) => {
      void queryClient.invalidateQueries({ queryKey: qk.feedbackPrefix(variables.projectId) });
    },
  });
}

export function useCreateDecisionFeedback(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    Feedback,
    Error,
    {
      decisionId: string;
      body: {
        verdict: string;
        correction?: { outcome: string } | null;
        note?: string | null;
      };
    }
  >({
    mutationFn: ({ decisionId, body }) => createDecisionFeedback(projectId, decisionId, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.feedbackPrefix(projectId) });
    },
  });
}
