import type {
  BootstrapResponse,
  SessionFeatures,
  SessionLimits,
  SessionProject,
  SessionResponse,
} from "@/lib/types";
import { bootstrapSession as bootstrap, getSession as getCurrent } from "@/lib/contract";

/** Session contracts live in `@/lib/types`; re-exported here for existing imports. */
export type {
  BootstrapResponse,
  SessionFeatures,
  SessionLimits,
  SessionProject,
  SessionResponse,
};

/** Idempotent anonymous-owner bootstrap; sets the HttpOnly `sa_owner` cookie. */
export function bootstrapSession(): Promise<BootstrapResponse> {
  return bootstrap();
}

/** Current owner session; 401 `unauthenticated` means bootstrap is needed. */
export function getSession(): Promise<SessionResponse> {
  return getCurrent();
}
