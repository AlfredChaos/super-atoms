import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { PlusIcon, SaveIcon, Trash2Icon } from "lucide-react";

import { ConfigCard, ErrorBanner, ErrorNote, InfoBanner, SuccessBanner } from "@/components/config/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import type { ToolGrantInput } from "@/lib/config-api";
import {
  useAgentDetail,
  useConnectorAccounts,
  useConnectorToolkits,
  useInstalledSkills,
  useProviders,
  usePutAgentSkills,
  usePutToolGrants,
  useUpdateAgent,
} from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { formatDateTime, shortHash } from "@/lib/format";
import type {
  Agent,
  AgentPatchBody,
  ConnectorAccount,
  ConnectorToolkit,
  ProviderConfig,
  ToolGrant,
  ToolGrantKind,
  WritePolicy,
} from "@/lib/types";

const MAX_INSTRUCTIONS = 32_000;
const MAX_SKILLS = 20;
const MAX_PARAMS_BYTES = 4 * 1024;
const SECRET_KEYS: Record<string, true> = {
  api_key: true,
  apikey: true,
  "api-key": true,
  authorization: true,
  secret: true,
  password: true,
};

const SELECT_CLASS =
  "h-8 w-full rounded-lg border border-input bg-background px-2.5 text-sm text-foreground outline-none transition-colors focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50";

const MEDIA_TOOLS = [
  { name: "generate_image", kind: "write", description: "生成图片（付费/写副作用，需审批）" },
  { name: "generate_video", kind: "write", description: "生成视频（付费/写副作用，需审批）" },
] as const;

/* ------------------------------------------------------------------ */
/* Helpers                                                              */
/* ------------------------------------------------------------------ */

interface ConfigSnapshot {
  instructions: string;
  providerId: string;
  model: string;
  params: Record<string, unknown>;
}

function configFromAgent(agent: Agent): ConfigSnapshot {
  const config = agent.model_config ?? { provider_config_id: null, model: null, params: {} };
  const params =
    config.params && typeof config.params === "object" && !Array.isArray(config.params)
      ? config.params
      : {};
  return {
    instructions: agent.instructions ?? "",
    providerId: config.provider_config_id ?? "",
    model: config.model ?? "",
    params,
  };
}

function prettyParams(params: Record<string, unknown>): string {
  return Object.keys(params).length === 0 ? "{}" : JSON.stringify(params, null, 2);
}

function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

function sameJson(a: unknown, b: unknown): boolean {
  return canonicalJson(a) === canonicalJson(b);
}

function containsSecretKey(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(containsSecretKey);
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).some(([key, item]) => {
      const normalized = key.trim().toLowerCase();
      return Boolean(SECRET_KEYS[normalized]) || normalized.includes("api_key") || containsSecretKey(item);
    });
  }
  return false;
}

function parseParams(text: string): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, value: {} };
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return { ok: false, error: "模型参数必须是合法的 JSON 对象（例如 {\"temperature\": 0.2}）。" };
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { ok: false, error: "模型参数必须是 JSON 对象，不能是数组、字符串或数字。" };
  }
  const bytes = new TextEncoder().encode(JSON.stringify(parsed)).length;
  if (bytes > MAX_PARAMS_BYTES) {
    return { ok: false, error: "模型参数序列化后超过 4KB 上限。" };
  }
  if (containsSecretKey(parsed)) {
    return { ok: false, error: "模型参数不能包含 api_key / secret 等敏感字段；密钥只能由运维以 Secret 引用名配置。" };
  }
  return { ok: true, value: parsed as Record<string, unknown> };
}

interface EditableGrant {
  key: string;
  kind: ToolGrantKind;
  connector_account_id: string | null;
  provider_config_id: string | null;
  toolkit: string;
  tools: string[];
  write_policy: WritePolicy;
  enabled: boolean;
}

function grantTargetId(grant: EditableGrant): string {
  return grant.kind === "connector"
    ? (grant.connector_account_id ?? "missing-account")
    : (grant.provider_config_id ?? "missing-provider");
}

function toEditableGrant(grant: ToolGrant): EditableGrant {
  return {
    key: grant.id ?? `${grant.kind}:${grant.connector_account_id ?? grant.provider_config_id ?? "unknown"}`,
    kind: grant.kind,
    connector_account_id: grant.connector_account_id ?? null,
    provider_config_id: grant.provider_config_id ?? null,
    toolkit: grant.toolkit ?? (grant.kind === "media" ? "media" : ""),
    tools: [...(grant.tools ?? [])],
    write_policy: grant.write_policy === "deny" ? "deny" : "approval",
    enabled: grant.enabled !== false,
  };
}

