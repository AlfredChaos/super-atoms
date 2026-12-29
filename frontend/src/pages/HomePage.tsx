import { useRef, useState, type KeyboardEvent, type SubmitEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpIcon, FolderPlusIcon, PaperclipIcon, XIcon } from "lucide-react";

import { BotAvatar } from "@/components/BotAvatar";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { qk } from "@/lib/query-keys";
import { bootstrapSession } from "@/lib/session";
import { useCreateProject, useHome, useSendHomeMessage, useSession } from "@/lib/queries";
import ProviderErrorPage from "@/pages/ProviderErrorPage";

function errorDetail(error: unknown): string {
  const text = describeError(error);
  if (error instanceof ApiError) {
    const parts = [text];
    if (error.code) parts.push(`code: ${error.code}`);
    if (error.requestId) parts.push(`request_id: ${error.requestId}`);
    return parts.join(" · ");
  }
  return text;
}

/** `/` home: big prompt input + server suggestions chips + new project entry (docs/api/01 §3). */
export default function HomePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const homeQuery = useHome();
  const session = useSession().data;
  const sendHomeMessage = useSendHomeMessage();
  const createProject = useCreateProject();

  const [prompt, setPrompt] = useState("");
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [rebooting, setRebooting] = useState(false);
  const [showNewProject, setShowNewProject] = useState(false);
  const [projectName, setProjectName] = useState("");
  const [projectDescription, setProjectDescription] = useState("");
  const [projectError, setProjectError] = useState<unknown>(null);
  const promptRef = useRef<HTMLTextAreaElement>(null);
  const keyRef = useRef<string | null>(null);

  const maxChars = session?.limits?.message_chars ?? 32000;
  const sending = sendHomeMessage.isPending;
  const home = homeQuery.data;
  const suggestions = home?.suggestions ?? [];

  async function submit() {
    const content = prompt.trim();
    if (!content || sending) return;
    setSubmitError(null);
    keyRef.current ??= newIdempotencyKey();
    try {
      const response = await sendHomeMessage.mutateAsync({
        content,
        conversation_id: null,
        idempotencyKey: keyRef.current,
      });
      keyRef.current = null;
      navigate(`/projects/${response.project_id}/workspace?conversation=${response.conversation_id}`);
    } catch (cause) {
      setSubmitError(cause);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    void submit();
  }

  async function handleRebootstrap() {
    setRebooting(true);
    setSubmitError(null);
    try {
      await bootstrapSession();
      await queryClient.invalidateQueries({ queryKey: qk.home });
      await queryClient.invalidateQueries({ queryKey: qk.session });
      await homeQuery.refetch();
    } catch (cause) {
      setSubmitError(cause);
    } finally {
      setRebooting(false);
    }
  }

  async function handleCreateProject(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createProject.isPending) return;
    setProjectError(null);
    try {
      const project = await createProject.mutateAsync({
        ...(projectName.trim() ? { name: projectName.trim() } : {}),
        ...(projectDescription.trim() ? { description: projectDescription.trim() } : {}),
        idempotencyKey: newIdempotencyKey(),
      });
      setShowNewProject(false);
      setProjectName("");
      setProjectDescription("");
      navigate(`/projects/${project.id}`);
    } catch (cause) {
      setProjectError(cause);
    }
  }

  if (homeQuery.isLoading) {
    return (
      <div data-testid="home-page" className="flex h-full w-full items-center justify-center">
        <LoadingState label="正在加载首页…" />
      </div>
    );
  }

  if (homeQuery.error) {
    const error = homeQuery.error;
    if (error instanceof ApiError && error.isProviderNotConfigured) {
      return <ProviderErrorPage error={error} onRetry={() => void homeQuery.refetch()} />;
    }
    const unauthenticated = error instanceof ApiError && error.isUnauthenticated;
    return (
      <div
        data-testid="home-page"
        className="flex h-full w-full items-center justify-center overflow-y-auto bg-background px-4 py-8 sm:px-6 sm:py-10"
      >
        <div className="w-full max-w-md space-y-3">
          {unauthenticated ? (
            <div
              role="alert"
              data-testid="home-unauthenticated"
              className="rounded-2xl border border-border bg-card p-5 text-sm"
            >
              <h1 className="text-base font-semibold">匿名会话已失效（401）</h1>
              <p className="mt-1 text-xs leading-relaxed text-body">
                首页数据需要匿名 Owner Cookie。重新建立会话后即可继续使用。
              </p>
              <Button className="mt-3" disabled={rebooting} onClick={() => void handleRebootstrap()}>
                {rebooting ? "正在重新建立会话…" : "重新建立会话"}
              </Button>
            </div>
          ) : (
            <ErrorState
              title="首页加载失败"
              message={errorDetail(error)}
              onRetry={() => void homeQuery.refetch()}
            />
          )}
          {submitError != null && (
            <ErrorState title="操作失败" message={errorDetail(submitError)} />
          )}
        </div>
      </div>
    );
  }

  return (
    <div
      data-testid="home-page"
      className="scrollbar-thin flex h-full min-h-0 w-full flex-col items-center justify-center overflow-y-auto bg-background px-4 py-8 sm:px-6 sm:py-10"
    >
      <div className="w-full max-w-[760px]">
        <p className="text-center text-[11px] font-medium tracking-[0.18em] text-muted-foreground">
          SUPER ATOMS · 新访免登录
        </p>
        <h1
          data-testid="home-title"
          className="mt-3 text-center text-[28px] font-extrabold leading-[1.18] tracking-[-0.028em] text-foreground sm:text-[36px]"
        >
          不与 Bug 鏖战，只与创意同行
        </h1>
        <p className="mt-2 text-center text-sm text-body">
          从需求到可运行代码，Milo 帮你持续迭代，让你的想法真正落地
        </p>

        <form onSubmit={handleSubmit} className="mt-[26px]">
          <div
            data-testid="home-composer"
            className="rounded-[22px] border border-[#EDE4DA] bg-card p-[17px_16px_12px_19px] shadow-[0_16px_40px_rgba(104,62,38,0.09)] transition-colors focus-within:border-ring focus-within:shadow-[0_18px_44px_rgba(104,62,38,0.12)]"
          >
            <label htmlFor="home-prompt" className="sr-only">
              描述你想做的产品
            </label>
            <textarea
              id="home-prompt"
              ref={promptRef}
              rows={3}
              value={prompt}
              maxLength={maxChars}
              disabled={sending}
              onChange={(event) => {
                setPrompt(event.target.value);
                if (submitError) setSubmitError(null);
              }}
              onKeyDown={handleKeyDown}
              placeholder="描述你想做的产品，比如「做一个山野咖啡的品牌官网，安静、自然、有质感」…"
              className="min-h-[78px] w-full resize-none bg-transparent text-[15px] leading-[1.65] text-foreground outline-none placeholder:text-muted-foreground disabled:opacity-70"
            />
            <div className="mt-3.5 flex flex-wrap items-center gap-2.5">
              <span
                data-testid="home-greeter"
                className="flex min-w-0 items-center gap-1.5 text-[11.5px] text-body"
              >
                <BotAvatar agent="milo" size={19} label="Milo avatar" />
                由 Milo 接待
              </span>
              <span className="ml-auto flex items-center gap-2">
                <button
                  type="button"
                  disabled
                  aria-label="添加附件（暂未开放）"
                  title="附件上传不在 S1 前端范围（attachment_ids 预留）"
                  className="flex size-8 items-center justify-center rounded-full border border-border text-muted-foreground opacity-50"
                >
                  <PaperclipIcon className="size-4" aria-hidden="true" />
                </button>
                <Button
                  type="submit"
                  size="icon"
                  aria-label="发送需求"
                  disabled={!prompt.trim() || sending}
                  className="rounded-full disabled:opacity-100"
                >
                  {sending ? (
                    <span
                      className="size-3.5 animate-spin rounded-full border-2 border-primary-foreground/40 border-t-primary-foreground"
                      aria-hidden="true"
                    />
                  ) : (
                    <ArrowUpIcon className="size-4" aria-hidden="true" />
                  )}
                </Button>
              </span>
            </div>
          </div>
        </form>

        {submitError != null && (
          <div
            role="alert"
            data-testid="home-submit-error"
            className="mt-3 rounded-xl border border-destructive/25 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
          >
            {errorDetail(submitError)}
          </div>
        )}

        {suggestions.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2" data-testid="home-suggestions">
            {suggestions.map((suggestion) => (
              <button
                key={suggestion.id}
                type="button"
                disabled={sending}
                onClick={() => {
                  setPrompt(suggestion.prompt);
                  promptRef.current?.focus();
                }}
                title={suggestion.prompt}
                className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-body transition-colors hover:bg-muted disabled:opacity-60"
              >
                {suggestion.title ?? suggestion.prompt}
              </button>
            ))}
          </div>
        )}

        <div className="mt-6 flex flex-col items-center gap-3">
          <button
            type="button"
            aria-expanded={showNewProject}
            onClick={() => {
              setShowNewProject((value) => !value);
              setProjectError(null);
            }}
            className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            {showNewProject ? (
              <XIcon className="size-3.5" aria-hidden="true" />
            ) : (
              <FolderPlusIcon className="size-3.5" aria-hidden="true" />
            )}
            {showNewProject ? "收起新建项目" : "新建项目"}
          </button>

          {showNewProject && (
            <form
              onSubmit={handleCreateProject}
              data-testid="new-project-form"
              className="w-full rounded-2xl border border-border bg-card p-4 text-left shadow-sm"
            >
              <h2 className="text-[13px] font-semibold">新建项目</h2>
              <div className="mt-3 grid gap-2">
                <label className="block text-xs">
                  <span className="mb-1 block text-[11px] text-muted-foreground">项目名称（可选）</span>
                  <input
                    aria-label="项目名称"
                    value={projectName}
                    onChange={(event) => setProjectName(event.target.value)}
                    disabled={createProject.isPending}
                    placeholder="例如：春山烘焙 · 新品页"
                    maxLength={120}
                    className="h-8 w-full rounded-lg border border-input bg-background px-2.5 text-xs text-foreground outline-none focus-visible:border-ring"
                  />
                </label>
                <label className="block text-xs">
                  <span className="mb-1 block text-[11px] text-muted-foreground">简介（可选）</span>
                  <input
                    aria-label="项目简介"
                    value={projectDescription}
                    onChange={(event) => setProjectDescription(event.target.value)}
                    disabled={createProject.isPending}
                    placeholder="新品展示与预订"
                    maxLength={2000}
                    className="h-8 w-full rounded-lg border border-input bg-background px-2.5 text-xs text-foreground outline-none focus-visible:border-ring"
                  />
                </label>
              </div>
              {projectError != null && (
                <p role="alert" className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
                  {errorDetail(projectError)}
                </p>
              )}
              <div className="mt-3 flex items-center justify-end gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setShowNewProject(false)}
                >
                  取消
                </Button>
                <Button type="submit" size="sm" disabled={createProject.isPending}>
                  {createProject.isPending ? "创建中…" : "创建项目"}
                </Button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
