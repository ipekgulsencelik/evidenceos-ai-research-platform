/** Actual Chromium + built Next.js + synthetic loopback HTTP backend. */
import { defineConfig } from "@playwright/test";

const origin = "http://127.0.0.1:13101";
export default defineConfig({
  testDir: "./e2e",
  testMatch: "citation-library.spec.mjs",
  workers: 1,
  retries: 0,
  timeout: 90000,
  expect: { timeout: 15000 },
  reporter: "list",
  use: { baseURL: origin, browserName: "chromium", acceptDownloads: true, trace: "off", screenshot: "off", video: "off" },
  webServer: [
    { command: "node e2e/citation-fixture.mjs", url: "http://127.0.0.1:18101/health", reuseExistingServer: false },
    { command: "npx next start -H 127.0.0.1 -p 13101", url: origin, reuseExistingServer: false,
      env: { BACKEND_API_URL: "http://127.0.0.1:18101", EVIDENCEOS_APP_ENV: "test", EVIDENCEOS_SECURITY_MODE: "local" },
      timeout: 60000 },
  ],
});
