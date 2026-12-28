import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import AgentsPage from "@/pages/AgentsPage";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import { useProjectEvents } from "@/lib/sse-store";
import type { Agent, ToolGrant } from "@/lib/types";
import { SESSION } from "./fixtures";
import { chooseSelectOption, openSelect } from "./select-helpers";
import {
  AGENT_LIST,
  CONNECTOR_ACCOUNTS,
  CONNECTOR_TOOLKITS,
  MEDIA_PROVIDER,
  OWNER_LLM_PROVIDER,
  OWNER_SKILLS,
  SYSTEM_LLM_PROVIDER,
} from "./config-fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

interface AgentsMockState {
  agents: Agent[];
  patchError?: (request: MockRequest) => Response | undefined;
  skillsError?: (request: MockRequest) => Response | undefined;
  grantsError?: (request: MockRequest) => Response | undefined;
}

function effectiveFor(agent: Agent): Agent["effective_model"] {
  const providerId = agent.model_config.provider_config_id;
  if (providerId) {
    const provider = [SYSTEM_LLM_PROVIDER, OWNER_LLM_PROVIDER].find((item) => item.id === providerId);
    if (!provider) return null;
    return {
      provider_id: provider.id,
      adapter: provider.adapter,
      model: agent.model_config.model || provider.default_model,
      source: "agent_config",
    };
  }
  return {
    provider_id: SYSTEM_LLM_PROVIDER.id,
    adapter: SYSTEM_LLM_PROVIDER.adapter,
    model: agent.model_config.model || SYSTEM_LLM_PROVIDER.default_model,
    source: "system_default",
  };
}

function installAgentsApi(state: AgentsMockState) {
  return installFetch((request) => {
    const { method, path } = request;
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
    if (method === "PATCH" && path.startsWith("/api/agents/")) {
      const override = state.patchError?.(request);
      if (override) return override;
      const agentId = decodeURIComponent(path.split("/")[3] ?? "");
      const agent = state.agents.find((item) => item.id === agentId);
      if (!agent) return apiError(404, "agent_not_found");
      const body = (request.body ?? {}) as Record<string, unknown>;
      const readonly = ["key", "name", "role", "description", "avatar", "tools_whitelist", "revision"].filter(
        (field) => field in body,
      );
      if (readonly.length > 0) {
        return jsonResponse(
          { error: { code: "readonly_field", message: `Fields are read-only: ${readonly.join(", ")}` }, request_id: "req" },
          422,
        );
      }
      if ("instructions" in body) {
        if (typeof body.instructions !== "string" || !body.instructions.trim()) {
          return apiError(422, "invalid_agent", "instructions must be a non-empty string");
        }
        agent.instructions = body.instructions;
      }
      if ("model_config" in body) {
        const config = body.model_config as Agent["model_config"];
        agent.model_config = {
          provider_config_id: config.provider_config_id ?? null,
          model: config.model ?? null,
          params: config.params ?? {},
        };
      }
      agent.revision += 1;
      agent.effective_model = effectiveFor(agent);
      agent.updated_at = "2026-12-28T05:00:00Z";
      return jsonResponse(agent);
    }
    if (method === "PUT" && /^\/api\/agents\/[^/]+\/skills$/.test(path)) {
      const override = state.skillsError?.(request);
      if (override) return override;
      const agentId = decodeURIComponent(path.split("/")[3] ?? "");
      const agent = state.agents.find((item) => item.id === agentId);
      if (!agent) return apiError(404, "agent_not_found");
      const body = (request.body ?? {}) as { skill_ids?: string[] };
      const ids = body.skill_ids ?? [];
      const missing = ids.filter((id) => !OWNER_SKILLS.some((skill) => skill.id === id));
      if (missing.length > 0) return apiError(422, "skill_not_installed");
      const items = ids.map((id) => {
        const skill = OWNER_SKILLS.find((entry) => entry.id === id)!;
        return { owner_skill_id: skill.id, slug: skill.slug, name: skill.name };
      });
      agent.skills = items;
      agent.revision += 1;
      return jsonResponse({ items, revision: agent.revision });
    }
    if (method === "PUT" && /^\/api\/agents\/[^/]+\/tool-grants$/.test(path)) {
      const override = state.grantsError?.(request);
      if (override) return override;
      const agentId = decodeURIComponent(path.split("/")[3] ?? "");
      const agent = state.agents.find((item) => item.id === agentId);
      if (!agent) return apiError(404, "agent_not_found");
      const body = (request.body ?? {}) as { grants?: Array<Omit<ToolGrant, "id" | "agent_definition_id">> };
      const rawGrants = body.grants ?? [];
      const items: ToolGrant[] = rawGrants.map((grant, index) => ({
        ...grant,
        id: `g_new_${index}`,
        agent_definition_id: agentId,
      }));
      agent.tool_grants = items;
      agent.revision += 1;
      return jsonResponse({ items, revision: agent.revision });
    }
    if (method === "GET" && path === "/api/providers") {
      const kind = request.search.get("kind") ?? "llm";
      if (kind === "llm") {
        return jsonResponse({
          kind: "llm",
          items: [SYSTEM_LLM_PROVIDER, OWNER_LLM_PROVIDER],
          system_default_provider_id: SYSTEM_LLM_PROVIDER.id,
          owner_default_provider_id: null,
        });
      }
      return jsonResponse({
        kind: "media",
        items: [MEDIA_PROVIDER],
        system_default_provider_id: MEDIA_PROVIDER.id,
        owner_default_provider_id: null,
      });
    }
    if (method === "GET" && path === "/api/skills/installed") {
      return jsonResponse({ items: OWNER_SKILLS });
    }
    if (method === "GET" && path === "/api/connectors/accounts") {
      return jsonResponse({ items: CONNECTOR_ACCOUNTS });
    }
    if (method === "GET" && path === "/api/connectors/toolkits") {
      return jsonResponse({ items: CONNECTOR_TOOLKITS });
    }
    return undefined;
  });
}

