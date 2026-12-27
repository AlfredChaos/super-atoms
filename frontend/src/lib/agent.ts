import { BOT_PROFILES, type BotId, type BotProfile } from "@/lib/avatar-state";

const FALLBACK_PROFILE: BotProfile = {
  id: "milo",
  name: "Bot",
  role: "",
  color: "#70665d",
  exampleId: "mug",
};

export function normalizedBotId(agentKey: string | null | undefined): BotId | null {
  if (!agentKey) return null;
  const key = agentKey.toLowerCase();
  if (key in BOT_PROFILES) return key as BotId;
  return null;
}

export function botProfileFor(agentKey: string | null | undefined): BotProfile {
  const id = normalizedBotId(agentKey);
  if (id) return BOT_PROFILES[id];
  if (!agentKey) return FALLBACK_PROFILE;
  return { ...FALLBACK_PROFILE, name: agentKey };
}

export function agentDisplayName(agentKey: string | null | undefined): string {
  const id = normalizedBotId(agentKey);
  if (id) return BOT_PROFILES[id].name;
  return agentKey ?? "助手";
}
