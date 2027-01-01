import { expect, resetDemo, test } from "./fixtures";

test("explores the synthetic demo with source evidence and an individual category", async ({ page, freshRecord }) => {
  await freshRecord();
  await resetDemo(page, "");
  await expect(page).toHaveURL(/view=this-month.*this-month_after=.*this-month_before=/);
  await expect(page.getByRole("row").nth(1)).toBeVisible();

  await page.getByRole("link", { name: "All activity" }).click();

  await page.getByLabel("Search activity").fill("METRO MART MARKET");
  const searched = page.waitForResponse((response) => new URL(response.url()).pathname.endsWith("/search"));
  await page.getByRole("button", { name: "Apply filters" }).click();
  expect((await searched).ok()).toBe(true);
  await expect(page.getByRole("region", { name: "Result summary" })).toBeVisible();
  const rows = page.getByRole("row", { name: /MetroMart/ });
  await expect(rows.first()).toBeVisible();
  await expect(rows.first()).not.toContainText("METRO MART MARKET");
  const sourcePanel = page.getByRole("complementary", { name: "Source evidence" });
  const statementText = sourcePanel.getByText("Statement text", { exact: true }).locator("..");
  await rows.first().click();
  await expect(statementText).toHaveText(/Statement text\s*METRO MART MARKET/);
  await page.getByRole("button", { name: "Close source evidence" }).click();

  await page.getByLabel("Group MetroMart").first().check();
  await expect(page.getByRole("region", { name: "Selected activity actions" })).toContainText("1 entry selected");
  await page.getByLabel("New category name").fill("Weekend groceries");
  await page.getByRole("button", { name: "Create and apply category" }).click();
  await expect(page.getByRole("status")).toHaveText("Weekend groceries applied to the selected entries.");
});

test("shows the complete API-derived result summary after searching demo activity", async ({ page, freshRecord }) => {
  await freshRecord();
  await resetDemo(page);

  await page.getByLabel("Search activity").fill("Fuel");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByRole("row", { name: /Orbit Fuel/ })).toBeVisible();

  const summary = page.getByRole("region", { name: "Result summary" });
  await expect(summary).toBeVisible();
  await expect(summary).toContainText(/all matching entries/i);
  await expect(summary).toContainText("AED");
});

test("keeps the personal record readable at each supported viewport", async ({ page, freshRecord }, testInfo) => {
  expect(testInfo.snapshotPath("wide-desktop.png", { kind: "screenshot" })).toMatch(new RegExp(`wide-desktop-${process.platform}\\.png$`));
  await freshRecord();
  await resetDemo(page);
  await expect(page.getByText("Synthetic demo")).toBeVisible();
  await page.locator(".demo-label").evaluate((element) => element.remove());

  for (const [name, width, height] of [["wide-desktop", 1600, 1000], ["laptop", 1280, 800], ["tablet", 768, 1024], ["mobile", 390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect(page).toHaveScreenshot(`${name}.png`);
  }
});
