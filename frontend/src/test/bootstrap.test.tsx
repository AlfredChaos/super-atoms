import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BootstrapGate } from "@/components/BootstrapGate";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type { SessionResponse } from "@/lib/types";
import { apiError, fetchCalls, installFetch, jsonResponse } from "./mock-api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const SESSION: SessionResponse = {
  authenticated: true,
  default_project_id: "p_1",
  project_count: 1,
  system_provider_ok: true,
  features: { demo_tools: false, aigc: "mock", custom_agents: false },
  limits: {
    message_chars: 16000,
    conversation_queue: 20,
    message_attachments: 4,
    quota_enforcement: "placeholder",
  },
};

const BOOTSTRAP = {
  owner_created: true,
  authenticated: true,
  default_project: { id: "p_1", key: "SA", name: "未命名项目", is_default: true },
  projects: [{ id: "p_1", key: "SA", name: "未命名项目", is_default: true }],
  system_provider_ok: true,
  features: SESSION.features,
  limits: SESSION.limits,
};

function renderGate(children: ReactNode, props: { enabled?: boolean } = {}) {
  const queryClient = createQueryClient();
  const result = render(
    <QueryClientProvider client={queryClient}>
      <BootstrapGate {...props}>{children}</BootstrapGate>
    </QueryClientProvider>,
  );
  return { queryClient, ...result };
}

describe("BootstrapGate", () => {
  it("is enabled by default: calls POST /api/session/bootstrap then GET /api/session and caches the session", async () => {
    const fetchMock = installFetch((request) => {
      if (request.method === "POST" && request.path === "/api/session/bootstrap") {
        return jsonResponse(BOOTSTRAP);
      }
      if (request.method === "GET" && request.path === "/api/session") {
        return jsonResponse(SESSION);
      }
      return undefined;
    });

    const { queryClient } = renderGate(<span>ready shell</span>);

    expect(await screen.findByText("ready shell")).toBeInTheDocument();
    const calls = fetchCalls(fetchMock);
    expect(calls).toHaveLength(2);
    expect(calls[0][0]).toBe("/api/session/bootstrap");
    expect(calls[0][1].method).toBe("POST");
    expect(calls[0][1].credentials).toBe("include");
    expect(calls[1][0]).toBe("/api/session");
    expect(calls[1][1].method).toBe("GET");
    expect(calls[1][1].credentials).toBe("include");
    expect(queryClient.getQueryData(qk.session)).toEqual(SESSION);
  });

  it("can be disabled explicitly (or with VITE_BOOTSTRAP=0) for static preview", () => {
    const fetchMock = installFetch(() => undefined);

    renderGate(<span>static shell</span>, { enabled: false });

    expect(screen.getByText("static shell")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the 503 provider_not_configured page when bootstrap reports a missing provider", async () => {
    const fetchMock = installFetch((request) => {
      if (request.path === "/api/session/bootstrap") {
        return apiError(503, "provider_not_configured", "system default provider missing", "req_boot");
      }
      return undefined;
    });

    renderGate(<span>ready shell</span>);

    expect(await screen.findByTestId("provider-error-page")).toBeInTheDocument();
    expect(screen.getByText("系统 Provider 尚未配置")).toBeInTheDocument();
    expect(screen.getByText("provider_not_configured")).toBeInTheDocument();
    expect(screen.queryByText("ready shell")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows the 401 session error state when GET /api/session rejects the cookie", async () => {
    installFetch((request) => {
      if (request.path === "/api/session/bootstrap") return jsonResponse(BOOTSTRAP);
      if (request.path === "/api/session") {
        return apiError(401, "unauthenticated", "no valid owner cookie");
      }
      return undefined;
    });

    renderGate(<span>ready shell</span>);

    expect(await screen.findByTestId("bootstrap-error-page")).toBeInTheDocument();
    expect(screen.getByText("会话未建立")).toBeInTheDocument();
    expect(screen.getByText("401")).toBeInTheDocument();
    expect(screen.getByText("unauthenticated")).toBeInTheDocument();
  });

  it("shows a retryable network error state and retries bootstrap", async () => {
    let attempts = 0;
    const fetchMock = installFetch((request) => {
      if (request.path === "/api/session/bootstrap") {
        attempts += 1;
        if (attempts === 1) throw new TypeError("Failed to fetch");
        return jsonResponse(BOOTSTRAP);
      }
      if (request.path === "/api/session") return jsonResponse(SESSION);
      return undefined;
    });

    renderGate(<span>ready shell</span>);

    expect(await screen.findByTestId("bootstrap-error-page")).toBeInTheDocument();
    expect(screen.getByText("无法启动工作区")).toBeInTheDocument();
    expect(screen.getByText("网络错误")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /重试/ }));
    expect(await screen.findByText("ready shell")).toBeInTheDocument();
    expect(attempts).toBe(2);
    expect(fetchMock).toHaveBeenCalled();
  });
});
