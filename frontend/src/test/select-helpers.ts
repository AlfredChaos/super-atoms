import { fireEvent, screen, within } from "@testing-library/react";

export function openSelect(trigger: HTMLElement): HTMLElement {
  fireEvent.click(trigger);
  return screen.getByRole("listbox");
}

export function chooseSelectOption(trigger: HTMLElement, optionName: string | RegExp): void {
  const listbox = openSelect(trigger);
  fireEvent.click(within(listbox).getByRole("option", { name: optionName }));
}
