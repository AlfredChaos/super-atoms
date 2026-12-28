import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import AgentsPage from "@/pages/AgentsPage";
import ConnectorsPage from "@/pages/ConnectorsPage";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type { Agent, ConnectorAccount } from "@/lib/types";
import { PROJECT, SESSION } from "./fixtures";
import {
  AGENT_LIST,
  CONNECTOR_ACCOUNTS,
  CONNECTOR_TOOLKITS,
} from "./config-fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

interface ConnectorsMockState {
  accounts: ConnectorAccount[];
  agents: Agent[];
  connectErrors: Record<string, (request: MockRequest) => Response>;
  deleteErrors: Record<string, (request: MockRequest) => Response>;
}

function installConnectorsApi(state: ConnectorsMockState) {
  return installFetch((request) => {
    const { method, path } = request;

    if (method === "GET" && path === "/api/projects") {
      return jsonResponse({ items: [PROJECT], next_cursor: null });
    }
    if (method === "GET" && path === "/api/projects/demo/agents") {
      return jsonResponse({
        items: state.agents.map(({ tool_grants: _grants, ...summary }) => summary),
      });
    }
    if (method === "GET" && path.startsWith("/api/agents/")) {
      const agentId = decodeURIComponent(path.split("/")[3] ?? "");
      const agent = state.agents.find((item) => item.id === agentId);
      return agent ? jsonResponse(agent) : apiError(404, "agent_not_found");
    }
    if (method === "GET" && path === "/api/connectors/toolkits") {
      return jsonResponse({ items: CONNECTOR_TOOLKITS });
    }
    if (method === "GET" && path === "/api/connectors/accounts") {
      return jsonResponse({ items: state.accounts });
    }
    if (method === "GET" && path === "/api/providers") {
      return jsonResponse({
        kind: request.search.get("kind") ?? "llm",
        items: [],
        system_default_provider_id: null,
        owner_default_provider_id: null,
      });
    }
    if (method === "GET" && path === "/api/skills/installed") {
      return jsonResponse({ items: [] });
    }
    if (method === "POST" && path === "/api/connectors/accounts/connect") {
      const body = (request.body ?? {}) as { toolkit?: string };
      const toolkit = body.toolkit ?? "";
      const errorFactory = state.connectErrors[toolkit];
      if (errorFactory) return errorFactory(request);
      if (toolkit === "gmail") {
        const account: ConnectorAccount = {
          id: "ca_gmail_new",
          toolkit: "gmail",
          display_name: "mock.gmail.new@example.com（mock）",
          external_account_id: "mock_gmail_new",
          status: "connected",
          scopes: ["gmail.readonly"],
          is_mock: true,
          metadata: {},
          created_at: "2026-12-28T06:00:00Z",
          updated_at: "2026-12-28T06:00:00Z",
        };
        state.accounts = [...state.accounts, account];
        return jsonResponse({ mode: "mock", account, auth_url: null }, 201);
      }
      if (toolkit === "slack") {
        return jsonResponse(
          {
            mode: "oauth",
            request_id: "r_oauth_1",
            card_id: "card_oauth_1",
            auth_url: "https://example.test/oauth/authorize?state=state-123",
            expires_at: "2026-12-28T07:00:00Z",
          },
          202,
        );
      }
      if (toolkit === "google_calendar") {
        return apiError(503, "connector_unavailable", "Composio is not configured");
      }
      return apiError(422, "unsupported_toolkit");
    }
    if (method === "POST" && /^\/api\/connectors\/accounts\/[^/]+\/verify$/.test(path)) {
      const accountId = decodeURIComponent(path.split("/")[4] ?? "");
      const account = state.accounts.find((item) => item.id === accountId);
      if (!account) return apiError(404, "connector_account_not_found");
      if (account.toolkit === "slack") {
        return jsonResponse({
          ok: false,
          checked_at: "2026-12-28T06:20:00Z",
          error: { code: "connector_auth_failed", message: "MCP probe failed" },
        });
      }
      return jsonResponse({ ok: true, checked_at: "2026-12-28T06:20:00Z" });
    }
    if (method === "DELETE" && /^\/api\/connectors\/accounts\/[^/]+$/.test(path)) {
      const accountId = decodeURIComponent(path.split("/")[4] ?? "");
      const errorFactory = state.deleteErrors[accountId];
      if (errorFactory) return errorFactory(request);
      const account = state.accounts.find((item) => item.id === accountId);
      if (!account) return apiError(404, "connector_account_not_found");
      const affected = new Set<string>();
      for (const agent of state.agents) {
        const before = (agent.tool_grants ?? []).length;
        agent.tool_grants = (agent.tool_grants ?? []).filter(
          (grant) => !(grant.kind === "connector" && grant.connector_account_id === accountId),
        );
        if ((agent.tool_grants ?? []).length !== before) affected.add(agent.id);
      }
      state.accounts = state.accounts.filter((item) => item.id !== accountId);
      return jsonResponse({
        removed: true,
        account_id: accountId,
        affected_agent_ids: Array.from(affected),
      });
    }
    return undefined;
  });
}

