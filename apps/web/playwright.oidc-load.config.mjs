/** Explicitly selected local OIDC concurrency scenario; no artifacts with secrets. */
import { defineConfig } from "@playwright/test";
import base from "./playwright.rate-limit.config.mjs";

export default defineConfig({
  ...base,
  testMatch: "oidc-concurrent-load.spec.mjs",
  timeout: 180_000,
  outputDir: "test-results/oidc-concurrent-load",
});
