import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BrandMark } from "@/components/BrandMark";
import favicon from "../../public/favicon.svg?raw";
import indexHtml from "../../index.html?raw";

describe("BrandMark and favicon", () => {
  it("renders the prototype brand-mark: three orbits around a solid centre dot", () => {
    const { container } = render(<BrandMark className="size-[22px]" />);
    const svg = container.querySelector("svg");

    expect(svg).not.toBeNull();
    expect(svg).toHaveAttribute("viewBox", "0 0 24 24");
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg).toHaveClass("size-[22px]");

    const ellipses = svg!.querySelectorAll("ellipse");
    expect(ellipses).toHaveLength(3);
    for (const ellipse of ellipses) {
      expect(ellipse).toHaveAttribute("cx", "12");
      expect(ellipse).toHaveAttribute("cy", "12");
      expect(ellipse).toHaveAttribute("rx", "9.6");
      expect(ellipse).toHaveAttribute("ry", "4.1");
    }
    expect(Array.from(ellipses, (ellipse) => ellipse.getAttribute("transform"))).toEqual([
      null,
      "rotate(60 12 12)",
      "rotate(120 12 12)",
    ]);

    const dot = svg!.querySelector("circle");
    expect(dot).toHaveAttribute("cx", "12");
    expect(dot).toHaveAttribute("cy", "12");
    expect(dot).toHaveAttribute("r", "2.6");
    expect(dot).toHaveAttribute("fill", "currentColor");
  });

  it("ships the same mark as public/favicon.svg in accent #B04619", () => {
    const doc = new DOMParser().parseFromString(favicon, "image/svg+xml");
    const svg = doc.querySelector("svg");

    expect(svg?.getAttribute("viewBox")).toBe("0 0 24 24");
    expect(svg?.getAttribute("stroke")).toBe("#B04619");
    expect(svg?.querySelectorAll("ellipse")).toHaveLength(3);
    expect(svg?.querySelector("circle")?.getAttribute("fill")).toBe("#B04619");
    // The old Anthropic-style sparkle used a 32px tile and radial paths.
    expect(favicon).not.toContain('viewBox="0 0 32 32"');
    expect(favicon).not.toContain("<path");
  });

  it("keeps index.html wired to the favicon and title", () => {
    expect(indexHtml).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />');
    expect(indexHtml).toContain("<title>Super Atoms</title>");
  });
});