function renderConnectorsPage(overrides: Partial<ConnectorsMockState> = {}) {
  const state: ConnectorsMockState = {
    accounts: structuredClone(CONNECTOR_ACCOUNTS),
    agents: structuredClone(AGENT_LIST),
    connectErrors: {},
    deleteErrors: {},
    ...overrides,
  };
  const fetchMock = installConnectorsApi(state);
  const queryClient = createQueryClient();
  queryClient.setQueryData(qk.session, SESSION);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/connectors"]}>
        <ConnectorsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock, state, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ConnectorsPage", () => {
  it("shows toolkits and accounts with mock/real badges, connects mock, shows OAuth card, and surfaces 503 connector_unavailable", async () => {
    const { fetchMock } = renderConnectorsPage();

    expect(await screen.findByTestId("connectors-page")).toBeInTheDocument();
    const gmailToolkit = await screen.findByTestId("toolkit-card-gmail");
    expect(gmailToolkit).toHaveTextContent("Mock");
    expect(gmailToolkit).not.toHaveTextContent("GMAIL_FETCH_EMAILS");
    expect(within(gmailToolkit).getByTitle("GMAIL_FETCH_EMAILS")).toHaveAttribute(
      "data-tool",
      "GMAIL_FETCH_EMAILS",
    );
    expect(gmailToolkit).toHaveTextContent("搜索/读取邮件");
    expect(gmailToolkit).toHaveTextContent("只读");
    expect(gmailToolkit).toHaveTextContent("写 · 需审批");
    expect(screen.getByTestId("toolkit-card-google_calendar")).toHaveTextContent("未配置（不可用）");

    const gmailAccount = await screen.findByTestId("connector-account-ca_gmail");
    expect(within(gmailAccount).getByTestId("account-kind-ca_gmail")).toHaveTextContent("Mock 账号");
    expect(within(gmailAccount).getByTestId("account-status-ca_gmail")).toHaveTextContent("已连接");
    const slackAccount = screen.getByTestId("connector-account-ca_slack_real");
    expect(within(slackAccount).getByTestId("account-kind-ca_slack_real")).toHaveTextContent("真实账号");

    // Existing grant linkage: Scout has a grant on the gmail account.
    await waitFor(() =>
      expect(screen.getByTestId("account-grants-ca_gmail")).toHaveTextContent("Scout"),
    );
    expect(screen.getByTestId("account-grants-ca_gmail")).toHaveTextContent("GMAIL_FETCH_EMAILS");

    // Unavailable toolkit returns 503 connector_unavailable and does not fake a connection.
    fireEvent.click(screen.getByTestId("connect-toolkit-google_calendar"));
    const unavailableError = await screen.findByTestId("connect-error-google_calendar");
    expect(unavailableError).toHaveTextContent("没有可用的真实连接器配置");
    expect(unavailableError).toHaveTextContent("connector_unavailable");
    expect(unavailableError).toHaveTextContent("503");
    expect(screen.queryByTestId("connector-account-ca_google_calendar")).not.toBeInTheDocument();
    expect(screen.queryByTestId("connectors-success")).not.toBeInTheDocument();

    // Mock connect returns 201 immediately and refreshes the accounts list.
    fireEvent.click(screen.getByTestId("connect-toolkit-gmail"));
    expect(await screen.findByTestId("connectors-success")).toHaveTextContent("已连接 Gmail（Mock）");
    expect(screen.getByTestId("connectors-success")).toHaveTextContent("到智能体里开启授权");
    const created = await screen.findByTestId("connector-account-ca_gmail_new");
    expect(within(created).getByTestId("account-kind-ca_gmail_new")).toHaveTextContent("Mock 账号");
    expect(within(created).getByTestId("account-status-ca_gmail_new")).toHaveTextContent("已连接");
    const connectCall = fetchCalls(fetchMock).find(
      ([url, init]) =>
        url === "/api/connectors/accounts/connect" &&
        init.method === "POST" &&
        (init.body as string).includes('"gmail"'),
    );
    expect(JSON.parse(connectCall![1].body as string)).toEqual({ toolkit: "gmail" });

    // OAuth mode (202) renders a connector_auth card with the authorization link.
    fireEvent.click(screen.getByTestId("connect-toolkit-slack"));
    const authCard = await screen.findByTestId("connector-auth-card");
    expect(authCard).toHaveTextContent("OAuth 授权待完成：Slack");
    expect(authCard).toHaveTextContent("r_oauth_1");
    expect(authCard).toHaveTextContent("card_oauth_1");
    const authLink = within(authCard).getByTestId("connector-auth-link");
    expect(authLink).toHaveAttribute("href", "https://example.test/oauth/authorize?state=state-123");
    expect(authLink).toHaveAttribute("target", "_blank");
    expect(authLink).toHaveAttribute("rel", "noopener noreferrer");
    // Slack is a real toolkit in fixtures → no mock warning banner.
    expect(within(authCard).queryByTestId("oauth-mock-warning")).not.toBeInTheDocument();
    // The pending account is not added to the connected list.
    expect(screen.queryByTestId("connector-account-ca_oauth")).not.toBeInTheDocument();
  });

  it("verifies accounts (success and failure) and deletes an account after listing affected grants", async () => {
    const { fetchMock, state } = renderConnectorsPage();
    await screen.findByTestId("connector-account-ca_gmail");
    await waitFor(() =>
      expect(screen.getByTestId("account-grants-ca_gmail")).toHaveTextContent("Scout"),
    );

    // Verify success.
    fireEvent.click(screen.getByTestId("verify-account-ca_gmail"));
    expect(await screen.findByTestId("verify-result-ca_gmail")).toHaveTextContent("验证通过");

    // Verify failure (200 {ok:false}) is readable and keeps the account.
    fireEvent.click(screen.getByTestId("verify-account-ca_slack_real"));
    const failedVerify = await screen.findByTestId("verify-result-ca_slack_real");
    expect(failedVerify).toHaveTextContent("连接器验证失败");
    expect(failedVerify).toHaveTextContent("connector_auth_failed");
    expect(screen.getByTestId("connector-account-ca_slack_real")).toBeInTheDocument();

    // Delete confirmation lists affected grants (Scout) before calling DELETE.
    fireEvent.click(screen.getByTestId("delete-account-ca_gmail"));
    const confirm = await screen.findByTestId("delete-confirm-ca_gmail");
    expect(confirm).toHaveTextContent("Scout");
    expect(confirm).toHaveTextContent("GMAIL_FETCH_EMAILS");
    expect(confirm).toHaveTextContent("写策略：");
    expect(confirm).not.toHaveTextContent("Milo");
    expect(confirm).toHaveTextContent("不会撤销外部平台");
    expect(
      fetchCalls(fetchMock).filter(
        ([url, init]) => url === "/api/connectors/accounts/ca_gmail" && init.method === "DELETE",
      ),
    ).toHaveLength(0);

    fireEvent.click(screen.getByTestId("confirm-delete-account-ca_gmail"));
    const success = await screen.findByTestId("connectors-success");
    expect(success).toHaveTextContent("已删除连接器账号");
    expect(success).toHaveTextContent("Scout");
    const deleteCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/connectors/accounts/ca_gmail" && init.method === "DELETE",
    );
    expect(deleteCall).toBeTruthy();
    await waitFor(() =>
      expect(screen.queryByTestId("connector-account-ca_gmail")).not.toBeInTheDocument(),
    );
    // Grants cascade in the mock state (linkage with Agent config).
    expect(state.agents.find((agent) => agent.key === "scout")?.tool_grants).toHaveLength(0);

    // Delete error is readable and keeps the account.
    state.deleteErrors.ca_slack_real = () => apiError(404, "connector_account_not_found");
    fireEvent.click(screen.getByTestId("delete-account-ca_slack_real"));
    fireEvent.click(await screen.findByTestId("confirm-delete-account-ca_slack_real"));
    const error = await screen.findByTestId("account-error-ca_slack_real");
    expect(error).toHaveTextContent("连接器账号不存在");
    expect(error).toHaveTextContent("connector_account_not_found");
    expect(screen.getByTestId("connector-account-ca_slack_real")).toBeInTheDocument();
  });

  it("shares the agents query cache with AgentsPage without type/shape mismatch", async () => {
    const state: ConnectorsMockState = {
      accounts: structuredClone(CONNECTOR_ACCOUNTS),
      agents: structuredClone(AGENT_LIST),
      connectErrors: {},
      deleteErrors: {},
    };
    installConnectorsApi(state);
    const queryClient = createQueryClient();
    queryClient.setQueryData(qk.session, SESSION);
    const first = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/connectors"]}>
          <ConnectorsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("account-grants-ca_gmail")).toHaveTextContent("Scout"),
    );
    first.unmount();

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/agents"]}>
          <AgentsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId("agent-detail")).toBeInTheDocument();
    expect(await screen.findByTestId("agent-list-item-milo")).toBeInTheDocument();
  });
});
