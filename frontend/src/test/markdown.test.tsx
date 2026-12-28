import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Markdown } from "@/components/chat/Markdown";

afterEach(() => {
  Reflect.deleteProperty(window, "__markdownXss");
});

describe("Markdown chat renderer", () => {
  it("renders bold, inline code, fenced code blocks, lists and safe links", () => {
    render(
      <Markdown
        content={[
          "**根因** 是 `index.html` 缺少入口。",
          "",
          "- 第一项",
          "- 第二项",
          "",
          "1. 步骤一",
          "2. 步骤二",
          "",
          "```ts",
          "const answer = 42;",
          "```",
          "",
          "[外部文档](https://example.com/docs)",
        ].join("\n")}
      />,
    );

    const bold = screen.getByText("根因");
    expect(bold.tagName).toBe("STRONG");

    const inlineCode = screen.getByText("index.html");
    expect(inlineCode.tagName).toBe("CODE");
    expect(inlineCode).toHaveAttribute("data-testid", "markdown-code");

    const block = screen.getByTestId("markdown-code-block");
    expect(block.tagName).toBe("PRE");
    expect(block).toHaveTextContent("const answer = 42;");
    expect(block.querySelector("code")).toHaveTextContent("const answer = 42;");

    const unordered = screen.getByText("第一项").closest("ul");
    expect(unordered).not.toBeNull();
    expect(unordered?.querySelectorAll("li")).toHaveLength(2);

    const ordered = screen.getByText("步骤一").closest("ol");
    expect(ordered).not.toBeNull();
    expect(ordered?.querySelectorAll("li")).toHaveLength(2);

    const link = screen.getByRole("link", { name: "外部文档" });
    expect(link).toHaveAttribute("href", "https://example.com/docs");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("does not render or execute raw HTML", () => {
    render(
      <Markdown
        content={[
          "<script>window.__markdownXss = 'script'</script>",
          "",
          '<img src="x" onerror="window.__markdownXss = \'img\'">',
          "",
          "**安全**文本",
        ].join("\n")}
      />,
    );

    expect(document.querySelector("script")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
    expect(Reflect.get(window, "__markdownXss")).toBeUndefined();
    expect(screen.getByText("安全").tagName).toBe("STRONG");
  });

  it("preserves plain text and newlines", () => {
    render(<Markdown content={"第一行\n第二行\n\n第二段"} />);

    const root = screen.getByTestId("markdown");
    expect(root).toHaveClass("whitespace-pre-wrap");
    const first = screen.getByText(/第一行/);
    expect(first.tagName).toBe("P");
    expect(first.textContent).toBe("第一行\n第二行");
    expect(screen.getByText("第二段")).toBeInTheDocument();
  });

  it("shows a streaming caret only while streaming", () => {
    const { rerender } = render(<Markdown content="正在生成" streaming />);
    expect(screen.getByTestId("streaming-caret")).toBeInTheDocument();
    expect(screen.getByTestId("markdown")).toHaveAttribute("data-streaming", "true");

    rerender(<Markdown content="正在生成完成" streaming={false} />);
    expect(screen.queryByTestId("streaming-caret")).not.toBeInTheDocument();
    expect(screen.getByTestId("markdown")).not.toHaveAttribute("data-streaming");
  });
});
