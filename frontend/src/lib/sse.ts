import { createParser, type EventSourceMessage } from "eventsource-parser";

/** SSE envelope from docs/api/10-events-sse.md §2. */
export interface ProjectEventEnvelope<T = Record<string, unknown>> {
  seq: number;
  type: string;
  project_id: string;
  conversation_id: string | null;
  ticket_id: string | null;
  issue_id: string | null;
  created_at: string;
  data: T;
}

export interface HelloPayload {
  project_id: string;
  latest_seq: number;
  retained_from_seq: number;
  replayed?: boolean;
}

export interface ResyncPayload {
  project_id: string;
  latest_seq: number;
  retained_from_seq: number;
  reason: string;
}

export type SseStatus =
  | "idle"
  | "connecting"
  | "open"
  | "reconnecting"
  | "resyncing"
  | "closed";

export interface SseRetryConfig {
  initialDelayMs?: number;
  maxDelayMs?: number;
  /**
   * Number of reconnects before the client stops. Defaults to `Infinity`
   * (keep reconnecting with capped exponential backoff until stopped).
   */
  maxAttempts?: number;
}

export interface SseClientOptions {
  /** Full events endpoint, e.g. `/api/projects/{pid}/events`. */
  url: string;
  projectId: string;
  /** Cursor from a REST snapshot; omitted when subscribing fresh. */
  initialLastEventId?: number | null;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number) => Promise<void>;
  retry?: SseRetryConfig;
  onHello?: (hello: HelloPayload) => void;
  onEvent: (event: ProjectEventEnvelope) => void;
  /**
   * Called after `event: resync`. Reload snapshots here and return the new
   * `latest_seq` cursor (or null to reconnect without a cursor). The client
   * reconnects with `Last-Event-ID` only after this resolves.
   */
  onResync: (resync: ResyncPayload) => Promise<number | null | void> | number | null | void;
  onStateChange?: (status: SseStatus) => void;
  onError?: (error: unknown) => void;
}

const DEFAULT_RETRY = {
  initialDelayMs: 500,
  maxDelayMs: 30_000,
  maxAttempts: Number.POSITIVE_INFINITY,
};

const defaultSleep = (ms: number) => {
  const { promise, resolve } = Promise.withResolvers<void>();
  setTimeout(resolve, ms);
  return promise;
};

/** Thrown when two consecutive resyncs arrive without any applied event. */
export class ResyncLoopError extends Error {
  constructor() {
    super("SSE resync loop: cursor is still outside the retention window after snapshot reload");
    this.name = "ResyncLoopError";
  }
}

interface ConnectionOutcome {
  kind: "resync";
  payload: ResyncPayload;
}

/**
 * Fetch-stream SSE client built on eventsource-parser (docs/api/10-events-sse.md).
 *
 * - Sends `Last-Event-ID` on every reconnect (the server prefers it over `after_seq`).
 * - Keeps the cursor from `envelope.seq`; ignores `seq <= lastEventId`.
 * - On `event: resync` it aborts the stream, awaits `onResync` (snapshot reload),
 *   then reconnects with the snapshot cursor instead of spinning.
 * - Two consecutive resyncs without any applied event stop the client.
 */
export class SseClient {
  private readonly opts: SseClientOptions;
  private readonly fetchImpl: typeof fetch;
  private readonly sleep: (ms: number) => Promise<void>;
  private readonly retry: Required<SseRetryConfig>;
  private lastEventId: number | null;
  private status: SseStatus = "idle";
  private stopped = true;
  private abortController: AbortController | null = null;
  private attempts = 0;
  private consecutiveResyncs = 0;
  private serverRetryMs: number | null = null;
  private wakeRetry: (() => void) | null = null;
  private lifecycleListenersAttached = false;
  private readonly handleOnline = () => {
    this.resetBackoffAndWake();
  };
  private readonly handleVisibilityChange = () => {
    if (typeof document !== "undefined" && document.visibilityState === "visible") {
      this.resetBackoffAndWake();
    }
  };

  constructor(opts: SseClientOptions) {
    this.opts = opts;
    // Call through globalThis: storing bare `fetch` and invoking it as
    // `this.fetchImpl(...)` would bind `this` to the client and throw
    // "Illegal invocation" in browsers.
    this.fetchImpl = opts.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.sleep = opts.sleep ?? defaultSleep;
    this.retry = { ...DEFAULT_RETRY, ...opts.retry };
    this.lastEventId = opts.initialLastEventId ?? null;
  }

  getLastEventId(): number | null {
    return this.lastEventId;
  }

  getStatus(): SseStatus {
    return this.status;
  }

  /** Starts the connection loop. Resolves when the client stops (stopped, resync loop, or retries exhausted). */
  async start(): Promise<void> {
    if (!this.stopped) return;
    this.stopped = false;
    this.attachLifecycleListeners();
    try {
      await this.loop();
    } finally {
      this.detachLifecycleListeners();
    }
  }

  stop(): void {
    this.stopped = true;
    this.abortController?.abort();
    this.abortController = null;
    this.detachLifecycleListeners();
    this.wakePendingRetry();
    this.setState("closed");
  }

