import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  CheckIcon,
  PlusIcon,
  SaveIcon,
  SearchIcon,
  SparklesIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";

import { BotAvatar } from "@/components/BotAvatar";
import { ConfigCard, ErrorBanner, ErrorNote, InfoBanner, SuccessBanner } from "@/components/config/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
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
import type {
  Agent,
  AgentModelConfig,
  ConnectorAccount,
  ConnectorToolkit,
  OwnerSkill,
  ProviderConfig,
  ToolGrant,
  ToolGrantKind,
  WritePolicy,
} from "@/lib/types";

const MAX_INSTRUCTIONS = 32_000;
const MAX_SOUL = 4_000;
const MAX_SKILLS = 20;

const CARD_CLASS =
  "rounded-[16px] border-card-border bg-card p-[15px_17px_16px] shadow-[0_8px_22px_rgba(104,62,38,.045)]";

const SOUL_TEMPLATES = [
  {
    label: "严谨工程师",
    text: "严谨、直接、重证据。先确认约束与验收标准，再给最小可行改动；不夸大结论。",
  },
  {
    label: "耐心管家",
    text: "耐心、周到、说话简洁。先复述目标，再拆解步骤；不确定时只问一个最小问题。",
  },
  {
    label: "尖锐评审",
    text: "敏锐、克制、不绕弯。优先指出风险和遗漏，给出可执行的修复建议。",
  },
] as const;

const MEDIA_TOOLS = [
  { name: "generate_image", kind: "write", description: "生成图片（付费/写副作用，需审批）" },
  { name: "generate_video", kind: "write", description: "生成视频（付费/写副作用，需审批）" },
] as const;

/* ------------------------------------------------------------------ */
/* Helpers                                                              */
/* ------------------------------------------------------------------ */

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

function skillTypeLabel(sourceType: string | null | undefined): string {
  if (sourceType === "builtin") return "内置";
  if (sourceType === "official") return "官方";
  if (sourceType === "community") return "社区";
  return sourceType || "技能";
}