function canonicalGrants(grants: EditableGrant[]): string {
  return JSON.stringify(
    [...grants]
      .map((grant) => ({
        kind: grant.kind,
        connector_account_id: grant.connector_account_id,
        provider_config_id: grant.provider_config_id,
        toolkit: grant.toolkit,
        tools: [...grant.tools].sort(),
        write_policy: grant.write_policy,
        enabled: grant.enabled,
      }))
      .sort((a, b) =>
        `${a.kind}:${a.connector_account_id ?? a.provider_config_id}`.localeCompare(
          `${b.kind}:${b.connector_account_id ?? b.provider_config_id}`,
        ),
      ),
  );
}

function toGrantInput(grant: EditableGrant): ToolGrantInput {
  return {
    kind: grant.kind,
    connector_account_id: grant.kind === "connector" ? grant.connector_account_id : null,
    provider_config_id: grant.kind === "media" ? grant.provider_config_id : null,
    tools: grant.tools,
    write_policy: grant.write_policy,
    enabled: grant.enabled,
  };
}

/* ------------------------------------------------------------------ */
/* Panel wrapper (fetch detail, mount editor per agent)                */
/* ------------------------------------------------------------------ */

export function AgentDetailPanel({
  agentId,
  projectId,
}: {
  agentId: string;
  projectId: string | undefined;
}) {
  const detailQuery = useAgentDetail(agentId);

  if (detailQuery.isLoading) {
    return (
      <div className="rounded-xl border border-border bg-card">
        <LoadingState label="正在加载智能体配置…" />
      </div>
    );
  }
  if (detailQuery.error) {
    return (
      <ErrorState
        title="无法加载智能体配置"
        message={describeError(detailQuery.error)}
        onRetry={() => void detailQuery.refetch()}
      />
    );
  }
  if (!detailQuery.data) return null;
  return <AgentEditor key={detailQuery.data.id} agent={detailQuery.data} projectId={projectId} />;
}

/* ------------------------------------------------------------------ */
/* Editor                                                               */
/* ------------------------------------------------------------------ */