  private attachLifecycleListeners(): void {
    if (this.lifecycleListenersAttached) return;
    if (typeof window === "undefined" || typeof window.addEventListener !== "function") return;
    window.addEventListener("online", this.handleOnline);
    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
      document.addEventListener("visibilitychange", this.handleVisibilityChange);
    }
    this.lifecycleListenersAttached = true;
  }

  private detachLifecycleListeners(): void {
    if (!this.lifecycleListenersAttached) return;
    window.removeEventListener("online", this.handleOnline);
    if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
      document.removeEventListener("visibilitychange", this.handleVisibilityChange);
    }
    this.lifecycleListenersAttached = false;
  }

  private wakePendingRetry(): void {
    const wake = this.wakeRetry;
    this.wakeRetry = null;
    wake?.();
  }

  /** Browser came back online / became visible: skip the remaining backoff and reset attempts. */
  private resetBackoffAndWake(): void {
    if (this.stopped) return;
    this.attempts = 0;
    this.wakePendingRetry();
  }

  private waitForRetry(ms: number): Promise<void> {
    const { promise, resolve } = Promise.withResolvers<void>();
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      if (this.wakeRetry === done) this.wakeRetry = null;
      resolve();
    };
    this.wakeRetry = done;
    Promise.resolve(this.sleep(ms)).then(done, done);
    return promise;
  }

  private setState(next: SseStatus): void {
    if (this.status === next) return;
    this.status = next;
    this.opts.onStateChange?.(next);
  }

  private async loop(): Promise<void> {
    while (!this.stopped) {
      this.setState(this.attempts === 0 ? "connecting" : "reconnecting");
      try {
        const outcome = await this.connectOnce();
        if (this.stopped) return;

        if (outcome?.kind === "resync") {
          this.consecutiveResyncs += 1;
          if (this.consecutiveResyncs > 1) {
            throw new ResyncLoopError();
          }
          this.setState("resyncing");
          try {
            const cursor = await this.opts.onResync(outcome.payload);
            if (typeof cursor === "number" && Number.isFinite(cursor)) {
              this.lastEventId = cursor;
            }
          } catch (error) {
            this.opts.onError?.(error);
            this.stopped = true;
            this.detachLifecycleListeners();
            this.setState("closed");
            return;
          }
          this.attempts = 0;
          continue;
        }

        // Clean EOF without resync is still a disconnect; retry with Last-Event-ID.
        throw new Error("SSE stream ended");
      } catch (error) {
        if (this.stopped) return;
        this.opts.onError?.(error);
        if (this.stopped) return;
        this.attempts += 1;
        const exhausted =
          Number.isFinite(this.retry.maxAttempts) && this.attempts > this.retry.maxAttempts;
        if (error instanceof ResyncLoopError || exhausted) {
          this.stopped = true;
          this.detachLifecycleListeners();
          this.setState("closed");
          return;
        }
        const baseDelay = this.serverRetryMs ?? this.retry.initialDelayMs;
        const delay = Math.min(
          baseDelay * 2 ** Math.min(this.attempts - 1, 30),
          this.retry.maxDelayMs,
        );
        this.setState("reconnecting");
        await this.waitForRetry(delay);
        if (this.stopped) return;
      }
    }
  }

  private async connectOnce(): Promise<ConnectionOutcome | null> {
    const controller = new AbortController();
    this.abortController = controller;
    const headers: Record<string, string> = { Accept: "text/event-stream" };
    if (this.lastEventId !== null) {
      headers["Last-Event-ID"] = String(this.lastEventId);
    }

    const response = await this.fetchImpl(this.opts.url, {
      method: "GET",
      headers,
      credentials: "include",
      cache: "no-store",
      signal: controller.signal,
    });

    if (!response.ok || !response.body) {
      throw new Error(`SSE request failed: ${response.status} ${response.statusText}`.trim());
    }

    this.setState("open");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pendingResync: ResyncPayload | null = null;

    const handleMessage = (message: EventSourceMessage) => {
      const eventName = message.event ?? "message";
      if (eventName === "hello") {
        const hello = safeJson<HelloPayload>(message.data);
        if (hello) this.opts.onHello?.(hello);
        return;
      }
      if (eventName === "resync") {
        const resync = safeJson<ResyncPayload>(message.data);
        if (resync) pendingResync = resync;
        return;
      }
      let envelope: ProjectEventEnvelope;
      try {
        envelope = JSON.parse(message.data) as ProjectEventEnvelope;
      } catch (error) {
        this.opts.onError?.(error);
        return;
      }
      if (typeof envelope.seq !== "number" || !Number.isFinite(envelope.seq)) {
        this.opts.onError?.(new Error("SSE frame missing numeric envelope.seq"));
        return;
      }
      if (this.lastEventId !== null && envelope.seq <= this.lastEventId) {
        return; // dedupe / out-of-order guard
      }
      this.lastEventId = envelope.seq;
      this.consecutiveResyncs = 0;
      this.opts.onEvent(envelope);
    };

    const parser = createParser({
      onEvent: handleMessage,
      onRetry: (ms) => {
        if (Number.isFinite(ms) && ms >= 0) this.serverRetryMs = ms;
      },
      onError: (error) => this.opts.onError?.(error),
    });

    try {
      while (!pendingResync) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) parser.feed(decoder.decode(value, { stream: true }));
      }
      if (!pendingResync) parser.feed(decoder.decode());
    } catch (error) {
      if (controller.signal.aborted && this.stopped) return null;
      throw error;
    } finally {
      reader.releaseLock();
      if (this.abortController === controller) this.abortController = null;
    }

    if (pendingResync) {
      controller.abort();
      return { kind: "resync", payload: pendingResync };
    }
    return null;
  }
}

function safeJson<T>(raw: string): T | null {
  try {
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}
