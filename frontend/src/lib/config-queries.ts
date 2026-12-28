import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteConnectorAccount,
  deleteSchedule,
  getAgent,
  getConnectorAccounts,
  getConnectorToolkits,
  getInstalledSkills,
  getOwnerSkillFile,
  getProjectAgents,
  getProviders,
  getSchedules,
  getSkillCatalog,
  installSkill,
  patchAgent,
  patchSchedule,
  previewSchedule,
  putAgentSkills,
  putToolGrants,
  runScheduleNow,
  uninstallSkill,
  verifyConnectorAccount,
  createSchedule,
  connectConnector,
} from "@/lib/config-api";
import { useProjects, useSession } from "@/lib/queries";
import type {
  Agent,
  AgentConfigSummary,
  AgentPatchBody,
  AgentSkillSummary,
  ConnectorAccount,
  OwnerSkill,
  ProviderConfig,
  Schedule,
  ScheduleInput,
  SchedulePatchBody,
  SkillCatalogItem,
  ToolGrant,
} from "@/lib/types";

/** Query keys for the W2-F3 configuration pages (shared for cross-page invalidation). */
export const configKeys = {
  agents: (projectId: string) => ["agents", projectId] as const,
  agentsPrefix: () => ["agents"] as const,
  agent: (agentId: string) => ["agent", agentId] as const,
  agentPrefix: () => ["agent"] as const,
  providers: (kind: string) => ["providers", kind] as const,
  skillCatalog: (category: string, q: string) => ["skills", "catalog", category, q] as const,
  skillCatalogPrefix: () => ["skills", "catalog"] as const,
  installedSkills: () => ["skills", "installed"] as const,
  ownerSkillFile: (ownerSkillId: string, path: string) => ["skills", "file", ownerSkillId, path] as const,
  schedules: (projectId: string) => ["schedules", projectId] as const,
  schedulesPrefix: () => ["schedules"] as const,
  connectorToolkits: () => ["connectors", "toolkits"] as const,
  connectorAccounts: () => ["connectors", "accounts"] as const,
  connectorsPrefix: () => ["connectors"] as const,
} as const;

/* Agents --------------------------------------------------------------- */

async function fetchProjectAgents(projectId: string): Promise<AgentConfigSummary[]> {
  return (await getProjectAgents(projectId)).items;
}

export function useProjectAgents(projectId: string | undefined) {
  return useQuery<AgentConfigSummary[]>({
    queryKey: configKeys.agents(projectId ?? ""),
    queryFn: () => fetchProjectAgents(projectId as string),
    enabled: Boolean(projectId),
  });
}

export function useAgentDetail(agentId: string | undefined) {
  return useQuery<Agent>({
    queryKey: configKeys.agent(agentId ?? ""),
    queryFn: () => getAgent(agentId as string),
    enabled: Boolean(agentId),
  });
}

/**
 * Full Agent details across all owner projects (used by the connectors page to
 * list affected grants before deleting an account and linked grants per account).
 */
export function useAllProjectAgents() {
  const projectsQuery = useProjects();
  const session = useSession();
  const sessionProjectId = session.data?.default_project_id;
  const fromProjects = (projectsQuery.data ?? []).map((project) => project.id);
  const projectIds = fromProjects.length > 0 ? fromProjects : sessionProjectId ? [sessionProjectId] : [];

  const lists = useQueries({
    queries: projectIds.map((projectId) => ({
      queryKey: configKeys.agents(projectId),
      queryFn: () => fetchProjectAgents(projectId),
      staleTime: 30_000,
    })),
  });
  const agentIds = Array.from(
    new Set(lists.flatMap((result) => result.data ?? []).map((agent) => agent.id)),
  );
  const details = useQueries({
    queries: agentIds.map((agentId) => ({
      queryKey: configKeys.agent(agentId),
      queryFn: () => getAgent(agentId),
      staleTime: 30_000,
    })),
  });
  const agents = details
    .map((result) => result.data)
    .filter((agent): agent is Agent => Boolean(agent));
  return {
    agents,
    isLoading:
      projectsQuery.isLoading ||
      lists.some((result) => result.isLoading) ||
      details.some((result) => result.isLoading),
  };
}

