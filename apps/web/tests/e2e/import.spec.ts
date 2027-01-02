import { expect, fixturePath, importStatement, resetDemo, test } from "./fixtures";
import { execFileSync } from "node:child_process";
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
  await page.goto("/?view=all-activity");
  await expect(page.getByText("Unchecked", { exact: true }).first()).toBeVisible();
});

const march = [
  "Account Number,Date,Description,Debit,Credit,Balance",
  "DAILY-002,2026-03-02,SALARY,,5000.00,5000.00",
  "DAILY-002,2026-03-05,CORNER CAFE,42.50,,4957.50",
  "DAILY-002,2026-03-09,CITY BUS,18.00,,4939.50",
].join("\n");

test("imports a second statement from an open record and shows its month", async ({ page, freshRecord }) => {
  await freshRecord();
  await importStatement(page, fixturePath("source", "aed_january_2026.csv"), "?after=2026-01-01&before=2026-02-01");
  await expect(page.getByText(/18 trusted entries/)).toBeVisible();

  await page.getByRole("link", { name: "Import", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Import a statement" })).toBeVisible();
  await page.getByLabel("Choose a CSV or PDF").setInputFiles({ name: "march.csv", mimeType: "text/csv", buffer: Buffer.from(`${march}\n`) });
  await page.getByRole("button", { name: "Import selected statement" }).click();
  await page.getByLabel("Statement currency").selectOption("AED");
  await page.getByRole("button", { name: "Use this currency" }).click();
  await expect(page.getByText("3 entries read from march.csv. Your record is ready to review.")).toBeVisible();

  await page.getByRole("link", { name: "This month" }).click();
  await expect(page).toHaveURL(/this-month_after=2026-03-01/);
  await expect(page.getByRole("row", { name: /Corner Cafe/ })).toBeVisible();
  await page.getByRole("link", { name: "All activity" }).click();
  await expect(page.getByText(/21 trusted entries/)).toBeVisible();
});

test("recovers from a bad file and a locked PDF on a second import", async ({ page, freshRecord }) => {
  await freshRecord();
  await importStatement(page, fixturePath("source", "aed_january_2026.csv"), "?after=2026-01-01&before=2026-02-01");
  await page.goto("/?view=import");

  const file = page.getByLabel("Choose a CSV or PDF");
  await expect(page.getByRole("button", { name: "Import a statement" })).toBeEnabled();
  await file.setInputFiles({ name: "letter.csv", mimeType: "text/csv", buffer: Buffer.from("Dear customer\nThank you\n") });
  const refused = page.waitForResponse((response) => response.request().method() === "POST");
  await page.getByRole("button", { name: "Import selected statement" }).click();
  const reason = (await (await refused).json()).error.message;
  await expect(page.getByText(reason)).toBeVisible();

  const locked = execFileSync("uv", ["run", "python", "-c", "import fitz, sys; sys.stdout.buffer.write(fitz.open(sys.argv[1]).tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='open-me'))", fixturePath("source", "aed_statement_tabular.pdf")]);
  await file.setInputFiles({ name: "locked.pdf", mimeType: "application/pdf", buffer: locked });
  await page.getByRole("button", { name: "Import selected statement" }).click();
  await page.getByLabel("Statement password").fill("wrong");
  await page.getByRole("button", { name: "Unlock and import" }).click();
  await expect(page.getByText("That PDF password is incorrect. Try again.")).toBeVisible();
  await page.getByLabel("Statement password").fill("open-me");
  await page.getByRole("button", { name: "Unlock and import" }).click();
  await expect(page.getByText(/entr(y|ies) read from locked\.pdf/)).toBeVisible();
});

test("asks to clear the demo before importing from an open record", async ({ page, freshRecord }) => {
  await freshRecord();
  await resetDemo(page);
  await page.getByRole("link", { name: "Import", exact: true }).click();
  await expect(page.getByLabel("Choose a CSV or PDF")).toHaveCount(0);
  await page.setViewportSize({ width: 320, height: 640 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);

  await page.getByRole("button", { name: "Clear demo data" }).click();
  await expect(page.getByText("Synthetic demo", { exact: true })).toHaveCount(0);
  await page.getByLabel("Choose a CSV or PDF").setInputFiles(fixturePath("source", "aed_january_2026.csv"));
  await page.getByRole("button", { name: "Import selected statement" }).click();
  await expect(page.getByText(/18 entries read from aed_january_2026\.csv/)).toBeVisible();
  await page.getByRole("link", { name: "All activity" }).click();
  await expect(page.getByText(/18 trusted entries/)).toBeVisible();
});

test("a stale demo marker never deletes a real statement", async ({ page, freshRecord }) => {
  await freshRecord();
  await importStatement(page, fixturePath("source", "aed_january_2026.csv"), "?after=2026-01-01&before=2026-02-01");
  await page.addInitScript(() => window.localStorage.setItem("spend-memory-demo-workspace", "true"));
  await page.goto("/?view=all-activity&after=garbage");

  await page.getByRole("button", { name: "Clear demo data" }).click();
  await expect(page.getByText("This record holds your own statements, so nothing was deleted.")).toBeVisible();
  await page.goto("/?view=all-activity");
  await expect(page.getByText(/18 trusted entries/)).toBeVisible();
});
