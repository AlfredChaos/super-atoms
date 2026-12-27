export interface MockFrame {
  chunk: string;
  delayMs?: number;
}

export interface MockSseConnection {
  frames: MockFrame[];
  /** Keep the stream open after the last frame (aborted by the client signal). */
  keepOpen?: boolean;
}

export interface RecordedSseRequest {
  url: string;
  headers: Record<string, string>;
}

export interface MockSseTransport {
  fetchImpl: typeof fetch;
  requests: RecordedSseRequest[];
}

export function sseFrame(opts: { id?: number | string; event?: string; data: string }): string {
  const lines: string[] = [];
  if (opts.id !== undefined) lines.push(`id: ${opts.id}`);
  if (opts.event) lines.push(`event: ${opts.event}`);
  for (const part of opts.data.split("\n")) lines.push(`data: ${part}`);
  return `${lines.join("\n")}\n\n`;
}

const sleep = (ms: number) => {
  const { promise, resolve } = Promise.withResolvers<void>();
  setTimeout(resolve, ms);
  return promise;
};

/**
 * Scripted in-memory SSE endpoint used by the demo and by tests. Each fetch
 * call consumes the next scripted connection (clamped to the last one) and
 * records the request headers so `Last-Event-ID` can be asserted.
 */
export function createMockSseFetch(script: MockSseConnection[]): MockSseTransport {
  const requests: RecordedSseRequest[] = [];
  const encoder = new TextEncoder();

  const fetchImpl: typeof fetch = async (input, init) => {
    const headers = new Headers(init?.headers);
    requests.push({
      url: String(input),
      headers: Object.fromEntries(headers.entries()),
    });
    const connection = script[Math.min(requests.length - 1, script.length - 1)] ?? {
      frames: [],
    };
    const signal = init?.signal;

    const body = new ReadableStream<Uint8Array>({
      async start(controller) {
        let aborted = false;
        const onAbort = () => {
          aborted = true;
          try {
            controller.error(new DOMException("Aborted", "AbortError"));
          } catch {
            // stream already closed
          }
        };
        if (signal?.aborted) {
          onAbort();
          return;
        }
        signal?.addEventListener("abort", onAbort, { once: true });

        try {
          for (const frame of connection.frames) {
            if (aborted) return;
            if (frame.delayMs) await sleep(frame.delayMs);
            if (aborted) return;
            controller.enqueue(encoder.encode(frame.chunk));
          }
          if (!aborted && connection.keepOpen) {
            const { promise, resolve } = Promise.withResolvers<void>();
            if (signal?.aborted) resolve();
            else signal?.addEventListener("abort", () => resolve(), { once: true });
            await promise;
          }
          if (!aborted) controller.close();
        } catch {
          // stream was aborted between checks
        } finally {
          signal?.removeEventListener("abort", onAbort);
        }
      },
    });

    return new Response(body, {
      status: 200,
      headers: { "Content-Type": "text/event-stream; charset=utf-8" },
    });
  };

  return { fetchImpl, requests };
}
