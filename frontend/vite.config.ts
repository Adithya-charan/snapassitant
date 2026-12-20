/// <reference types="vitest/config" />
import basicSsl from "@vitejs/plugin-basic-ssl";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// LAN_HTTPS=1  -> serve over HTTPS (self-signed) and on all interfaces. Browsers only allow the microphone on https:// or localhost,
// so a second laptop reaching this machine by IP needs this (see docs/WEBRTC_CALLS.md).
const lan = process.env.LAN_HTTPS === "1";
const proxy = { "/api": { target: "http://localhost:8000", ws: true } };

export default defineConfig({
  plugins: [react(), ...(lan ? [basicSsl()] : [])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, proxy, ...(lan ? { host: true } : {}) },
  // `npm run preview` serves the production build with the same API proxy (more stable than the dev server for long browser runs)
  preview: { port: 5173, strictPort: true, proxy, ...(lan ? { host: true } : {}) },
  test: { environment: "jsdom", globals: true },
});
