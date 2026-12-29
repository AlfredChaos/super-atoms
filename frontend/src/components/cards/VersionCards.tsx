import { useState } from "react";
import {
  CircleCheckIcon,
  CircleHelpIcon,
  ExternalLinkIcon,
  EyeIcon,
  FileCheck2Icon,
  ListChecksIcon,
  MinusCircleIcon,
  XCircleIcon,
} from "lucide-react";

import { CardError, CardShell } from "@/components/cards/CardShell";
import { StatusToast } from "@/components/status-ui";
import { asString, checkEvidenceText, checkName, checkResult } from "@/components/cards/helpers";
import type { CardRenderProps } from "@/components/cards/types";
import { Button } from "@/components/ui/button";
import { describeError } from "@/lib/error-text";
import { VERDICT_LABELS, VERSION_STATUS_LABELS } from "@/lib/format";
import type { EvalCheck, EvalDetail, EvalReportPayload, PreviewPayload, VersionDetail } from "@/lib/types";

const VERDICT_TONES: Record<string, string> = {
  pass: "bg-success-soft text-success",
  fail: "bg-destructive/10 text-destructive",
  uncertain: "bg-warning-soft text-warning",
};

const RESULT_ICONS: Record<string, typeof CircleCheckIcon> = {
  pass: CircleCheckIcon,
  fail: XCircleIcon,
  uncertain: MinusCircleIcon,
};

