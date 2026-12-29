import type { ReactElement } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "cn";

export interface MarkdownProps {
  content: string;
  /** Show a caret after the last block while a reply is streaming. */
  streaming?: boolean;
  className?: string;
}

const EXTERNAL_LINK = /^(?:https?:)?\/\//i;

const MARKDOWN_COMPONENTS: Components = {
  a: ({ href, children }) => {
    const external = typeof href === "string" && EXTERNAL_LINK.test(href);
    return (
      <a
        href={href}
        className="font-medium text-primary underline underline-offset-2 hover:text-primary/80"
        {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      >
        {children}
      </a>
    );
  },
  p: ({ children }) => (
    <p className="my-2 whitespace-pre-wrap first:mt-0 last:mb-0">{children}</p>
  ),
  strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
  em: ({ children }) => <em className="italic">{children}</em>,
  del: ({ children }) => <del className="text-muted-foreground line-through">{children}</del>,
  h1: ({ children }) => (
    <h1 className="mb-1.5 mt-4 text-base font-semibold leading-snug first:mt-0">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="mb-1.5 mt-3.5 text-[15px] font-semibold leading-snug first:mt-0">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="mb-1 mt-3 text-sm font-semibold leading-snug first:mt-0">{children}</h3>
  ),
  h4: ({ children }) => (
    <h4 className="mb-1 mt-2.5 text-sm font-semibold leading-snug first:mt-0">{children}</h4>
  ),
  ul: ({ children }) => (
    <ul className="my-2 list-disc space-y-0.5 pl-5 first:mt-0 last:mb-0 [&_ol]:my-1 [&_ul]:my-1">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="my-2 list-decimal space-y-0.5 pl-5 first:mt-0 last:mb-0 [&_ol]:my-1 [&_ul]:my-1">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="pl-0.5 [&>p]:my-0">{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className="my-2 border-l-2 border-border pl-3 text-body">{children}</blockquote>
  ),
  hr: () => <hr className="my-3 border-border" />,
  pre: ({ children }) => (
    <pre
      data-testid="markdown-code-block"
      className="my-2 overflow-x-auto whitespace-pre rounded-lg border border-border bg-muted/70 p-2.5 font-mono text-[12px] leading-[1.6] text-foreground [&_code]:bg-transparent [&_code]:p-0 [&_code]:text-[12px]"
    >
      {children}
    </pre>
  ),
  code: ({ className, children }) => (
    <code
      data-testid="markdown-code"
      className={cn(
        "rounded bg-muted px-1 py-0.5 font-mono text-[12px] text-foreground",
        className,
      )}
    >
      {children}
    </code>
  ),
  table: ({ children }) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-[12.5px]">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-muted/60">{children}</thead>,
  th: ({ children }) => (
    <th className="border border-border px-2 py-1 text-left font-semibold">{children}</th>
  ),
  td: ({ children }) => <td className="border border-border px-2 py-1 align-top">{children}</td>,
  img: ({ src, alt }) =>
    typeof src === "string" ? (
      <img
        src={src}
        alt={alt ?? ""}
        referrerPolicy="no-referrer"
        className="my-2 max-w-full rounded-lg border border-border"
      />
    ) : null,
};

/**
 * Safe Markdown renderer for chat messages (ADR-0005).
 * Raw HTML is never injected: react-markdown parses Markdown only, without
 * rehype-raw, so embedded tags stay text/inert. External links open safely.
 * Soft line breaks stay visible on paragraphs via `whitespace-pre-wrap`, while
 * block containers use normal whitespace so nested lists/blank lines do not
 * collapse into giant gaps.
 */
export function Markdown({ content, streaming = false, className }: MarkdownProps): ReactElement {
  return (
    <div
      data-testid="markdown"
      data-streaming={streaming ? "true" : undefined}
      aria-busy={streaming || undefined}
      className={cn(
        "markdown break-words text-[13.5px] leading-[1.6] text-body",
        streaming && "is-streaming",
        className,
      )}
    >
      <div className="markdown-body contents">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>
          {content}
        </ReactMarkdown>
      </div>
      {streaming && (
        <span
          data-testid="streaming-caret"
          aria-hidden="true"
          className="ux-caret ml-0.5 inline-block h-[1.05em] w-[0.42rem] translate-y-[0.15em] rounded-[1px] bg-primary align-baseline"
        />
      )}
    </div>
  );
}
