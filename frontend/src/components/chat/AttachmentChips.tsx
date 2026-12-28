import { FileTextIcon, ImageIcon, XIcon } from "lucide-react";
import { cn } from "cn";

import type { DraftAttachment, DraftAttachmentStatus } from "@/lib/attachments";
import type { MessageAttachment } from "@/lib/types";

const STATUS_LABELS: Record<DraftAttachmentStatus, string> = {
  uploading: "上传中…",
  processing: "处理中…",
  ready: "已就绪",
  failed: "失败",
};

function attachmentPreviewUrl(attachment: DraftAttachment): string | null {
  if (attachment.kind !== "image") return null;
  return attachment.previewUrl ?? attachment.thumbnailUrl ?? null;
}

export interface DraftAttachmentChipsProps {
  items: DraftAttachment[];
  onRemove: (localId: string) => void;
  disabled?: boolean;
  label?: string;
}

/** Draft attachment chips shown in the composer and queued-message editor. */
export function DraftAttachmentChips({ items, onRemove, disabled, label = "待发送附件" }: DraftAttachmentChipsProps) {
  if (items.length === 0) return null;
  return (
    <ul aria-label={label} data-testid="attachment-chips" className="flex flex-wrap gap-1.5">
      {items.map((attachment) => {
        const preview = attachmentPreviewUrl(attachment);
        const failed = attachment.status === "failed";
        return (
          <li
            key={attachment.localId}
            data-testid="attachment-chip"
            data-attachment-status={attachment.status}
            data-attachment-kind={attachment.kind}
            title={attachment.textPreview ?? attachment.error ?? attachment.filename}
            className={cn(
              "flex max-w-[220px] items-center gap-1.5 rounded-lg border bg-background py-1 pr-1 pl-1.5 text-[11px]",
              failed ? "border-destructive/40 text-destructive" : "border-border text-body",
            )}
          >
            {preview ? (
              <img
                src={preview}
                alt={attachment.filename}
                className="size-7 shrink-0 rounded object-cover"
              />
            ) : attachment.kind === "image" ? (
              <span className="flex size-7 shrink-0 items-center justify-center rounded bg-muted text-muted-foreground">
                <ImageIcon className="size-3.5" aria-hidden="true" />
              </span>
            ) : (
              <span className="flex size-7 shrink-0 items-center justify-center rounded bg-muted text-muted-foreground">
                <FileTextIcon className="size-3.5" aria-hidden="true" />
              </span>
            )}
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">{attachment.filename}</span>
              <span className="block truncate text-[10px] text-muted-foreground">
                {failed && attachment.error ? attachment.error : STATUS_LABELS[attachment.status]}
              </span>
            </span>
            <button
              type="button"
              aria-label={`移除附件 ${attachment.filename}`}
              disabled={disabled}
              onClick={() => onRemove(attachment.localId)}
              className="flex size-5 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
            >
              <XIcon className="size-3" aria-hidden="true" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** Sent-message attachment references (images render thumbnails, text/files render metadata). */
export function MessageAttachmentChips({ attachments }: { attachments?: MessageAttachment[] }) {
  if (!attachments || attachments.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5" data-testid="message-attachments">
      {attachments.map((attachment, index) => {
        const isImage = attachment.kind === "image" || attachment.mime?.startsWith("image/");
        const thumb =
          attachment.thumbnail_url ??
          (isImage ? `/api/assets/${encodeURIComponent(attachment.asset_id)}/thumbnail` : null);
        const href = attachment.content_url ?? `/api/assets/${encodeURIComponent(attachment.asset_id)}/content`;
        const filename = attachment.filename ?? attachment.kind ?? "附件";
        return (
          <a
            key={`${attachment.asset_id}-${index}`}
            data-testid="message-attachment"
            data-attachment-kind={attachment.kind ?? ""}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            title={filename}
            className="flex max-w-[220px] items-center gap-1.5 rounded-lg border border-border bg-card py-1 pr-2 pl-1 text-[11px] text-body transition-colors hover:bg-muted"
          >
            {isImage && thumb ? (
              <img src={thumb} alt={filename} className="size-8 shrink-0 rounded object-cover" />
            ) : (
              <span className="flex size-8 shrink-0 items-center justify-center rounded bg-muted text-muted-foreground">
                {isImage ? (
                  <ImageIcon className="size-3.5" aria-hidden="true" />
                ) : (
                  <FileTextIcon className="size-3.5" aria-hidden="true" />
                )}
              </span>
            )}
            <span className="min-w-0">
              <span className="block truncate font-medium">{filename}</span>
              {attachment.kind && (
                <span className="block text-[10px] text-muted-foreground">
                  {attachment.kind === "text" ? "文本" : attachment.kind === "image" ? "图片" : attachment.kind}
                </span>
              )}
            </span>
          </a>
        );
      })}
    </div>
  );
}
