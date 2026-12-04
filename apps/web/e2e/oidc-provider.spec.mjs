/** Real-browser E2E against an already-deployed disposable OIDC staging stack.
 *
 * This suite does NOT mock OIDC. The app must use a real provider issuing
 * JWT access tokens for its configured API audience. Keep all credentials in
 * GitHub Environment secrets; the test does not print or persist them.
 */
import { test, expect } from "@playwright/test";

const origin = process.env.EVIDENCEOS_E2E_ORIGIN;
const userA = process.env.EVIDENCEOS_E2E_USER_A;
const passwordA = process.env.EVIDENCEOS_E2E_PASSWORD_A;
const userB = process.env.EVIDENCEOS_E2E_USER_B;
const passwordB = process.env.EVIDENCEOS_E2E_PASSWORD_B;
const citationEnabled = process.env.EVIDENCEOS_E2E_CITATION_LIVE === "1";
const citationDoi = process.env.EVIDENCEOS_E2E_CITATION_DOI;
const citationTitle = process.env.EVIDENCEOS_E2E_CITATION_TITLE;

function assertStagingConfiguration() {
  for (const [name, value] of Object.entries({
    EVIDENCEOS_E2E_ORIGIN: origin,
    EVIDENCEOS_E2E_USER_A: userA,
    EVIDENCEOS_E2E_PASSWORD_A: passwordA,
    EVIDENCEOS_E2E_USER_B: userB,
    EVIDENCEOS_E2E_PASSWORD_B: passwordB,
  })) {
    if (!value) throw new Error(name + " is required for the gated OIDC staging test.");
  }
  if (citationEnabled && (!citationDoi || citationDoi.length > 255 ||
      !/^10\.\d{4,9}\/[!-~]+$/.test(citationDoi) || citationDoi !== citationDoi.toLowerCase() ||
      !citationTitle || citationTitle.trim() !== citationTitle || citationTitle.length > 500)) {
    throw new Error("Live citation acceptance requires a canonical public DOI and its exact Crossref title.");
  }
  const url = new URL(origin);
  // HTTP is permitted ONLY for the pinned isolated loopback Docker staging
  // app. The actual Keycloak issuer remains HTTPS with a trusted certificate.
  const explicitLocal = process.env.EVIDENCEOS_E2E_ALLOW_LOCAL_HTTP === "1" &&
    origin === "http://127.0.0.1:3101";
  if ((!explicitLocal && url.protocol !== "https:") ||
      url.origin !== origin || url.pathname !== "/" ||
      url.search || url.hash || userA === userB) {
    throw new Error("Use an exact HTTPS staging origin or explicit 127.0.0.1 local test.");
  }
}

async function authenticate(context, username, password) {
  const page = await context.newPage();
  await page.goto(origin + "/signin");
  await expect(page.getByRole("link", { name: "Sign in securely" })).toBeVisible();
  await page.getByRole("link", { name: "Sign in securely" }).click();

  // Ordinary IdP login form; use two dedicated test identities without MFA.
  // Customize these selectors only for the organization's *test* provider.
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[type="password"]').fill(password);
  await page.locator('input[type="submit"], button[type="submit"]').first().click();

  await page.waitForURL((url) => url.origin === origin && url.pathname === "/", {
    timeout: 45000,
  });
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  const response = await context.request.get(origin + "/api/identity");
  expect(response.status()).toBe(200);
  const identity = await response.json();
  expect(identity).toMatchObject({ kind: "oidc_user" });
  expect(identity.principal_key).toMatch(/^[a-f0-9]{64}$/);
  return { page, key: identity.principal_key };
}

async function listProjects(context) {
  const response = await context.request.get(origin + "/api/projects");
  expect(response.status()).toBe(200);
  return response.json();
}

