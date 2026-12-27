import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BootstrapGate } from "@/components/BootstrapGate";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("BootstrapGate placeholder", () => {
  it("is disabled by default and does not call the API", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    render(
      <BootstrapGate>
        <span>static shell</span>
      </BootstrapGate>,
    );

    expect(screen.getByText("static shell")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the 503 provider error skeleton when bootstrap returns provider_not_configured", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "provider_not_configured",
            message: "system default provider missing",
          },
          request_id: "req_boot",
        }),
        { status: 503, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(
      <BootstrapGate enabled>
        <span>ready shell</span>
      </BootstrapGate>,
    );

    expect(await screen.findByTestId("provider-error-page")).toBeInTheDocument();
    expect(screen.getByText("系统 Provider 尚未配置")).toBeInTheDocument();
    expect(screen.getByText("provider_not_configured")).toBeInTheDocument();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/session/bootstrap");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
  });

  it("renders children after a successful bootstrap", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            owner_created: true,
            authenticated: true,
            default_project: { id: "p_1", key: "SA", name: "未命名项目", is_default: true },
            projects: [],
            system_provider_ok: true,
            features: { demo_tools: false, aigc: "mock", custom_agents: false },
            limits: {
              message_chars: 16000,
              conversation_queue: 20,
              message_attachments: 4,
              quota_enforcement: "placeholder",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    render(
      <BootstrapGate enabled>
        <span>ready shell</span>
      </BootstrapGate>,
    );

    expect(await screen.findByText("ready shell")).toBeInTheDocument();
  });
});
