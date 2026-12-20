// Hand-transcribed from /DESIGN.md front matter. A test (tokens.test.ts) asserts they still match.
export const colors = {
  background: "#000000",
  "on-surface": "#FFFFFF",
  "on-surface-variant": "#E5E7EB",
  "on-surface-muted": "#6B7280",
  "surface-low": "#030318",
  surface: "#160D29",
  "surface-high": "#1A1A1A",
  outline: "#1A1A1A",
  "outline-strong": "#FFFFFF40",
  primary: "#EE11BD",
  "on-primary": "#FFFFFF",
  secondary: "#3C0D57",
  link: "#D1D5DC",
  // Extension (NOT in DESIGN.md): small semantic status indicators only.
  success: "#22C55E",
  warning: "#F59E0B",
  danger: "#EF4444",
} as const;

export const radii = { xs: "12.99px", sm: "14px", md: "17.99px", lg: "18px", xl: "20px", btn: "10px", card: "32px" } as const;

export const spacing = { xs: "4px", sm: "8px", md: "10px", lg: "24px", xl: "64px" } as const;

export const shadows = {
  sm: "0 1px 3px 0 rgba(0,0,0,0.1), 0 1px 2px -1px rgba(0,0,0,0.1)",
  soft: "0 2px 8px 0 rgba(26,26,26,0.04)",
  hard: "2px 3px 0 0 rgb(26,26,26)",
  pink: "0 10px 15px -3px rgba(238,17,189,0.2), 0 4px 6px -4px rgba(238,17,189,0.2)",
  card: "0 40px 100px -40px rgba(26,26,26,0.55), 0 0 0 1px rgba(26,26,26,0.06)",
} as const;
