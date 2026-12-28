import { deleteJson, getJson, patchJson, postJson, putJson } from "@/lib/api";
import type {
  AccountListResponse,
  Agent,
  AgentListResponse,
  AgentPatchBody,
  AgentSkillsPutResponse,
  ConnectorAccount,
  ConnectorConnectResponse,
  ConnectorDeleteResponse,
  ConnectorToolkit,
  ConnectorVerifyResponse,
  OwnerSkillDeleteResponse,
  OwnerSkillListResponse,
  ProviderListResponse,
  Schedule,
  ScheduleDeleteResponse,
  ScheduleInput,
  ScheduleListResponse,
  SchedulePatchBody,
  SchedulePreviewResponse,
  ScheduleRunNowResponse,
  SkillCatalogDetail,
  SkillCatalogListResponse,
  SkillFileContent,
  SkillInstallResponse,
  ToolGrant,
  ToolGrantsPutResponse,
  ToolkitListResponse,
} from "@/lib/types";

/**
 * Typed client for W2-F3 config pages (docs/api/04, docs/api/07):
 * agents + skills + tool grants, skills market/library, schedules,
 * providers (read-only lookups) and connectors.
 */

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const enc = encodeURIComponent;

/* Agents + tool grants ------------------------------------------------ */

export async function getProjectAgents(projectId: string): Promise<AgentListResponse> {
  return getJson<AgentListResponse>(`/api/projects/${enc(projectId)}/agents`);
}

export function getAgent(agentId: string): Promise<Agent> {
  return getJson<Agent>(`/api/agents/${enc(agentId)}`);
}

export function patchAgent(agentId: string, body: AgentPatchBody): Promise<Agent> {
  return patchJson<Agent>(`/api/agents/${enc(agentId)}`, body);
}

export function putAgentSkills(agentId: string, skillIds: string[]): Promise<AgentSkillsPutResponse> {
  return putJson<AgentSkillsPutResponse>(`/api/agents/${enc(agentId)}/skills`, {
    skill_ids: skillIds,
  });
}

export interface ToolGrantInput {
  kind: ToolGrant["kind"];
  connector_account_id: string | null;
  provider_config_id: string | null;
  tools: string[];
  write_policy: ToolGrant["write_policy"];
  enabled: boolean;
}

export function putToolGrants(agentId: string, grants: ToolGrantInput[]): Promise<ToolGrantsPutResponse> {
  return putJson<ToolGrantsPutResponse>(`/api/agents/${enc(agentId)}/tool-grants`, { grants });
}

/* Providers (read-only lookups) --------------------------------------- */

export function getProviders(kind: "llm" | "media"): Promise<ProviderListResponse> {
  return getJson<ProviderListResponse>(`/api/providers${query({ kind })}`);
}

/* Skills catalog + owner library -------------------------------------- */

export function getSkillCatalog(params: {
  category?: string;
  q?: string;
  limit?: number;
} = {}): Promise<SkillCatalogListResponse> {
  return getJson<SkillCatalogListResponse>(
    `/api/skills/catalog${query({ category: params.category, q: params.q, limit: params.limit ?? 100 })}`,
  );
}

export function getSkillCatalogItem(skillId: string): Promise<SkillCatalogDetail> {
  return getJson<SkillCatalogDetail>(`/api/skills/catalog/${enc(skillId)}`);
}

export function installSkill(skillId: string): Promise<SkillInstallResponse> {
  return postJson<SkillInstallResponse>(`/api/skills/catalog/${enc(skillId)}/install`, {});
}

export async function getInstalledSkills(): Promise<OwnerSkillListResponse> {
  return getJson<OwnerSkillListResponse>("/api/skills/installed");
}

export function uninstallSkill(ownerSkillId: string): Promise<OwnerSkillDeleteResponse> {
  return deleteJson<OwnerSkillDeleteResponse>(`/api/skills/installed/${enc(ownerSkillId)}`);
}

export function getOwnerSkillFile(ownerSkillId: string, path: string): Promise<SkillFileContent> {
  return getJson<SkillFileContent>(
    `/api/skills/installed/${enc(ownerSkillId)}/files/${enc(path)}`,
  );
}

/* Schedules ------------------------------------------------------------ */

export async function getSchedules(projectId: string): Promise<ScheduleListResponse> {
  return getJson<ScheduleListResponse>(`/api/projects/${enc(projectId)}/schedules${query({ limit: 100 })}`);
}

export function createSchedule(projectId: string, body: ScheduleInput): Promise<Schedule> {
  return postJson<Schedule>(`/api/projects/${enc(projectId)}/schedules`, body);
}

export function patchSchedule(scheduleId: string, body: SchedulePatchBody): Promise<Schedule> {
  return patchJson<Schedule>(`/api/schedules/${enc(scheduleId)}`, body);
}

export function deleteSchedule(scheduleId: string): Promise<ScheduleDeleteResponse> {
  return deleteJson<ScheduleDeleteResponse>(`/api/schedules/${enc(scheduleId)}`);
}

export function previewSchedule(
  cron: string,
  timezone: string,
  count = 5,
): Promise<SchedulePreviewResponse> {
  return postJson<SchedulePreviewResponse>("/api/schedules/preview", { cron, timezone, count });
}

export function runScheduleNow(scheduleId: string): Promise<ScheduleRunNowResponse> {
  return postJson<ScheduleRunNowResponse>(`/api/schedules/${enc(scheduleId)}/run-now`, {});
}

/* Connectors ----------------------------------------------------------- */

export async function getConnectorToolkits(): Promise<ConnectorToolkit[]> {
  const page = await getJson<ToolkitListResponse>("/api/connectors/toolkits");
  return page.items;
}

export async function getConnectorAccounts(): Promise<ConnectorAccount[]> {
  const page = await getJson<AccountListResponse>("/api/connectors/accounts");
  return page.items;
}

export function connectConnector(toolkit: string): Promise<ConnectorConnectResponse> {
  return postJson<ConnectorConnectResponse>("/api/connectors/accounts/connect", { toolkit });
}

export function verifyConnectorAccount(accountId: string): Promise<ConnectorVerifyResponse> {
  return postJson<ConnectorVerifyResponse>(`/api/connectors/accounts/${enc(accountId)}/verify`, {});
}

export function deleteConnectorAccount(accountId: string): Promise<ConnectorDeleteResponse> {
  return deleteJson<ConnectorDeleteResponse>(`/api/connectors/accounts/${enc(accountId)}`);
}
