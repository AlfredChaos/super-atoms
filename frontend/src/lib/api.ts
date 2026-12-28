/**
 * Minimal fetch wrapper for the frozen `/api` contract (docs/api/README.md,
 * docs/api/01-auth-session.md):
 * - always sends the `sa_owner` cookie (`credentials: "include"`)
 * - JSON request/response helpers
 * - normalizes the error envelope `{"error":{code,message,details?},"request_id"}`
 *   into a single `ApiError`
 * - optionally forwards a caller-supplied `X-Request-Id`
 */

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: unknown;
  };
  request_id: string | null;
}

export interface ApiErrorInit {
  status: number;
  code: string;
  message: string;
  details?: unknown;
  requestId?: string | null;
  cause?: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;
  readonly requestId: string | null;

  constructor(init: ApiErrorInit) {
    super(init.message, init.cause === undefined ? undefined : { cause: init.cause });
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.details = init.details;
    this.requestId = init.requestId ?? null;
  }

  /** System provider missing / disabled — render the 503 provider error page. */
  get isProviderNotConfigured(): boolean {
    return this.code === "provider_not_configured" || this.status === 503;
  }

  get isUnauthenticated(): boolean {
    return this.status === 401 || this.code === "unauthenticated";
  }
}

export interface ApiRequestOptions extends RequestInit {
  /** Optional caller-generated request id, forwarded as `X-Request-Id`. */
  requestId?: string;
}

/** Extract a valid error envelope from an arbitrary parsed JSON value. */
export function parseErrorEnvelope(payload: unknown): ApiErrorEnvelope | null {
  if (!payload || typeof payload !== "object") return null;
  const record = payload as Record<string, unknown>;
  const rawError = record.error;
  if (!rawError || typeof rawError !== "object") return null;
  const error = rawError as Record<string, unknown>;
  if (typeof error.code !== "string" || typeof error.message !== "string") return null;
  const requestId = typeof record.request_id === "string" ? record.request_id : null;
  return {
    error: {
      code: error.code,
      message: error.message,
      ...(error.details !== undefined ? { details: error.details } : {}),
    },
    request_id: requestId,
  };
}

async function readBody(response: Response): Promise<unknown> {
  if (response.status === 204) return undefined;
  const text = await response.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

/**
 * `fetch` wrapper that throws a normalized `ApiError` for network failures and
 * non-2xx responses (including the frozen error envelope).
 */
export async function apiFetch<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const { requestId, ...init } = options;
  const headers = new Headers(init.headers);
  if (init.body !== undefined && init.body !== null && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (requestId) {
    headers.set("X-Request-Id", requestId);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers,
      credentials: init.credentials ?? "include",
    });
  } catch (cause) {
    throw new ApiError({
      status: 0,
      code: "network_error",
      message: "无法连接服务器，请检查网络后重试",
      cause,
    });
  }

  const payload = await readBody(response);
  const headerRequestId = response.headers.get("X-Request-Id");

  if (!response.ok) {
    const envelope = parseErrorEnvelope(payload);
    if (envelope) {
      throw new ApiError({
        status: response.status,
        code: envelope.error.code,
        message: envelope.error.message,
        details: envelope.error.details,
        requestId: envelope.request_id ?? headerRequestId,
      });
    }
    const fallbackMessage =
      typeof payload === "string" && payload.trim().length > 0
        ? payload.slice(0, 200)
        : response.statusText || `Request failed with HTTP ${response.status}`;
    throw new ApiError({
      status: response.status,
      code: `http_${response.status}`,
      message: fallbackMessage,
      requestId: headerRequestId,
    });
  }

  return payload as T;
}

export function getJson<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  return apiFetch<T>(path, { ...options, method: "GET" });
}

export function postJson<T>(
  path: string,
  body?: unknown,
  options: ApiRequestOptions = {},
): Promise<T> {
  return apiFetch<T>(path, {
    ...options,
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function patchJson<T>(
  path: string,
  body: unknown,
  options: ApiRequestOptions = {},
): Promise<T> {
  return apiFetch<T>(path, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function putJson<T>(
  path: string,
  body: unknown,
  options: ApiRequestOptions = {},
): Promise<T> {
  return apiFetch<T>(path, {
    ...options,
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function deleteJson<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  return apiFetch<T>(path, { ...options, method: "DELETE" });
}
