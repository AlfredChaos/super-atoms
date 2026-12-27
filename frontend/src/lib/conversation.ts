import type { Conversation } from "@/lib/types";

/** Resolve the project's default conversation: prefer 主聊天, then the first active one. */
export function pickDefaultConversation(conversations: Conversation[]): string | null {
  if (conversations.length === 0) return null;
  const main = conversations.find((conversation) => conversation.title === "主聊天");
  if (main) return main.id;
  const active = conversations.find((conversation) => conversation.status !== "archived");
  return (active ?? conversations[0]).id;
}
