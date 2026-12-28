import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import SkillsPage from "@/pages/SkillsPage";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type { Agent, OwnerSkill, SkillCatalogItem } from "@/lib/types";
import { SESSION } from "./fixtures";
import {
  AGENT_LIST,
  CATALOG_ITEMS,
  OWNER_SKILLS,
} from "./config-fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

interface SkillsMockState {
  catalog: SkillCatalogItem[];
  installed: OwnerSkill[];
  agents: Agent[];
  installErrors: Record<string, (request: MockRequest) => Response>;
  pendingInstall?: Promise<Response>;
  fileErrors: boolean;
  uninstallErrors: Record<string, (request: MockRequest) => Response>;
}

function installSkillsApi(state: SkillsMockState) {
  return installFetch((request) => {
    const { method, path } = request;

    if (method === "GET" && path === "/api/skills/catalog") {
      const category = request.search.get("category") ?? "";
      const q = (request.search.get("q") ?? "").trim().toLowerCase();
      const items = state.catalog.filter((item) => {
        if (category && item.category !== category) return false;
        if (!q) return true;
        return `${item.name} ${item.description} ${item.slug}`.toLowerCase().includes(q);
      });
      return jsonResponse({ items, next_cursor: null });
    }
    if (method === "POST" && /^\/api\/skills\/catalog\/[^/]+\/install$/.test(path)) {
      const skillId = decodeURIComponent(path.split("/")[4] ?? "");
      const errorFactory = state.installErrors[skillId];
      if (errorFactory) return errorFactory(request);
      if (state.pendingInstall) {
        const pending = state.pendingInstall;
        state.pendingInstall = undefined;
        return pending;
      }
      return handleInstall(state, skillId);
    }
    if (method === "GET" && path === "/api/skills/installed") {
      return jsonResponse({ items: state.installed });
    }
    if (method === "GET" && /^\/api\/skills\/installed\/[^/]+\/files\//.test(path)) {
      if (state.fileErrors) return apiError(404, "file_not_found");
      const ownerSkillId = decodeURIComponent(path.split("/")[4] ?? "");
      const encodedPath = path.slice(path.indexOf("/files/") + "/files/".length);
      const filePath = decodeURIComponent(encodedPath);
      const skill = state.installed.find((item) => item.id === ownerSkillId);
      if (!skill) return apiError(404, "owner_skill_not_found");
      const meta = skill.files.find((file) => file.path === filePath);
      if (!meta) return apiError(404, "file_not_found");
      return jsonResponse({
        path: filePath,
        content: `# ${skill.name}\n\npath: ${filePath}\n`,
        bytes: meta.bytes,
        sha256: meta.sha256,
      });
    }
    if (method === "DELETE" && /^\/api\/skills\/installed\/[^/]+$/.test(path)) {
      const ownerSkillId = decodeURIComponent(path.split("/")[4] ?? "");
      const errorFactory = state.uninstallErrors[ownerSkillId];
      if (errorFactory) return errorFactory(request);
      const affected: string[] = [];
      for (const agent of state.agents) {
        const before = agent.skills.length;
        agent.skills = agent.skills.filter((skill) => skill.owner_skill_id !== ownerSkillId);
        if (agent.skills.length !== before) affected.push(agent.id);
      }
      const removedSkill = state.installed.find((item) => item.id === ownerSkillId);
      state.installed = state.installed.filter((item) => item.id !== ownerSkillId);
      for (const item of state.catalog) {
        if (item.installed_skill_id === ownerSkillId) {
          item.installed = false;
          item.installed_skill_id = null;
        }
      }
      if (!removedSkill) return apiError(404, "owner_skill_not_found");
      return jsonResponse({ removed: true, owner_skill_id: ownerSkillId, affected_agents: affected });
    }
    if (method === "GET" && path === "/api/projects/demo/agents") {
      return jsonResponse({
        items: state.agents.map(({ tool_grants: _grants, ...summary }) => summary),
      });
    }
    return undefined;
  });
}

async function handleInstall(state: SkillsMockState, skillId: string): Promise<Response> {
  const item = state.catalog.find((entry) => entry.id === skillId);
  if (!item) return apiError(404, "skill_not_found");
  const existing = state.installed.find(
    (skill) =>
      skill.catalog_id === item.id ||
      (item.installed_skill_id && skill.id === item.installed_skill_id),
  );
  if (existing) {
    return jsonResponse({ ...existing, already_installed: true });
  }
  const newId = `os_${item.slug}`;
  const sourcePath = item.path;
  const created: OwnerSkill = {
    id: newId,
    catalog_id: item.id,
    slug: item.slug,
    name: item.name,
    description: item.description,
    source_type: item.source_type,
    source: {
      repo_url: item.repo_url ?? null,
      path: sourcePath,
      ref: item.ref ?? null,
      commit: "9".repeat(40),
    },
    content_sha256: "8".repeat(64),
    license: item.license ?? null,
    file_count: 1,
    total_bytes: 1234,
    files: [{ path: "SKILL.md", bytes: 1234, sha256: "7".repeat(64) }],
    installed_at: "2026-12-28T06:00:00Z",
  };
  state.installed.push(created);
  item.installed = true;
  item.installed_skill_id = newId;
  return jsonResponse({ ...created, already_installed: false }, 201);
}

