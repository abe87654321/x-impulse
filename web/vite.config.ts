import { resolve } from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const backend = process.env.KB_API_URL ?? "http://127.0.0.1:18090";
const devIdentity = {
  "x-principal-id": process.env.KB_DEV_PRINCIPAL ?? "alice",
  "x-roles": process.env.KB_DEV_ROLES ?? "system_admin",
  "x-tenant-id": process.env.KB_DEV_TENANT ?? "default",
  "x-channel": "web",
};
const proxyToBackend = {
  target: backend,
  changeOrigin: true,
  headers: devIdentity,
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/v1": proxyToBackend,
      "/admin": proxyToBackend,
      "/metrics": proxyToBackend,
      "/health": proxyToBackend,
    },
  },
  build: {
    rollupOptions: {
      input: {
        index: resolve(__dirname, "index.html"),
        sidebar: resolve(__dirname, "sidebar.html"),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
});
