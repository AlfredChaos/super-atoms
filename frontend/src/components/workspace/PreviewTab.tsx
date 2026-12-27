import { MonitorIcon, SmartphoneIcon } from "lucide-react";

/** 预览 tab placeholder: iframe + CSS phone frame arrive in S1-07/ADR-0013. */
export default function PreviewTab() {
  return (
    <div className="flex flex-col gap-3" data-testid="preview-tab">
      <div className="flex items-center gap-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-secondary px-2.5 py-1 text-xs font-medium text-foreground">
          <MonitorIcon className="size-3.5" aria-hidden="true" />
          桌面 1440×900
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs text-muted-foreground">
          <SmartphoneIcon className="size-3.5" aria-hidden="true" />
          手机 390×844
        </span>
      </div>
      <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border bg-card p-6 text-center">
        <div className="flex size-10 items-center justify-center rounded-xl bg-muted text-muted-foreground">
          <MonitorIcon className="size-5" aria-hidden="true" />
        </div>
        <p className="text-sm font-medium">预览尚未生成</p>
        <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
          构建完成后在 pv-* 子域加载当前版本（ADR-0013）。此页仅为占位，不嵌入 iframe。
        </p>
      </div>
    </div>
  );
}
