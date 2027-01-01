import { expect, fixturePath, importStatement, resetDemo, test } from "./fixtures";

test("opens place activity without inheriting another tab's scope", async ({ page, freshRecord }) => {
  test.slow();
  await freshRecord();
  await resetDemo(page, "?after=2026-01-01&before=2026-04-01");
  await page.getByRole("link", { name: "People & places" }).click();
  await expect(page).toHaveURL(/view=people-places$/);
  const card = page.getByRole("article", { name: "MetroMart" });
  await expect(card).toContainText("transactions");
  await card.getByRole("button", { name: "Show activity" }).click();
  await expect(page).toHaveURL(/view=all-activity.*all-activity_merchant=MetroMart/);
  await expect(page.getByRole("heading", { name: "All activity" })).toBeVisible();
});

test("shows recurring evidence in the synthetic demo's monthly overview", async ({ page, freshRecord }) => {
  await freshRecord();
  await resetDemo(page, "");
  await expect(page.getByRole("heading", { name: "Recurring payments" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Streambox" })).toBeVisible();
});

test("shows possible duplicate evidence from the synthetic PKR statement", async ({ page, freshRecord }) => {
  await freshRecord();
  await importStatement(page, fixturePath("source", "pkr_statement_compact.pdf"));
  await page.goto("/?view=this-month&this-month_after=2024-09-01&this-month_before=2024-10-01");
  await expect(page).toHaveURL(/view=this-month.*this-month_after=2024-09-01.*this-month_before=2024-10-01/);
  await expect(page.getByRole("heading", { name: "Worth checking" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Possible duplicate" })).toBeVisible();
});
