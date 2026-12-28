import { useState } from "react";

import { SkillLibraryPanel } from "@/components/config/SkillLibraryPanel";
import { SkillMarketPanel } from "@/components/config/SkillMarketPanel";
import { useInstalledSkills } from "@/lib/config-queries";

/** `/skills`: marketplace (catalog links + install) and my skill library (files + uninstall). */
export default function SkillsPage() {
  const [tab, setTab] = useState<"market" | "library">("market");
  const [libraryTick, setLibraryTick] = useState(0);
  const installedQuery = useInstalledSkills();
  const installedCount = installedQuery.data?.length ?? 0;

  function openLibrary() {
    setTab("library");
    setLibraryTick((value) => value + 1);
  }

  return (
    <div data-testid="skills-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1120px] px-4 py-5 sm:px-6 sm:py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">技能</h1>
          <p className="mt-1 text-sm text-body">
            技能市场只保存 GitHub 链接与元数据；安装后以不可变文本快照进入我的技能库，再绑定到智能体
          </p>
        </div>

        <div className="mb-4 flex flex-wrap items-center gap-2">
          <div role="tablist" aria-label="技能视图" className="flex gap-1.5">
            <button
              type="button"
              role="tab"
              id="skills-tab-market"
              aria-selected={tab === "market"}
              aria-controls="skills-panel-market"
              data-testid="skills-tab-market"
              onClick={() => setTab("market")}
              className={
                tab === "market"
                  ? "rounded-full bg-secondary px-3 py-1.5 text-xs font-medium text-foreground"
                  : "rounded-full px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-muted"
              }
            >
              技能市场
            </button>
            <button
              type="button"
              role="tab"
              id="skills-tab-library"
              aria-selected={tab === "library"}
              aria-controls="skills-panel-library"
              data-testid="skills-tab-library"
              onClick={() => setTab("library")}
              className={
                tab === "library"
                  ? "rounded-full bg-secondary px-3 py-1.5 text-xs font-medium text-foreground"
                  : "rounded-full px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-muted"
              }
            >
              我的技能库{installedCount > 0 ? `（${installedCount}）` : ""}
            </button>
          </div>
        </div>

        {tab === "market" ? (
          <div id="skills-panel-market" role="tabpanel" aria-labelledby="skills-tab-market">
            <SkillMarketPanel onOpenLibrary={openLibrary} />
          </div>
        ) : (
          <div id="skills-panel-library" role="tabpanel" aria-labelledby="skills-tab-library">
            <SkillLibraryPanel key={libraryTick} onOpenMarket={() => setTab("market")} />
          </div>
        )}
      </div>
    </div>
  );
}