function renderAgentsPage(state?: Partial<AgentsMockState>) {
  const mockState: AgentsMockState = {
    agents: structuredClone(AGENT_LIST),
    ...state,
  };
  const fetchMock = installAgentsApi(mockState);
  const queryClient = createQueryClient();
  queryClient.setQueryData(qk.session, SESSION);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/agents"]}>
        <AgentsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock, state: mockState, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AgentsPage", () => {
  it("renders the four-bot roster, disabled readonly fields and effective model, and switches agents", async () => {
    renderAgentsPage();

    expect(await screen.findByTestId("agents-page")).toBeInTheDocument();
    expect(await screen.findByTestId("agent-list-item-milo")).toBeInTheDocument();
    for (const key of ["milo", "nova", "pip", "scout"]) {
      expect(screen.getByTestId(`agent-list-item-${key}`)).toBeInTheDocument();
    }
    expect(within(screen.getByTestId("agent-list-item-milo")).getByText("管家 · 接待、调度、汇总")).toBeInTheDocument();
    expect(within(screen.getByTestId("agent-list-item-nova")).getByText("编码 · 页面与文件")).toBeInTheDocument();
    expect(within(screen.getByTestId("agent-list-item-milo")).getByTestId("bot-avatar")).toHaveAttribute("data-agent", "milo");
    expect(within(screen.getByTestId("agent-list-item-nova")).getByTestId("bot-avatar")).toHaveAttribute("data-agent", "nova");

    const instructions = (await screen.findByLabelText("系统提示词")) as HTMLTextAreaElement;
    await waitFor(() => expect(instructions.value).toBe("你是 Milo，负责接待与调度。"));

    expect(screen.queryByLabelText("只读字段 key")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("只读字段 name")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("只读字段 role")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("只读字段 description")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("高级 · 系统字段"));
    expect(screen.getByTestId("agent-key")).toHaveTextContent("milo");
    expect(screen.getByTestId("agent-revision")).toHaveTextContent("3");

    expect(await screen.findByTestId("effective-model-name")).toHaveTextContent("deepseek-chat");
    expect(screen.getByTestId("effective-model-source")).toHaveTextContent("跟随系统默认");

    // System provider is shown as a read-only option and exposes only the secret ref name.
    const providerSelect = screen.getByLabelText("模型 Provider");
    const providerListbox = openSelect(providerSelect);
    const systemProviderOption = within(providerListbox).getByRole("option", {
      name: /DeepSeek.*deepseek.*系统/,
    });
    expect(systemProviderOption).toBeInTheDocument();
    fireEvent.click(systemProviderOption);
    expect(await screen.findByTestId("selected-provider-meta")).toHaveTextContent("系统 Provider · 只读");
    expect(screen.getByTestId("selected-provider-meta")).toHaveTextContent("DEEPSEEK_API_KEY");
    expect(screen.getByTestId("selected-provider-meta")).not.toHaveTextContent("sk-");

    // Switch to Nova: detail panel remounts with Nova's saved model and skill binding.
    fireEvent.click(screen.getByTestId("agent-list-item-nova"));
    expect(await screen.findByTestId("effective-model-name")).toHaveTextContent("gpt-4.1-mini");
    expect(screen.getByTestId("effective-model-source")).toHaveTextContent("智能体配置");
    await waitFor(() =>
      expect((screen.getByLabelText("系统提示词") as HTMLTextAreaElement).value).toBe(
        "你是 Nova，负责编写页面与样式。",
      ),
    );
    const reactSkill = (await screen.findByLabelText("绑定技能 React Vite Starter")) as HTMLInputElement;
    expect(reactSkill.checked).toBe(true);
  });

  it("saves instructions and model_config via PATCH and refreshes effective_model/revision", async () => {
    const { fetchMock } = renderAgentsPage();

    const instructions = (await screen.findByLabelText("系统提示词")) as HTMLTextAreaElement;
    await waitFor(() => expect(instructions.value).toBe("你是 Milo，负责接待与调度。"));
    fireEvent.change(instructions, { target: { value: "你是 Milo，新的系统提示词。" } });

    chooseSelectOption(screen.getByLabelText("模型 Provider"), /My OpenAI-compatible/);
    fireEvent.change(screen.getByLabelText("模型名"), { target: { value: "gpt-4.1-mini" } });
    fireEvent.change(screen.getByLabelText("模型参数"), {
      target: { value: '{"temperature": 0.2, "nested": {"a": 1}}' },
    });

    const saveButton = screen.getByTestId("save-agent-config") as HTMLButtonElement;
    expect(saveButton).toBeEnabled();
    fireEvent.click(saveButton);

    const success = await screen.findByTestId("agent-config-success");
    expect(success).toHaveTextContent("已保存");

    const patchCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/agents/a_milo" && init.method === "PATCH",
    );
    expect(patchCall).toBeTruthy();
    const body = JSON.parse(patchCall![1].body as string) as Record<string, unknown>;
    expect(body).toEqual({
      instructions: "你是 Milo，新的系统提示词。",
      model_config: {
        provider_config_id: "pc_custom",
        model: "gpt-4.1-mini",
        params: { temperature: 0.2, nested: { a: 1 } },
      },
    });
    for (const readonly of ["key", "name", "role", "description", "avatar", "tools_whitelist", "revision"]) {
      expect(body).not.toHaveProperty(readonly);
    }

    await waitFor(() => expect(screen.getByTestId("effective-model-name")).toHaveTextContent("gpt-4.1-mini"));
    expect(screen.getByTestId("effective-model-source")).toHaveTextContent("智能体配置");
    await waitFor(() => expect(screen.getByTestId("agent-revision")).toHaveTextContent("4"));
  });

  it("validates params locally (JSON object, no secret keys) and surfaces readable 422/403 API errors", async () => {
    const { fetchMock, state } = renderAgentsPage();
    const instructions = (await screen.findByLabelText("系统提示词")) as HTMLTextAreaElement;
    await waitFor(() => expect(instructions.value).toBe("你是 Milo，负责接待与调度。"));

    // Invalid JSON is rejected before any request.
    fireEvent.change(screen.getByLabelText("模型参数"), { target: { value: "{not-json" } });
    fireEvent.change(instructions, { target: { value: "改动提示词" } });
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("params-error")).toHaveTextContent("合法的 JSON 对象");
    expect(
      fetchCalls(fetchMock).filter(([, init]) => init.method === "PATCH"),
    ).toHaveLength(0);

    // Secret key in params is rejected locally.
    fireEvent.change(screen.getByLabelText("模型参数"), {
      target: { value: '{"api_key": "sk-should-not-send"}' },
    });
    expect(await screen.findByTestId("params-error")).toHaveTextContent("不能包含 api_key");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(
      fetchCalls(fetchMock).filter(([, init]) => init.method === "PATCH"),
    ).toHaveLength(0);

    // Empty instructions rejected locally.
    fireEvent.change(screen.getByLabelText("模型参数"), { target: { value: "{}" } });
    fireEvent.change(instructions, { target: { value: "   " } });
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("agent-config-error")).toHaveTextContent("系统提示词不能为空");
    expect(
      fetchCalls(fetchMock).filter(([, init]) => init.method === "PATCH"),
    ).toHaveLength(0);

    // Backend 422 invalid_agent is readable and shows the code.
    fireEvent.change(instructions, { target: { value: "合法改动" } });
    state.patchError = () => apiError(422, "invalid_agent", "provider disabled");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    const errorBanner = await screen.findByTestId("agent-config-error");
    expect(errorBanner).toHaveTextContent("智能体配置不合法");
    expect(errorBanner).toHaveTextContent("invalid_agent");

    // Backend 403 is readable.
    state.patchError = () => apiError(403, "forbidden", "forbidden");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    await waitFor(() =>
      expect(screen.getByTestId("agent-config-error")).toHaveTextContent("没有权限执行该操作"),
    );
  });

  it("saves skill bindings via PUT and surfaces 422 skill_not_installed", async () => {
    const { fetchMock, state } = renderAgentsPage();
    await screen.findByLabelText("系统提示词");

    const reactSkill = (await screen.findByLabelText("绑定技能 React Vite Starter")) as HTMLInputElement;
    await waitFor(() => expect(reactSkill).toBeInTheDocument());
    fireEvent.click(reactSkill);
    expect(screen.getByTestId("save-agent-skills")).toBeEnabled();
    fireEvent.click(screen.getByTestId("save-agent-skills"));

    expect(await screen.findByTestId("agent-skills-success")).toHaveTextContent("已保存");
    const putCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/agents/a_milo/skills" && init.method === "PUT",
    );
    expect(putCall).toBeTruthy();
    expect(JSON.parse(putCall![1].body as string)).toEqual({ skill_ids: ["os_react"] });

    // Backend 422 skill_not_installed is readable.
    const sqlSkill = screen.getByLabelText("绑定技能 SQL Analytics");
    fireEvent.click(sqlSkill);
    state.skillsError = () => apiError(422, "skill_not_installed");
    fireEvent.click(screen.getByTestId("save-agent-skills"));
    const error = await screen.findByTestId("agent-skills-error");
    expect(error).toHaveTextContent("尚未安装到你的技能库");
    expect(error).toHaveTextContent("skill_not_installed");
  });

  it("adds connector and media grants, sends write_policy/enabled, and validates default-deny", async () => {
    const { fetchMock, state } = renderAgentsPage();
    await screen.findByLabelText("系统提示词");

    expect(await screen.findByTestId("grants-default-deny-note")).toHaveTextContent("默认拒绝");
    expect(await screen.findByTestId("grants-empty")).toBeInTheDocument();

    // Add connector grant for the mock Gmail account.
    const accountSelect = await screen.findByLabelText("添加连接器账号");
    openSelect(accountSelect);
    const accountOption = await screen.findByRole("option", { name: /Gmail.*Mock/ });
    expect(accountOption).toBeInTheDocument();
    fireEvent.click(accountOption);
    fireEvent.click(screen.getByTestId("add-connector-grant"));

    const connectorRow = await screen.findByTestId("grant-connector-ca_gmail");
    // Saving with no tools selected is rejected locally.
    fireEvent.click(screen.getByTestId("save-agent-grants"));
    expect(await screen.findByTestId("agent-grants-error")).toHaveTextContent("至少勾选一个工具");

    fireEvent.click(within(connectorRow).getByLabelText("工具 GMAIL_FETCH_EMAILS"));
    fireEvent.click(within(connectorRow).getByLabelText("工具 GMAIL_SEND_EMAIL"));
    expect(within(connectorRow).getByText("写 · 需审批")).toBeInTheDocument();
    chooseSelectOption(within(connectorRow).getByLabelText("写策略 ca_gmail"), /deny/);
    expect(within(connectorRow).getByText("写 · deny 禁止")).toBeInTheDocument();
    fireEvent.click(within(connectorRow).getByLabelText("启用授权 ca_gmail"));

    // Add media grant with generate_image.
    const mediaSelect = await screen.findByLabelText("添加媒体 Provider");
    chooseSelectOption(mediaSelect, /Mock Media/);
    fireEvent.click(screen.getByTestId("add-media-grant"));
    const mediaRow = await screen.findByTestId("grant-media-pc_media");
    fireEvent.click(within(mediaRow).getByLabelText("工具 generate_image"));

    fireEvent.click(screen.getByTestId("save-agent-grants"));
    expect(await screen.findByTestId("agent-grants-success")).toHaveTextContent("已保存");

    const putCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/agents/a_milo/tool-grants" && init.method === "PUT",
    );
    expect(putCall).toBeTruthy();
    expect(JSON.parse(putCall![1].body as string)).toEqual({
      grants: [
        {
          kind: "connector",
          connector_account_id: "ca_gmail",
          provider_config_id: null,
          tools: ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
          write_policy: "deny",
          enabled: false,
        },
        {
          kind: "media",
          connector_account_id: null,
          provider_config_id: "pc_media",
          tools: ["generate_image"],
          write_policy: "approval",
          enabled: true,
        },
      ],
    });

    // Backend 422 invalid_grant is readable.
    const mediaRowAfterSave = await screen.findByTestId("grant-media-pc_media");
    fireEvent.click(within(mediaRowAfterSave).getByLabelText("启用授权 pc_media"));
    state.grantsError = () => apiError(422, "invalid_grant", "bad grant");
    fireEvent.click(screen.getByTestId("save-agent-grants"));
    const error = await screen.findByTestId("agent-grants-error");
    expect(error).toHaveTextContent("工具授权不合法");
    expect(error).toHaveTextContent("invalid_grant");
  });

  it("reflects live bot.status in the agent list avatars", async () => {
    const projectId = SESSION.default_project_id ?? "";
    expect(projectId).not.toBe("");
    useProjectEvents.getState().resetForProject(projectId);
    renderAgentsPage();
    const novaItem = await screen.findByTestId("agent-list-item-nova");
    const avatar = within(novaItem).getByTestId("bot-avatar");
    expect(avatar).toHaveAttribute("data-state", "idle");

    const event = (seq: number, status: string) => ({
      seq,
      type: "bot.status",
      project_id: projectId,
      conversation_id: null,
      ticket_id: null,
      issue_id: null,
      created_at: `2026-12-28T04:00:${String(seq).padStart(2, "0")}Z`,
      data: { agent_key: "nova", status },
    });
    act(() => {
      useProjectEvents.getState().applyEvent(event(1, "working"));
    });
    await waitFor(() => expect(avatar).toHaveAttribute("data-state", "working"));
    act(() => {
      useProjectEvents.getState().applyEvent(event(2, "done"));
    });
    await waitFor(() => expect(avatar).toHaveAttribute("data-state", "done"));
    useProjectEvents.getState().resetForProject(projectId);
  });
});
