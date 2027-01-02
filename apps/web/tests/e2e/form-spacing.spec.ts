import type { Locator } from "@playwright/test";
import { execFileSync } from "node:child_process";

import { expect, fixturePath, resetDemo, test } from "./fixtures";

async function box(locator: Locator) {
  const bounds = await locator.boundingBox();
  if (!bounds) throw new Error("The element has no layout box");
  return { ...bounds, right: bounds.x + bounds.width, bottom: bounds.y + bounds.height };
}

test("keeps the locked PDF form spaced and the two start cards level", async ({ page, freshRecord }) => {
  await freshRecord();
  const importButton = page.getByRole("button", { name: "Import a statement" });
  const demoButton = page.getByRole("button", { name: "Explore the synthetic demo" });
  for (const width of [1280, 768]) {
    await page.setViewportSize({ width, height: 900 });
    expect(Math.abs((await box(importButton)).y - (await box(demoButton)).y)).toBeLessThanOrEqual(1);
  }

  const locked = execFileSync("uv", ["run", "python", "-c", "import fitz, sys; sys.stdout.buffer.write(fitz.open(sys.argv[1]).tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='open-me'))", fixturePath("source", "aed_statement_tabular.pdf")]);
  await page.getByLabel("Choose a CSV or PDF").setInputFiles({ name: "locked.pdf", mimeType: "application/pdf", buffer: locked });
  const preview = page.getByRole("region", { name: "Preview before import" });
  const importSelected = page.getByRole("button", { name: "Import selected statement" });
  expect((await box(importSelected)).y - (await box(preview)).bottom).toBeGreaterThanOrEqual(12);
  await importSelected.click();

  const password = page.getByLabel("Statement password");
  await expect(password).toBeVisible();
  const label = page.getByText("Statement password", { exact: true });
  const unlock = page.getByRole("button", { name: "Unlock and import" });
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect((await box(label)).y - (await box(preview)).bottom).toBeGreaterThanOrEqual(12);
    expect((await box(unlock)).y - (await box(password)).bottom).toBeGreaterThanOrEqual(8);
  }
});

test("keeps the comparison fields apart", async ({ page, freshRecord }) => {
  await freshRecord();
  await resetDemo(page);
  await page.goto("/?view=compare&compare_after=2026-06-01&compare_before=2026-07-01");
  await expect(page.getByText("Exact contribution evidence")).toBeVisible();
  for (const width of [1280, 768, 320]) {
    await page.setViewportSize({ width, height: 900 });
    const currency = await box(page.getByRole("combobox", { name: "Currency" }));
    const month = await box(page.getByLabel("Later complete month"));
    expect(month.x - currency.right).toBeGreaterThanOrEqual(8);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  }
});

test("keeps long review entries inside the page with room for the focus ring", async ({ page, freshRecord }) => {
  await freshRecord();
  const statement = [
    "Account Number,Date,Description,Debit,Credit,Balance,Currency",
    "DAILY-001,2026-01-03,SALARY,,5000.00,5000.00,AED",
    "DAILY-001,2026-01-04,RENT,1000.00,,4000.00,AED",
    "DAILY-001,2026-01-05,ONLINE PAYMENT TO NORTHERN ELECTRIC COMPANY CONSUMER NUMBER 0400012345678,42.50,,3900.00,AED",
    "DAILY-001,2026-01-06,CITY BUS,18.00,,3800.00,AED",
  ].join("\n");
  await page.getByLabel("Choose a CSV or PDF").setInputFiles({ name: "Premier_Current_Account_Statement_2026-06.csv", mimeType: "text/csv", buffer: Buffer.from(`${statement}\n`) });
  await page.getByRole("button", { name: "Import selected statement" }).click();
  await page.getByRole("link", { name: "Review them" }).click();
  const dismiss = page.getByRole("button", { name: /^Dismiss ONLINE PAYMENT/ });
  await expect(dismiss).toBeVisible();

  for (const width of [1280, 768, 681, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth), `${width}px page width`).toBe(width);
  }
  await page.setViewportSize({ width: 768, height: 900 });
  const scrollArea = await box(page.locator(".ledger-scroll").first());
  expect(scrollArea.right - (await box(dismiss)).right).toBeGreaterThanOrEqual(6);
});