function EvalChecksList({ checks }: { checks: EvalCheck[] }) {
  if (checks.length === 0) {
    return <p className="text-xs text-muted-foreground">没有清单检查项。</p>;
  }
  return (
    <ul className="space-y-1.5">
      {checks.map((check, index) => {
        const result = checkResult(check);
        const Icon = RESULT_ICONS[result] ?? CircleHelpIcon;
        const evidence = checkEvidenceText(check);
        return (
          <li
            key={`${checkName(check, index)}-${index}`}
            data-testid="eval-check"
            data-result={result}
            className="rounded-lg border border-border bg-background/60 px-2.5 py-2"
          >
            <div className="flex items-start gap-2">
              <Icon
                className={`mt-0.5 size-3.5 shrink-0 ${
                  result === "pass"
                    ? "text-success"
                    : result === "fail"
                      ? "text-destructive"
                      : "text-warning"
                }`}
                aria-hidden="true"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="break-words text-xs font-medium text-foreground">
                    {checkName(check, index)}
                  </span>
                  <span className="text-[11px] text-muted-foreground">{VERDICT_LABELS[result]}</span>
                </div>
                {evidence && (
                  <details className="mt-1 text-[11px] text-muted-foreground">
                    <summary className="cursor-pointer select-none text-body hover:text-foreground">
                      证据与理由
                    </summary>
                    <p className="mt-1 whitespace-pre-wrap break-words leading-relaxed">{evidence}</p>
                  </details>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function HardChecksList({ hardChecks }: { hardChecks: Record<string, number | string> }) {
  const entries = Object.entries(hardChecks);
  if (entries.length === 0) return null;
  return (
    <div>
      <div className="mb-1 text-[11px] font-medium text-muted-foreground">硬规则</div>
      <div className="flex flex-wrap gap-1.5">
        {entries.map(([key, value]) => (
          <span
            key={key}
            className="rounded-md border border-border bg-background px-2 py-0.5 text-[11px] text-body"
          >
            {key}: <span className="font-medium text-foreground">{String(value)}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export function EvalDetailView({ detail }: { detail: EvalDetail | null | undefined }) {
  if (!detail) return <p className="text-xs text-muted-foreground">暂无评测详情。</p>;
  const verdict = detail.verdict ?? "uncertain";
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${VERDICT_TONES[verdict] ?? "bg-secondary"}`}>
          {VERDICT_LABELS[verdict] ?? verdict}
        </span>
        {detail.hard_checks && <HardChecksList hardChecks={detail.hard_checks} />}
      </div>
      <EvalChecksList checks={detail.checks ?? []} />
    </div>
  );
}

/** `preview` (version) card: version summary, eval score, preview/set-current/publish/eval actions. */
export function PreviewCard({ card, payload, state, actions, version, conversationId }: CardRenderProps) {
  const preview = payload as PreviewPayload;
  const versionId = asString(preview.version_id) ?? version?.id ?? null;
  const versionNumber = preview.number ?? preview.version_number ?? version?.number;
  const summary = asString(preview.summary) ?? asString(version?.summary);
  const evalScore = asString(preview.eval_score) ?? asString(version?.eval_score);
  const versionStatus = asString(preview.status) ?? version?.status;
  const blocked = Boolean(versionStatus && versionStatus !== "verified");
  const [busy, setBusy] = useState<"current" | "publish" | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [publishedUrl, setPublishedUrl] = useState<string | null>(null);
  const [evalOpen, setEvalOpen] = useState(false);
  const [evalLoading, setEvalLoading] = useState(false);
  const [evalError, setEvalError] = useState<string | null>(null);
  const [evalDetail, setEvalDetail] = useState<EvalDetail | null>(
    (payload.eval_detail as EvalDetail | undefined) ?? null,
  );

  async function setCurrent() {
    if (!versionId || !actions.setCurrentVersion || busy) return;
    setBusy("current");
    setError(null);
    setNotice(null);
    try {
      await actions.setCurrentVersion(versionId);
      setNotice("已设为当前版本");
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setBusy(null);
    }
  }

  async function publish() {
    if (!versionId || !actions.publishVersion || busy) return;
    setBusy("publish");
    setError(null);
    setNotice(null);
    setPublishedUrl(null);
    try {
      const result = await actions.publishVersion(versionId);
      setNotice("已发布到线上");
      setPublishedUrl(result.published_url ?? null);
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setBusy(null);
    }
  }

  async function toggleEval() {
    if (evalOpen) {
      setEvalOpen(false);
      return;
    }
    setEvalOpen(true);
    if (evalDetail || !versionId || !actions.fetchVersion) return;
    setEvalLoading(true);
    setEvalError(null);
    try {
      const detail: VersionDetail = await actions.fetchVersion(versionId);
      setEvalDetail(detail.eval_detail ?? null);
    } catch (cause) {
      setEvalError(describeError(cause));
    } finally {
      setEvalLoading(false);
    }
  }

  return (
    <CardShell
      kind="preview"
      title={`版本 ${versionNumber !== undefined ? `V${versionNumber}` : (versionId ?? "预览")}`}
      kicker={`版本 · ${versionStatus ? (VERSION_STATUS_LABELS[versionStatus] ?? versionStatus) : "VERSION"}`}
      icon={<EyeIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      stateLabel={versionStatus ? (VERSION_STATUS_LABELS[versionStatus] ?? versionStatus) : undefined}
      createdAt={card.created_at}
      className={previewing ? "ring-2 ring-primary/40" : undefined}
    >
      <div className="flex flex-wrap items-center gap-2">
        {evalScore && (
          <span
            data-testid="preview-eval-score"
            className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success"
          >
            自检 {evalScore}
          </span>
        )}
        {versionStatus && (
          <span className="text-[11px] text-muted-foreground">
            {VERSION_STATUS_LABELS[versionStatus] ?? versionStatus}
          </span>
        )}
        {conversationId && (
          <span className="text-[11px] text-muted-foreground">可设为该会话当前基线</span>
        )}
      </div>
      {summary && (
        <p className="max-w-[60ch] whitespace-pre-wrap break-words text-[12.5px] leading-[1.65] text-body">
          {summary}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          size="xs"
          variant="outline"
          disabled={!versionId || blocked}
          title={blocked ? "仅已验证版本可预览" : undefined}
          className="ux-press"
          onClick={() => {
            setPreviewing(true);
            actions.openPreview(versionId);
          }}
        >
          <EyeIcon className="size-3" aria-hidden="true" />
          预览
        </Button>
        <Button
          size="xs"
          variant="outline"
          loading={busy === "current"}
          disabled={!versionId || blocked || !actions.setCurrentVersion || !conversationId || busy !== null}
          onClick={() => void setCurrent()}
        >
          {busy === "current" ? "设置中…" : "设为当前"}
        </Button>
        <Button
          size="xs"
          loading={busy === "publish"}
          disabled={!versionId || blocked || !actions.publishVersion || busy !== null}
          onClick={() => void publish()}
        >
          {busy === "publish" ? "发布中…" : "发布"}
        </Button>
        <Button size="xs" variant="ghost" onClick={() => void toggleEval()}>
          <ListChecksIcon className="size-3" aria-hidden="true" />
          {evalOpen ? "收起自检" : "查看自检"}
        </Button>
      </div>
      {blocked && (
        <p className="text-[11px] text-muted-foreground">
          该版本状态为「{VERSION_STATUS_LABELS[versionStatus ?? ""] ?? versionStatus}」，仅已验证版本可预览或发布。
        </p>
      )}
      {notice && (
        <StatusToast
          tone="success"
          onDismiss={() => setNotice(null)}
          className="px-2.5 py-1.5"
        >
          {notice}
          {publishedUrl && (
            <>
              {" · "}
              <a
                href={publishedUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-0.5 font-medium text-primary underline-offset-2 hover:underline"
              >
                {publishedUrl}
                <ExternalLinkIcon className="size-3" aria-hidden="true" />
              </a>
            </>
          )}
        </StatusToast>
      )}
      {error && <CardError message={error} />}
      {evalOpen && (
        <div
          data-testid="preview-eval-panel"
          className="rounded-lg border border-border bg-background/60 p-2.5"
        >
          {evalLoading ? (
            <p className="text-xs text-muted-foreground">正在加载评测详情…</p>
          ) : evalError ? (
            <CardError message={evalError} />
          ) : (
            <EvalDetailView detail={evalDetail} />
          )}
        </div>
      )}
    </CardShell>
  );
}

/** `eval_report` card: verdict, hard checks, per-item pass/fail/uncertain with expandable evidence. */
export function EvalReportCard({ card, payload, state, actions, version }: CardRenderProps) {
  const report = payload as EvalReportPayload;
  const versionId = asString(report.version_id) ?? version?.id ?? null;
  const verdict = asString(report.verdict) ?? "uncertain";
  const checks = Array.isArray(report.checks) ? report.checks : [];
  const evidence = Array.isArray(report.evidence) ? report.evidence : [];
  const hardChecks = report.hard_checks && typeof report.hard_checks === "object" ? report.hard_checks : null;
  const versionNumber = version?.number ?? (payload.number as number | undefined);

  return (
    <CardShell
      kind="eval_report"
      title={`验收报告${versionNumber !== undefined ? ` · V${versionNumber}` : ""}`}
      icon={<FileCheck2Icon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span
          data-testid="eval-verdict"
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${VERDICT_TONES[verdict] ?? "bg-secondary text-foreground"}`}
        >
          结论：{VERDICT_LABELS[verdict] ?? verdict}
        </span>
        {versionId && (
          <button
            type="button"
            onClick={() => actions.openPreview(versionId)}
            className="text-[11px] text-primary underline-offset-2 hover:underline"
          >
            打开预览
          </button>
        )}
      </div>
      {hardChecks && <HardChecksList hardChecks={hardChecks} />}
      <EvalChecksList checks={checks} />
      {evidence.length > 0 && (
        <details className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer select-none text-body hover:text-foreground">
            证据（{evidence.length}）
          </summary>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {evidence.map((entry, index) => (
              <li key={index} className="whitespace-pre-wrap break-words">
                {typeof entry === "string"
                  ? entry
                  : (asString(entry.label) ?? asString(entry.text) ?? asString(entry.detail) ?? "")}
              </li>
            ))}
          </ul>
        </details>
      )}
      {evidence.length === 0 && checks.length === 0 && !hardChecks && (
        <p className="text-xs text-muted-foreground">报告未包含检查项。</p>
      )}
    </CardShell>
  );
}
