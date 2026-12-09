import { defineConfig } from "@playwright/test";
const baseURL = process.env.DEMO_URL || "http://127.0.0.1:4180";
const target = new URL(baseURL);
export default defineConfig({
  testDir: "tests",
  testMatch: "**/*.spec.ts",
  workers: 1,
  timeout: 100000,
  use: {
    baseURL,
    ignoreHTTPSErrors: target.protocol === "https:" && target.hostname === "terrain.localhost",
    channel: process.env.CHROME_CHANNEL || "chrome",
    viewport: { width: 1440, height: 960 },
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
