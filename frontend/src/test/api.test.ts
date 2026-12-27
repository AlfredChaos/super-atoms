import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  apiFetch,
  deleteJson,
  getJson,
  parseErrorEnvelope,
  patchJson,
  postJson,
} from "@/lib/api";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("parseErrorEnvelope", () => {
  it("extracts the frozen error envelope shape", () => {
    expect(
      parseErrorEnvelope({
        error: { code: "provider_not_configured", message: "system default provider missing", details: { kind: "llm" } },
        request_id: "req_1",
      }),
    ).toEqual({
      error: {
        code: "provider_not_configured",
        message: "system default provider missing",
        details: { kind: "llm" },
      },
      request_id: "req_1",
    });
  });

  it("ignores payloads without a valid error object", () => {
    expect(parseErrorEnvelope(null)).toBeNull();
    expect(parseErrorEnvelope("oops")).toBeNull();
    expect(parseErrorEnvelope({ error: "bad" })).toBeNull();
    expect(parseErrorEnvelope({ error: { code: "x" } })).toBeNull();
    expect(parseErrorEnvelope({ message: "no error" })).toBeNull();
  });
});

describe("apiFetch error handling", () => {
  it("throws ApiError from the error envelope with request_id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "request_already_answered",
            message: "request already answered",
            details: { request_id: "r_1" },
          },
          request_id: "req_env",
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const error = await getJson("/api/requests/r_1/respond").catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(409);
    expect(apiError.code).toBe("request_already_answered");
    expect(apiError.message).toBe("request already answered");
    expect(apiError.details).toEqual({ request_id: "r_1" });
    expect(apiError.requestId).toBe("req_env");
    expect(apiError.isUnauthenticated).toBe(false);
  });

  it("marks 503 provider_not_configured and 401 unauthenticated", async () => {
    const providerError = new ApiError({
      status: 503,
      code: "provider_not_configured",
      message: "system default provider missing",
      requestId: "req_2",
    });
    expect(providerError.isProviderNotConfigured).toBe(true);
    expect(providerError.isUnauthenticated).toBe(false);

    const unauthenticated = new ApiError({
      status: 401,
      code: "unauthenticated",
      message: "no owner cookie",
    });
    expect(unauthenticated.isUnauthenticated).toBe(true);
    expect(unauthenticated.requestId).toBeNull();
  });

  it("falls back to http_<status> when the body has no envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("gateway down", {
          status: 502,
          statusText: "Bad Gateway",
          headers: { "X-Request-Id": "hdr_req" },
        }),
      ),
    );

    const error = (await getJson("/api/x").catch((cause: unknown) => cause)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(502);
    expect(error.code).toBe("http_502");
    expect(error.message).toBe("gateway down");
    expect(error.requestId).toBe("hdr_req");
  });

  it("wraps network failures as status 0 network_error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    const error = (await getJson("/api/x").catch((cause: unknown) => cause)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.code).toBe("network_error");
    expect(error.cause).toBeInstanceOf(TypeError);
  });
});

describe("json helpers", () => {
  it("sends cookies, JSON body, and an optional X-Request-Id; parses JSON response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await postJson<{ ok: boolean }>(
      "/api/projects/p_1/messages",
      { content: "你好" },
      { requestId: "req_client_1" },
    );
    expect(result).toEqual({ ok: true });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/projects/p_1/messages");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(init.body).toBe(JSON.stringify({ content: "你好" }));
    const headers = new Headers(init.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("Accept")).toBe("application/json");
    expect(headers.get("X-Request-Id")).toBe("req_client_1");
  });

  it("handles 204 no-content responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    await expect(deleteJson("/api/schedules/s_1")).resolves.toBeUndefined();
  });

  it("supports getJson and patchJson methods", async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await getJson("/api/home");
    await patchJson("/api/projects/p_1", { name: "新名字" });
    await apiFetch("/api/custom", { method: "PUT" });

    const methods = fetchMock.mock.calls.map(([, init]) => (init as RequestInit).method);
    expect(methods).toEqual(["GET", "PATCH", "PUT"]);
  });
});
