import { FlaskConicalIcon } from "lucide-react";

import { EmptyState } from "@/components/states";

/** `/eval` placeholder: Eval 2.0 suite, evidence and judge audit arrive later. */
export default function EvalPage() {
  return (
    <div data-testid="eval-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[900px] px-6 py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">评测</h1>
          <p className="mt-1 text-sm text-body">Eval 套件 / 证据 / 裁判审计占位</p>
        </div>
        <EmptyState
          icon={<FlaskConicalIcon className="size-4" />}
          title="暂无评测运行"
          description="eval_runs、指标与门禁由 Eval 2.0 相关 issue 接入。"
        />
      </div>
    </div>
  );
}
