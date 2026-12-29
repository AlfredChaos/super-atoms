import { waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SseClient, type ProjectEventEnvelope, type SseStatus } from "@/lib/sse";
import { createMockSseFetch, sseFrame, type MockSseConnection } from "./mock-sse";

const PROJECT = "p_test";

function eventFrame(seq: number, type = "message.updated", data: Record<string, unknown> = {}) {
  const payload: ProjectEventEnvelope = {
    seq,
    type,
    project_id: PROJECT,
    conversation_id: "c_1",
    ticket_id: null,
    issue_id: null,
    created_at: `2026-12-28T04:00:${String(seq % 60).padStart(2, "0")}Z`,
    data,
  };
  return sseFrame({ id: seq, event: type, data: JSON.stringify(payload) });
}

const helloFrame = (latest_seq: number, retained_from_seq = 1) =>
  sseFrame({
    event: "hello",
    data: JSON.stringify({
      project_id: PROJECT,
      latest_seq,
      retained_from_seq,
      replayed: false,
    }),
  });

const resyncFrame = (latest_seq: number, retained_from_seq = 50) =>
  sseFrame({
    event: "resync",
    data: JSON.stringify({
      project_id: PROJECT,
      latest_seq,
      retained_from_seq,
      reason: "cursor_expired",
    }),
  });

const fastSleep = vi.fn().mockResolvedValue(undefined);

