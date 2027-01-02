import { expect, test } from "./fixtures";

async function importCsv(page: import("@playwright/test").Page, name: string, lines: string[]) {
  await page.goto("/?view=all-activity");
  await page.getByLabel("Choose a CSV or PDF").setInputFiles({ name, mimeType: "text/csv", buffer: Buffer.from(`${lines.join("\n")}\n`) });
  await page.getByRole("button", { name: "Import selected statement" }).click();
}

test("counts entries without a balance and marks them as unchecked", async ({ page, freshRecord }) => {
  await freshRecord();
  await importCsv(page, "no-balances.csv", [
    "transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type",
    "SYN-00001,2026-01-05,DAILY-001,AED,-4250,CORNER CAFE,debit",
    "SYN-00002,2026-01-06,DAILY-001,AED,-1800,CITY BUS,debit",
  ]);

  await expect(page.getByText("2 trusted entries")).toBeVisible();
  await expect(page.getByText("Unchecked", { exact: true })).toHaveCount(2);
  await expect(page.getByRole("link", { name: /Needs review/ })).toHaveCount(0);
});

test("shows unverified entries and adds them to totals only after acceptance", async ({ page, freshRecord }) => {
  await freshRecord();
  await importCsv(page, "wrong-balances.csv", [
    "Account Number,Date,Description,Debit,Credit,Balance,Currency",
    "DAILY-001,2026-01-03,SALARY,,5000.00,5000.00,AED",
    "DAILY-001,2026-01-04,RENT,1000.00,,4000.00,AED",
    "DAILY-001,2026-01-05,CORNER CAFE,42.50,,3900.00,AED",
    "DAILY-001,2026-01-06,CITY BUS,18.00,,3800.00,AED",
  ]);

  await expect(page.getByText("2 entries are unverified and not in your totals.")).toBeVisible();
  await expect(page.getByText("2 trusted entries")).toBeVisible();
  await page.getByRole("link", { name: "Review them" }).click();

  const entry = page.getByRole("row").filter({ hasText: "CORNER CAFE" });
  await expect(entry).toContainText("Unverified");
  await expect(entry).toContainText("does not match the printed balance");
  await page.getByRole("button", { name: "Accept CORNER CAFE" }).click();
  await expect(page.getByText("1 entry accepted and added to your totals.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Needs review (1)" })).toBeVisible();

  await page.getByRole("link", { name: "All activity" }).click();
  await expect(page.getByText("3 trusted entries")).toBeVisible();
  await expect(page.getByText("Accepted by you")).toBeVisible();

  await page.goto("/?view=needs-review");
  await page.getByRole("button", { name: "Dismiss 1 entry from wrong-balances.csv" }).click();
  await expect(page.getByText("Nothing needs review.")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Move 2 entries from wrong-balances.csv back to review" }).click();
  await expect(page.getByRole("link", { name: "Needs review (2)" })).toBeVisible();
});
