import { expect, test } from "./fixtures";

const statement = [
  "transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type",
  "SYN-00001,2026-01-05,DAILY-001,AED,-4250,CORNER CAFE,debit",
  "SYN-00002,2026-01-06,DAILY-001,AED,-1800,CITY BUS,debit",
].join("\n");

test("shows unverified entries and adds them to totals only after acceptance", async ({ page, freshRecord }) => {
  await freshRecord();
  await page.goto("/?view=all-activity");
  await page.getByLabel("Choose a CSV or PDF").setInputFiles({ name: "no-balances.csv", mimeType: "text/csv", buffer: Buffer.from(`${statement}\n`) });
  await page.getByRole("button", { name: "Import selected statement" }).click();

  await expect(page.getByText("2 entries are unverified and not in your totals.")).toBeVisible();
  await expect(page.getByText("0 trusted entries")).toBeVisible();
  await page.getByRole("link", { name: "Review them" }).click();

  const entry = page.getByRole("row").filter({ hasText: "CORNER CAFE" });
  await expect(entry).toContainText("Unverified");
  await expect(entry).toContainText("no running balance");
  await page.getByRole("button", { name: "Accept CORNER CAFE" }).click();
  await expect(page.getByText("1 entry accepted and added to your totals.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Needs review (1)" })).toBeVisible();

  await page.getByRole("link", { name: "All activity" }).click();
  await expect(page.getByText("1 trusted entry")).toBeVisible();
  await expect(page.getByText("Accepted by you")).toBeVisible();

  await page.goto("/?view=needs-review");
  await page.getByRole("button", { name: "Dismiss 1 entry from no-balances.csv" }).click();
  await expect(page.getByText("Nothing needs review.")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Move 2 entries from no-balances.csv back to review" }).click();
  await expect(page.getByRole("link", { name: "Needs review (2)" })).toBeVisible();
});