async function logOutAtProvider(page, context) {
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) =>
    url.origin !== new URL(origin).origin || url.pathname === "/signed-out",
  { timeout: 45000 });

  // Local Redis revocation takes effect before provider logout.
  expect((await context.request.get(origin + "/api/identity")).status()).toBe(401);

  // Keycloak can show a confirmation page when using client_id without an
  // id_token_hint. The registered redirect may be a follow-up link/button,
  // not an automatic redirect when logout confirmation is enabled.
  if (new URL(page.url()).origin !== new URL(origin).origin) {
    const confirm = page.getByRole("button", { name: /^(Log out|Logout|Yes|Confirm logout)$/i });
    if (await confirm.isVisible({ timeout: 2500 }).catch(() => false)) {
      await confirm.click();
    }
    const back = page.getByRole("link", {
      name: /back to application|return to application|continue|back to evidenceos/i,
    }).or(page.getByRole("button", {
      name: /back to application|return to application|continue|back to evidenceos/i,
    })).first();
    if (await back.isVisible({ timeout: 2500 }).catch(() => false)) {
      await back.click();
    }
  }

  await page.waitForURL((url) => url.origin === origin && url.pathname === "/signed-out", {
    timeout: 45000,
  });
  await expect(page.getByRole("heading", { name: "You are logged out" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign in again" })).toBeVisible();

  // Sign-in is user-controlled: this one click starts a new OIDC login.
  await page.getByRole("link", { name: "Sign in again" }).click();
  await expect(page.locator('input[name="username"]')).toBeVisible({ timeout: 45000 });
}

/** No artificial metadata changes: live Crossref may legitimately return an unchanged snapshot. */
async function exerciseLiveCitation(owner, ownerContext, memberContext, projectId) {
  const url = origin + "/api/projects/" + projectId + "/citations";
  const historyUrl = url + "/history?" + new URLSearchParams({ doi: citationDoi });
  const identity = { doi: citationDoi, expected_title: citationTitle };
  const list = async () => {
    const response = await ownerContext.request.get(url);
    expect(response.status()).toBe(200);
    expect(response.headers()["cache-control"]).toBe("no-store");
    return response.json();
  };
  expect(await list()).toEqual([]);
  const saved = await ownerContext.request.post(url, { headers: { Origin: origin }, data: identity });
  expect(saved.status()).toBe(200);
  const first = await saved.json();
  expect(first).toMatchObject({ project_id: projectId, doi: citationDoi, revision: 1 });
  expect(first.authors.length).toBeGreaterThan(0);
  expect(await list()).toEqual([first]);
  const initialHistory = await ownerContext.request.get(historyUrl);
  expect(initialHistory.status()).toBe(200);
  expect(await initialHistory.json()).toEqual([]);

  const precondition = {
    ...identity, expected_revision: first.revision, expected_verified_at: first.verified_at,
  };
  // Exercise the authenticated web gateway, not direct backend credentials.
  expect((await memberContext.request.get(historyUrl)).status()).toBe(200);
  expect((await memberContext.request.post(url + "/refresh", {
    headers: { Origin: origin }, data: precondition,
  })).status()).toBe(404);
  expect((await ownerContext.request.post(url + "/refresh", {
    headers: { Origin: "https://attacker.invalid" }, data: precondition,
  })).status()).toBe(403);
  expect((await ownerContext.request.post(url + "/refresh", {
    headers: { Origin: origin }, data: { ...precondition, expected_revision: 20 },
  })).status()).toBe(409);
  expect(await list()).toEqual([first]);

  // Genuine Chromium interaction starts exactly one explicit refresh.
  await owner.page.reload();
  const library = owner.page.getByRole("region", { name: "Persistent citation library" });
  await library.getByLabel("Destination project").selectOption(projectId);
  const panel = library.getByRole("region", { name: "Metadata revisions for " + first.title });
  await expect(panel.getByText(/Current revision: 1/)).toBeVisible();
  await panel.getByRole("button", { name: "Manage metadata revisions" }).click();
  await panel.getByLabel("Exact title for refresh").fill(citationTitle);
  const refreshResponse = owner.page.waitForResponse(r =>
    r.url() === url + "/refresh" && r.request().method() === "POST", { timeout: 45000 });
  await panel.getByRole("button", { name: "Verify and refresh metadata" }).click();
  expect((await refreshResponse).status()).toBe(200);
  await expect(library.getByText(/^(No metadata change\.|Metadata refreshed\. Previous revision archived\.)$/)).toBeVisible({ timeout: 45000 });

  const entries = await list();
  expect(entries).toHaveLength(1);
  const current = entries[0];
  expect(current).toMatchObject({ project_id: projectId, doi: citationDoi });
  expect([1, 2]).toContain(current.revision);
  const history = await ownerContext.request.get(historyUrl);
  expect(history.status()).toBe(200);
  expect(history.headers()["cache-control"]).toBe("no-store");
  if (current.revision === 1) {
    expect(current).toEqual(first);
    expect(await history.json()).toEqual([]);
  } else {
    expect(await history.json()).toEqual([first]);
    expect(current.verified_at).not.toBe(first.verified_at);
  }
  const readOnlyHistory = await memberContext.request.get(historyUrl);
  expect(readOnlyHistory.status()).toBe(200);
  expect(await readOnlyHistory.json()).toEqual(current.revision === 1 ? [] : [first]);
  return { url, historyUrl, precondition: {
    ...identity, expected_revision: current.revision, expected_verified_at: current.verified_at,
  } };
}

test("real IdP PKCE, two users, RBAC, CSRF, logout and stolen-cookie replay", async ({ browser }) => {
  assertStagingConfiguration();
  const ownerContext = await browser.newContext();
  const memberContext = await browser.newContext();
  let replayContext;
  try {
    // The actual IdP handles authorization, PKCE exchange, nonce, JWT signing.
    const owner = await authenticate(ownerContext, userA, passwordA);
    const member = await authenticate(memberContext, userB, passwordB);
    expect(member.key).not.toBe(owner.key);

    // Project creation is deliberately performed only on a disposable staging DB.
    const projectResponse = await ownerContext.request.post(origin + "/api/projects", {
      headers: { Origin: origin },
      data: {
        title: "OIDC E2E isolation " + Date.now(),
        domain: "academic",
      },
    });
    expect(projectResponse.status()).toBe(201);
    const project = await projectResponse.json();
    expect(project.id).toMatch(/^[a-f0-9-]{36}$/i);
    const library = origin + "/api/projects/" + project.id + "/library";
    const members = origin + "/api/projects/" + project.id + "/memberships";
    const memberAssignment = members + "/" + member.key;

    const ownerProjects = await listProjects(ownerContext);
    expect(ownerProjects.some((p) => p.id === project.id)).toBe(true);
    expect((await ownerContext.request.get(library)).status()).toBe(200);
    expect((await memberContext.request.get(library)).status()).toBe(404);
    expect((await memberContext.request.get(members)).status()).toBe(404);
    expect((await memberContext.request.put(memberAssignment, {
      headers: { Origin: origin }, data: { role: "editor" },
    })).status()).toBe(404);

    // SameSite cookies are not the only CSRF barrier.
    expect((await ownerContext.request.put(memberAssignment, {
      headers: { Origin: "https://attacker.invalid" }, data: { role: "viewer" },
    })).status()).toBe(403);
    expect((await memberContext.request.get(library)).status()).toBe(404);

    const grant = await ownerContext.request.put(memberAssignment, {
      headers: { Origin: origin }, data: { role: "viewer" },
    });
    expect(grant.status()).toBe(200);
    expect((await grant.json()).role).toBe("viewer");
    expect((await memberContext.request.get(library)).status()).toBe(200);
    expect((await memberContext.request.get(members)).status()).toBe(404);
    expect((await memberContext.request.delete(memberAssignment, {
      headers: { Origin: origin },
    })).status()).toBe(404);

    // Opt-in only: public bibliographic identity sent to the configured live provider.
    const citation = citationEnabled
      ? await exerciseLiveCitation(owner, ownerContext, memberContext, project.id)
      : null;

    const ownerMutation = await ownerContext.request.put(members + "/" + owner.key, {
      headers: { Origin: origin }, data: { role: "viewer" },
    });
    expect(ownerMutation.status()).toBe(409);

    const revoke = await ownerContext.request.delete(memberAssignment, {
      headers: { Origin: origin },
    });
    expect(revoke.status()).toBe(204);
    expect((await memberContext.request.get(library)).status()).toBe(404);
    expect((await listProjects(memberContext)).some((p) => p.id === project.id)).toBe(false);

    if (citation) {
      expect((await memberContext.request.get(citation.historyUrl)).status()).toBe(404);
      expect((await memberContext.request.post(citation.url + "/refresh", {
        headers: { Origin: origin }, data: citation.precondition,
      })).status()).toBe(404);
      // The project is disposable and retained for existing E2E semantics.
      // Explicitly remove only the citation created by this scenario.
      expect((await ownerContext.request.delete(citation.url + "?" + new URLSearchParams({ doi: citationDoi }), {
        headers: { Origin: origin },
      })).status()).toBe(204);
      expect((await ownerContext.request.get(citation.historyUrl)).status()).toBe(404);
      console.log("Live citation acceptance: refresh, history, RBAC, CSRF, conflict and cleanup passed.");
    }

    // Browser logout must revoke the Redis allowlist entry, not just clear
    // the user's local browser cookie. Replaying a copied cookie must fail.
    const cookie = (await ownerContext.cookies(origin)).find((c) => c.name === "eos_session");
    expect(cookie).toBeDefined();
    expect(cookie.httpOnly).toBe(true);
    await logOutAtProvider(owner.page, ownerContext);

    replayContext = await browser.newContext();
    await replayContext.addCookies([cookie]);
    expect((await replayContext.request.get(origin + "/api/identity")).status()).toBe(401);

    // Member remains logged in; logout revokes a single browser session,
    // not other users' sessions.
    expect((await memberContext.request.get(origin + "/api/identity")).status()).toBe(200);
    await logOutAtProvider(member.page, memberContext);
  } finally {
    if (replayContext) await replayContext.close();
    await ownerContext.close();
    await memberContext.close();
  }
});
