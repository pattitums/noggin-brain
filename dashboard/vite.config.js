import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The KMS version (set by scripts/kms_release.py when a release is prepared).
const { version } = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8"));

const src = fileURLToPath(new URL("./src", import.meta.url));
// Plugins from other people (see src/plugins/index.js). In Docker they are copied to /extra-plugins.
const extraPlugins = fileURLToPath(new URL("../extra-plugins", import.meta.url));

// In dev (`npm run dev`), proxy API calls to a backend on :8000.
const backend = process.env.BACKEND_URL || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  resolve: {
    // Extra plugins import the app's helpers as "@kms/core/api.js", and use the app's React.
    alias: { "@kms": src },
    dedupe: ["react", "react-dom"],
  },
  // Shown in the dashboard (More, or the page footer) so you can tell which build a phone has loaded.
  define: { __BUILD_TIME__: JSON.stringify(new Date().toISOString()), __KMS_VERSION__: JSON.stringify(version) },
  server: {
    port: 5173,
    fs: { allow: [fileURLToPath(new URL(".", import.meta.url)), extraPlugins] },
    proxy: { "/api": backend, "/auth": backend, "/health": backend },
  },
});
