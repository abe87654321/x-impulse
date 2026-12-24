import { defineConfig } from "@playwright/test";

const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.KB_WEB_URL ?? "http://127.0.0.1:18090",
    headless: true,
    viewport: { width: 1440, height: 900 },
    extraHTTPHeaders: {
      "x-principal-id": process.env.KB_DEV_PRINCIPAL ?? "alice",
      "x-roles": process.env.KB_DEV_ROLES ?? "system_admin",
      "x-tenant-id": process.env.KB_DEV_TENANT ?? "default",
      "x-channel": "web",
    },
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
  },
});
