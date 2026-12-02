import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";

const first = "11111111-1111-4111-8111-111111111111";
const second = "22222222-2222-4222-8222-222222222222";
const title = "Synthetic browser acceptance study";
const doi = "10.1234/synthetic-acceptance";

test("save, reload, project isolation, eight browser downloads and delete", async ({ page }) => {
  await page.goto("/");
  const library = page.getByRole("region", { name: "Persistent citation library" });
  const picker = library.getByLabel("Destination project");
  await expect(picker.locator("option")).toHaveCount(3);
  await picker.selectOption(first);
  await expect(library.getByText("0 of 0 saved citations")).toBeVisible();
  await library.getByLabel("DOI", { exact: true }).fill(doi);
  await library.getByLabel("Exact publication title").fill("Wrong title");
  await library.getByRole("button", { name: "Verify and save to project" }).click();
  await expect(library.getByRole("alert")).toContainText("Synthetic identity mismatch");
  await library.getByLabel("Exact publication title").fill(title);
  await library.getByRole("button", { name: "Verify and save to project" }).click();
  await expect(library.getByText("1 of 1 saved citations")).toBeVisible();
  await page.reload();
  await expect(picker.locator("option")).toHaveCount(3);
  await picker.selectOption(first);
  await expect(library.getByText("1 of 1 saved citations")).toBeVisible();
  await library.getByLabel("Search saved citations").fill("not present");
  await expect(library.getByText("0 of 1 saved citations")).toBeVisible();
  await library.getByLabel("Search saved citations").fill("");
  await picker.selectOption(second);
  await expect(library.getByText("0 of 0 saved citations")).toBeVisible();
  await picker.selectOption(first);
  await expect(library.getByText("1 of 1 saved citations")).toBeVisible();

  const panel = library.getByRole("region", { name: "Export saved citations" });
  await panel.getByRole("checkbox").check();
  for (const [format, extension] of [
    ["apa7-txt", ".txt"], ["apa7-html", ".html"], ["vancouver-txt", ".txt"], ["vancouver-html", ".html"],
    ["apa7-docx", ".docx"], ["vancouver-docx", ".docx"], ["bibtex", ".bib"], ["ris", ".ris"],
  ]) {
    await panel.getByLabel("Export format").selectOption(format);
    const [download] = await Promise.all([
      page.waitForEvent("download"), panel.getByRole("button", { name: "Download selected references" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(new RegExp(extension.replace(".", "\\.") + "$"));
    const path = await download.path();
    expect(path).toBeTruthy();
    const bytes = await readFile(path);
    expect(bytes.length).toBeGreaterThan(0);
    expect(bytes.length).toBeLessThanOrEqual(4 * 1024 * 1024);
    if (extension === ".docx") {
      const result = spawnSync(process.env.PYTHON || "python3", ["e2e/validate-citation-docx.py", path, format], { encoding: "utf8" });
      expect(result.status, result.stderr || String(result.error || "")).toBe(0);
    } else {
      const text = bytes.toString("utf8");
      expect(text).toContain(title);
      expect(text).toContain(doi);
    }
  }
  await library.getByRole("button", { name: "Remove " + title }).click();
  await library.getByRole("button", { name: "Confirm remove" }).click();
  await expect(library.getByText("0 of 0 saved citations")).toBeVisible();
  await library.getByRole("button", { name: "Reload saved citations" }).click();
  await expect(library.getByText("0 of 0 saved citations")).toBeVisible();
});
