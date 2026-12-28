import { vi } from "vitest";

export interface MockRequest {
  url: string;
  path: string;
  method: string;
  search: URLSearchParams;
  headers: Headers;
  body: unknown;
  signal?: AbortSignal;
}

export type MockHandler = (request: MockRequest) => Response | Promise<Response> | undefined;

export function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

export function apiError(
  status: number,
  code: string,
  message = code,
  requestId = "req_test",
): Response {
  return jsonResponse(
    { error: { code, message }, request_id: requestId },
    status,
    { "X-Request-Id": requestId },
  );
}

/** SSE response with optional initial frames; keeps the stream open for integrations. */
export function sseResponse(frames: string[] = [], options: { keepOpen?: boolean } = {}): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      if (!options.keepOpen) controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream; charset=utf-8" },
  });
}

export function sseEventFrame(input: {
  seq: number;
  type: string;
  projectId: string;
  conversationId?: string | null;
  ticketId?: string | null;
  data?: Record<string, unknown>;
}): string {
  const payload = {
    seq: input.seq,
    type: input.type,
    project_id: input.projectId,
    conversation_id: input.conversationId ?? null,
    ticket_id: input.ticketId ?? null,
    issue_id: null,
    created_at: `2026-12-28T04:00:${String(input.seq % 60).padStart(2, "0")}Z`,
    data: input.data ?? {},
  };
  return `id: ${input.seq}\nevent: ${input.type}\ndata: ${JSON.stringify(payload)}\n\n`;
}

export function sseHelloFrame(projectId: string, latestSeq = 0): string {
  return `event: hello\ndata: ${JSON.stringify({
    project_id: projectId,
    latest_seq: latestSeq,
    retained_from_seq: 1,
    replayed: false,
  })}\n\n`;
}

/** Stub global fetch with a handler; unhandled requests return a 500 mock error envelope. */
export function installFetch(handler: MockHandler) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl =
      typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const parsed = new URL(rawUrl, "http://localhost");
    const headers = new Headers(init?.headers);
    let body: unknown;
    if (typeof init?.body === "string" && init.body.length > 0) {
      try {
        body = JSON.parse(init.body) as unknown;
      } catch {
        body = init.body;
      }
    } else if (typeof FormData !== "undefined" && init?.body instanceof FormData) {
      body = init.body;
    }
    const request: MockRequest = {
      url: rawUrl,
      path: parsed.pathname,
      method: (init?.method ?? "GET").toUpperCase(),
      search: parsed.searchParams,
      headers,
      body,
      signal: init?.signal ?? undefined,
    };
    const response = await handler(request);
    if (!response) {
      return apiError(500, "mock_unhandled", `No mock handler for ${request.method} ${request.path}`);
    }
    return response;
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** Extract requests of a fetch mock (typed view for assertions). */
export function fetchCalls(fetchMock: ReturnType<typeof vi.fn>): Array<[string, RequestInit]> {
  return fetchMock.mock.calls as Array<[string, RequestInit]>;
}
