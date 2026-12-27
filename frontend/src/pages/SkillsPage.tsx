import { SparklesIcon } from "lucide-react";

import { EmptyState } from "@/components/states";

/** `/skills` placeholder: marketplace + personal library (W2-05). */
export default function SkillsPage() {
  return (
    <div data-testid="skills-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[900px] px-6 py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">技能</h1>
          <p className="mt-1 text-sm text-body">技能市场 + 我的技能库占位</p>
        </div>
        <div className="mb-4 flex gap-2">
          <span className="rounded-full bg-secondary px-3 py-1.5 text-xs font-medium text-foreground">技能市场</span>
          <span className="rounded-full px-3 py-1.5 text-xs text-muted-foreground">我的技能库</span>
        </div>
        <EmptyState
          icon={<SparklesIcon className="size-4" />}
          title="技能市场尚未加载"
          description="skill_catalog / owner_skills / 添加与移除流程由 W2-05 接入；此处不展示虚构技能。"
        />
      </div>
    </div>
  );
}
