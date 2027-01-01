import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { PREVIEW_DEVICE_DIMENSIONS, type PreviewDevice } from "@/lib/preview";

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
 * Iframe inside the preview window's single rounded chrome (Muse §2):
 * no nested frame, no padding, no letterbox bands. Desktop scales by width
 * and stretches the virtual viewport height to fill the stage; mobile fits
 * 390×844 inside the same window without a second phone shell.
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
  const frameRef = useRef<HTMLIFrameElement>(null);

  // React does not wire `onError` for iframes, so listen natively to surface
  // load failures; CSP-blocked frames usually do not fire `error` at all and
  // are covered by the timeout / `securitypolicyviolation` paths instead.
  useEffect(() => {
    const element = frameRef.current;
    if (!element) return;
    element.addEventListener("error", onError);
    return () => element.removeEventListener("error", onError);
  }, [onError, url, frameKey]);

  const isMobile = device === "mobile";
  const designWidth = isMobile
    ? PREVIEW_DEVICE_DIMENSIONS.mobile.width
    : PREVIEW_DEVICE_DIMENSIONS.desktop.width;
  const designHeight = isMobile
    ? PREVIEW_DEVICE_DIMENSIONS.mobile.height
    : PREVIEW_DEVICE_DIMENSIONS.desktop.height;
  const availableWidth = width > 0 ? width : 480;
  const availableHeight = height > 0 ? height : 480;
  const scale = isMobile
    ? Math.min(1, availableWidth / designWidth, availableHeight / designHeight)
    : Math.min(1, availableWidth / designWidth);
  const logicalHeight = isMobile
    ? designHeight
    : Math.max(designHeight, availableHeight / Math.max(scale, 0.01));
  const scaledWidth = designWidth * scale;
  const scaledHeight = logicalHeight * scale;
  const leftOffset = Math.max(0, (availableWidth - scaledWidth) / 2);
  const topOffset = isMobile ? Math.max(0, (availableHeight - scaledHeight) / 2) : 0;

  if (error) {
    return (
      <div
        ref={ref}
        data-testid="preview-device-frame"
        data-device={device}
        className="relative flex h-full w-full items-center justify-center overflow-hidden bg-white"
      >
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
      </div>
    );
  }

  return (
    <div
      ref={ref}
      data-testid="preview-device-frame"
      data-device={device}
      className="relative h-full w-full overflow-hidden bg-white"
    >
      {!loaded && (
        <div
          role="status"
          data-testid="preview-loading"
          className="ux-delayed-enter absolute inset-x-0 top-0 z-10 flex items-center justify-center gap-2 bg-background/85 py-2 text-xs text-muted-foreground"
        >
          <span
            className="size-3 animate-spin rounded-full border-2 border-border border-t-primary"
            aria-hidden="true"
          />
          正在加载预览…
        </div>
      )}
      <div
        className="ux-preview-stage absolute"
        style={{
          left: leftOffset,
          top: topOffset,
          width: designWidth,
          height: logicalHeight,
          transform: `scale(${scale})`,
          transformOrigin: "top left",
        }}
      >
        <iframe
          key={`${url}-${frameKey}`}
          ref={frameRef}
          data-testid="preview-iframe"
          data-device={device}
          data-preview-width={designWidth}
          data-preview-height={designHeight}
          title="应用预览"
          src={url}
          sandbox={sandbox}
          referrerPolicy="no-referrer"
          onLoad={onLoad}
          onError={onError}
          className="block border-0 bg-white"
          style={{ width: designWidth, height: logicalHeight }}
        />
      </div>
    </div>
  );
}
