import type { MessageAttachment } from "@/lib/types";

export const MAX_MESSAGE_ATTACHMENTS = 4;

/** Upload allowlist for chat attachments (docs/api/06 §3, ADR-0014 §4). */
export const CHAT_ATTACHMENT_MIME_TYPES = [
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
  "text/plain",
  "text/markdown",
] as const;

export const CHAT_ATTACHMENT_ACCEPT = [
  ...CHAT_ATTACHMENT_MIME_TYPES,
  ".txt",
  ".md",
  ".markdown",
].join(",");

export type DraftAttachmentStatus = "uploading" | "processing" | "ready" | "failed";

export interface DraftAttachment {
  localId: string;
  assetId?: string;
  filename: string;
  mime: string;
  kind: string;
  width?: number | null;
  height?: number | null;
  thumbnailUrl?: string | null;
  contentUrl?: string | null;
  status: DraftAttachmentStatus;
  error?: string;
  previewUrl?: string | null;
  textPreview?: string | null;
}

export function isAcceptedAttachment(file: File): boolean {
  const mime = (file.type || "").toLowerCase();
  if ((CHAT_ATTACHMENT_MIME_TYPES as readonly string[]).includes(mime)) return true;
  const lower = file.name.toLowerCase();
  if (!mime || mime === "application/octet-stream") {
    return lower.endsWith(".txt") || lower.endsWith(".md") || lower.endsWith(".markdown");
  }
  return false;
}

export function kindForMime(mime: string): "image" | "text" | "other" {
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("text/") || mime === "application/markdown") return "text";
  return "other";
}

export function draftFromMessageAttachments(attachments: MessageAttachment[] | undefined): DraftAttachment[] {
  return (attachments ?? []).map((attachment, index) => ({
    localId: `${attachment.asset_id}-${index}`,
    assetId: attachment.asset_id,
    filename: attachment.filename ?? attachment.kind ?? "附件",
    mime: attachment.mime ?? "",
    kind: attachment.kind ?? kindForMime(attachment.mime ?? ""),
    width: attachment.width,
    height: attachment.height,
    thumbnailUrl: attachment.thumbnail_url ?? null,
    contentUrl: `/api/assets/${encodeURIComponent(attachment.asset_id)}/content`,
    status: "ready",
  }));
}
