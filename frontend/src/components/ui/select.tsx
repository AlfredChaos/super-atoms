import * as React from "react";
import { createPortal } from "react-dom";
import { cn } from "cn";
import { ChevronDownIcon } from "lucide-react";

export interface SelectOption {
  value: string;
  label: React.ReactNode;
  disabled?: boolean;
  /** Full text shown on hover when the label is truncated. */
  title?: string;
}

type NativeButtonProps = Omit<
  React.ButtonHTMLAttributes<HTMLButtonElement>,
  "children" | "defaultValue" | "onChange" | "role" | "type" | "value"
>;

export interface SelectProps extends NativeButtonProps {
  value?: string;
  defaultValue?: string;
  onChange?: (value: string) => void;
  options?: readonly SelectOption[];
  children?: React.ReactNode;
  placeholder?: string;
}

interface SelectItem extends SelectOption {
  key: React.Key;
}

const TRIGGER_CLASS =
  "inline-flex h-8 w-full min-w-0 cursor-pointer items-center justify-between gap-1.5 rounded-lg border border-input bg-transparent py-1 pr-2 pl-2.5 text-left text-base text-foreground transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 md:text-sm";

const LIST_CLASS =
  "fixed z-[1000] max-h-[260px] overflow-x-hidden overflow-y-auto rounded-lg border border-border bg-popover p-1 text-sm text-popover-foreground shadow-md";

const OPTION_CLASS =
  "flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-sm select-none";

function nodeText(node: React.ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(nodeText).join("");
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) {
    return nodeText(node.props.children);
  }
  return "";
}

function collectChildren(children: React.ReactNode): SelectItem[] {
  const items: SelectItem[] = [];
  React.Children.forEach(children, (child) => {
    if (
      !React.isValidElement<{
        value?: string | number;
        disabled?: boolean;
        title?: string;
        children?: React.ReactNode;
      }>(child) ||
      child.type !== "option"
    ) {
      return;
    }
    const label = child.props.children ?? "";
    const value = child.props.value !== undefined ? String(child.props.value) : nodeText(label);
    items.push({
      key: child.key ?? `${value}-${items.length}`,
      value,
      label,
      disabled: Boolean(child.props.disabled),
      title: typeof child.props.title === "string" ? child.props.title : undefined,
    });
  });
  return items;
}

function firstEnabledIndex(items: readonly SelectItem[], from: number, step: 1 | -1): number {
  if (items.length === 0) return -1;
  for (let offset = 0; offset < items.length; offset += 1) {
    const index = (((from + offset * step) % items.length) + items.length) % items.length;
    if (!items[index]?.disabled) return index;
  }
  return -1;
}

