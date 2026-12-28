import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { mergeMemoryFile } from "@/lib/console-helpers";
import {
  getHealthReady,
  getProjectDecisions,
  getProjectInboxEvents,
  getProjectMemory,
  getProjectNeedsYou,
  getProjectPolicy,
  getProjectTickets,
  getTicket,
  patchProjectPolicy,
  putProjectMemoryFile,
  retryTicket,
  stopTicket,
} from "@/lib/contract";
import { qk } from "@/lib/query-keys";
import type {
  Decision,
  HealthReadyResponse,
  InboxEvent,
  MemoryFile,
  NeedsYouResponse,
  Policy,
  PolicyPatch,
  Ticket,
  TicketDetail,
  TicketStopResult,
} from "@/lib/types";

/** Console console-only query hooks (kept out of queries.ts so the entry chunk stays small). */

export function useHealthReady() {
  return useQuery<HealthReadyResponse>({
    queryKey: qk.health,
    queryFn: getHealthReady,
    retry: false,
    staleTime: 30_000,
  });
}

export function useNeedsYou(projectId: string | undefined) {
  return useQuery<NeedsYouResponse>({
    queryKey: qk.needsYou(projectId ?? ""),
    queryFn: () => getProjectNeedsYou(projectId as string),
    enabled: Boolean(projectId),
  });
}

export function useInboxEvents(
  projectId: string | undefined,
  source: string | undefined,
  status: string | undefined,
) {
  return useQuery<InboxEvent[]>({
    queryKey: qk.inbox(projectId ?? "", source ?? null, status ?? null),
    queryFn: async () =>
      (
        await getProjectInboxEvents(projectId as string, {
          source: source || undefined,
          status: status || undefined,
          limit: 50,
        })
      ).items,
    enabled: Boolean(projectId),
  });
}

export function useTickets(projectId: string | undefined, stage: string | undefined) {
  return useQuery<Ticket[]>({
    queryKey: qk.tickets(projectId ?? "", stage ?? null),
    queryFn: async () =>
      (
        await getProjectTickets(projectId as string, {
          stage: stage || undefined,
          limit: 50,
        })
      ).items,
    enabled: Boolean(projectId),
  });
}

export function useTicket(ticketId: string | null | undefined) {
  return useQuery<TicketDetail>({
    queryKey: qk.ticket(ticketId ?? ""),
    queryFn: () => getTicket(ticketId as string),
    enabled: Boolean(ticketId),
  });
}

export function useStopTicket(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<TicketStopResult, Error, { ticketId: string; cancelQueued?: boolean }>({
    mutationFn: ({ ticketId, cancelQueued }) =>
      stopTicket(ticketId, { cancel_queued: cancelQueued ?? true }),
    onSuccess: (_result, variables) => {
      void queryClient.invalidateQueries({ queryKey: qk.ticketsPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.ticket(variables.ticketId) });
      void queryClient.invalidateQueries({ queryKey: qk.needsYouPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    },
  });
}

export function useRetryTicket(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Ticket, Error, { ticketId: string }>({
    mutationFn: ({ ticketId }) => retryTicket(ticketId),
    onSuccess: (_ticket, variables) => {
      void queryClient.invalidateQueries({ queryKey: qk.ticketsPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.ticket(variables.ticketId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    },
  });
}

export function useDecisions(projectId: string | undefined) {
  return useQuery<Decision[]>({
    queryKey: qk.decisions(projectId ?? ""),
    queryFn: async () => (await getProjectDecisions(projectId as string, { limit: 50 })).items,
    enabled: Boolean(projectId),
  });
}

export function usePolicy(projectId: string | undefined) {
  return useQuery<Policy>({
    queryKey: qk.policy(projectId ?? ""),
    queryFn: () => getProjectPolicy(projectId as string),
    enabled: Boolean(projectId),
  });
}

export function usePatchPolicy(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Policy, Error, PolicyPatch>({
    mutationFn: (body) => patchProjectPolicy(projectId, body),
    onSuccess: (policy) => {
      queryClient.setQueryData<Policy>(qk.policy(projectId), policy);
    },
  });
}

export function useMemoryFiles(projectId: string | undefined) {
  return useQuery<MemoryFile[]>({
    queryKey: qk.memory(projectId ?? ""),
    queryFn: async () => (await getProjectMemory(projectId as string)).files,
    enabled: Boolean(projectId),
  });
}

export function usePutMemoryFile(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<MemoryFile, Error, { file: string; content: string }>({
    mutationFn: ({ file, content }) => putProjectMemoryFile(projectId, file, content),
    onSuccess: (updated) => {
      queryClient.setQueryData<MemoryFile[]>(qk.memory(projectId), (previous) =>
        previous ? mergeMemoryFile(previous, updated) : [updated],
      );
    },
  });
}