function AgentEditor({ agent, projectId }: { agent: Agent; projectId: string | undefined }) {
  const installedSkillsQuery = useInstalledSkills();
  const llmProvidersQuery = useProviders("llm");
  const mediaProvidersQuery = useProviders("media");
  const accountsQuery = useConnectorAccounts();
  const toolkitsQuery = useConnectorToolkits();

  const updateAgent = useUpdateAgent(projectId);
  const putSkills = usePutAgentSkills(projectId, agent.id);
  const putGrants = usePutToolGrants(projectId, agent.id);

  /* ----- config (instructions / model) ----- */
  const initialConfig = useMemo(() => configFromAgent(agent), [agent]);
  const [instructions, setInstructions] = useState(initialConfig.instructions);
  const [providerId, setProviderId] = useState(initialConfig.providerId);
  const [model, setModel] = useState(initialConfig.model);
  const [paramsText, setParamsText] = useState(() => prettyParams(initialConfig.params));
  const [savedConfig, setSavedConfig] = useState<ConfigSnapshot>(initialConfig);
  const [configError, setConfigError] = useState<unknown>(null);
  const [configSuccess, setConfigSuccess] = useState<string | null>(null);

  const parsedParams = useMemo(() => parseParams(paramsText), [paramsText]);
  const nextProviderId = providerId || null;
  const nextModel = model.trim() || null;
  const modelDirty =
    nextProviderId !== (savedConfig.providerId || null) ||
    nextModel !== (savedConfig.model || null) ||
    !parsedParams.ok ||
    !sameJson(parsedParams.ok ? parsedParams.value : {}, savedConfig.params);
  const instructionsDirty = instructions !== savedConfig.instructions;
  const configDirty = instructionsDirty || modelDirty;

  const llmProviders = llmProvidersQuery.data ?? [];
  const selectedProvider = llmProviders.find((provider) => provider.id === providerId) ?? null;
  const defaultProvider =
    llmProviders.find((provider) => provider.is_default && provider.scope === "owner") ??
    llmProviders.find((provider) => provider.is_default && provider.scope === "system") ??
    null;

  async function handleSaveConfig() {
    setConfigError(null);
    setConfigSuccess(null);
    if (!instructions.trim()) {
      setConfigError(new Error("系统提示词不能为空。"));
      return;
    }
    if (instructions.length > MAX_INSTRUCTIONS) {
      setConfigError(new Error(`系统提示词不能超过 ${MAX_INSTRUCTIONS.toLocaleString("en-US")} 个字符。`));
      return;
    }
    if (!parsedParams.ok) {
      setConfigError(new Error(parsedParams.error));
      return;
    }
    const body: AgentPatchBody = {};
    if (instructionsDirty) body.instructions = instructions;
    if (modelDirty) {
      body.model_config = {
        provider_config_id: nextProviderId,
        model: nextModel,
        params: parsedParams.value,
      };
    }
    if (!body.instructions && !body.model_config) {
      setConfigSuccess("没有需要保存的改动。");
      return;
    }
    try {
      const updated = await updateAgent.mutateAsync({ agentId: agent.id, body });
      const next = configFromAgent(updated);
      setSavedConfig(next);
      setInstructions(next.instructions);
      setProviderId(next.providerId);
      setModel(next.model);
      setParamsText(prettyParams(next.params));
      setConfigSuccess(
        updated.effective_model
          ? `配置已保存（revision ${updated.revision}），生效模型：${updated.effective_model.adapter} / ${updated.effective_model.model}`
          : `配置已保存（revision ${updated.revision}），但当前没有可用模型。`,
      );
    } catch (cause) {
      setConfigError(cause);
    }
  }

  /* ----- skills binding ----- */
  const installedSkills = installedSkillsQuery.data ?? [];
  const initialSkillIds = useMemo(
    () => agent.skills.map((skill) => skill.owner_skill_id).sort(),
    [agent.skills],
  );
  const [savedSkillIds, setSavedSkillIds] = useState<string[]>(initialSkillIds);
  const [selectedSkillIds, setSelectedSkillIds] = useState<string[]>(initialSkillIds);
  const [skillsError, setSkillsError] = useState<unknown>(null);
  const [skillsSuccess, setSkillsSuccess] = useState<string | null>(null);
  const skillsDirty =
    [...savedSkillIds].sort().join("|") !== [...selectedSkillIds].sort().join("|");

  const skillRows: Array<{ id: string; name: string; slug: string; description?: string; sourceType?: string | null; fileCount?: number; missing?: boolean }> = [
    ...installedSkills.map((skill) => ({
      id: skill.id,
      name: skill.name,
      slug: skill.slug,
      description: skill.description,
      sourceType: skill.source_type ?? null,
      fileCount: skill.file_count,
      missing: false,
    })),
  ];
  for (const id of selectedSkillIds) {
    if (!installedSkills.some((skill) => skill.id === id)) {
      skillRows.push({
        id,
        name: "已不在技能库的技能",
        slug: id,
        description: "该技能可能已被卸载，保存前请取消勾选。",
        missing: true,
      });
    }
  }

  function toggleSkill(id: string) {
    setSelectedSkillIds((previous) => {
      if (previous.includes(id)) return previous.filter((item) => item !== id);
      if (previous.length >= MAX_SKILLS) return previous;
      return [...previous, id];
    });
  }

  async function handleSaveSkills() {
    setSkillsError(null);
    setSkillsSuccess(null);
    if (selectedSkillIds.length > MAX_SKILLS) {
      setSkillsError(new Error(`每个智能体最多绑定 ${MAX_SKILLS} 个技能。`));
      return;
    }
    try {
      const result = await putSkills.mutateAsync(selectedSkillIds);
      const ids = result.items.map((item) => item.owner_skill_id);
      setSavedSkillIds([...ids].sort());
      setSelectedSkillIds([...ids].sort());
      setSkillsSuccess(`技能绑定已保存（revision ${result.revision}，共 ${result.items.length} 个技能）。`);
    } catch (cause) {
      setSkillsError(cause);
    }
  }

  /* ----- tool grants ----- */
  const accounts = accountsQuery.data ?? [];
  const toolkits = toolkitsQuery.data ?? [];
  const mediaProviders = mediaProvidersQuery.data ?? [];
  const initialGrants = useMemo(() => agent.tool_grants.map(toEditableGrant), [agent.tool_grants]);
  const [savedGrants, setSavedGrants] = useState<EditableGrant[]>(initialGrants);
  const [grants, setGrants] = useState<EditableGrant[]>(initialGrants);
  const [grantsError, setGrantsError] = useState<unknown>(null);
  const [grantsSuccess, setGrantsSuccess] = useState<string | null>(null);
  const [addConnectorId, setAddConnectorId] = useState("");
  const [addMediaId, setAddMediaId] = useState("");
  const grantsDirty = canonicalGrants(savedGrants) !== canonicalGrants(grants);

  function toolkitDefinition(toolkit: string): ConnectorToolkit | undefined {
    return toolkits.find((item) => item.toolkit === toolkit);
  }

  function toolsForGrant(grant: EditableGrant): Array<{ name: string; kind: string; description?: string }> {
    if (grant.kind === "media") return [...MEDIA_TOOLS];
    const account = accounts.find((item) => item.id === grant.connector_account_id);
    const definition = toolkitDefinition(account?.toolkit ?? grant.toolkit);
    if (definition) return definition.tools;
    return grant.tools.map((name) => ({ name, kind: "unknown", description: "未知工具类型" }));
  }

  function updateGrant(key: string, updater: (grant: EditableGrant) => EditableGrant) {
    setGrants((previous) => previous.map((grant) => (grant.key === key ? updater(grant) : grant)));
  }

  function toggleGrantTool(key: string, toolName: string) {
    updateGrant(key, (grant) => ({
      ...grant,
      tools: grant.tools.includes(toolName)
        ? grant.tools.filter((name) => name !== toolName)
        : [...grant.tools, toolName],
    }));
  }

  const availableConnectorAccounts = accounts.filter(
    (account) =>
      account.status === "connected" &&
      !grants.some(
        (grant) => grant.kind === "connector" && grant.connector_account_id === account.id,
      ),
  );
  const availableMediaProviders = mediaProviders.filter(
    (provider) =>
      provider.enabled && !grants.some((grant) => grant.kind === "media" && grant.provider_config_id === provider.id),
  );

  function addConnectorGrant() {
    const account = accounts.find((item) => item.id === addConnectorId);
    if (!account) return;
    const definition = toolkitDefinition(account.toolkit);
    const next: EditableGrant = {
      key: `connector:${account.id}`,
      kind: "connector",
      connector_account_id: account.id,
      provider_config_id: null,
      toolkit: definition?.toolkit ?? account.toolkit,
      tools: [],
      write_policy: "approval",
      enabled: true,
    };
    setGrants((previous) => [...previous, next]);
    setAddConnectorId("");
  }

  function addMediaGrant() {
    const provider = mediaProviders.find((item) => item.id === addMediaId);
    if (!provider) return;
    const next: EditableGrant = {
      key: `media:${provider.id}`,
      kind: "media",
      connector_account_id: null,
      provider_config_id: provider.id,
      toolkit: "media",
      tools: [],
      write_policy: "approval",
      enabled: true,
    };
    setGrants((previous) => [...previous, next]);
    setAddMediaId("");
  }

  async function handleSaveGrants() {
    setGrantsError(null);
    setGrantsSuccess(null);
    if (grants.length > 20) {
      setGrantsError(new Error("每个智能体最多 20 条工具授权。"));
      return;
    }
    for (const grant of grants) {
      if (grant.tools.length === 0) {
        setGrantsError(new Error("每条授权至少勾选一个工具（默认拒绝：未列出的工具不可调用）。"));
        return;
      }
      if (grant.kind === "connector") {
        if (accountsQuery.data && !accounts.some((account) => account.id === grant.connector_account_id)) {
          setGrantsError(new Error("授权引用的连接器账号不存在，请移除该授权后重试。"));
          return;
        }
      } else if (mediaProvidersQuery.data && !mediaProviders.some((p) => p.id === grant.provider_config_id)) {
        setGrantsError(new Error("授权引用的媒体 Provider 不存在，请移除该授权后重试。"));
        return;
      }
    }
    try {
      const result = await putGrants.mutateAsync(grants.map(toGrantInput));
      const next = result.items.map(toEditableGrant);
      setSavedGrants(next);
      setGrants(next);
      setGrantsSuccess(`工具授权已保存（revision ${result.revision}，共 ${result.items.length} 条）。`);
    } catch (cause) {
      setGrantsError(cause);
    }
  }

  const sourceLabels: Record<string, string> = {
    agent_config: "Agent 配置",
    owner_default: "Owner 默认",
    system_default: "系统默认",
  };

  return (
    <div className="space-y-4" data-testid="agent-detail">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold tracking-tight">{agent.name}</h2>
            <Badge variant="secondary">{agent.role}</Badge>
            <Badge variant="outline">revision {agent.revision}</Badge>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">{agent.description}</p>
        </div>
        <p className="text-[11px] text-muted-foreground">最近更新：{formatDateTime(agent.updated_at)}</p>
      </div>

      {/* Read-only fields */}
      <ConfigCard
        title="基础信息（只读）"
        description="key / name / role / description / tools_whitelist / revision 由系统模板与项目克隆决定，不可在此修改。"
        testId="agent-readonly-section"
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-xs text-muted-foreground">
            <span>key</span>
            <Input aria-label="只读字段 key" value={agent.key} disabled readOnly />
          </label>
          <label className="space-y-1 text-xs text-muted-foreground">
            <span>name</span>
            <Input aria-label="只读字段 name" value={agent.name} disabled readOnly />
          </label>
          <label className="space-y-1 text-xs text-muted-foreground">
            <span>role</span>
            <Input aria-label="只读字段 role" value={agent.role} disabled readOnly />
          </label>
          <label className="space-y-1 text-xs text-muted-foreground">
            <span>avatar</span>
            <Input aria-label="只读字段 avatar" value={agent.avatar} disabled readOnly />
          </label>
          <label className="space-y-1 text-xs text-muted-foreground sm:col-span-2">
            <span>description</span>
            <Textarea aria-label="只读字段 description" value={agent.description} disabled readOnly rows={2} />
          </label>
        </div>
        <div className="mt-3 space-y-1.5">
          <p className="text-xs text-muted-foreground">tools_whitelist（内置工具白名单）</p>
          <div className="flex flex-wrap gap-1.5">
            {agent.tools_whitelist.length === 0 ? (
              <span className="text-xs text-muted-foreground">无内置工具</span>
            ) : (
              agent.tools_whitelist.map((tool) => (
                <Badge key={tool} variant="outline" className="font-mono text-[10px]">
                  {tool}
                </Badge>
              ))
            )}
          </div>
        </div>
      </ConfigCard>

      {/* Effective model */}
      <ConfigCard
        title="当前生效模型"
        description="effective_model 由服务端按「Agent 配置 → Owner 默认 → 系统默认」解析，只读。"
        testId="agent-effective-model-section"
      >
        {agent.effective_model ? (
          <dl
            data-testid="effective-model"
            className="grid gap-2 rounded-lg border border-border bg-background/60 p-3 text-xs sm:grid-cols-2"
          >
            <div>
              <dt className="text-muted-foreground">Provider</dt>
              <dd className="mt-0.5 font-mono">{shortHash(agent.effective_model.provider_id, 16)}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">adapter</dt>
              <dd className="mt-0.5 font-mono">{agent.effective_model.adapter}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">model</dt>
              <dd className="mt-0.5 font-mono" data-testid="effective-model-name">
                {agent.effective_model.model}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">source</dt>
              <dd className="mt-0.5" data-testid="effective-model-source">
                {sourceLabels[agent.effective_model.source] ?? agent.effective_model.source}
                <span className="ml-1 font-mono text-[10px] text-muted-foreground">
                  ({agent.effective_model.source})
                </span>
              </dd>
            </div>
          </dl>
        ) : (
          <InfoBanner tone="warning" testId="effective-model-missing">
            当前没有可用模型：请选择可用的 LLM Provider，或让 Owner/系统默认 Provider 处于启用状态；否则运行会失败。
          </InfoBanner>
        )}
      </ConfigCard>

      {/* Instructions + model config */}
      <ConfigCard
        title="系统提示词与模型配置"
        description="保存通过 PATCH /api/agents/{id}，revision 递增并写 agent.updated 事件；只影响后续运行。"
        actions={
          <Button
            size="sm"
            data-testid="save-agent-config"
            disabled={!configDirty || updateAgent.isPending}
            onClick={() => void handleSaveConfig()}
          >
            {updateAgent.isPending ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {updateAgent.isPending ? "保存中…" : "保存提示词与模型"}
          </Button>
        }
        testId="agent-config-section"
      >
        <div className="space-y-4">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="agent-instructions" className="text-xs font-medium text-foreground">
                系统提示词（instructions）
              </label>
              <span
                data-testid="instructions-counter"
                className={instructions.length > MAX_INSTRUCTIONS ? "text-[11px] text-destructive" : "text-[11px] text-muted-foreground"}
              >
                {instructions.length.toLocaleString("en-US")} / {MAX_INSTRUCTIONS.toLocaleString("en-US")}
              </span>
            </div>
            <Textarea
              id="agent-instructions"
              aria-label="系统提示词"
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
              rows={8}
              aria-invalid={!instructions.trim() || instructions.length > MAX_INSTRUCTIONS}
              placeholder="输入该智能体的系统提示词"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor="agent-provider" className="block text-xs font-medium text-foreground">
                模型 Provider
              </label>
              <select
                id="agent-provider"
                aria-label="模型 Provider"
                className={SELECT_CLASS}
                value={providerId}
                onChange={(event) => setProviderId(event.target.value)}
              >
                <option value="">跟随默认（Owner 默认 → 系统默认）</option>
                {llmProviders.map((provider) => (
                  <option key={provider.id} value={provider.id} disabled={!provider.enabled}>
                    {provider.label} · {provider.adapter}
                    {provider.scope === "system" ? "（系统 · 只读配置）" : provider.is_default ? "（Owner 默认）" : ""}
                    {!provider.enabled ? "（已禁用）" : ""}
                  </option>
                ))}
              </select>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                系统 Provider 只读（不能在此修改），但可作为模型来源；留空时按 Owner 默认 → 系统默认解析
                {defaultProvider ? `（当前默认：${defaultProvider.label}）` : ""}。
              </p>
              {llmProvidersQuery.error && (
                <ErrorNote message={`无法加载 Provider 列表：${describeError(llmProvidersQuery.error)}`} />
              )}
              {selectedProvider && (
                <div
                  data-testid="selected-provider-meta"
                  className="space-y-1 rounded-lg border border-border bg-background/60 p-2.5 text-[11px] text-muted-foreground"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="outline">{selectedProvider.adapter}</Badge>
                    <Badge variant="secondary">{selectedProvider.scope === "system" ? "系统 Provider · 只读" : "Owner Provider"}</Badge>
                    {!selectedProvider.enabled && <Badge variant="destructive">已禁用</Badge>}
                  </div>
                  <p>
                    默认模型：<span className="font-mono">{selectedProvider.default_model}</span>
                  </p>
                  <p>
                    Secret 引用名：<span className="font-mono">{selectedProvider.api_key_ref ?? "—"}</span>
                    （仅引用名，不显示也不接受明文密钥）
                  </p>
                  {selectedProvider.base_url && (
                    <p>
                      base_url：<span className="font-mono">{selectedProvider.base_url}</span>
                    </p>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <label htmlFor="agent-model" className="block text-xs font-medium text-foreground">
                模型名（可留空）
              </label>
              <Input
                id="agent-model"
                aria-label="模型名"
                value={model}
                onChange={(event) => setModel(event.target.value)}
                placeholder={
                  selectedProvider?.default_model
                    ? `留空使用 ${selectedProvider.default_model}`
                    : "留空使用 Provider 默认模型"
                }
              />
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                模型名留空时使用所选 Provider 的默认模型；Provider 也留空时使用默认解析结果。
              </p>
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="agent-params" className="block text-xs font-medium text-foreground">
              模型参数 params（JSON 对象）
            </label>
            <Textarea
              id="agent-params"
              aria-label="模型参数"
              className="font-mono text-xs"
              value={paramsText}
              onChange={(event) => setParamsText(event.target.value)}
              rows={4}
              spellCheck={false}
              aria-invalid={!parsedParams.ok}
            />
            {!parsedParams.ok ? (
              <ErrorNote message={parsedParams.error} testId="params-error" />
            ) : (
              <p className="text-[11px] text-muted-foreground">
                例如 {'{"temperature": 0.2}'}；上限 4KB；禁止写入 API key / secret 字段。
              </p>
            )}
          </div>

          {configError != null && (
            <ErrorBanner error={configError} title="保存失败" testId="agent-config-error" />
          )}
          {configSuccess && <SuccessBanner message={configSuccess} testId="agent-config-success" />}
        </div>
      </ConfigCard>

      {/* Skills binding */}
      <ConfigCard
        title="技能绑定"
        description="只可绑定当前 Owner 已安装的技能（最多 20 个）。技能为提示词/参考资料，不会越过工具授权。"
        actions={
          <Button
            size="sm"
            data-testid="save-agent-skills"
            disabled={!skillsDirty || putSkills.isPending}
            onClick={() => void handleSaveSkills()}
          >
            {putSkills.isPending ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {putSkills.isPending ? "保存中…" : "保存技能绑定"}
          </Button>
        }
        testId="agent-skills-section"
      >
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>
              已选 {selectedSkillIds.length} / {MAX_SKILLS}
            </span>
            <Link to="/skills" className="text-primary underline-offset-2 hover:underline">
              去技能市场安装 / 管理技能库
            </Link>
          </div>

          {installedSkillsQuery.isLoading && <p className="text-xs text-muted-foreground">正在加载已安装技能…</p>}
          {installedSkillsQuery.error && (
            <ErrorNote message={`无法加载技能库：${describeError(installedSkillsQuery.error)}`} />
          )}

          {!installedSkillsQuery.isLoading && skillRows.length === 0 && (
            <p className="rounded-lg border border-dashed border-border px-3 py-4 text-xs text-muted-foreground">
              技能库为空。先到「技能」页面安装技能，再回到这里绑定。
            </p>
          )}

          <ul className="space-y-2">
            {skillRows.map((skill) => {
              const checked = selectedSkillIds.includes(skill.id);
              const disabled = !checked && selectedSkillIds.length >= MAX_SKILLS;
              return (
                <li
                  key={skill.id}
                  className="flex items-start gap-2.5 rounded-lg border border-border bg-background/50 px-3 py-2"
                >
                  <input
                    id={`agent-skill-${skill.id}`}
                    type="checkbox"
                    className="mt-0.5 size-4 accent-primary"
                    aria-label={`绑定技能 ${skill.name}`}
                    checked={checked}
                    disabled={disabled}
                    onChange={() => toggleSkill(skill.id)}
                  />
                  <label htmlFor={`agent-skill-${skill.id}`} className="min-w-0 flex-1 cursor-pointer">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-medium text-foreground">{skill.name}</span>
                      <span className="font-mono text-[10px] text-muted-foreground">{skill.slug}</span>
                      {skill.sourceType && <Badge variant="outline">{skill.sourceType}</Badge>}
                      {skill.missing && <Badge variant="destructive">缺失</Badge>}
                      {typeof skill.fileCount === "number" && (
                        <span className="text-[10px] text-muted-foreground">{skill.fileCount} 个文件</span>
                      )}
                    </div>
                    {skill.description && (
                      <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">{skill.description}</p>
                    )}
                  </label>
                </li>
              );
            })}
          </ul>

          {skillsError != null && (
            <ErrorBanner error={skillsError} title="技能绑定保存失败" testId="agent-skills-error" />
          )}
          {skillsSuccess && <SuccessBanner message={skillsSuccess} testId="agent-skills-success" />}
        </div>
      </ConfigCard>

      {/* Tool grants */}
      <ConfigCard
        title="工具授权（默认拒绝）"
        description="Owner 连接器账号 / 媒体 Provider 按 Agent 单独授权；写/付费工具默认需审批，可改为 deny。"
        actions={
          <Button
            size="sm"
            data-testid="save-agent-grants"
            disabled={!grantsDirty || putGrants.isPending}
            onClick={() => void handleSaveGrants()}
          >
            {putGrants.isPending ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {putGrants.isPending ? "保存中…" : "保存工具授权"}
          </Button>
        }
        testId="agent-grants-section"
      >
        <div className="space-y-3">
          <InfoBanner testId="grants-default-deny-note">
            <strong>默认拒绝：</strong>没有 grant 的工具不可见、不可调用；未勾选的工具不会授予。
            写/付费工具在 <code>approval</code> 下每次调用都需审批，<code>deny</code> 完全禁止；
            <code>enabled=false</code> 保留配置但不生效。
          </InfoBanner>

          {grants.length === 0 && (
            <p
              data-testid="grants-empty"
              className="rounded-lg border border-dashed border-border px-3 py-4 text-xs text-muted-foreground"
            >
              当前没有任何工具授权：该智能体不能调用连接器或媒体生成工具。
            </p>
          )}

          <ul className="space-y-3">
            {grants.map((grant) => {
              const targetId = grantTargetId(grant);
              const account: ConnectorAccount | undefined =
                grant.kind === "connector"
                  ? accounts.find((item) => item.id === grant.connector_account_id)
                  : undefined;
              const provider: ProviderConfig | undefined =
                grant.kind === "media"
                  ? mediaProviders.find((item) => item.id === grant.provider_config_id)
                  : undefined;
              const targetLabel =
                grant.kind === "connector"
                  ? account
                    ? `${account.display_name}（${account.toolkit}）`
                    : accountsQuery.isLoading
                      ? "正在加载连接器账号…"
                      : `账号不可用（${grant.connector_account_id ?? "未指定"}）`
                  : provider
                    ? `${provider.label}${provider.enabled ? "" : "（已禁用）"}`
                    : mediaProvidersQuery.isLoading
                      ? "正在加载媒体 Provider…"
                      : `媒体 Provider 不可用（${grant.provider_config_id ?? "未指定"}）`;
              const tools = toolsForGrant(grant);
              const missingTarget =
                grant.kind === "connector"
                  ? Boolean(accountsQuery.data) && !account
                  : Boolean(mediaProvidersQuery.data) && !provider;
              return (
                <li
                  key={grant.key}
                  data-testid={`grant-${grant.kind}-${targetId}`}
                  className="space-y-2.5 rounded-lg border border-border bg-background/50 p-3"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="secondary">{grant.kind === "connector" ? "连接器授权" : "媒体授权"}</Badge>
                        <span className="text-xs font-medium text-foreground">{targetLabel}</span>
                        {account?.is_mock && <Badge variant="outline">Mock 账号</Badge>}
                        {account && account.status !== "connected" && (
                          <Badge variant="destructive">状态：{account.status}</Badge>
                        )}
                        {grant.kind === "media" && <Badge variant="outline">toolkit: media</Badge>}
                      </div>
                      <p className="font-mono text-[10px] text-muted-foreground">{targetId}</p>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      aria-label={`移除授权 ${targetId}`}
                      onClick={() => setGrants((previous) => previous.filter((item) => item.key !== grant.key))}
                    >
                      <Trash2Icon className="size-3.5" aria-hidden="true" />
                      移除
                    </Button>
                  </div>

                  {missingTarget && (
                    <ErrorNote message="该授权引用的账号或 Provider 已不存在，保存会被拒绝；请移除这条授权。" />
                  )}

                  <div className="space-y-1">
                    <p className="text-[11px] font-medium text-muted-foreground">允许的工具（至少选 1 个）</p>
                    <div className="grid gap-1.5 sm:grid-cols-2">
                      {tools.map((tool) => {
                        const checked = grant.tools.includes(tool.name);
                        const isWrite = tool.kind !== "read";
                        const writeLabel = isWrite
                          ? grant.write_policy === "deny"
                            ? "写 · deny 禁止"
                            : "写 · 需审批"
                          : "只读";
                        return (
                          <label
                            key={tool.name}
                            className="flex items-start gap-2 rounded-md border border-border/70 bg-background px-2 py-1.5 text-xs"
                          >
                            <input
                              type="checkbox"
                              className="mt-0.5 size-4 accent-primary"
                              aria-label={`工具 ${tool.name}`}
                              checked={checked}
                              onChange={() => toggleGrantTool(grant.key, tool.name)}
                            />
                            <span className="min-w-0 flex-1">
                              <span className="flex flex-wrap items-center gap-1.5">
                                <span className="font-mono text-[11px] text-foreground">{tool.name}</span>
                                <Badge
                                  variant={isWrite && grant.write_policy === "deny" ? "destructive" : "outline"}
                                  className="text-[10px]"
                                >
                                  {writeLabel}
                                </Badge>
                              </span>
                              {tool.description && (
                                <span className="mt-0.5 block text-[10px] leading-relaxed text-muted-foreground">
                                  {tool.description}
                                </span>
                              )}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-end gap-3">
                    <label className="space-y-1 text-[11px] text-muted-foreground">
                      <span className="block">写/付费策略（write_policy）</span>
                      <select
                        aria-label={`写策略 ${targetId}`}
                        className={`${SELECT_CLASS} w-52`}
                        value={grant.write_policy}
                        onChange={(event) =>
                          updateGrant(grant.key, (current) => ({
                            ...current,
                            write_policy: event.target.value === "deny" ? "deny" : "approval",
                          }))
                        }
                      >
                        <option value="approval">approval · 每次写/付费需审批</option>
                        <option value="deny">deny · 禁止写/付费调用</option>
                      </select>
                    </label>
                    <label className="flex items-center gap-2 pb-1.5 text-xs text-foreground">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        aria-label={`启用授权 ${targetId}`}
                        checked={grant.enabled}
                        onChange={(event) =>
                          updateGrant(grant.key, (current) => ({ ...current, enabled: event.target.checked }))
                        }
                      />
                      启用（enabled）
                    </label>
                  </div>
                </li>
              );
            })}
          </ul>

          <div className="grid gap-3 rounded-lg border border-dashed border-border p-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <p className="text-xs font-medium text-foreground">添加连接器授权</p>
              {accountsQuery.isLoading ? (
                <p className="text-[11px] text-muted-foreground">正在加载 Owner 连接器账号…</p>
              ) : accountsQuery.error ? (
                <ErrorNote message={`无法加载连接器账号：${describeError(accountsQuery.error)}`} />
              ) : availableConnectorAccounts.length === 0 ? (
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  {accounts.length === 0 ? (
                    <>
                      还没有已连接的账号。请先到{" "}
                      <Link to="/settings/connectors" className="text-primary underline-offset-2 hover:underline">
                        连接器页面
                      </Link>{" "}
                      连接账号。
                    </>
                  ) : (
                    "没有可新增的已连接账号（可能都已授权，或账号尚未 connected）。"
                  )}
                </p>
              ) : (
                <>
                  <select
                    aria-label="添加连接器账号"
                    className={SELECT_CLASS}
                    value={addConnectorId}
                    onChange={(event) => setAddConnectorId(event.target.value)}
                  >
                    <option value="">选择已连接账号…</option>
                    {availableConnectorAccounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.toolkit} · {account.display_name}
                        {account.is_mock ? "（mock）" : ""}
                      </option>
                    ))}
                  </select>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    data-testid="add-connector-grant"
                    disabled={!addConnectorId}
                    onClick={addConnectorGrant}
                  >
                    <PlusIcon className="size-3.5" aria-hidden="true" />
                    添加连接器授权
                  </Button>
                </>
              )}
            </div>

            <div className="space-y-1.5">
              <p className="text-xs font-medium text-foreground">添加媒体授权</p>
              {mediaProvidersQuery.isLoading ? (
                <p className="text-[11px] text-muted-foreground">正在加载媒体 Provider…</p>
              ) : mediaProvidersQuery.error ? (
                <ErrorNote message={`无法加载媒体 Provider：${describeError(mediaProvidersQuery.error)}`} />
              ) : availableMediaProviders.length === 0 ? (
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  没有可新增的已启用媒体 Provider（kind=media）。可跳过媒体授权。
                </p>
              ) : (
                <>
                  <select
                    aria-label="添加媒体 Provider"
                    className={SELECT_CLASS}
                    value={addMediaId}
                    onChange={(event) => setAddMediaId(event.target.value)}
                  >
                    <option value="">选择媒体 Provider…</option>
                    {availableMediaProviders.map((provider) => (
                      <option key={provider.id} value={provider.id}>
                        {provider.label} · {provider.adapter}
                        {provider.scope === "system" ? "（系统 · 只读）" : ""}
                      </option>
                    ))}
                  </select>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    data-testid="add-media-grant"
                    disabled={!addMediaId}
                    onClick={addMediaGrant}
                  >
                    <PlusIcon className="size-3.5" aria-hidden="true" />
                    添加媒体授权
                  </Button>
                </>
              )}
            </div>
          </div>

          {toolkitsQuery.error && (
            <ErrorNote message={`无法加载连接器工具目录：${describeError(toolkitsQuery.error)}`} />
          )}

          {grantsError != null && (
            <ErrorBanner error={grantsError} title="工具授权保存失败" testId="agent-grants-error" />
          )}
          {grantsSuccess && <SuccessBanner message={grantsSuccess} testId="agent-grants-success" />}
        </div>
      </ConfigCard>
    </div>
  );
}

