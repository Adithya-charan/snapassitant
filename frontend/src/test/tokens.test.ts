import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { colors, radii } from "../styles/tokens";

const md = readFileSync(resolve(__dirname, "../../../DESIGN.md"), "utf8");
const hex = (key: string) => new RegExp(`^  ${key}: "(#[0-9A-Fa-f]{6})"`, "m").exec(md)?.[1];

describe("tokens match DESIGN.md", () => {
  it.each([
    ["background", colors.background], ["on-surface", colors["on-surface"]],
    ["on-surface-variant", colors["on-surface-variant"]], ["on-surface-muted", colors["on-surface-muted"]],
    ["surface-container-low", colors["surface-low"]], ["surface-container", colors.surface],
    ["surface-container-high", colors["surface-high"]], ["primary", colors.primary], ["secondary", colors.secondary],
  ])("%s", (key, actual) => expect(actual.toUpperCase()).toBe(hex(key as string)?.toUpperCase()));

  it("radii", () => {
    const g = (k: string) => new RegExp(`^  ${k}: ([0-9.]+px)`, "m").exec(md)?.[1];
    expect(radii.lg).toBe(g("lg")); expect(radii.sm).toBe(g("sm")); expect(radii.xl).toBe(g("xl"));
  });
});
