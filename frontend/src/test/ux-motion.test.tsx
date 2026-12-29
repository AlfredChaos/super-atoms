import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "@/components/ui/button";
import { StatusToast } from "@/components/status-ui";
import { ListSkeleton } from "@/components/states";
import { DevicePreview } from "@/components/workspace/preview/DevicePreview";
import { describeMessageError } from "@/lib/error-text";

describe("loading skeletons", () => {
  it("announces the status and hides decorative blocks from assistive tech", () => {
    render(<ListSkeleton rows={2} label="正在加载项目…" />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status).toHaveTextContent("正在加载项目…");
    const decorative = status.querySelector("[aria-hidden='true']");
    expect(decorative).not.toBeNull();
    expect(decorative?.children).toHaveLength(2);
  });
});

describe("StatusToast", () => {
  it("auto-dismisses success messages after the dwell plus exit beat", () => {
    vi.useFakeTimers();
    try {
      const onDismiss = vi.fn();
      render(
        <StatusToast tone="success" onDismiss={onDismiss}>
          已保存
        </StatusToast>,
      );
      expect(screen.getByRole("status")).toHaveTextContent("已保存");

      act(() => {
        vi.advanceTimersByTime(3500);
      });
      expect(onDismiss).not.toHaveBeenCalled();

      act(() => {
        vi.advanceTimersByTime(120);
      });
      expect(onDismiss).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the dwell timer paused while hovered", () => {
    vi.useFakeTimers();
    try {
      const onDismiss = vi.fn();
      render(
        <StatusToast tone="success" onDismiss={onDismiss}>
          已发布
        </StatusToast>,
      );
      act(() => {
        vi.advanceTimersByTime(3000);
      });
      fireEvent.mouseEnter(screen.getByRole("status"));
      act(() => {
        vi.advanceTimersByTime(10_000);
      });
      expect(onDismiss).not.toHaveBeenCalled();

      fireEvent.mouseLeave(screen.getByRole("status"));
      act(() => {
        vi.advanceTimersByTime(500 + 120);
      });
      expect(onDismiss).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps error toasts until the next action", () => {
    vi.useFakeTimers();
    try {
      const onDismiss = vi.fn();
      render(
        <StatusToast tone="error" onDismiss={onDismiss}>
          操作失败
        </StatusToast>,
      );
      expect(screen.getByRole("alert")).toHaveTextContent("操作失败");
      act(() => {
        vi.advanceTimersByTime(20_000);
      });
      expect(onDismiss).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("describeMessageError", () => {
  it("maps a runtime verification failure to Chinese and folds the raw detail", () => {
    expect(
      describeMessageError({
        code: "verify_failed",
        message: "page verification reported hard errors",
      }),
    ).toEqual({
      text: "自检未通过，请查看自检详情或重试。",
      code: "verify_failed",
      raw: "page verification reported hard errors",
    });
  });

  it("does not repeat the code when the worker message already embeds it", () => {
    expect(
      describeMessageError({
        code: "upstream_error",
        message: "模型调用失败（upstream_error）",
      }),
    ).toEqual({
      text: "模型调用失败",
      code: "upstream_error",
      raw: "模型调用失败",
    });
  });
});

describe("Button loading state", () => {
  it("blocks clicks, exposes aria-busy and keeps the label", () => {
    render(<Button loading>发布</Button>);
    const button = screen.getByRole("button", { name: "发布" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
  });
});

describe("DevicePreview stage", () => {
  it("resizes the same iframe when switching between desktop and mobile", () => {
    const props = {
      url: "http://127.0.0.1:8787/pv/v1",
      frameKey: 1,
      sandbox: "allow-scripts",
      loaded: true,
      error: null,
      onLoad: vi.fn(),
      onError: vi.fn(),
      onRetry: vi.fn(),
    };
    const { rerender } = render(<DevicePreview {...props} device="desktop" />);
    const iframe = screen.getByTestId("preview-iframe");
    expect(iframe).toHaveAttribute("data-device", "desktop");

    rerender(<DevicePreview {...props} device="mobile" />);
    const resized = screen.getByTestId("preview-iframe");
    expect(resized).toBe(iframe);
    expect(resized).toHaveAttribute("data-device", "mobile");
    expect(resized).toHaveAttribute("data-preview-width", "390");
    expect(resized).toHaveAttribute("src", props.url);
  });
});
