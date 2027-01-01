import { describe, expect, it } from "vitest";

import { formatMoney } from "./format";

describe("formatMoney", () => {
  it("formats an API integer amount for display", () => {
    expect(formatMoney(12345, "USD")).toContain("123.45");
  });

  it("keeps two decimal places for PKR minor units", () => {
    expect(formatMoney(12811055, "PKR")).toContain("128,110.55");
    expect(formatMoney(15000, "PKR")).toContain("150.00");
  });
});
