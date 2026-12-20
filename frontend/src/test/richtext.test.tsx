import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RichText } from "@/components/ui/RichText";

describe("RichText", () => {
  it("renders paragraphs, line breaks and bold", () => {
    const html = renderToStaticMarkup(<RichText text={"Hello **world**\nnext line\n\nSecond paragraph"} />);
    expect(html).toBe("<p class=\"\">Hello <strong>world</strong><br/>next line</p><p class=\"mt-2\">Second paragraph</p>");
  });
  it("never injects HTML from model or user text", () => {
    const html = renderToStaticMarkup(<RichText text={'<img src=x onerror=alert(1)> **<script>x</script>**'} />);
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<script");
    expect(html).toContain("&lt;img");
  });
});
