import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BalanceOverview } from "./balance-overview";

describe("BalanceOverview", () => {
  it("shows the latest verified balance separately from spending flow", () => {
    render(<BalanceOverview points={[
      { transaction_id: "one", transaction_date: "2026-04-01", account: "Daily", currency: "AED", balance_minor: 12500000 },
      { transaction_id: "two", transaction_date: "2026-04-12", account: "Daily", currency: "AED", balance_minor: 12811055 },
    ]} />);

    expect(screen.getByRole("heading", { name: "Verified balance" })).toBeTruthy();
    expect(screen.getByText("Latest verified balance")).toBeTruthy();
    expect(screen.getAllByText(/128,110\.55/)).toHaveLength(2);
    expect(screen.getByText("2 verified balance points")).toBeTruthy();
  });

  it("explains when the selected scope has no verified running balance", () => {
    render(<BalanceOverview points={[]} />);

    expect(screen.getByText("No verified running balance is available for this scope.")).toBeTruthy();
  });
});
