import { expect, fixturePath, importStatement, test } from "./fixtures";
import { readFileSync } from "node:fs";

test("imports and reconciles a synthetic CSV without duplicating a retry", async ({ page, freshRecord }) => {
  await freshRecord();
  const csv = fixturePath("source", "aed_january_2026.csv");
  await importStatement(page, csv, "?after=2026-01-01&before=2026-02-01");
  await expect(page.getByText(/18 trusted entries/)).toBeVisible();

  const retry = await page.request.post("/api/v1/imports", {
    multipart: { file: { name: "aed_january_2026.csv", mimeType: "text/csv", buffer: readFileSync(csv) } },
  });
  expect(retry.ok()).toBe(true);
  expect((await retry.json()).was_already_imported).toBe(true);
});

test("imports the scanned synthetic PDF through the OCR-capable local path", async ({ page, freshRecord }) => {
  await freshRecord();
  const imported = page.waitForResponse((response) => (
    response.request().method() === "POST"
    && new URL(response.url()).pathname === "/api/v1/imports"
  ));
  await page.getByLabel("Choose a CSV or PDF").setInputFiles(fixturePath("source", "aed_statement_image_only.pdf"));
  await page.getByRole("button", { name: "Import selected statement" }).click();
  const response = await imported;
  expect(response.ok()).toBe(true);
  expect((await response.json()).transaction_count).toBeGreaterThan(0);
  await expect(page.getByText(/unverified and not in your totals/)).toBeVisible();
});