function modelConfigOf(agent: Agent): Required<AgentModelConfig> {
  const config = agent.model_config ?? { provider_config_id: null, model: null, params: {} };
  const params =
    config.params && typeof config.params === "object" && !Array.isArray(config.params)
      ? config.params
      : {};
  return {
    provider_config_id: config.provider_config_id ?? null,
    model: config.model ?? null,
    params,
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
      <div className="rounded-[16px] border border-card-border bg-card">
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

  /* ----- page-level config (soul / instructions / model) ----- */
  const initialInstructions = agent.instructions ?? "";
  const initialSoul = agent.soul ?? "";
  const initialModelConfig = useMemo(() => modelConfigOf(agent), [agent]);

  const [savedInstructions, setSavedInstructions] = useState(initialInstructions);
  const [instructions, setInstructions] = useState(initialInstructions);
  const [savedSoul, setSavedSoul] = useState(initialSoul);
  const [soul, setSoul] = useState(initialSoul);
  const [savedModelConfig, setSavedModelConfig] = useState(initialModelConfig);
  const [providerId, setProviderId] = useState(initialModelConfig.provider_config_id ?? "");
  const [model, setModel] = useState(initialModelConfig.model ?? "");
  const [configError, setConfigError] = useState<unknown>(null);
  const [configSuccess, setConfigSuccess] = useState<string | null>(null);

  const instructionsDirty = instructions !== savedInstructions;
  const soulDirty = soul !== savedSoul;
  const modelDirty =
    (providerId || null) !== (savedModelConfig.provider_config_id ?? null) ||
    (model.trim() || null) !== (savedModelConfig.model ?? null);
  const configDirty = instructionsDirty || soulDirty || modelDirty;

  const llmProviders = llmProvidersQuery.data ?? [];
  const selectedProvider = llmProviders.find((provider) => provider.id === providerId) ?? null;
  const effectiveProvider =
    llmProviders.find((provider) => provider.id === agent.effective_model?.provider_id) ?? null;
  const metaProvider = selectedProvider ?? effectiveProvider;

  async function handleSaveConfig() {
    setConfigError(null);
    setConfigSuccess(null);
    if (!instructions.trim()) {
      setConfigError(new Error("系统提示词不能为空。"));
      return;
    }
    if (instructions.length > MAX_INSTRUCTIONS) {
      setConfigError(
        new Error(`系统提示词不能超过 ${MAX_INSTRUCTIONS.toLocaleString("en-US")} 个字符。`),
      );
      return;
    }
    if (soul.length > MAX_SOUL) {
      setConfigError(new Error(`Soul 不能超过 ${MAX_SOUL.toLocaleString("en-US")} 个字符。`));
      return;
    }
    const body: { instructions?: string; soul?: string; model_config?: AgentModelConfig } = {};
    if (instructionsDirty) body.instructions = instructions;
    if (soulDirty) body.soul = soul;
    if (modelDirty) {
      body.model_config = {
        provider_config_id: providerId || null,
        model: model.trim() || null,
        params: savedModelConfig.params,
      };
    }
    if (!body.instructions && !body.soul && !body.model_config) {
      setConfigSuccess("没有需要保存的改动。");
      return;
    }
    try {
      const updated = await updateAgent.mutateAsync({ agentId: agent.id, body });
      const nextInstructions = updated.instructions ?? "";
      const nextSoul = updated.soul ?? "";
      const nextModelConfig = modelConfigOf(updated);
      setSavedInstructions(nextInstructions);
      setInstructions(nextInstructions);
      setSavedSoul(nextSoul);
      setSoul(nextSoul);
      setSavedModelConfig(nextModelConfig);
      setProviderId(nextModelConfig.provider_config_id ?? "");
      setModel(nextModelConfig.model ?? "");
      setConfigSuccess("已保存");
    } catch (cause) {
      setConfigError(cause);
    }
  }

  /* ----- skills binding ----- */
  const installedSkills = installedSkillsQuery.data ?? [];
  const installedSkillById = useMemo(
    () => new Map(installedSkills.map((skill) => [skill.id, skill])),
    [installedSkills],
  );
  const boundSkillSummaryById = useMemo(
    () => new Map(agent.skills.map((skill) => [skill.owner_skill_id, skill])),
    [agent.skills],
  );
  const initialSkillIds = useMemo(
    () => agent.skills.map((skill) => skill.owner_skill_id),
    [agent.skills],
  );
  const [selectedSkillIds, setSelectedSkillIds] = useState<string[]>(initialSkillIds);
  const [skillsError, setSkillsError] = useState<unknown>(null);
  const [skillsSuccess, setSkillsSuccess] = useState<string | null>(null);
  const [pickerQuery, setPickerQuery] = useState("");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [activeOptionIndex, setActiveOptionIndex] = useState(0);
  const [limitNotice, setLimitNotice] = useState<string | null>(null);
  const listboxId = "agent-skill-listbox";
  const searchRef = useRef<HTMLInputElement>(null);

  const boundSkills = selectedSkillIds.map((id) => {
    const installed = installedSkillById.get(id);
    const summary = boundSkillSummaryById.get(id);
    const missing = !installedSkillsQuery.isLoading && !installed;
    return {
      id,
      name: installed?.name ?? summary?.name ?? "已不在技能库的技能",
      slug: installed?.slug ?? summary?.slug ?? id,
      sourceType: installed?.source_type ?? null,
      missing,
    };
  });

  const normalizedPickerQuery = pickerQuery.trim().toLowerCase();
  const pickerSkills: OwnerSkill[] = installedSkills.filter((skill) => {
    if (!normalizedPickerQuery) return true;
    return `${skill.name} ${skill.slug} ${skill.description ?? ""}`.toLowerCase().includes(normalizedPickerQuery);
  });
  const activeOption = pickerSkills[activeOptionIndex] ?? null;

  async function persistSkillIds(nextIds: string[]) {
    setSkillsError(null);
    setSkillsSuccess(null);
    if (nextIds.length > MAX_SKILLS) {
      setSkillsError(new Error(`每个智能体最多绑定 ${MAX_SKILLS} 个技能。`));
      return false;
    }
    try {
      const result = await putSkills.mutateAsync(nextIds);
      const ids = result.items.map((item) => item.owner_skill_id);
      setSelectedSkillIds(ids);
      setSkillsSuccess("已保存");
      return true;
    } catch (cause) {
      setSkillsError(cause);
      return false;
    }
  }

  function toggleSkill(skillId: string) {
    if (putSkills.isPending) return;
    const checked = selectedSkillIds.includes(skillId);
    if (!checked && selectedSkillIds.length >= MAX_SKILLS) {
      setLimitNotice(`最多绑定 ${MAX_SKILLS} 个技能，先移除一个再添加`);
      return;
    }
    setLimitNotice(null);
    const next = checked
      ? selectedSkillIds.filter((id) => id !== skillId)
      : [...selectedSkillIds, skillId];
    void persistSkillIds(next);
  }

  function handleSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!pickerOpen) setPickerOpen(true);
      setActiveOptionIndex((index) => Math.min(index + 1, Math.max(pickerSkills.length - 1, 0)));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveOptionIndex((index) => Math.max(index - 1, 0));
      return;
    }
    if (event.key === "Enter") {
      if (pickerOpen && activeOption) {
        event.preventDefault();
        toggleSkill(activeOption.id);
      }
      return;
    }
    if (event.key === "Escape") {
      setPickerOpen(false);
      return;
    }
    if (event.key === "Backspace" && pickerQuery === "" && selectedSkillIds.length > 0) {
      event.preventDefault();
      const lastId = selectedSkillIds[selectedSkillIds.length - 1];
      if (!putSkills.isPending) void persistSkillIds(selectedSkillIds.filter((id) => id !== lastId));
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
      setGrantsSuccess("已保存");
    } catch (cause) {
      setGrantsError(cause);
    }
  }

  const skillCountTone =
    selectedSkillIds.length >= MAX_SKILLS
      ? "text-[#B04619]"
      : selectedSkillIds.length >= 18
        ? "text-[#855800]"
        : "text-muted-foreground";

  return (
    <div className="space-y-3" data-testid="agent-detail">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <BotAvatar agent={agent.key} size={46} label={`${agent.name} avatar`} />
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-[25px] font-extrabold leading-[1.2] tracking-[-.022em]">{agent.name}</h1>
              <Badge variant="secondary">{agent.role}</Badge>
            </div>
            <p className="mt-1 text-xs text-body">{agent.description}</p>
          </div>
        </div>
        <div className="flex items-center gap-2.5">
          {configDirty && (
            <span
              data-testid="config-dirty-indicator"
              className="inline-flex items-center gap-1.5 text-[11px] text-[#855800]"
            >
              <span className="size-1.5 rounded-full bg-[#B5852E]" aria-hidden="true" />
              未保存
            </span>
          )}
          <Button
            size="sm"
            data-testid="save-agent-config"
            disabled={!configDirty || updateAgent.isPending}
            onClick={() => void handleSaveConfig()}
          >
            {updateAgent.isPending ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {updateAgent.isPending ? "保存中…" : "保存更改"}
          </Button>
        </div>
      </div>

      {configError != null && (
        <ErrorBanner error={configError} title="保存失败" testId="agent-config-error" />
      )}
      {configSuccess && <SuccessBanner message={configSuccess} testId="agent-config-success" />}

      {/* Soul */}
      <ConfigCard
        title={
          <span className="flex items-center gap-1.5">
            <SparklesIcon className="size-4 text-[#B04619]" aria-hidden="true" />
            <span className="font-mono text-[10px] uppercase tracking-[.14em] text-[#B04619]">
              SOUL · 灵魂
            </span>
          </span>
        }
        description={`人设会拼在系统提示词最前面：你是 ${agent.name}，{人设}。`}
        className={`${CARD_CLASS} border-[#EADCCB] bg-[#FFFDFA]`}
        testId="agent-soul-section"
      >
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {SOUL_TEMPLATES.map((template) => (
                <button
                  key={template.label}
                  type="button"
                  data-testid={`soul-template-${template.label}`}
                  onClick={() => {
                    setSoul(template.text);
                    setConfigSuccess(null);
                  }}
                  className="h-6 rounded-full border border-[#EDE5DC] bg-[#FDFBF8] px-2.5 text-[10.5px] text-body transition-colors hover:border-[#E2D0BE] hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                >
                  {template.label}
                </button>
              ))}
            </div>
            <span
              data-testid="soul-counter"
              className={
                soul.length > MAX_SOUL
                  ? "font-mono text-[9.5px] text-destructive"
                  : "font-mono text-[9.5px] text-muted-foreground"
              }
            >
              {soul.length.toLocaleString("en-US")} / {MAX_SOUL.toLocaleString("en-US")} 字
            </span>
          </div>
          <Textarea
            id="agent-soul"
            aria-label="Soul"
            className="min-h-[88px] rounded-[12px] border-[#EDE5DC] bg-[#FDFBF8] p-[10px_12px] text-xs leading-[1.7]"
            value={soul}
            onChange={(event) => {
              setSoul(event.target.value);
              setConfigSuccess(null);
            }}
            rows={3}
            aria-invalid={soul.length > MAX_SOUL}
            placeholder={`例如：你是 ${agent.name}，简洁、可靠，先给结论再给依据。`}
          />
        </div>
      </ConfigCard>

      {/* Instructions + model */}
      <ConfigCard
        title="系统提示词"
        actions={
          <span
            data-testid="instructions-counter"
            className={
              instructions.length > MAX_INSTRUCTIONS
                ? "font-mono text-[9.5px] text-destructive"
                : "font-mono text-[9.5px] text-muted-foreground"
            }
          >
            {instructions.length} 字
          </span>
        }
        className={CARD_CLASS}
        testId="agent-instructions-section"
      >
        <div className="space-y-3">
          <div className="space-y-1.5">
            <label htmlFor="agent-instructions" className="block text-[11px] text-muted-foreground">
              每次被唤醒时的固定指令
            </label>
            <Textarea
              id="agent-instructions"
              aria-label="系统提示词"
              className="min-h-[176px] rounded-[12px] border-[#EDE5DC] bg-[#FDFBF8] p-[11px_12px] font-mono text-[11px] leading-[1.75]"
              value={instructions}
              onChange={(event) => {
                setInstructions(event.target.value);
                setConfigSuccess(null);
              }}
              rows={8}
              aria-invalid={!instructions.trim() || instructions.length > MAX_INSTRUCTIONS}
              placeholder="输入该智能体的系统提示词"
            />
          </div>

          <div className="grid grid-cols-1 gap-2.5 border-t border-border pt-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="agent-provider"
                className="block font-mono text-[9px] uppercase tracking-[.08em] text-muted-foreground"
              >
                模型来源
              </label>
              <Select
                id="agent-provider"
                aria-label="模型 Provider"
                className="h-8 rounded-[10px] border-[#EDE5DC] bg-[#FDFBF8] text-xs"
                value={providerId}
                onChange={(value) => {
                  setProviderId(value);
                  setConfigSuccess(null);
                }}
              >
                <option value="">跟随默认</option>
                {llmProviders.map((provider) => (
                  <option key={provider.id} value={provider.id} disabled={!provider.enabled}>
                    {provider.label} · {provider.adapter}
                    {provider.scope === "system" ? "（系统 · 只读）" : provider.is_default ? "（Owner 默认）" : ""}
                    {!provider.enabled ? "（已禁用）" : ""}
                  </option>
                ))}
              </Select>
              {llmProvidersQuery.error && (
                <ErrorNote message={`无法加载 Provider 列表：${describeError(llmProvidersQuery.error)}`} />
              )}
              {metaProvider && (
                <div
                  data-testid="selected-provider-meta"
                  className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-muted-foreground"
                >
                  <span>{selectedProvider ? selectedProvider.label : `跟随默认：${metaProvider.label}`}</span>
                  <span className="font-mono">· {metaProvider.adapter}</span>
                  {metaProvider.scope === "system" && (
                    <Badge variant="outline" className="text-[9px]">
                      系统 Provider · 只读
                    </Badge>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="agent-model"
                className="block font-mono text-[9px] uppercase tracking-[.08em] text-muted-foreground"
              >
                模型名（可选）
              </label>
              <Input
                id="agent-model"
                aria-label="模型名"
                className="h-8 rounded-[10px] border-[#EDE5DC] bg-[#FDFBF8] text-xs"
                value={model}
                onChange={(event) => {
                  setModel(event.target.value);
                  setConfigSuccess(null);
                }}
                placeholder={
                  metaProvider?.default_model
                    ? `留空使用 ${metaProvider.default_model}`
                    : "留空跟随默认"
                }
              />
            </div>
          </div>
        </div>
      </ConfigCard>

      {/* Skills binding */}
      <ConfigCard
        title="技能绑定"
        actions={
          <span
            data-testid="skills-bound-count"
            className={`font-mono text-[10px] ${skillCountTone}`}
          >
            已绑定 {selectedSkillIds.length} / {MAX_SKILLS}
          </span>
        }
        className={CARD_CLASS}
        testId="agent-skills-section"
      >
        <div className="space-y-2.5">
          {boundSkills.length === 0 ? (
            <div
              data-testid="bound-skills-empty"
              className="flex h-11 items-center justify-center rounded-[10px] border border-dashed border-[#E2D0BE] text-[11px] text-muted-foreground"
            >
              还没有绑定技能，从下方搜索添加
            </div>
          ) : (
            <div
              data-testid="bound-skill-list"
              className="flex max-h-[120px] flex-wrap gap-1.5 overflow-y-auto"
            >
              {boundSkills.map((skill) => (
                <span
                  key={skill.id}
                  data-testid={`bound-skill-${skill.id}`}
                  className="inline-flex h-7 items-center gap-1.5 rounded-full bg-[#EEE9E3] pl-2.5 pr-1 text-[11.5px] font-semibold text-foreground"
                >
                  <span className="max-w-[220px] truncate">{skill.name}</span>
                  {skill.sourceType && (
                    <span className="text-[9px] font-normal text-muted-foreground">
                      {skillTypeLabel(skill.sourceType)}
                    </span>
                  )}
                  {skill.missing && (
                    <span className="text-[9px] font-normal text-destructive">缺失</span>
                  )}
                  <button
                    type="button"
                    aria-label={`移除技能 ${skill.name}`}
                    data-testid={`remove-skill-${skill.id}`}
                    disabled={putSkills.isPending}
                    onClick={() =>
                      void persistSkillIds(selectedSkillIds.filter((id) => id !== skill.id))
                    }
                    className="grid size-4 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-black/10 hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary disabled:opacity-50"
                  >
                    <XIcon className="size-3" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <div
            className="relative"
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                setPickerOpen(false);
              }
            }}
          >
            <div className="relative">
              <SearchIcon
                className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                ref={searchRef}
                role="combobox"
                aria-label="搜索技能"
                aria-expanded={pickerOpen}
                aria-controls={listboxId}
                aria-autocomplete="list"
                aria-activedescendant={
                  pickerOpen && activeOption ? `skill-option-${activeOption.id}` : undefined
                }
                className="h-[34px] rounded-[10px] border-[#EDE5DC] bg-[#FDFBF8] pl-8 pr-16 text-xs"
                placeholder="搜索技能名称、描述或分类…"
                value={pickerQuery}
                onFocus={() => {
                  setPickerOpen(true);
                  setActiveOptionIndex(0);
                }}
                onChange={(event) => {
                  setPickerQuery(event.target.value);
                  setPickerOpen(true);
                  setActiveOptionIndex(0);
                  setLimitNotice(null);
                }}
                onKeyDown={handleSearchKeyDown}
              />
              <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 font-mono text-[10px] text-muted-foreground">
                共 {installedSkills.length} 个
              </span>
            </div>

            {pickerOpen && (
              <div
                id={listboxId}
                role="listbox"
                aria-label="已安装技能"
                className="absolute inset-x-0 top-full z-30 mt-1 max-h-[320px] overflow-y-auto rounded-[14px] border border-card-border bg-card shadow-[0_12px_30px_rgba(104,62,38,.13)]"
              >
                {installedSkillsQuery.isLoading && (
                  <p className="px-3 py-3 text-xs text-muted-foreground">正在加载已安装技能…</p>
                )}
                {installedSkillsQuery.error && (
                  <div className="p-2">
                    <ErrorNote message={`无法加载技能库：${describeError(installedSkillsQuery.error)}`} />
                  </div>
                )}
                {!installedSkillsQuery.isLoading && installedSkills.length === 0 && (
                  <p className="px-3 py-4 text-xs text-muted-foreground">技能库为空，先到「技能」页面安装。</p>
                )}
                {!installedSkillsQuery.isLoading &&
                  installedSkills.length > 0 &&
                  pickerSkills.length === 0 && (
                    <p className="px-3 py-4 text-xs text-muted-foreground">
                      没有找到匹配「{pickerQuery.trim()}」的技能。
                    </p>
                  )}
                {pickerSkills.map((skill, index) => {
                  const checked = selectedSkillIds.includes(skill.id);
                  const disabled = !checked && selectedSkillIds.length >= MAX_SKILLS;
                  const active = index === activeOptionIndex;
                  return (
                    <div
                      key={skill.id}
                      id={`skill-option-${skill.id}`}
                      role="option"
                      aria-selected={checked}
                      aria-disabled={disabled}
                      data-testid={`skill-option-${skill.id}`}
                      onMouseEnter={() => setActiveOptionIndex(index)}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => toggleSkill(skill.id)}
                      className={`flex min-h-[44px] cursor-pointer items-center gap-2.5 px-3 py-1.5 transition-colors ${
                        active ? "bg-[#FAF6F1]" : ""
                      } ${disabled ? "cursor-not-allowed opacity-55" : ""}`}
                    >
                      <span
                        className={`grid size-4 shrink-0 place-items-center rounded-full border ${
                          checked
                            ? "border-[#B04619] bg-[#B04619] text-white"
                            : "border-[#D9CFC3] bg-white"
                        }`}
                        aria-hidden="true"
                      >
                        {checked && <CheckIcon className="size-2.5" />}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[12.5px] font-semibold text-foreground">{skill.name}</span>
                          <span className="rounded-[5px] bg-black/[.05] px-1.5 py-px text-[10px] text-muted-foreground">
                            {skillTypeLabel(skill.source_type)}
                          </span>
                          <span className="font-mono text-[10px] text-muted-foreground">{skill.slug}</span>
                        </span>
                        {skill.description && (
                          <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
                            {skill.description}
                          </span>
                        )}
                      </span>
                    </div>
                  );
                })}
                {selectedSkillIds.length >= MAX_SKILLS && (
                  <p
                    data-testid="skill-picker-limit"
                    className="border-t border-border px-3 py-2 text-[11px] text-[#B04619]"
                  >
                    {limitNotice ?? `最多绑定 ${MAX_SKILLS} 个技能，先移除一个再添加`}
                  </p>
                )}
              </div>
            )}
          </div>

          {limitNotice && selectedSkillIds.length < MAX_SKILLS && (
            <p role="status" className="text-[11px] text-[#855800]">
              {limitNotice}
            </p>
          )}

          {skillsError != null && (
            <ErrorBanner error={skillsError} title="技能绑定保存失败" testId="agent-skills-error" />
          )}
          {skillsSuccess && <SuccessBanner message={skillsSuccess} testId="agent-skills-success" />}

          <Link
            to="/skills"
            className="inline-flex items-center gap-1 text-[11px] font-medium text-[#B04619] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          >
            去技能市场添加更多技能 →
          </Link>
        </div>
      </ConfigCard>

      {/* Tool grants (connectors + media) */}
      <ConfigCard
        title="连接器与工具授权（默认拒绝）"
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
        className={CARD_CLASS}
        testId="agent-grants-section"
      >
        <div className="space-y-3">
          <InfoBanner testId="grants-default-deny-note">
            <strong>默认拒绝：</strong>未授权的工具不可调用；写/付费工具默认需审批。
          </InfoBanner>

          {grants.length === 0 && (
            <p
              data-testid="grants-empty"
              className="rounded-[10px] border border-dashed border-[#E2D0BE] px-3 py-4 text-xs text-muted-foreground"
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
                  className="space-y-2.5 rounded-[12px] border border-border bg-background/50 p-3"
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
                        {grant.kind === "media" && <Badge variant="outline">媒体服务</Badge>}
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
                      <span className="block">写/付费策略</span>
                      <Select
                        aria-label={`写策略 ${targetId}`}
                        className="w-52"
                        value={grant.write_policy}
                        onChange={(value) =>
                          updateGrant(grant.key, (current) => ({
                            ...current,
                            write_policy: value === "deny" ? "deny" : "approval",
                          }))
                        }
                      >
                        <option value="approval">每次写/付费需审批</option>
                        <option value="deny">deny · 禁止写/付费调用</option>
                      </Select>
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
                      启用
                    </label>
                  </div>
                </li>
              );
            })}
          </ul>

          <div className="grid gap-3 rounded-[12px] border border-dashed border-border p-3 sm:grid-cols-2">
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
                    "没有可新增的已连接账号。"
                  )}
                </p>
              ) : (
                <>
                  <Select
                    aria-label="添加连接器账号"
                    value={addConnectorId}
                    onChange={setAddConnectorId}
                  >
                    <option value="">选择已连接账号…</option>
                    {availableConnectorAccounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {toolkitDefinition(account.toolkit)?.name ?? account.toolkit} · {account.display_name}
                        {account.is_mock ? "（Mock）" : ""}
                      </option>
                    ))}
                  </Select>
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
                  没有可新增的媒体服务。
                </p>
              ) : (
                <>
                  <Select
                    aria-label="添加媒体 Provider"
                    value={addMediaId}
                    onChange={setAddMediaId}
                  >
                    <option value="">选择媒体 Provider…</option>
                    {availableMediaProviders.map((provider) => (
                      <option key={provider.id} value={provider.id}>
                        {provider.label} · {provider.adapter}
                        {provider.scope === "system" ? "（系统 · 只读）" : ""}
                      </option>
                    ))}
                  </Select>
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