function renderSkillsPage(overrides: Partial<SkillsMockState> = {}) {
  const agents = structuredClone(AGENT_LIST);
  // Make two agents bound to os_react so uninstall shows a list of affected agents.
  const pip = agents.find((agent) => agent.key === "pip");
  if (pip) {
    pip.skills = [{ owner_skill_id: "os_react", slug: "react-vite-starter", name: "React Vite Starter" }];
  }
  const state: SkillsMockState = {
    catalog: structuredClone(CATALOG_ITEMS),
    installed: structuredClone(OWNER_SKILLS),
    agents,
    installErrors: {},
    fileErrors: false,
    uninstallErrors: {},
    ...overrides,
  };
  const fetchMock = installSkillsApi(state);
  const queryClient = createQueryClient();
  queryClient.setQueryData(qk.session, SESSION);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <SkillsPage />
    </QueryClientProvider>,
  );
  return { fetchMock, state, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("SkillsPage", () => {
  it("lists market cards with source/license/GitHub link, filters by category/search, and installs with loading/error states", async () => {
    const { fetchMock, state } = renderSkillsPage();

    expect(await screen.findByTestId("skills-page")).toBeInTheDocument();
    expect(await screen.findByTestId("skill-card-sk_official_react_vite_starter")).toBeInTheDocument();
    expect(await screen.findByTestId("skill-installed-badge-sk_official_react_vite_starter")).toBeInTheDocument();
    expect(screen.getByTestId("install-skill-sk_official_react_vite_starter")).toBeDisabled();

    const designCard = screen.getByTestId("skill-card-sk_community_frontend_design");
    expect(designCard).toHaveTextContent("Frontend Design Review");
    expect(designCard).toHaveTextContent("社区");
    expect(designCard).toHaveTextContent("design");
    expect(designCard).toHaveTextContent("未声明许可");
    const sourceLink = within(designCard).getByTestId("skill-source-sk_community_frontend_design");
    expect(sourceLink).toHaveAttribute(
      "href",
      "https://github.com/anthropics/skills/tree/main/skills/frontend-design",
    );
    expect(sourceLink).toHaveAttribute("target", "_blank");
    expect(sourceLink).toHaveAttribute("rel", "noopener noreferrer");

    // Category filter hits the catalog API with category=design.
    fireEvent.click(screen.getByTestId("skill-category-design"));
    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).some(([url]) => url.includes("/api/skills/catalog?") && url.includes("category=design")),
      ).toBe(true),
    );
    await waitFor(() =>
      expect(screen.queryByTestId("skill-card-sk_official_react_vite_starter")).not.toBeInTheDocument(),
    );
    expect(screen.getByTestId("skill-card-sk_community_frontend_design")).toBeInTheDocument();

    // Back to all + search.
    fireEvent.click(screen.getByTestId("skill-category-all"));
    fireEvent.change(screen.getByLabelText("搜索技能"), { target: { value: "sql" } });
    fireEvent.click(screen.getByRole("button", { name: /搜索/ }));
    await waitFor(() =>
      expect(fetchCalls(fetchMock).some(([url]) => url.includes("q=sql"))).toBe(true),
    );
    await waitFor(() =>
      expect(screen.getByTestId("skill-card-sk_community_data_sql")).toBeInTheDocument(),
    );
    expect(screen.queryByTestId("skill-card-sk_community_frontend_design")).not.toBeInTheDocument();

    // Clear search again.
    fireEvent.change(screen.getByLabelText("搜索技能"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /搜索/ }));
    await screen.findByTestId("skill-card-sk_community_frontend_design");

    // Install with a pending request shows loading and then refreshes the installed state.
    const pending = Promise.withResolvers<Response>();
    state.pendingInstall = pending.promise;
    const installButton = screen.getByTestId("install-skill-sk_community_frontend_design") as HTMLButtonElement;
    fireEvent.click(installButton);
    await waitFor(() => expect(installButton).toHaveTextContent("安装中…"));
    expect(installButton).toBeDisabled();
    const pendingCall = fetchCalls(fetchMock).find(
      ([url, init]) => url.endsWith("/install") && init.method === "POST",
    );
    expect(pendingCall?.[0]).toBe("/api/skills/catalog/sk_community_frontend_design/install");
    const installed = await handleInstall(state, "sk_community_frontend_design");
    pending.resolve(installed);
    expect(await screen.findByTestId("skill-install-success")).toHaveTextContent("已安装「Frontend Design Review」");
    expect(await screen.findByTestId("skill-installed-badge-sk_community_frontend_design")).toBeInTheDocument();
    expect(screen.getByTestId("skills-tab-library")).toHaveTextContent("我的技能库（3）");
  });

  it("shows readable install errors (502 skill_fetch_failed / 413 skill_too_large) without marking installed", async () => {
    const { state } = renderSkillsPage({
      installErrors: {
        sk_community_frontend_design: () => apiError(502, "skill_fetch_failed", "upstream"),
      },
    });
    const card = await screen.findByTestId("skill-card-sk_community_frontend_design");
    fireEvent.click(within(card).getByTestId("install-skill-sk_community_frontend_design"));
    const error = await screen.findByTestId("skill-install-error-sk_community_frontend_design");
    expect(error).toHaveTextContent("从 GitHub 拉取技能失败");
    expect(error).toHaveTextContent("skill_fetch_failed");
    expect(within(card).queryByTestId("skill-installed-badge-sk_community_frontend_design")).not.toBeInTheDocument();

    state.installErrors.sk_community_frontend_design = () =>
      apiError(413, "skill_too_large", "too large");
    fireEvent.click(within(card).getByTestId("install-skill-sk_community_frontend_design"));
    await waitFor(() =>
      expect(screen.getByTestId("skill-install-error-sk_community_frontend_design")).toHaveTextContent(
        "超过大小限制",
      ),
    );
    expect(screen.getByTestId("skill-install-error-sk_community_frontend_design")).toHaveTextContent(
      "skill_too_large",
    );
  });

  it("shows library detail/files, loads file content with encoded path, and uninstalls with affected-agent reminder", async () => {
    const { fetchMock, state } = renderSkillsPage();

    fireEvent.click(await screen.findByTestId("skills-tab-library"));
    expect(await screen.findByTestId("skill-library-panel")).toBeInTheDocument();
    expect(await screen.findByTestId("installed-skill-os_react")).toBeInTheDocument();
    expect(screen.getByTestId("installed-skill-os_sql")).toBeInTheDocument();

    // Default selected skill detail (react) shows metadata, files and bound agents.
    const detail = await screen.findByTestId("skill-detail");
    expect(detail).toHaveTextContent("React Vite Starter");
    expect(detail).toHaveTextContent("内置");
    expect(detail).toHaveTextContent("MIT");
    expect(detail).toHaveTextContent("Nova");
    expect(detail).toHaveTextContent("Pip");
    expect(detail).toHaveTextContent("skills/builtin/react-vite-starter");

    // File with nested path is URL-encoded including the slash.
    fireEvent.click(screen.getByTestId("skill-file-references/structure.md"));
    expect(await screen.findByTestId("skill-file-content")).toHaveTextContent("path: references/structure.md");
    const fileCall = fetchCalls(fetchMock).find(([url]) => url.includes("/api/skills/installed/os_react/files/"));
    expect(fileCall?.[0]).toBe("/api/skills/installed/os_react/files/references%2Fstructure.md");

    // File 404 is readable.
    state.fileErrors = true;
    fireEvent.click(screen.getByTestId("skill-file-SKILL.md"));
    expect(await screen.findByTestId("skill-file-error")).toHaveTextContent("技能文件不存在");
    state.fileErrors = false;

    // Confirm uninstall lists affected agents before calling DELETE.
    fireEvent.click(screen.getByTestId("uninstall-skill"));
    const confirm = await screen.findByTestId("uninstall-confirm");
    expect(confirm).toHaveTextContent("Nova、Pip");
    expect(confirm).toHaveTextContent("2 个智能体");
    expect(
      fetchCalls(fetchMock).filter(([, init]) => init.method === "DELETE"),
    ).toHaveLength(0);

    // Uninstall error is readable first.
    state.uninstallErrors.os_react = () => apiError(404, "owner_skill_not_found");
    fireEvent.click(screen.getByTestId("confirm-uninstall-skill"));
    const uninstallError = await screen.findByTestId("skill-uninstall-error");
    expect(uninstallError).toHaveTextContent("已安装的技能不存在");

    // Then successful uninstall returns affected agents.
    delete state.uninstallErrors.os_react;
    fireEvent.click(screen.getByTestId("confirm-uninstall-skill"));
    const success = await screen.findByTestId("skill-uninstall-success");
    expect(success).toHaveTextContent("已卸载「React Vite Starter」");
    expect(success).toHaveTextContent("Nova、Pip");
    const deleteCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/skills/installed/os_react" && init.method === "DELETE",
    );
    expect(deleteCall).toBeTruthy();
    await waitFor(() =>
      expect(screen.queryByTestId("installed-skill-os_react")).not.toBeInTheDocument(),
    );
    // Next selected skill is SQL Analytics, which has no bound agents.
    fireEvent.click(screen.getByTestId("uninstall-skill"));
    expect(await screen.findByTestId("uninstall-confirm")).toHaveTextContent("没有智能体绑定该技能");
  });
});
