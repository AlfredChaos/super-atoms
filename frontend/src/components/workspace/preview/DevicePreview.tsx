import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { PREVIEW_DEVICE_DIMENSIONS, type PreviewDevice } from "@/lib/preview";

const PHONE_OUTER_WIDTH = 422;
const PHONE_OUTER_HEIGHT = 914;
const STAGE_GUTTER = 8;

export interface DevicePreviewProps {
  url: string;
  device: PreviewDevice;
  frameKey: number;
  sandbox: string;
  loaded: boolean;
  error: string | null;
  onLoad: () => void;
  onError: () => void;
  onRetry: () => void;
}

function useContainerSize(defaultWidth = 480, defaultHeight = 480) {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: defaultWidth, height: defaultHeight });

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      const rect = element.getBoundingClientRect();
      setSize((previous) => {
        const width = rect.width > 0 ? rect.width : previous.width;
        const height = rect.height > 0 ? rect.height : previous.height;
        return previous.width === width && previous.height === height
          ? previous
          : { width, height };
      });
    };
    measure();
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(measure);
      observer.observe(element);
      return () => observer.disconnect();
    }
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  return { ref, ...size };
}

/**
 * Preview chrome (ADR-0013): fixed logical viewports 1440×900 / 390×844,
 * uniformly scaled to fit the workspace pane via CSS transform (both width
 * and height, so the iframe fills the stage). Mobile wraps the iframe in a
 * pure-CSS phone frame; the iframe's internal CSS viewport stays exactly
 * 390×844 (transform does not affect layout viewport).
 */
export function DevicePreview({
  url,
  device,
  frameKey,
  sandbox,
  loaded,
  error,
  onLoad,
  onError,
  onRetry,
}: DevicePreviewProps) {
  const { ref, width, height } = useContainerSize();
  const isMobile = device === "mobile";
  const logicalWidth = isMobile
    ? PHONE_OUTER_WIDTH
    : PREVIEW_DEVICE_DIMENSIONS.desktop.width;
  const logicalHeight = isMobile
    ? PHONE_OUTER_HEIGHT
    : PREVIEW_DEVICE_DIMENSIONS.desktop.height;
  const widthScale = width > 0 ? (width - STAGE_GUTTER) / logicalWidth : 0.3;
  const heightScale = height > 0 ? (height - STAGE_GUTTER) / logicalHeight : widthScale;
  const scale = Math.min(1, Math.max(0.2, Math.min(widthScale, heightScale)));
  const scaledWidth = logicalWidth * scale;
  const scaledHeight = logicalHeight * scale;
  const leftOffset = Math.max(0, (width - scaledWidth) / 2);
  const topOffset = Math.max(0, (height - scaledHeight) / 2);

  const loadOverlay = !loaded && !error && (
    <div
      role="status"
      data-testid="preview-loading"
      className="absolute inset-x-0 top-0 z-10 flex items-center justify-center gap-2 bg-background/85 py-2 text-xs text-muted-foreground"
    >
      <span
        className="size-3 animate-spin rounded-full border-2 border-border border-t-primary"
        aria-hidden="true"
      />
      正在加载预览…
    </div>
  );

  const errorPanel = error && (
    <div
      role="alert"
      data-testid="preview-frame-error"
      className="flex h-full min-h-[220px] flex-col items-center justify-center gap-2 p-6 text-center"
    >
      <p className="text-sm font-medium">预览加载失败</p>
      <p className="max-w-xs text-xs text-muted-foreground">{error}</p>
      <Button type="button" size="sm" variant="outline" onClick={onRetry}>
        重试加载
      </Button>
    </div>
  );

  if (isMobile) {
    return (
      <div
        ref={ref}
        data-testid="preview-device-frame"
        data-device="mobile"
        className="relative h-full w-full overflow-hidden rounded-lg border border-border bg-[#f2ece5]"
      >
        <div
          className="absolute"
          style={{
            left: leftOffset,
            top: topOffset,
            width: PHONE_OUTER_WIDTH,
            height: PHONE_OUTER_HEIGHT,
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        >
          <div
            data-testid="preview-phone-frame"
            className="flex h-full w-full flex-col items-center rounded-[2.6rem] border-[6px] border-[#2a2320] bg-[#2a2320] px-[10px] py-[10px] shadow-xl"
          >
            <div className="flex h-6 w-[390px] shrink-0 items-center justify-between px-3 text-[10px] font-medium text-white/90">
              <span>9:41</span>
              <span
                className="h-3.5 w-[74px] rounded-full bg-black"
                aria-hidden="true"
              />
              <span aria-hidden="true" className="tracking-tight">
                5G ▮▮▮
              </span>
            </div>
            <div className="relative h-[844px] w-[390px] shrink-0 overflow-hidden rounded-[1.8rem] bg-white">
              {loadOverlay}
              {errorPanel ?? (
                <iframe
                  key={`${url}-mobile-${frameKey}`}
                  data-testid="preview-iframe"
                  data-device="mobile"
                  data-preview-width={PREVIEW_DEVICE_DIMENSIONS.mobile.width}
                  data-preview-height={PREVIEW_DEVICE_DIMENSIONS.mobile.height}
                  title="应用预览"
                  src={url}
                  sandbox={sandbox}
                  referrerPolicy="no-referrer"
                  onLoad={onLoad}
                  onError={onError}
                  className="block h-[844px] w-[390px] border-0 bg-white"
                />
              )}
            </div>
            <div className="flex h-3.5 w-[390px] shrink-0 items-center justify-center">
              <span className="h-1 w-[110px] rounded-full bg-white/40" aria-hidden="true" />
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      ref={ref}
      data-testid="preview-device-frame"
      data-device="desktop"
      className="relative h-full w-full overflow-hidden rounded-lg border border-border bg-[#f2ece5]"
    >
      <div
        className="absolute"
        style={{
          left: leftOffset,
          top: topOffset,
          width: PREVIEW_DEVICE_DIMENSIONS.desktop.width,
          height: PREVIEW_DEVICE_DIMENSIONS.desktop.height,
          transform: `scale(${scale})`,
          transformOrigin: "top left",
        }}
      >
        <div className="relative h-full w-full overflow-hidden bg-white">
          {loadOverlay}
          {errorPanel ?? (
            <iframe
              key={`${url}-desktop-${frameKey}`}
              data-testid="preview-iframe"
              data-device="desktop"
              data-preview-width={PREVIEW_DEVICE_DIMENSIONS.desktop.width}
              data-preview-height={PREVIEW_DEVICE_DIMENSIONS.desktop.height}
              title="应用预览"
              src={url}
              sandbox={sandbox}
              referrerPolicy="no-referrer"
              onLoad={onLoad}
              onError={onError}
              className="block h-[900px] w-[1440px] border-0 bg-white"
            />
          )}
        </div>
      </div>
    </div>
  );
}