export function useUpdateAgent(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<Agent, Error, { agentId: string; body: AgentPatchBody }>({
    mutationFn: ({ agentId, body }) => patchAgent(agentId, body),
    onSuccess: (agent) => {
      queryClient.setQueryData(configKeys.agent(agent.id), agent);
      if (projectId) void queryClient.invalidateQueries({ queryKey: configKeys.agents(projectId) });
      else void queryClient.invalidateQueries({ queryKey: configKeys.agentsPrefix() });
    },
  });
}

export function usePutAgentSkills(projectId: string | undefined, agentId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<{ items: AgentSkillSummary[]; revision: number }, Error, string[]>({
    mutationFn: (skillIds) => putAgentSkills(agentId as string, skillIds),
    onSuccess: (result) => {
      if (agentId) {
        queryClient.setQueryData<Agent>(configKeys.agent(agentId), (previous) =>
          previous ? { ...previous, skills: result.items, revision: result.revision } : previous,
        );
        void queryClient.invalidateQueries({ queryKey: configKeys.agent(agentId) });
      }
      if (projectId) void queryClient.invalidateQueries({ queryKey: configKeys.agents(projectId) });
      else void queryClient.invalidateQueries({ queryKey: configKeys.agentsPrefix() });
    },
  });
}

export function usePutToolGrants(projectId: string | undefined, agentId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<{ items: ToolGrant[]; revision: number }, Error, Parameters<typeof putToolGrants>[1]>({
    mutationFn: (grants) => putToolGrants(agentId as string, grants),
    onSuccess: (result) => {
      if (agentId) {
        queryClient.setQueryData<Agent>(configKeys.agent(agentId), (previous) =>
          previous ? { ...previous, tool_grants: result.items, revision: result.revision } : previous,
        );
        void queryClient.invalidateQueries({ queryKey: configKeys.agent(agentId) });
      }
      if (projectId) void queryClient.invalidateQueries({ queryKey: configKeys.agents(projectId) });
      else void queryClient.invalidateQueries({ queryKey: configKeys.agentsPrefix() });
    },
  });
}

/* Providers ------------------------------------------------------------ */

export function useProviders(kind: "llm" | "media") {
  return useQuery<ProviderConfig[]>({
    queryKey: configKeys.providers(kind),
    queryFn: async () => (await getProviders(kind)).items,
    staleTime: 60_000,
  });
}

/* Skills --------------------------------------------------------------- */

export function useSkillCatalog(category: string, q: string) {
  return useQuery<SkillCatalogItem[]>({
    queryKey: configKeys.skillCatalog(category, q),
    queryFn: async () => (await getSkillCatalog({ category, q })).items,
  });
}

export function useInstalledSkills() {
  return useQuery<OwnerSkill[]>({
    queryKey: configKeys.installedSkills(),
    queryFn: async () => (await getInstalledSkills()).items,
  });
}

export function useInstallSkill() {
  const queryClient = useQueryClient();
  return useMutation<{ skill: OwnerSkill; already_installed: boolean }, Error, string>({
    mutationFn: async (skillId) => {
      const response = await installSkill(skillId);
      return { skill: response, already_installed: Boolean(response.already_installed) };
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: configKeys.skillCatalogPrefix() });
      void queryClient.invalidateQueries({ queryKey: configKeys.installedSkills() });
    },
  });
}

export function useUninstallSkill() {
  const queryClient = useQueryClient();
  return useMutation<{ removed: boolean; owner_skill_id: string; affected_agents: string[] }, Error, string>({
    mutationFn: (ownerSkillId) => uninstallSkill(ownerSkillId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: configKeys.installedSkills() });
      void queryClient.invalidateQueries({ queryKey: configKeys.skillCatalogPrefix() });
      void queryClient.invalidateQueries({ queryKey: configKeys.agentPrefix() });
      void queryClient.invalidateQueries({ queryKey: configKeys.agentsPrefix() });
    },
  });
}

