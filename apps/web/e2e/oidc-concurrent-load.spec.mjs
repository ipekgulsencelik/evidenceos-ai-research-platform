/** Opt-in read-only concurrency test of two genuine local Keycloak sessions. */
import { test, expect } from "@playwright/test";
import { performance } from "node:perf_hooks";

const origin = "http://127.0.0.1:3101";
const quota = 24;

function percentile(values, fraction) {
  return Number([...values].sort((a, b) => a - b)[Math.ceil(values.length * fraction) - 1].toFixed(3));
}

async function authenticate(context, username, password) {
  const page = await context.newPage();
  await page.goto(origin + "/signin");
  await page.getByRole("link", { name: "Sign in securely" }).click();
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[type="password"]').fill(password);
  await page.locator('input[type="submit"], button[type="submit"]').first().click();
  await page.waitForURL(url => url.origin === origin && url.pathname === "/", { timeout: 45000 });
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  // Stop background page traffic before measuring quota usage.
  await page.goto("about:blank");
  const response = await context.request.get(origin + "/api/identity", { timeout: 10000 });
  expect(response.status()).toBe(200);
  const identity = await response.json();
  expect(identity.kind).toBe("oidc_user");
  expect(/^[a-f0-9]{64}$/.test(identity.principal_key)).toBe(true);
  return identity.principal_key;
}

async function read(context) {
  const started = performance.now();
  const response = await context.request.get(origin + "/api/projects", {
    timeout: 10000, failOnStatusCode: false, maxRetries: 0,
  });
  const elapsed = performance.now() - started;
  const status = response.status();
  try {
    expect([200, 429].includes(status), "Only success or quota rejection is allowed").toBe(true);
    expect(response.headers()["cache-control"]).toBe("no-store");
    if (status === 200) {
      expect(Array.isArray(await response.json())).toBe(true);
    } else {
      const retry = response.headers()["retry-after"] ?? "";
      expect(/^[1-9][0-9]*$/.test(retry)).toBe(true);
      expect(Number(retry)).toBeLessThanOrEqual(60);
    }
    return { status, elapsed };
  } finally {
    await response.dispose();
  }
}

async function burst(context) {
  const started = performance.now();
  const samples = [];
  for (let wave = 0; wave < 4; wave++) {
    samples.push(...await Promise.all(Array.from({ length: 8 }, () => read(context))));
  }
  const elapsed = performance.now() - started;
  expect(elapsed).toBeLessThan(20000);
  const successes = samples.filter(sample => sample.status === 200);
  const limited = samples.filter(sample => sample.status === 429);
  expect(successes.length).toBeGreaterThan(0);
  expect(successes.length).toBeLessThanOrEqual(quota);
  expect(limited.length).toBeGreaterThanOrEqual(8);
  const latency = group => ({
    p50_ms: percentile(group.map(s => s.elapsed), 0.5),
    p95_ms: percentile(group.map(s => s.elapsed), 0.95),
    p99_ms: percentile(group.map(s => s.elapsed), 0.99),
  });
  return {
    measured_requests: samples.length,
    successes: successes.length,
    quota_rejections: limited.length,
    elapsed_ms: Number(elapsed.toFixed(3)),
    requests_per_second: Number((samples.length * 1000 / elapsed).toFixed(3)),
    success_latency: latency(successes),
    rejection_latency: latency(limited),
  };
}

async function statusOf(context, url) {
  const response = await context.request.get(url, { timeout: 10000, failOnStatusCode: false });
  try {
    return response.status();
  } finally {
    await response.dispose();
  }
}

async function revokeLocalSession(context) {
  const response = await context.request.post(origin + "/auth/logout", {
    headers: { Origin: origin, "X-EvidenceOS-Logout": "1" }, timeout: 10000,
  });
  try {
    expect(response.status()).toBe(200);
  } finally {
    await response.dispose();
  }
  expect(await statusOf(context, origin + "/api/identity")).toBe(401);
}

test("two genuine OIDC sessions isolate concurrent Redis quotas", async ({ browser }) => {
  const { EVIDENCEOS_E2E_USER_A: userA, EVIDENCEOS_E2E_PASSWORD_A: passA,
    EVIDENCEOS_E2E_USER_B: userB, EVIDENCEOS_E2E_PASSWORD_B: passB } = process.env;
  if (process.env.EVIDENCEOS_E2E_ALLOW_LOCAL_HTTP !== "1" ||
      process.env.EVIDENCEOS_E2E_CONCURRENT_LOAD !== "1" ||
      process.env.EVIDENCEOS_E2E_ORIGIN !== origin ||
      !userA || !passA || !userB || !passB || userA === userB) {
    throw new Error("Explicit opt-in and two distinct disposable loopback identities are required.");
  }
  const a = await browser.newContext();
  const b = await browser.newContext();
  try {
    expect(await statusOf(a, origin + "/api/projects")).toBe(401);
    // Each identity's fixed 60 s quota window opens at its own sign-in, so sign
    // in immediately before that identity's burst: a slow sign-in of the other
    // identity can then never move a window boundary into a measured burst.
    const keyA = await authenticate(a, userA, passA);
    const resultA = await burst(a);
    // B signs in (its identity read must succeed) while A's quota is saturated:
    // saturating A must not consume B's independent principal quota.
    const keyB = await authenticate(b, userB, passB);
    expect(keyA !== keyB).toBe(true);
    expect((await read(b)).status).toBe(200);
    const resultB = await burst(b);
    await revokeLocalSession(a);
    await revokeLocalSession(b);
    console.log("EVIDENCEOS_OIDC_CONCURRENT_LOAD " + JSON.stringify({ a: resultA, b: resultB }));
  } finally {
    await a.close();
    await b.close();
  }
});