describe("SseClient", () => {
  it("reconnects with Last-Event-ID, reloads snapshots on resync, then reconnects with the snapshot cursor", async () => {
    const script: MockSseConnection[] = [
      {
        frames: [
          { chunk: helloFrame(40) },
          { chunk: eventFrame(41, "message.created") },
          { chunk: eventFrame(42, "bot.status") },
        ],
      },
      {
        frames: [
          { chunk: eventFrame(41, "message.created") }, // duplicate: must be dropped
          { chunk: `: ping\n\n${eventFrame(43, "card.created")}` },
          { chunk: resyncFrame(60, 50) },
        ],
      },
      {
        frames: [
          { chunk: helloFrame(100, 50) },
          { chunk: eventFrame(101, "bot.status") },
        ],
      },
    ];
    const transport = createMockSseFetch(script);
    const received: number[] = [];
    const states: SseStatus[] = [];
    const errors: unknown[] = [];
    const onResync = vi.fn(async () => 100);

    let client: SseClient;
    client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      initialLastEventId: 40,
      fetchImpl: transport.fetchImpl,
      sleep: fastSleep,
      retry: { initialDelayMs: 1, maxAttempts: 5 },
      onStateChange: (status) => states.push(status),
      onHello: vi.fn(),
      onEvent: (event) => {
        received.push(event.seq);
        if (event.seq === 101) client.stop();
      },
      onResync,
      onError: (error) => errors.push(error),
    });

    await client.start();

    expect(received).toEqual([41, 42, 43, 101]);
    expect(onResync).toHaveBeenCalledTimes(1);
    expect(onResync).toHaveBeenCalledWith(
      expect.objectContaining({ project_id: PROJECT, latest_seq: 60, reason: "cursor_expired" }),
    );
    expect(transport.requests).toHaveLength(3);
    expect(transport.requests[0].headers["last-event-id"]).toBe("40");
    expect(transport.requests[1].headers["last-event-id"]).toBe("42");
    expect(transport.requests[2].headers["last-event-id"]).toBe("100");
    expect(transport.requests.every((req) => !req.url.includes("after_seq"))).toBe(true);
    expect(states).toContain("connecting");
    expect(states).toContain("reconnecting");
    expect(states).toContain("resyncing");
    expect(states[states.length - 1]).toBe("closed");
    // The stream EOF before reconnect is an error surfaced through onError.
    expect(errors.length).toBeGreaterThanOrEqual(1);
    expect(client.getLastEventId()).toBe(101);
  });

  it("stops after two consecutive resyncs without applying any event", async () => {
    const transport = createMockSseFetch([
      { frames: [{ chunk: resyncFrame(60, 50) }] },
      { frames: [{ chunk: resyncFrame(60, 50) }] },
    ]);
    const onResync = vi.fn(async () => 50);
    const errors: unknown[] = [];
    const client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      initialLastEventId: 10,
      fetchImpl: transport.fetchImpl,
      sleep: fastSleep,
      retry: { initialDelayMs: 1, maxAttempts: 5 },
      onEvent: vi.fn(),
      onResync,
      onError: (error) => errors.push(error),
    });

    await client.start();

    expect(onResync).toHaveBeenCalledTimes(1);
    expect(transport.requests).toHaveLength(2);
    expect(client.getStatus()).toBe("closed");
    expect(
      errors.some((error) => error instanceof Error && /resync loop/i.test(error.message)),
    ).toBe(true);
  });

  it("ignores events with seq <= lastEventId inside a stream", async () => {
    const transport = createMockSseFetch([
      {
        frames: [
          {
            chunk: [
              eventFrame(5, "message.updated", { text: "five" }),
              eventFrame(4, "message.updated", { text: "four-late" }),
              eventFrame(5, "message.updated", { text: "five-again" }),
              eventFrame(6, "message.updated", { text: "six" }),
            ].join(""),
          },
        ],
      },
    ]);
    const received: Array<{ seq: number; data: unknown }> = [];
    let client: SseClient;
    client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      fetchImpl: transport.fetchImpl,
      sleep: fastSleep,
      retry: { maxAttempts: 0 },
      onEvent: (event) => {
        received.push({ seq: event.seq, data: event.data });
        if (event.seq === 6) client.stop();
      },
      onResync: vi.fn(),
    });

    await client.start();

    expect(received).toEqual([
      { seq: 5, data: { text: "five" } },
      { seq: 6, data: { text: "six" } },
    ]);
    expect(transport.requests[0].headers["last-event-id"]).toBeUndefined();
  });

  it("invokes the global fetch with globalThis as receiver when no fetchImpl is provided", async () => {
    const hello = helloFrame(1);
    const fetchMock = vi.fn(async function (this: unknown) {
      if (this !== globalThis) throw new TypeError("Illegal invocation");
      const encoder = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(encoder.encode(hello));
          controller.close();
        },
      });
      return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    let client: SseClient;
    client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      sleep: fastSleep,
      retry: { maxAttempts: 0 },
      onHello: () => client.stop(),
      onEvent: vi.fn(),
      onResync: vi.fn(),
    });
    await client.start();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(client.getStatus()).toBe("closed");
    vi.unstubAllGlobals();
  });

  it("stops retrying after maxAttempts when every connection ends", async () => {
    const transport = createMockSseFetch([{ frames: [] }]);
    const errors: unknown[] = [];
    const client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      fetchImpl: transport.fetchImpl,
      sleep: fastSleep,
      retry: { initialDelayMs: 1, maxAttempts: 2 },
      onEvent: vi.fn(),
      onResync: vi.fn(),
      onError: (error) => errors.push(error),
    });

    await client.start();

    // 1 initial connection + 2 retries
    expect(transport.requests).toHaveLength(3);
    expect(errors).toHaveLength(3);
    expect(client.getStatus()).toBe("closed");
  });

  it("keeps retrying past the old 5-attempt limit by default with backoff capped at maxDelayMs", async () => {
    const transport = createMockSseFetch([{ frames: [] }]);
    const delays: number[] = [];
    const errors: unknown[] = [];
    let client: SseClient;
    client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      fetchImpl: transport.fetchImpl,
      sleep: vi.fn(async (ms: number) => {
        delays.push(ms);
      }),
      retry: { initialDelayMs: 500, maxDelayMs: 30_000 },
      onEvent: vi.fn(),
      onResync: vi.fn(),
      onError: (error) => {
        errors.push(error);
        if (errors.length >= 9) client.stop();
      },
    });

    await client.start();

    // Default maxAttempts is unbounded: 9 failed connections (old limit was 6).
    expect(transport.requests).toHaveLength(9);
    expect(delays).toEqual([500, 1000, 2000, 4000, 8000, 16000, 30000, 30000]);
    expect(client.getStatus()).toBe("closed");
  });

  it("reconnects immediately and resets backoff on online and visibilitychange", async () => {
    const transport = createMockSseFetch([{ frames: [] }]);
    const pending: Array<{ ms: number; resolve: () => void }> = [];
    const sleep = vi.fn((ms: number) => {
      const { promise, resolve } = Promise.withResolvers<void>();
      pending.push({ ms, resolve });
      return promise;
    });
    const client = new SseClient({
      url: `/api/projects/${PROJECT}/events`,
      projectId: PROJECT,
      fetchImpl: transport.fetchImpl,
      sleep,
      retry: { initialDelayMs: 500, maxDelayMs: 30_000 },
      onEvent: vi.fn(),
      onResync: vi.fn(),
    });
    const originalVisibility = Object.getOwnPropertyDescriptor(document, "visibilityState");

    try {
      const started = client.start();
      await waitFor(() => expect(transport.requests).toHaveLength(1));
      await waitFor(() => expect(pending).toHaveLength(1));
      expect(pending[0].ms).toBe(500);

      // Coming back online skips the remaining delay and resets attempts.
      window.dispatchEvent(new Event("online"));
      await waitFor(() => expect(transport.requests).toHaveLength(2));
      await waitFor(() => expect(pending).toHaveLength(2));
      expect(pending[1].ms).toBe(500);

      // Returning to a visible tab does the same.
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        value: "visible",
      });
      document.dispatchEvent(new Event("visibilitychange"));
      await waitFor(() => expect(transport.requests).toHaveLength(3));
      await waitFor(() => expect(pending).toHaveLength(3));
      expect(pending[2].ms).toBe(500);

      client.stop();
      await started;
      expect(client.getStatus()).toBe("closed");
    } finally {
      if (originalVisibility) {
        Object.defineProperty(document, "visibilityState", originalVisibility);
      } else {
        Reflect.deleteProperty(document, "visibilityState");
      }
    }
  });
});
