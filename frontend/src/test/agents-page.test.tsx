import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import AgentDetailPage from "@/pages/AgentDetailPage";
import AgentsPage from "@/pages/AgentsPage";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import { useProjectEvents } from "@/lib/sse-store";
import type { Agent, OwnerSkill, ToolGrant } from "@/lib/types";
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
  skills?: OwnerSkill[];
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
  const skillList = state.skills ?? OWNER_SKILLS;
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
      if ("soul" in body) {
        if (typeof body.soul !== "string") {
          return apiError(422, "invalid_agent", "soul must be a string");
        }
        if (body.soul.length > 4000) {
          return apiError(422, "invalid_agent", "soul is too long");
        }
        agent.soul = body.soul;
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
      const missing = ids.filter((id) => !skillList.some((skill) => skill.id === id));
      if (missing.length > 0) return apiError(422, "skill_not_installed");
      const items = ids.map((id) => {
        const skill = skillList.find((entry) => entry.id === id)!;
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
      return jsonResponse({ items: skillList });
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

function renderAgentsPage(state?: Partial<AgentsMockState>, initialEntry = "/agents") {
  const mockState: AgentsMockState = {
    agents: structuredClone(AGENT_LIST),
    ...state,
  };
  const fetchMock = installAgentsApi(mockState);
  const queryClient = createQueryClient();
  queryClient.setQueryData(qk.session, SESSION);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/agents/:id" element={<AgentDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock, state: mockState, ...view };
}

function makeSkill(index: number): OwnerSkill {
  return {
    id: `os_skill_${index}`,
    catalog_id: `sk_skill_${index}`,
    slug: `skill-${index}`,
    name: `Skill ${String(index).padStart(2, "0")}`,
    description: `第 ${index} 个技能`,
    source_type: index % 2 === 0 ? "official" : "community",
    source: { type: "builtin" },
    content_sha256: "a".repeat(64),
    license: null,
    file_count: 1,
    total_bytes: 100,
    files: [{ path: "SKILL.md", bytes: 100, sha256: "b".repeat(64) }],
    installed_at: "2026-12-28T04:00:00Z",
    updated_at: "2026-12-28T04:00:00Z",
  };
}

function patchCalls(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchCalls(fetchMock).filter(([, init]) => init.method === "PATCH");
}

function putSkillCalls(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchCalls(fetchMock).filter(
    ([url, init]) => url === "/api/agents/a_milo/skills" && init.method === "PUT",
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AgentsPage", () => {
  it("renders the four-bot 2x2 grid and opens the trimmed detail page", async () => {
    renderAgentsPage();

    expect(await screen.findByTestId("agents-page")).toBeInTheDocument();
    expect(await screen.findByTestId("agent-card-milo")).toBeInTheDocument();
    expect(screen.getByTestId("agent-grid")).toHaveClass("md:grid-cols-2");
    for (const key of ["milo", "nova", "pip", "scout"]) {
      expect(screen.getByTestId(`agent-card-${key}`)).toBeInTheDocument();
    }
    const miloCard = screen.getByTestId("agent-card-milo");
    expect(within(miloCard).getByText("管家 · 接待、调度、汇总")).toBeInTheDocument();
    expect(within(miloCard).getByText("默认接待")).toBeInTheDocument();
    expect(within(miloCard).getByText("技能 0")).toBeInTheDocument();
    expect(within(miloCard).getByTestId("bot-avatar")).toHaveAttribute("data-agent", "milo");
    expect(within(screen.getByTestId("agent-card-nova")).getByText("按需调度")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("agent-card-milo"));
    expect(await screen.findByTestId("agent-detail-page")).toBeInTheDocument();
    const instructions = (await screen.findByLabelText("系统提示词")) as HTMLTextAreaElement;
    await waitFor(() => expect(instructions.value).toBe("你是 Milo，负责接待与调度。"));

    // Old system fields, effective model and advanced params blocks are gone.
    expect(screen.queryByTestId("agent-advanced-system")).not.toBeInTheDocument();
    expect(screen.queryByTestId("agent-effective-model-section")).not.toBeInTheDocument();
    expect(screen.queryByTestId("agent-advanced-params")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("模型参数")).not.toBeInTheDocument();
    expect(screen.queryByTestId("agent-key")).not.toBeInTheDocument();

    expect(screen.getByTestId("agent-soul-section")).toBeInTheDocument();
    expect(screen.getByTestId("agent-instructions-section")).toBeInTheDocument();
    expect(screen.getByTestId("agent-skills-section")).toBeInTheDocument();
    expect(screen.getByTestId("agent-grants-section")).toBeInTheDocument();

    const soul = screen.getByLabelText("Soul") as HTMLTextAreaElement;
    expect(soul.value).toBe("温和、可靠、说话简洁；先复述目标与约束。");
    expect(screen.getByTestId("soul-counter")).toHaveTextContent("/ 4,000 字");
    expect(screen.getByTestId("agent-soul-section")).toHaveTextContent(
      "人设会拼在系统提示词最前面：你是 Milo，{人设}。",
    );

    // System provider stays a read-only option and exposes its name + adapter type only.
    const providerListbox = openSelect(screen.getByLabelText("模型 Provider"));
    const systemProviderOption = within(providerListbox).getByRole("option", {
      name: /DeepSeek.*deepseek.*系统/,
    });
    expect(systemProviderOption).toBeInTheDocument();
    fireEvent.click(systemProviderOption);
    expect(await screen.findByTestId("selected-provider-meta")).toHaveTextContent("系统 Provider · 只读");
    expect(screen.getByTestId("selected-provider-meta")).toHaveTextContent("deepseek");
    expect(screen.getByTestId("selected-provider-meta")).not.toHaveTextContent("sk-");

    // Back to the grid and open Nova: prompt/soul/bound skill all reflect Nova.
    fireEvent.click(screen.getByText("← 全部智能体"));
    fireEvent.click(await screen.findByTestId("agent-card-nova"));
    await waitFor(() =>
      expect((screen.getByLabelText("系统提示词") as HTMLTextAreaElement).value).toBe(
        "你是 Nova，负责编写页面与样式。",
      ),
    );
    expect((screen.getByLabelText("Soul") as HTMLTextAreaElement).value).toBe("专注、直接、不怕细节。");
    const boundSkill = await screen.findByTestId("bound-skill-os_react");
    expect(boundSkill).toHaveTextContent("React Vite Starter");
    expect(boundSkill).toHaveTextContent("内置");
    expect(screen.getByTestId("skills-bound-count")).toHaveTextContent("已绑定 1 / 20");
  });

  it("saves Soul via PATCH, validates the 4000-char limit locally and surfaces 422 errors", async () => {
    const { fetchMock, state } = renderAgentsPage(undefined, "/agents/a_milo");
    await screen.findByLabelText("Soul");
    const soul = screen.getByLabelText("Soul") as HTMLTextAreaElement;

    fireEvent.change(soul, { target: { value: "新的 Soul 人设：简洁、直接。" } });
    expect(screen.getByTestId("config-dirty-indicator")).toHaveTextContent("未保存");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("agent-config-success")).toHaveTextContent("已保存");
    expect(screen.queryByTestId("config-dirty-indicator")).not.toBeInTheDocument();

    const patchCall = patchCalls(fetchMock)[0];
    expect(patchCall?.[0]).toBe("/api/agents/a_milo");
    expect(JSON.parse(patchCall![1].body as string)).toEqual({ soul: "新的 Soul 人设：简洁、直接。" });

    // Persona template chip fills the Soul field.
    fireEvent.click(screen.getByTestId("soul-template-尖锐评审"));
    expect(soul.value).toContain("敏锐、克制");

    // Over 4000 chars is rejected locally before any request.
    const callsBefore = patchCalls(fetchMock).length;
    fireEvent.change(soul, { target: { value: "x".repeat(4001) } });
    expect(screen.getByTestId("soul-counter")).toHaveTextContent("4,001");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("agent-config-error")).toHaveTextContent("不能超过 4,000 个字符");
    expect(patchCalls(fetchMock)).toHaveLength(callsBefore);

    // Backend 422 invalid_agent is readable and shows the code.
    fireEvent.change(soul, { target: { value: "再改一次" } });
    state.patchError = () => apiError(422, "invalid_agent", "soul is too long");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    const errorBanner = await screen.findByTestId("agent-config-error");
    expect(errorBanner).toHaveTextContent("智能体配置不合法");
    expect(errorBanner).toHaveTextContent("invalid_agent");
  });

  it("saves instructions and model together via PATCH, preserving existing model params", async () => {
    const agents = structuredClone(AGENT_LIST);
    agents[0].model_config.params = { temperature: 0.2 };
    const { fetchMock, state } = renderAgentsPage({ agents }, "/agents/a_milo");

    const instructions = (await screen.findByLabelText("系统提示词")) as HTMLTextAreaElement;
    await waitFor(() => expect(instructions.value).toBe("你是 Milo，负责接待与调度。"));
    fireEvent.change(instructions, { target: { value: "你是 Milo，新的系统提示词。" } });
    chooseSelectOption(screen.getByLabelText("模型 Provider"), /My OpenAI-compatible/);
    fireEvent.change(screen.getByLabelText("模型名"), { target: { value: "gpt-4.1-mini" } });
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("agent-config-success")).toHaveTextContent("已保存");

    expect(JSON.parse(patchCalls(fetchMock)[0][1].body as string)).toEqual({
      instructions: "你是 Milo，新的系统提示词。",
      model_config: {
        provider_config_id: "pc_custom",
        model: "gpt-4.1-mini",
        params: { temperature: 0.2 },
      },
    });
    expect(await screen.findByTestId("selected-provider-meta")).toHaveTextContent("My OpenAI-compatible");
    expect(screen.getByTestId("selected-provider-meta")).toHaveTextContent("openai_like");

    // Empty instructions rejected locally.
    const callsBefore = patchCalls(fetchMock).length;
    fireEvent.change(instructions, { target: { value: "   " } });
    fireEvent.click(screen.getByTestId("save-agent-config"));
    expect(await screen.findByTestId("agent-config-error")).toHaveTextContent("系统提示词不能为空");
    expect(patchCalls(fetchMock)).toHaveLength(callsBefore);

    // Backend 403 is readable.
    fireEvent.change(instructions, { target: { value: "合法改动" } });
    state.patchError = () => apiError(403, "forbidden", "forbidden");
    fireEvent.click(screen.getByTestId("save-agent-config"));
    await waitFor(() =>
      expect(screen.getByTestId("agent-config-error")).toHaveTextContent("没有权限执行该操作"),
    );
  });

  it("searches installed skills in-card, toggles via PUT, removes chips, and surfaces 422", async () => {
    const { fetchMock, state } = renderAgentsPage(undefined, "/agents/a_milo");
    await screen.findByLabelText("Soul");

    expect(await screen.findByTestId("bound-skills-empty")).toBeInTheDocument();
    const search = screen.getByRole("combobox", { name: "搜索技能" });
    fireEvent.focus(search);
    const listbox = await screen.findByRole("listbox", { name: "已安装技能" });
    expect(screen.getByText("共 2 个")).toBeInTheDocument();

    // Search filters installed skills by name/description.
    fireEvent.change(search, { target: { value: "sql" } });
    const sqlOption = within(listbox).getByTestId("skill-option-os_sql");
    expect(sqlOption).toBeInTheDocument();
    expect(within(listbox).queryByTestId("skill-option-os_react")).not.toBeInTheDocument();

    fireEvent.click(sqlOption);
    expect(await screen.findByTestId("agent-skills-success")).toHaveTextContent("已保存");
    expect(JSON.parse(putSkillCalls(fetchMock)[0][1].body as string)).toEqual({
      skill_ids: ["os_sql"],
    });
    const bound = await screen.findByTestId("bound-skill-os_sql");
    expect(bound).toHaveTextContent("SQL Analytics");
    expect(bound).toHaveTextContent("社区");
    expect(screen.getByTestId("skills-bound-count")).toHaveTextContent("已绑定 1 / 20");

    // Escape closes the listbox; Backspace with an empty query removes the last chip.
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByRole("listbox", { name: "已安装技能" })).not.toBeInTheDocument();
    fireEvent.change(search, { target: { value: "" } });
    fireEvent.keyDown(search, { key: "Backspace" });
    await waitFor(() => expect(screen.getByTestId("bound-skills-empty")).toBeInTheDocument());
    expect(JSON.parse(putSkillCalls(fetchMock)[1][1].body as string)).toEqual({ skill_ids: [] });

    // Selecting another skill via keyboard Enter works on the active option.
    fireEvent.focus(search);
    fireEvent.change(search, { target: { value: "react" } });
    fireEvent.keyDown(search, { key: "Enter" });
    await screen.findByTestId("bound-skill-os_react");

    // Backend 422 skill_not_installed is readable and the chip list stays unchanged.
    state.skillsError = () => apiError(422, "skill_not_installed");
    fireEvent.change(search, { target: { value: "sql" } });
    fireEvent.click(within(screen.getByRole("listbox")).getByTestId("skill-option-os_sql"));
    const error = await screen.findByTestId("agent-skills-error");
    expect(error).toHaveTextContent("尚未安装到你的技能库");
    expect(error).toHaveTextContent("skill_not_installed");
    expect(screen.queryByTestId("bound-skill-os_sql")).not.toBeInTheDocument();
  });

  it("disables new picks once 20 skills are bound and shows the limit hint", async () => {
    const skills = Array.from({ length: 21 }, (_, index) => makeSkill(index + 1));
    const agents = structuredClone(AGENT_LIST);
    agents[0].skills = skills.slice(0, 20).map((skill) => ({
      owner_skill_id: skill.id,
      slug: skill.slug,
      name: skill.name,
    }));
    const { fetchMock } = renderAgentsPage({ agents, skills }, "/agents/a_milo");
    await screen.findByLabelText("Soul");

    expect(await screen.findByTestId("skills-bound-count")).toHaveTextContent("已绑定 20 / 20");
    const search = screen.getByRole("combobox", { name: "搜索技能" });
    fireEvent.focus(search);
    const listbox = await screen.findByRole("listbox", { name: "已安装技能" });
    expect(within(listbox).getByTestId("skill-picker-limit")).toHaveTextContent(
      "最多绑定 20 个技能，先移除一个再添加",
    );

    const skill21 = within(listbox).getByTestId("skill-option-os_skill_21");
    expect(skill21).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(skill21);
    expect(putSkillCalls(fetchMock)).toHaveLength(0);

    // Unbind one chip, then the 21st skill becomes selectable.
    fireEvent.click(screen.getByTestId("remove-skill-os_skill_1"));
    await waitFor(() =>
      expect(screen.getByTestId("skills-bound-count")).toHaveTextContent("已绑定 19 / 20"),
    );
    expect(within(listbox).queryByTestId("skill-picker-limit")).not.toBeInTheDocument();
    expect(within(listbox).getByTestId("skill-option-os_skill_21")).toHaveAttribute(
      "aria-disabled",
      "false",
    );
    fireEvent.click(within(listbox).getByTestId("skill-option-os_skill_21"));
    await waitFor(() =>
      expect(screen.getByTestId("skills-bound-count")).toHaveTextContent("已绑定 20 / 20"),
    );

    const lastPut = putSkillCalls(fetchMock)[putSkillCalls(fetchMock).length - 1];
    const body = JSON.parse(lastPut[1].body as string) as { skill_ids: string[] };
    expect(body.skill_ids).toHaveLength(20);
    expect(body.skill_ids).toContain("os_skill_21");
    expect(body.skill_ids).not.toContain("os_skill_1");
  });

  it("adds connector and media grants, sends write_policy/enabled, and validates default-deny", async () => {
    const { fetchMock, state } = renderAgentsPage(undefined, "/agents/a_milo");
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

  it("reflects live bot.status in the agent card avatars", async () => {
    const projectId = SESSION.default_project_id ?? "";
    expect(projectId).not.toBe("");
    useProjectEvents.getState().resetForProject(projectId);
    renderAgentsPage();
    const novaCard = await screen.findByTestId("agent-card-nova");
    const avatar = within(novaCard).getByTestId("bot-avatar");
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
