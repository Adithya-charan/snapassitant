import type { Config } from "tailwindcss";
import { colors, radii, shadows, spacing } from "./src/styles/tokens";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    screens: { sm: "350px", md: "1000px", lg: "1200px", xl: "1400px" },
    extend: {
      colors,
      borderRadius: { ...radii },
      boxShadow: { ...shadows },
      spacing: { ...spacing, gutter: "10px", margin: "24px" },
      fontFamily: { sans: ['"Mona Sans Variable"', '"Mona Sans"', "sans-serif"] },
      transitionTimingFunction: { ts: "cubic-bezier(0.4, 0, 0.2, 1)", "ts-out": "cubic-bezier(0.22, 1, 0.36, 1)" },
      transitionDuration: { fast: "150ms", base: "200ms", slow: "300ms" },
      letterSpacing: { tight2: "-0.025em" },
    },
  },
} satisfies Config;
