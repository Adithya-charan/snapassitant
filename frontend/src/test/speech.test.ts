import { describe, expect, it } from "vitest";
import { firstFrame, spokenText } from "@/lib/speech";

describe("spokenText", () => {
  it("removes markdown marks and list bullets so they are not read aloud", () => {
    expect(spokenText("**Step 1** — open `My Courses`.\n- Press [Refresh](https://x.example) now.")).toBe("Step 1 — open My Courses. Press Refresh now.");
  });
  it("keeps short text as it is", () => {
    expect(spokenText("Hello there.")).toBe("Hello there.");
  });
  it("cuts long text at a sentence end, never mid-word, within the limit", () => {
    const long = Array.from({ length: 80 }, (_, i) => `Sentence number ${i} is here.`).join(" ");
    const out = spokenText(long, 900);
    expect(out.length).toBeLessThanOrEqual(900);
    expect(out.endsWith(".")).toBe(true);
    expect(long.startsWith(out)).toBe(true);
  });
  it("cuts at a Devanagari full stop too", () => {
    const hi = "यह एक वाक्य है। ".repeat(120);
    const out = spokenText(hi, 300);
    expect(out.length).toBeLessThanOrEqual(300);
    expect(out.endsWith("।")).toBe(true);
  });
  it("still cuts text that has no sentence end", () => {
    expect(spokenText("a".repeat(2000), 900).length).toBe(900);
  });
});

describe("firstFrame", () => {
  const video = (w: number, ready: number) => ({ videoWidth: w, readyState: ready }) as unknown as HTMLVideoElement;
  it("is true as soon as a frame is decoded", async () => {
    expect(await firstFrame(video(1280, 4), 500)).toBe(true);
  });
  it("is false when nothing is ever decoded (a connected room alone is not proof)", async () => {
    expect(await firstFrame(video(0, 0), 300)).toBe(false);
  });
});
