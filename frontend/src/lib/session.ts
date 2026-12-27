import { getJson, postJson } from "@/lib/api";

/** `POST /api/session/bootstrap` 200 payload (docs/api/01-auth-session.md §2). */
export interface SessionProject {
  id: string;
  key: string;
  name: string;
  is_default: boolean;
  default_branch?: string;
  status?: string;
  priority?: string;
}

export interface SessionFeatures {
  demo_tools: boolean;
  aigc: string;
  custom_agents: boolean;
}

export interface SessionLimits {
  message_chars: number;
  conversation_queue: number;
  message_attachments: number;
  quota_enforcement: string;
}

export interface BootstrapResponse {
  owner_created: boolean;
  authenticated: boolean;
  default_project: SessionProject;
  projects: SessionProject[];
  system_provider_ok: boolean;
  features: SessionFeatures;
  limits: SessionLimits;
}

export interface SessionResponse {
  authenticated: boolean;
  default_project_id: string;
  project_count: number;
  system_provider_ok: boolean;
  features: SessionFeatures;
  limits: SessionLimits;
}

/** Idempotent anonymous-owner bootstrap; sets the HttpOnly `sa_owner` cookie. */
export function bootstrapSession(): Promise<BootstrapResponse> {
  return postJson<BootstrapResponse>("/api/session/bootstrap", {});
}

/** Current owner session; 401 `unauthenticated` means bootstrap is needed. */
export function getSession(): Promise<SessionResponse> {
  return getJson<SessionResponse>("/api/session");
}