export function useOwnerSkillFile(ownerSkillId: string | null, path: string | null) {
  return useQuery({
    queryKey: configKeys.ownerSkillFile(ownerSkillId ?? "", path ?? ""),
    queryFn: () => getOwnerSkillFile(ownerSkillId as string, path as string),
    enabled: Boolean(ownerSkillId && path),
  });
}

/* Schedules ------------------------------------------------------------ */

export function useSchedules(projectId: string | undefined) {
  return useQuery<Schedule[]>({
    queryKey: configKeys.schedules(projectId ?? ""),
    queryFn: async () => (await getSchedules(projectId as string)).items,
    enabled: Boolean(projectId),
  });
}

export function useCreateSchedule(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<Schedule, Error, ScheduleInput>({
    mutationFn: (body) => createSchedule(projectId as string, body),
    onSuccess: () => {
      if (projectId) void queryClient.invalidateQueries({ queryKey: configKeys.schedules(projectId) });
      else void queryClient.invalidateQueries({ queryKey: configKeys.schedulesPrefix() });
    },
  });
}

export function usePatchSchedule(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<Schedule, Error, { scheduleId: string; body: SchedulePatchBody }>({
    mutationFn: ({ scheduleId, body }) => patchSchedule(scheduleId, body),
    onSuccess: (schedule) => {
      if (projectId) {
        queryClient.setQueryData<Schedule[]>(configKeys.schedules(projectId), (previous) =>
          previous?.map((item) => (item.id === schedule.id ? schedule : item)),
        );
        void queryClient.invalidateQueries({ queryKey: configKeys.schedules(projectId) });
      }
    },
  });
}

export function useDeleteSchedule(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<{ deleted: boolean; id: string }, Error, string>({
    mutationFn: (scheduleId) => deleteSchedule(scheduleId),
    onSuccess: (result) => {
      if (projectId) {
        queryClient.setQueryData<Schedule[]>(configKeys.schedules(projectId), (previous) =>
          previous?.filter((item) => item.id !== result.id),
        );
        void queryClient.invalidateQueries({ queryKey: configKeys.schedules(projectId) });
      }
    },
  });
}

export function usePreviewSchedule() {
  return useMutation<{ next_runs: string[] }, Error, { cron: string; timezone: string; count?: number }>({
    mutationFn: ({ cron, timezone, count }) => previewSchedule(cron, timezone, count ?? 5),
  });
}

export function useRunScheduleNow(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<{ event_id: string; queued: boolean }, Error, string>({
    mutationFn: (scheduleId) => runScheduleNow(scheduleId),
    onSuccess: () => {
      if (projectId) void queryClient.invalidateQueries({ queryKey: configKeys.schedules(projectId) });
    },
  });
}

/* Connectors ----------------------------------------------------------- */

export function useConnectorToolkits() {
  return useQuery({
    queryKey: configKeys.connectorToolkits(),
    queryFn: getConnectorToolkits,
    staleTime: 60_000,
  });
}

export function useConnectorAccounts() {
  return useQuery<ConnectorAccount[]>({
    queryKey: configKeys.connectorAccounts(),
    queryFn: getConnectorAccounts,
  });
}

export function useConnectConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (toolkit: string) => connectConnector(toolkit),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: configKeys.connectorAccounts() });
    },
  });
}

export function useVerifyConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (accountId: string) => verifyConnectorAccount(accountId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: configKeys.connectorAccounts() });
    },
  });
}

export function useDeleteConnectorAccount() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (accountId: string) => deleteConnectorAccount(accountId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: configKeys.connectorAccounts() });
      void queryClient.invalidateQueries({ queryKey: configKeys.agentPrefix() });
      void queryClient.invalidateQueries({ queryKey: configKeys.agentsPrefix() });
    },
  });
}