export function Select({
  value,
  defaultValue,
  onChange,
  options,
  children,
  placeholder,
  disabled = false,
  className,
  title,
  onClick,
  onKeyDown,
  ...rest
}: SelectProps) {
  const items = React.useMemo<SelectItem[]>(
    () =>
      options
        ? options.map((option, index) => ({
            key: `${option.value}-${index}`,
            value: option.value,
            label: option.label,
            disabled: option.disabled,
            title: option.title,
          }))
        : collectChildren(children),
    [options, children],
  );

  const [uncontrolledValue, setUncontrolledValue] = React.useState<string | undefined>(defaultValue);
  const isControlled = value !== undefined;
  const currentValue =
    (isControlled ? value : uncontrolledValue) ?? items[0]?.value ?? "";
  const selectedItem = items.find((item) => item.value === currentValue);
  const displayLabel = selectedItem?.label ?? placeholder ?? "";

  const [open, setOpen] = React.useState(false);
  const [highlighted, setHighlighted] = React.useState(-1);
  const [position, setPosition] = React.useState({ top: 0, left: 0, width: 0 });
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const listRef = React.useRef<HTMLDivElement>(null);
  const baseId = React.useId();
  const listboxId = `${baseId}-listbox`;

  const optionId = (index: number) => `${baseId}-option-${index}`;

  const closeList = React.useCallback((restoreFocus: boolean) => {
    setOpen(false);
    setHighlighted(-1);
    if (restoreFocus) triggerRef.current?.focus();
  }, []);

  const openList = React.useCallback(() => {
    if (disabled) return;
    const rect = triggerRef.current?.getBoundingClientRect();
    if (rect) {
      setPosition({ top: rect.bottom + 4, left: rect.left, width: rect.width });
    }
    const selectedIndex = items.findIndex((item) => item.value === currentValue && !item.disabled);
    setHighlighted(selectedIndex >= 0 ? selectedIndex : firstEnabledIndex(items, 0, 1));
    setOpen(true);
  }, [currentValue, disabled, items]);

  const commit = React.useCallback(
    (nextValue: string) => {
      if (disabled) return;
      if (nextValue !== currentValue) {
        if (!isControlled) setUncontrolledValue(nextValue);
        onChange?.(nextValue);
      }
      setOpen(false);
      setHighlighted(-1);
      triggerRef.current?.focus();
    },
    [currentValue, disabled, isControlled, onChange],
  );

  React.useEffect(() => {
    if (!open) return;

    function handleOutsideMouseDown(event: MouseEvent) {
      const target = event.target as Node | null;
      if (!target) return;
      if (listRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
      setHighlighted(-1);
    }

    function handleScrollOrResize(event: Event) {
      const target = event.target;
      if (target instanceof Node && listRef.current?.contains(target)) return;
      setOpen(false);
      setHighlighted(-1);
    }

    document.addEventListener("mousedown", handleOutsideMouseDown);
    window.addEventListener("scroll", handleScrollOrResize, true);
    window.addEventListener("resize", handleScrollOrResize);
    return () => {
      document.removeEventListener("mousedown", handleOutsideMouseDown);
      window.removeEventListener("scroll", handleScrollOrResize, true);
      window.removeEventListener("resize", handleScrollOrResize);
    };
  }, [open]);

  React.useEffect(() => {
    if (!open || highlighted < 0) return;
    document.getElementById(`${baseId}-option-${highlighted}`)?.scrollIntoView({ block: "nearest" });
  }, [baseId, open, highlighted]);

  function moveHighlight(step: 1 | -1) {
    if (items.length === 0) return;
    const start = highlighted < 0 ? (step === 1 ? -1 : 0) : highlighted;
    const next = firstEnabledIndex(items, start + step, step);
    if (next >= 0) setHighlighted(next);
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (disabled) return;
    const { key } = event;

    if (!open) {
      if (key === "ArrowDown" || key === "ArrowUp" || key === "Enter" || key === " ") {
        event.preventDefault();
        openList();
      }
      return;
    }

    switch (key) {
      case "ArrowDown":
        event.preventDefault();
        moveHighlight(1);
        break;
      case "ArrowUp":
        event.preventDefault();
        moveHighlight(-1);
        break;
      case "Home": {
        event.preventDefault();
        const first = firstEnabledIndex(items, 0, 1);
        if (first >= 0) setHighlighted(first);
        break;
      }
      case "End": {
        event.preventDefault();
        const last = firstEnabledIndex(items, items.length - 1, -1);
        if (last >= 0) setHighlighted(last);
        break;
      }
      case "Enter":
      case " ": {
        event.preventDefault();
        const item = items[highlighted];
        if (item && !item.disabled) {
          commit(item.value);
        } else {
          closeList(true);
        }
        break;
      }
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        closeList(true);
        break;
      case "Tab":
        closeList(false);
        break;
      default:
        break;
    }
  }

  return (
    <>
      <button
        {...rest}
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-activedescendant={open && highlighted >= 0 ? optionId(highlighted) : undefined}
        data-slot="select-trigger"
        data-value={currentValue}
        title={title ?? selectedItem?.title}
        disabled={disabled}
        className={cn(TRIGGER_CLASS, className)}
        onClick={(event) => {
          onClick?.(event);
          if (event.defaultPrevented || disabled) return;
          if (open) closeList(true);
          else openList();
        }}
        onKeyDown={(event) => {
          onKeyDown?.(event);
          if (event.defaultPrevented) return;
          handleKeyDown(event);
        }}
      >
        <span className="min-w-0 flex-1 truncate">{displayLabel}</span>
        <ChevronDownIcon
          className={cn(
            "size-3.5 shrink-0 text-muted-foreground transition-transform",
            open && "rotate-180",
          )}
          aria-hidden="true"
        />
      </button>
      {open &&
        createPortal(
          <div
            ref={listRef}
            id={listboxId}
            role="listbox"
            data-slot="select-content"
            className={LIST_CLASS}
            style={{
              position: "fixed",
              top: position.top,
              left: position.left,
              width: position.width,
              zIndex: 1000,
            }}
          >
            {items.map((item, index) => {
              const isSelected = item.value === currentValue;
              const isHighlighted = index === highlighted;
              return (
                <div
                  key={item.key}
                  id={optionId(index)}
                  role="option"
                  aria-selected={isSelected}
                  aria-disabled={item.disabled || undefined}
                  data-value={item.value}
                  title={item.title}
                  className={cn(
                    OPTION_CLASS,
                    isSelected && "font-medium",
                    isHighlighted && "bg-secondary text-secondary-foreground",
                    item.disabled && "pointer-events-none cursor-not-allowed opacity-50",
                  )}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => {
                    if (!item.disabled) setHighlighted(index);
                  }}
                  onClick={() => {
                    if (!item.disabled) commit(item.value);
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">{item.label}</span>
                </div>
              );
            })}
          </div>,
          document.body,
        )}
    </>
  );
}

