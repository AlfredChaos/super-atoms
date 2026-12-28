import { useEffect, useRef, useState } from "react";
import { CircleHelpIcon, ExternalLinkIcon, PlugIcon, ShieldAlertIcon } from "lucide-react";

import { CardError, CardShell } from "@/components/cards/CardShell";
import {
  asString,
  asStringArray,
  normalizeApprovalActions,
  normalizeQuestions,
} from "@/components/cards/helpers";
import type { CardRenderProps } from "@/components/cards/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { describeError } from "@/lib/error-text";
import type { ApprovalPayload, ConnectorAuthPayload, QuestionPayload } from "@/lib/types";

function terminalMessage(state: string): string | null {
  switch (state) {
    case "answered":
    case "completed":
      return "已响应，等待 Agent 继续执行。";
    case "expired":
      return "请求已过期，无法再响应。";
    case "cancelled":
      return "请求已取消。";
    case "dismissed":
      return "已忽略。";
    default:
      return null;
  }
}

/** `approval` card: blast radius first, evidence, approve / always_allow / deny via `/requests/{id}/respond`. */
export function ApprovalCard({ card, payload, state, actions }: CardRenderProps) {
  const approval = payload as ApprovalPayload;
  const title = asString(approval.title) ?? "需要你的确认";
  const blastRadius = asString(approval.blast_radius);
  const blastText =
    blastRadius && !blastRadius.startsWith("影响范围") ? `影响范围：${blastRadius}` : blastRadius;
  const approvalActions = normalizeApprovalActions(approval.actions);
  const evidence = asStringArray(approval.evidence);
  const [note, setNote] = useState("");
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const terminal = state !== "pending";
  const terminalText = terminalMessage(state);

  async function submit(actionId: string, label: string) {
    if (pendingAction) return;
    if (!card.request_id) {
      setError("该审批卡缺少 request_id，无法响应。");
      return;
    }
    setPendingAction(actionId);
    setError(null);
    try {
      const trimmed = note.trim();
      const response = await actions.respond(card.request_id, actionId, trimmed ? trimmed : null);
      setResult(
        response.idempotent
          ? `已确认（重复提交已幂等忽略）：${label}`
          : `已提交：${label}`,
      );
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setPendingAction(null);
    }
  }

  return (
    <CardShell
      kind="approval"
      title={title}
      kicker="需要你 · APPROVAL"
      icon={<ShieldAlertIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      {blastText && (
        <p
          data-testid="approval-blast-radius"
          className="rounded-[10px] bg-[#FAF4EE] px-2.5 py-2 text-[12.5px] leading-[1.65] text-body"
        >
          <span className="font-medium">影响范围</span>
          {blastText.startsWith("影响范围") ? blastText.slice("影响范围".length) : `：${blastText}`}
        </p>
      )}
      {evidence.length > 0 && (
        <details className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer select-none text-body hover:text-foreground">
            证据（{evidence.length}）
          </summary>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {evidence.map((item, index) => (
              <li key={index} className="whitespace-pre-wrap break-words">
                {item}
              </li>
            ))}
          </ul>
        </details>
      )}
      {!terminal && (
        <>
          <label className="block">
            <span className="sr-only">备注（可选）</span>
            <Input
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="可选备注（随本次回答一起提交）"
              aria-label="审批备注"
              disabled={pendingAction !== null}
            />
          </label>
          <div className="flex flex-wrap items-center gap-2">
            {approvalActions.map((action) => (
              <Button
                key={action.id}
                size="sm"
                variant={
                  action.style === "primary"
                    ? "default"
                    : action.style === "danger"
                      ? "destructive"
                      : "outline"
                }
                disabled={pendingAction !== null}
                onClick={() => void submit(action.id, action.label ?? action.id)}
                className="ux-press rounded-full"
              >
                {pendingAction === action.id ? "提交中…" : (action.label ?? action.id)}
              </Button>
            ))}
          </div>
        </>
      )}
      {result && (
        <p role="status" className="ux-collapse-enter text-xs text-success">
          {result}
        </p>
      )}
      {terminal && !result && terminalText && (
        <p role="status" className="text-xs text-muted-foreground">
          {terminalText}
        </p>
      )}
      {error && <CardError message={error} />}
    </CardShell>
  );
}

/** `question` card: single/multi choice or free text questions answered via `respond(action="answer")`. */
export function QuestionCard({ card, payload, state, actions }: CardRenderProps) {
  const questionPayload = payload as QuestionPayload;
  const questions = normalizeQuestions(questionPayload.questions);
  const title = asString(questionPayload.title) ?? "需要你的回答";
  const [values, setValues] = useState<Record<string, string | string[]>>({});
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const terminal = state !== "pending";
  const terminalText = terminalMessage(state);

  function updateSingle(id: string, value: string) {
    setValues((current) => ({ ...current, [id]: value }));
  }

  function toggleMulti(id: string, optionValue: string, checked: boolean) {
    setValues((current) => {
      const existing = Array.isArray(current[id]) ? (current[id] as string[]) : [];
      const next = checked
        ? [...new Set([...existing, optionValue])]
        : existing.filter((item) => item !== optionValue);
      return { ...current, [id]: next };
    });
  }

  async function submit() {
    if (pending) return;
    if (!card.request_id) {
      setError("该问题卡缺少 request_id，无法回答。");
      return;
    }
    const answer: Record<string, unknown> = {};
    for (const question of questions) {
      const raw = values[question.id];
      if (question.type === "multi") {
        const list = Array.isArray(raw) ? raw : [];
        if (question.required && list.length === 0) {
          setError(`请回答：${question.text}`);
          return;
        }
        answer[question.id] = list;
      } else {
        const text = typeof raw === "string" ? raw.trim() : "";
        if (question.required && text.length === 0) {
          setError(`请回答：${question.text}`);
          return;
        }
        answer[question.id] = text;
      }
    }
    const value = questions.length === 1 ? answer[questions[0].id] : answer;
    setPending(true);
    setError(null);
    try {
      const response = await actions.respond(card.request_id, "answer", value);
      setResult(
        response.idempotent ? "已回答（重复提交已幂等忽略）" : "已回答，等待 Agent 继续执行。",
      );
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setPending(false);
    }
  }

  return (
    <CardShell
      kind="question"
      title={title}
      kicker="需要你 · QUESTION"
      icon={<CircleHelpIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      {questions.length === 0 && <p className="text-xs text-muted-foreground">问题卡没有提供问题内容。</p>}
      {questions.map((question) => {
        const current = values[question.id];
        return (
          <fieldset key={question.id} className="space-y-1.5" disabled={terminal || pending}>
            <legend className="text-xs font-medium text-foreground">
              {question.text}
              {question.required && <span className="ml-0.5 text-destructive">*</span>}
            </legend>
            {question.type === "single" && (
              <div className="flex flex-col gap-1.5">
                {question.options.map((option) => (
                  <label key={option.value} className="flex items-center gap-2 text-xs text-body">
                    <input
                      type="radio"
                      name={`${card.id}-${question.id}`}
                      value={option.value}
                      checked={current === option.value}
                      onChange={() => updateSingle(question.id, option.value)}
                      className="accent-primary"
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            )}
            {question.type === "multi" && (
              <div className="flex flex-col gap-1.5">
                {question.options.map((option) => (
                  <label key={option.value} className="flex items-center gap-2 text-xs text-body">
                    <input
                      type="checkbox"
                      value={option.value}
                      checked={Array.isArray(current) && current.includes(option.value)}
                      onChange={(event) => toggleMulti(question.id, option.value, event.target.checked)}
                      className="accent-primary"
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            )}
            {question.type === "text" && (
              <Textarea
                rows={2}
                aria-label={question.text}
                placeholder="输入回答…"
                value={typeof current === "string" ? current : ""}
                onChange={(event) => updateSingle(question.id, event.target.value)}
                className="min-h-16 text-xs"
              />
            )}
          </fieldset>
        );
      })}
      {!terminal && questions.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={pending} onClick={() => void submit()}>
            {pending ? "提交中…" : "提交回答"}
          </Button>
          {Object.keys(values).length === 0 && (
            <span className="text-[11px] text-muted-foreground">单选 / 多选 / 自由文本</span>
          )}
        </div>
      )}
      {result && (
        <p role="status" className="text-xs text-success">
          {result}
        </p>
      )}
      {terminal && !result && terminalText && (
        <p role="status" className="text-xs text-muted-foreground">
          {terminalText}
        </p>
      )}
      {error && <CardError message={error} />}
    </CardShell>
  );
}

const CONNECTOR_STATUS_LABELS: Record<string, string> = {
  connected: "已连接",
  pending: "待授权",
  disconnected: "未连接",
  error: "连接异常",
  answered: "已授权",
  completed: "已连接",
  expired: "已过期",
  cancelled: "已取消",
};

const CONNECTOR_STATUS_TONES: Record<string, string> = {
  connected: "bg-success-soft text-success",
  answered: "bg-success-soft text-success",
  completed: "bg-success-soft text-success",
  pending: "bg-warning-soft text-warning",
  error: "bg-destructive/10 text-destructive",
  expired: "bg-secondary text-muted-foreground",
  cancelled: "bg-secondary text-muted-foreground",
  disconnected: "bg-secondary text-muted-foreground",
};

/** `connector_auth` card: toolkit display, connect link and optional OAuth complete/cancel respond. */
export function ConnectorAuthCard({ card, payload, state, actions, request }: CardRenderProps) {
  const auth = payload as ConnectorAuthPayload;
  const toolkit = asString(auth.toolkit);
  const displayName = asString(auth.display_name) ?? toolkit ?? "连接器授权";
  const connectUrl = asString(auth.connect_url);
  const payloadStatus = asString(auth.status);
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const terminal = state !== "pending";
  const hasRequest = Boolean(card.request_id);
  const requestStatus = request?.status;
  const effectiveStatus =
    state === "completed" || state === "answered" || requestStatus === "answered"
      ? "connected"
      : state === "expired" || requestStatus === "expired"
        ? "expired"
        : state === "cancelled" || requestStatus === "cancelled"
          ? "cancelled"
          : payloadStatus ?? (requestStatus === "pending" ? "pending" : undefined);
  const terminalText =
    effectiveStatus === "connected"
      ? result ?? "连接器已授权完成，状态已同步。"
      : effectiveStatus === "expired"
        ? "授权请求已过期，请重新发起连接。"
        : effectiveStatus === "cancelled"
          ? "授权请求已取消。"
          : terminalMessage(state);

  // OAuth callbacks land on the server; poll the request while pending as a
  // fallback for SSE (card.updated / request.updated also update the card).
  const refreshRef = useRef(actions.refreshRequest);
  useEffect(() => {
    refreshRef.current = actions.refreshRequest;
  }, [actions.refreshRequest]);
  useEffect(() => {
    if (terminal || !card.request_id) return;
    const refresh = refreshRef.current;
    if (!refresh) return;
    let cancelled = false;
    const requestId = card.request_id;
    const tick = () => {
      if (!cancelled) void refresh(requestId).catch(() => undefined);
    };
    const timer = setInterval(tick, 4000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [terminal, card.request_id, state]);

  async function respond(action: "complete" | "cancel", label: string) {
    if (!card.request_id || pendingAction) return;
    setPendingAction(action);
    setError(null);
    try {
      const response = await actions.respond(card.request_id, action, undefined);
      setResult(response.idempotent ? `已确认（幂等）：${label}` : `已提交：${label}`);
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setPendingAction(null);
    }
  }

  return (
    <CardShell
      kind="connector_auth"
      title={displayName}
      kicker="需要你 · CONNECTOR"
      icon={<PlugIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      <div className="flex flex-wrap items-center gap-2 text-xs text-body">
        {toolkit && <span className="font-mono text-[11px] text-muted-foreground">{toolkit}</span>}
        {effectiveStatus && (
          <span
            data-testid="connector-status"
            data-status={effectiveStatus}
            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
              CONNECTOR_STATUS_TONES[effectiveStatus] ?? "bg-secondary text-foreground"
            }`}
          >
            {CONNECTOR_STATUS_LABELS[effectiveStatus] ?? effectiveStatus}
          </span>
        )}
        {auth.expires_at && !terminal && (
          <span className="text-[11px] text-muted-foreground">授权链接有效期内完成</span>
        )}
      </div>
      {connectUrl && (
        <a
          href={connectUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-xs font-medium text-primary underline-offset-2 hover:underline"
        >
          打开授权页面
          <ExternalLinkIcon className="size-3" aria-hidden="true" />
        </a>
      )}
      {hasRequest && !terminal && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={pendingAction !== null} onClick={() => void respond("complete", "已完成连接")}>
            {pendingAction === "complete" ? "提交中…" : "我已完成连接"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={pendingAction !== null}
            onClick={() => void respond("cancel", "已取消授权")}
          >
            {pendingAction === "cancel" ? "提交中…" : "取消"}
          </Button>
        </div>
      )}
      {!hasRequest && (
        <p className="text-[11px] text-muted-foreground">此卡片无需回答，连接状态以服务端为准。</p>
      )}
      {result && (
        <p role="status" className="text-xs text-success">
          {result}
        </p>
      )}
      {terminal && !result && terminalText && (
        <p role="status" className="text-xs text-muted-foreground">
          {terminalText}
        </p>
      )}
      {!terminal && hasRequest && (
        <p className="text-[11px] text-muted-foreground">授权完成后状态会自动更新（SSE / 轮询）。</p>
      )}
      {error && <CardError message={error} />}
    </CardShell>
  );
}
