import { useState } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Select, type SelectOption } from "@/components/ui/select";

const OPTIONS: SelectOption[] = [
  { value: "a", label: "Alpha" },
  { value: "b", label: "Beta" },
  { value: "c", label: "Gamma", disabled: true },
  { value: "d", label: "Delta" },
];

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Select", () => {
  it("exposes combobox/listbox semantics and opens/closes on trigger click", () => {
    render(<Select aria-label="测试选择" options={OPTIONS} defaultValue="b" />);

    const trigger = screen.getByRole("combobox", { name: "测试选择" });
    expect(trigger).toHaveTextContent("Beta");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const listbox = screen.getByRole("listbox");
    const options = within(listbox).getAllByRole("option");
    expect(options).toHaveLength(4);
    expect(within(listbox).getByRole("option", { name: "Beta" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(within(listbox).getByRole("option", { name: "Alpha" })).toHaveAttribute(
      "aria-selected",
      "false",
    );

    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("passes option titles to the trigger and options for truncated labels", () => {
    render(
      <Select aria-label="版本" defaultValue="long">
        <option value="short">短摘要</option>
        <option value="long" title="V2 · 很长很长很长的完整摘要">
          V2 · 很长…
        </option>
      </Select>,
    );
    const trigger = screen.getByRole("combobox", { name: "版本" });
    expect(trigger).toHaveTextContent("V2 · 很长…");
    expect(trigger).toHaveAttribute("title", "V2 · 很长很长很长的完整摘要");

    fireEvent.click(trigger);
    expect(screen.getByRole("option", { name: "V2 · 很长…" })).toHaveAttribute(
      "title",
      "V2 · 很长很长很长的完整摘要",
    );
    expect(screen.getByRole("option", { name: "短摘要" })).not.toHaveAttribute("title");
  });

  it("reports value changes through onChange and updates a controlled value", () => {
    const onChange = vi.fn();

    function Harness() {
      const [value, setValue] = useState("a");
      return (
        <Select
          aria-label="受控选择"
          options={OPTIONS}
          value={value}
          onChange={(next) => {
            onChange(next);
            setValue(next);
          }}
        />
      );
    }

    render(<Harness />);
    const trigger = screen.getByRole("combobox", { name: "受控选择" });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("option", { name: "Beta" }));

    expect(onChange).toHaveBeenCalledWith("b");
    expect(trigger).toHaveTextContent("Beta");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("supports <option> children, keyboard navigation, Enter selection, Escape and Tab", () => {
    const onChange = vi.fn();
    render(
      <Select aria-label="键盘选择" defaultValue="x" onChange={onChange}>
        <option value="x">Xray</option>
        <option value="y">Yankee</option>
        <option value="z">Zulu</option>
      </Select>,
    );

    const trigger = screen.getByRole("combobox", { name: "键盘选择" });
    expect(trigger).toHaveTextContent("Xray");

    trigger.focus();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(trigger).toHaveTextContent("Xray");

    // Opening highlights the current value; ArrowDown moves to Yankee.
    const firstActive = trigger.getAttribute("aria-activedescendant");
    expect(firstActive).toBe(screen.getByRole("option", { name: "Xray" }).id);

    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(trigger.getAttribute("aria-activedescendant")).toBe(
      screen.getByRole("option", { name: "Yankee" }).id,
    );

    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("y");
    expect(trigger).toHaveTextContent("Yankee");
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    // Space opens; Escape closes and keeps focus on the trigger.
    fireEvent.keyDown(trigger, { key: " " });
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.keyDown(trigger, { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);

    // Tab closes without preventing focus movement.
    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.keyDown(trigger, { key: "Tab" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("skips disabled options with keyboard and ignores clicks on them", () => {
    const onChange = vi.fn();
    render(<Select aria-label="禁用项" options={OPTIONS} defaultValue="a" onChange={onChange} />);

    const trigger = screen.getByRole("combobox", { name: "禁用项" });
    trigger.focus();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    // Alpha -> Beta -> Delta (Gamma is disabled).
    expect(trigger.getAttribute("aria-activedescendant")).toBe(
      screen.getByRole("option", { name: "Delta" }).id,
    );

    const gamma = screen.getByRole("option", { name: "Gamma" });
    expect(gamma).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(gamma);
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("d");
  });

  it("cannot be opened when disabled", () => {
    render(<Select aria-label="禁用选择" options={OPTIONS} defaultValue="a" disabled />);

    const trigger = screen.getByRole("combobox", { name: "禁用选择" });
    expect(trigger).toBeDisabled();
    fireEvent.click(trigger);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("closes on outside mousedown, window scroll and resize", () => {
    render(<Select aria-label="关闭方式" options={OPTIONS} defaultValue="a" />);
    const trigger = screen.getByRole("combobox", { name: "关闭方式" });

    fireEvent.click(trigger);
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    fireEvent.click(trigger);
    fireEvent.scroll(document.body);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    fireEvent.click(trigger);
    fireEvent(window, new Event("resize"));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("renders the listbox in a body portal below the trigger with fixed positioning", () => {
    render(<Select aria-label="定位选择" options={OPTIONS} defaultValue="a" />);
    const trigger = screen.getByRole("combobox", { name: "定位选择" });
    vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue({
      x: 12,
      y: 10,
      top: 10,
      left: 12,
      right: 192,
      bottom: 40,
      width: 180,
      height: 30,
      toJSON: () => ({}),
    });

    expect(trigger.className).toContain("pr-2");
    fireEvent.click(trigger);

    const listbox = screen.getByRole("listbox");
    expect(listbox.parentElement).toBe(document.body);
    expect(listbox.style.position).toBe("fixed");
    expect(listbox.style.top).toBe("44px");
    expect(listbox.style.left).toBe("12px");
    expect(listbox.style.width).toBe("180px");
    expect(listbox.className).toContain("max-h-[260px]");
  });
});
