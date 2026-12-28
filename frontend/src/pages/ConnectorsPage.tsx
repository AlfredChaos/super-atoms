import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ExternalLinkIcon,
  Link2Icon,
  PlugIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  Trash2Icon,
} from "lucide-react";

import {
  ConfigCard,
  ErrorBanner,
  ErrorNote,
  InfoBanner,
  SuccessBanner,
} from "@/components/config/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  useAllProjectAgents,
  useConnectConnector,
  useConnectorAccounts,
  useConnectorToolkits,
  useDeleteConnectorAccount,
  useVerifyConnector,
} from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import type {
  Agent,
  ConnectorAccount,
  ConnectorConnectOAuthResponse,
  ConnectorToolkit,
  ToolGrant,
} from "@/lib/types";

const STATUS_LABELS: Record<string, string> = {
  connected: "已连接",
  pending: "待授权",
  error: "异常",
  disconnected: "已断开",
};

const VERIFY_ERROR_LABELS: Record<string, string> = {
  connector_auth_failed: "连接器验证失败：账号状态异常或无法连接，请重新连接或检查配置。",
};

interface AffectedGrant {
  agent: Agent;
  grant: ToolGrant;
}

/** 连接器：owner connector accounts + OAuth/mock connect, verify, delete with affected grants. */
export default function ConnectorsPage({ embedded = false }: { embedded?: boolean } = {}) {
  const toolkitsQuery = useConnectorToolkits();
  const accountsQuery = useConnectorAccounts();
  const { agents, isLoading: agentsLoading } = useAllProjectAgents();

  const connect = useConnectConnector();
  const verify = useVerifyConnector();
  const removeAccount = useDeleteConnectorAccount();

  const toolkits = toolkitsQuery.data ?? [];
  const accounts = accountsQuery.data ?? [];

  const [connectingToolkit, setConnectingToolkit] = useState<string | null>(null);
  const [connectErrors, setConnectErrors] = useState<Record<string, unknown>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [oauthPending, setOauthPending] = useState<{
    toolkit: string;
    name: string;
    isMock: boolean;
    response: ConnectorConnectOAuthResponse;
  } | null>(null);

  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [verifyResults, setVerifyResults] = useState<
    Record<string, { ok: boolean; checkedAt?: string; message?: string; code?: string }>
  >({});
  const [accountErrors, setAccountErrors] = useState<Record<string, unknown>>({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const toolkitDefinition = (toolkit: string) => toolkits.find((item) => item.toolkit === toolkit);
  const toolkitName = (toolkit: string) => toolkitDefinition(toolkit)?.name ?? toolkit;
  const agentName = (agentId: string) => agents.find((agent) => agent.id === agentId)?.name ?? agentId;

  function affectedGrantsFor(accountId: string): AffectedGrant[] {
    const results: AffectedGrant[] = [];
    for (const agent of agents) {
      for (const grant of agent.tool_grants ?? []) {
        if (grant.kind === "connector" && grant.connector_account_id === accountId) {
          results.push({ agent, grant });
        }
      }
    }
    return results;
  }

  async function handleConnect(toolkit: ConnectorToolkit) {
    setConnectErrors((previous) => {
      const next = { ...previous };
      delete next[toolkit.toolkit];
      return next;
    });
    setNotice(null);
    setConnectingToolkit(toolkit.toolkit);
    try {
      const response = await connect.mutateAsync(toolkit.toolkit);
      if (response.mode === "mock") {
        setOauthPending(null);
        setNotice(
          `已创建 Mock 连接器账号：${response.account.display_name}（is_mock=true，非真实 OAuth）。请到「智能体 → 工具授权」显式授权。`,
        );
      } else {
        setOauthPending({
          toolkit: toolkit.toolkit,
          name: toolkit.name,
          isMock: Boolean(toolkit.is_mock),
          response,
        });
        setNotice(null);
      }
    } catch (cause) {
      setConnectErrors((previous) => ({ ...previous, [toolkit.toolkit]: cause }));
    } finally {
      setConnectingToolkit(null);
    }
  }

  async function handleVerify(account: ConnectorAccount) {
    setAccountErrors((previous) => {
      const next = { ...previous };
      delete next[account.id];
      return next;
    });
    setVerifyResults((previous) => {
      const next = { ...previous };
      delete next[account.id];
      return next;
    });
    setVerifyingId(account.id);
    try {
      const response = await verify.mutateAsync(account.id);
      setVerifyResults((previous) => ({
        ...previous,
        [account.id]: response.ok
          ? { ok: true, checkedAt: response.checked_at }
          : {
              ok: false,
              checkedAt: response.checked_at,
              message: response.error?.message ?? "连接器健康检查未通过。",
              code: response.error?.code ?? "connector_auth_failed",
            },
      }));
    } catch (cause) {
      setAccountErrors((previous) => ({ ...previous, [account.id]: cause }));
    } finally {
      setVerifyingId(null);
    }
  }

  async function handleDelete(account: ConnectorAccount) {
    setAccountErrors((previous) => {
      const next = { ...previous };
      delete next[account.id];
      return next;
    });
    setNotice(null);
    setDeletingId(account.id);
    try {
      const response = await removeAccount.mutateAsync(account.id);
      const names = response.affected_agent_ids.map(agentName);
      setNotice(
        `已删除连接器账号「${account.display_name}」。${
          names.length > 0
            ? `已级联移除以下智能体的工具授权：${names.join("、")}。`
            : "没有智能体授权受影响。"
        }`,
      );
      setConfirmDeleteId(null);
      setVerifyResults((previous) => {
        const next = { ...previous };
        delete next[account.id];
        return next;
      });
    } catch (cause) {
      setAccountErrors((previous) => ({ ...previous, [account.id]: cause }));
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div
      data-testid="connectors-page"
      className={
        embedded
          ? "w-full"
          : "scrollbar-thin h-full w-full overflow-y-auto bg-background"
      }
    >
      <div
        className={
          embedded
            ? "w-full"
            : "mx-auto max-w-[1120px] px-4 py-5 sm:px-6 sm:py-8"
        }
      >
        <div className="mb-4">
          {!embedded && <h1 className="text-xl font-semibold tracking-tight">连接器</h1>}
          <p className={`text-sm text-body${embedded ? "" : " mt-1"}`}>
            Owner 账号 + 每个 Agent 单独授权（默认拒绝；写/付费工具需审批）· Mock 与真实账号明确区分
          </p>
        </div>

        <InfoBanner className="mb-4" testId="connectors-owner-note">
          <strong>账号属于 Owner，授权属于 Agent：</strong>连接成功不会自动授予任何智能体；请到{" "}
          <Link to="/agents" className="text-primary underline-offset-2 hover:underline">
            智能体 → 工具授权
          </Link>{" "}
          显式勾选账号与工具。未连接真实 Composio 配置时连接会返回 503{" "}
          <code>connector_unavailable</code>，不会伪造 connected；Mock 账号始终标{" "}
          <code>is_mock=true</code>。
        </InfoBanner>

        {notice && <SuccessBanner className="mb-4" message={notice} testId="connectors-success" />}

        {oauthPending && (
          <section
            data-testid="connector-auth-card"
            className="mb-4 space-y-2 rounded-xl border border-primary/30 bg-card p-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <h2 className="text-sm font-semibold text-foreground">
                    OAuth 授权待完成：{oauthPending.name}
                  </h2>
                  <Badge variant="outline">connector_auth 卡片</Badge>
                  {oauthPending.isMock && <Badge variant="secondary">Mock 提供方</Badge>}
                </div>
                <p className="mt-0.5 font-mono text-[10px] text-muted-foreground">
                  toolkit: {oauthPending.toolkit}
                </p>
              </div>
              <Button type="button" size="sm" variant="ghost" onClick={() => setOauthPending(null)}>
                收起
              </Button>
            </div>

            {oauthPending.isMock && (
              <InfoBanner tone="warning" testId="oauth-mock-warning">
                当前为 Mock 连接器提供方：授权链接指向本地 mock OAuth，不会连接真实账号；完成后新账号会标记{" "}
                <code>is_mock=true</code>。
              </InfoBanner>
            )}

            <div className="flex flex-wrap items-center gap-3">
              <a
                href={oauthPending.response.auth_url}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="connector-auth-link"
                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/80"
              >
                打开授权链接
                <ExternalLinkIcon className="size-3.5" aria-hidden="true" />
              </a>
              <Button
                type="button"
                size="sm"
                variant="outline"
                data-testid="refresh-accounts-oauth"
                onClick={() => void accountsQuery.refetch()}
              >
                <RefreshCwIcon className="size-3.5" aria-hidden="true" />
                刷新账号列表
              </Button>
              <span className="text-[11px] text-muted-foreground">
                有效期至 {formatDateTime(oauthPending.response.expires_at)}
              </span>
            </div>
            <p className="break-all font-mono text-[10px] text-muted-foreground">{oauthPending.response.auth_url}</p>
            <p className="text-[11px] text-muted-foreground">
              request_id: <span className="font-mono">{oauthPending.response.request_id}</span> · card_id:{" "}
              <span className="font-mono">{oauthPending.response.card_id}</span>。授权完成后账号状态会在服务端更新；
              授权成功也不会自动授予任何 Agent。
            </p>
          </section>
        )}

        {/* Toolkits */}
        <ConfigCard
          title="连接器工具包"
          description="平台支持的连接器目录（工具名保持同协议）；Mock 标记表示由内置 mock MCP 提供，不代表真实账号。"
          className="mb-4"
          testId="connector-toolkits-section"
        >
          {toolkitsQuery.isLoading ? (
            <LoadingState label="正在加载工具包…" />
          ) : toolkitsQuery.error ? (
            <ErrorState
              title="无法加载连接器工具包"
              message={describeError(toolkitsQuery.error)}
              onRetry={() => void toolkitsQuery.refetch()}
            />
          ) : toolkits.length === 0 ? (
            <p className="text-xs text-muted-foreground">当前部署没有可用的连接器工具包。</p>
          ) : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {toolkits.map((toolkit) => {
                const isConnecting = connectingToolkit === toolkit.toolkit && connect.isPending;
                const error = connectErrors[toolkit.toolkit];
                return (
                  <article
                    key={toolkit.toolkit}
                    data-testid={`toolkit-card-${toolkit.toolkit}`}
                    className="flex flex-col gap-2 rounded-xl border border-border bg-background/50 p-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">{toolkit.name}</h3>
                        <p className="font-mono text-[10px] text-muted-foreground">
                          {toolkit.toolkit} · {toolkit.auth_type}
                        </p>
                      </div>
                      <div className="flex flex-wrap justify-end gap-1">
                        {toolkit.is_mock ? (
                          <Badge variant="outline" data-testid={`toolkit-mock-${toolkit.toolkit}`}>
                            Mock 模式（非真实 OAuth）
                          </Badge>
                        ) : (
                          <Badge variant="secondary" data-testid={`toolkit-real-${toolkit.toolkit}`}>
                            真实连接
                          </Badge>
                        )}
                        <Badge variant={toolkit.available ? "secondary" : "destructive"}>
                          {toolkit.available ? "可连接" : "未配置（不可用）"}
                        </Badge>
                      </div>
                    </div>
                    <p className="text-xs leading-relaxed text-body">{toolkit.description}</p>

                    {!toolkit.available && (
                      <InfoBanner tone="warning">
                        当前部署未配置真实 Composio（缺少 key / MCP / OAuth URL）；发起连接会返回 503{" "}
                        <code>connector_unavailable</code>，不会创建账号。
                      </InfoBanner>
                    )}

                    <ul className="space-y-1">
                      {toolkit.tools.map((tool) => (
                        <li key={tool.name} className="flex items-start gap-1.5 text-[11px]">
                          <span className="font-mono text-foreground">{tool.name}</span>
                          <Badge variant={tool.kind === "write" ? "outline" : "secondary"} className="h-4 text-[9px]">
                            {tool.kind === "write" ? "写 · 需审批" : "只读"}
                          </Badge>
                          {tool.description && (
                            <span className="text-muted-foreground">{tool.description}</span>
                          )}
                        </li>
                      ))}
                    </ul>

                    <div className="mt-auto pt-1">
                      <Button
                        type="button"
                        size="sm"
                        data-testid={`connect-toolkit-${toolkit.toolkit}`}
                        disabled={connectingToolkit !== null}
                        onClick={() => void handleConnect(toolkit)}
                      >
                        {isConnecting ? <Spinner className="size-3.5" /> : <Link2Icon className="size-3.5" aria-hidden="true" />}
                        {isConnecting ? "正在发起连接…" : `连接 ${toolkit.name}`}
                      </Button>
                    </div>
                    {error != null && (
                      <ErrorBanner
                        error={error}
                        title="连接失败"
                        testId={`connect-error-${toolkit.toolkit}`}
                      />
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </ConfigCard>

        {/* Accounts */}
        <ConfigCard
          title="已连接账号"
          description="Owner 级连接器账号；Mock 账号与真实账号分开展示。删除账号会级联删除引用它的 Agent 工具授权。"
          actions={
            <Button
              type="button"
              size="sm"
              variant="outline"
              data-testid="refresh-accounts"
              onClick={() => void accountsQuery.refetch()}
            >
              <RefreshCwIcon className="size-3.5" aria-hidden="true" />
              刷新
            </Button>
          }
          testId="connector-accounts-section"
        >
          {accountsQuery.isLoading ? (
            <LoadingState label="正在加载连接器账号…" />
          ) : accountsQuery.error ? (
            <ErrorState
              title="无法加载连接器账号"
              message={describeError(accountsQuery.error)}
              onRetry={() => void accountsQuery.refetch()}
            />
          ) : accounts.length === 0 ? (
            <EmptyState
              icon={<PlugIcon className="size-4" />}
              title="还没有连接器账号"
              description="在上方工具包卡片点击「连接」创建账号；Mock 账号会标记 is_mock=true，真实 OAuth 会给出授权链接。"
            />
          ) : (
            <ul className="space-y-3">
              {accounts.map((account) => {
                const affected = affectedGrantsFor(account.id);
                const isConfirming = confirmDeleteId === account.id;
                const isDeleting = deletingId === account.id && removeAccount.isPending;
                const isVerifying = verifyingId === account.id && verify.isPending;
                const verifyResult = verifyResults[account.id];
                const error = accountErrors[account.id];
                return (
                  <li
                    key={account.id}
                    data-testid={`connector-account-${account.id}`}
                    className="space-y-2.5 rounded-xl border border-border bg-background/50 p-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-sm font-medium text-foreground">{account.display_name}</span>
                          <Badge variant="secondary">{toolkitName(account.toolkit)}</Badge>
                          <Badge
                            variant={account.is_mock ? "outline" : "default"}
                            data-testid={`account-kind-${account.id}`}
                          >
                            {account.is_mock ? "Mock 账号（非真实）" : "真实账号"}
                          </Badge>
                          <Badge
                            variant={account.status === "connected" ? "secondary" : "destructive"}
                            data-testid={`account-status-${account.id}`}
                          >
                            {STATUS_LABELS[account.status] ?? account.status}
                          </Badge>
                        </div>
                        <p className="font-mono text-[10px] text-muted-foreground">
                          id: {account.id} · toolkit: {account.toolkit}
                          {account.external_account_id ? ` · external: ${account.external_account_id}` : ""}
                        </p>
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                          {account.scopes.map((scope) => (
                            <span key={scope} className="rounded bg-secondary px-1.5 py-0.5 font-mono">
                              {scope}
                            </span>
                          ))}
                          <span>更新于 {formatDateTime(account.updated_at)}</span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          data-testid={`verify-account-${account.id}`}
                          disabled={isVerifying || isDeleting}
                          onClick={() => void handleVerify(account)}
                        >
                          {isVerifying ? <Spinner className="size-3.5" /> : <ShieldCheckIcon className="size-3.5" aria-hidden="true" />}
                          {isVerifying ? "验证中…" : "验证"}
                        </Button>
                        {!isConfirming && (
                          <Button
                            type="button"
                            size="sm"
                            variant="destructive"
                            data-testid={`delete-account-${account.id}`}
                            disabled={isVerifying || isDeleting}
                            onClick={() => setConfirmDeleteId(account.id)}
                          >
                            <Trash2Icon className="size-3.5" aria-hidden="true" />
                            删除
                          </Button>
                        )}
                      </div>
                    </div>

                    <div className="text-[11px] text-muted-foreground" data-testid={`account-grants-${account.id}`}>
                      {affected.length === 0 ? (
                        "未被任何智能体授权（默认拒绝：Agent 不可调用该账号的工具）"
                      ) : (
                        <span>
                          已授权给：
                          {affected.map(({ agent, grant }, index) => (
                            <span key={`${agent.id}-${grant.id ?? index}`}>
                              {index > 0 ? "；" : ""}
                              <span className="text-foreground">{agent.name}</span>（
                              <span className="font-mono">{grant.tools.join(", ")}</span>
                              {grant.enabled ? "" : " · 已停用"}
                              ，write_policy: {grant.write_policy}）
                            </span>
                          ))}
                        </span>
                      )}
                    </div>

                    {verifyResult && (
                      <div>
                        {verifyResult.ok ? (
                          <SuccessBanner
                            testId={`verify-result-${account.id}`}
                            message={`验证通过 · ${formatDateTime(verifyResult.checkedAt)}`}
                          />
                        ) : (
                          <ErrorNote
                            testId={`verify-result-${account.id}`}
                            message={
                              VERIFY_ERROR_LABELS[verifyResult.code ?? ""] ??
                              `验证失败：${verifyResult.message ?? "连接器健康检查未通过。"}`
                            }
                            code={verifyResult.code}
                          />
                        )}
                      </div>
                    )}

                    {error != null && (
                      <ErrorBanner
                        error={error}
                        title="操作失败"
                        testId={`account-error-${account.id}`}
                      />
                    )}

                    {isConfirming && (
                      <div
                        data-testid={`delete-confirm-${account.id}`}
                        className="space-y-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs"
                      >
                        <p className="font-medium text-foreground">确认删除账号「{account.display_name}」？</p>
                        <div className="space-y-1">
                          <p className="font-medium text-body">受影响的工具授权（将级联删除）：</p>
                          {agentsLoading ? (
                            <p className="text-muted-foreground">正在检查受影响的智能体授权…</p>
                          ) : affected.length === 0 ? (
                            <p className="text-muted-foreground">没有智能体引用该账号的授权。</p>
                          ) : (
                            <ul className="space-y-1">
                              {affected.map(({ agent, grant }, index) => (
                                <li key={`${agent.id}-${grant.id ?? index}`} className="text-body">
                                  <span className="font-medium text-foreground">{agent.name}</span>：工具{" "}
                                  <span className="font-mono">{grant.tools.join(", ")}</span> · write_policy{" "}
                                  <span className="font-mono">{grant.write_policy}</span>
                                  {grant.enabled ? "" : " · 已停用"}
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                        <p className="text-muted-foreground">
                          删除只移除本系统内的账号与授权，不会撤销外部平台（Google / Slack 等）上的授权。删除后相关 Agent 的
                          tool grants 会被移除。
                        </p>
                        <div className="flex flex-wrap items-center gap-2">
                          <Button
                            type="button"
                            size="sm"
                            variant="destructive"
                            data-testid={`confirm-delete-account-${account.id}`}
                            disabled={isDeleting}
                            onClick={() => void handleDelete(account)}
                          >
                            {isDeleting && <Spinner className="size-3.5" />}
                            {isDeleting ? "删除中…" : "确认删除"}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={isDeleting}
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            取消
                          </Button>
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </ConfigCard>
      </div>
    </div>
  );
}
