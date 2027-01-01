import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MonthOverview } from "./month-overview";

describe("MonthOverview", () => {
  it("answers the monthly question with detailed server-provided activity", () => {
    render(
      <MonthOverview
        lens={{
          lens: [{ currency: "AED", sent_minor: 1200, received_minor: 200, net_minor: -1000, transaction_count: 2 }],
          trend: [{ period_start: "2026-08-01", currency: "AED", sent_minor: 1200, received_minor: 200, net_minor: -1000, transaction_count: 2 }],
        }}
        monthly={{ months: [{ period_start: "2026-08-01", currency: "AED", sent_minor: 1200, received_minor: 200, net_minor: -1000, transaction_count: 2, categories: [{ label: "Groceries", currency: "AED", sent_minor: 1200, received_minor: 0, net_minor: -1200, transaction_count: 1 }] }] }}
        balances={{ points: [{ transaction_id: "balance-1", transaction_date: "2026-08-12", account: "Daily", currency: "AED", balance_minor: 92345 }] }}
        state={{ after: "2026-08-01", before: "2026-09-01" }}
        scope="2026-08-01 to 2026-09-01 · Direction: debit"
      />,
    );

    expect(screen.getByRole("heading", { name: "What happened this month?" })).toBeTruthy();
    expect(screen.getByText("Scope: 2026-08-01 to 2026-09-01 · Direction: debit")).toBeTruthy();
    expect(screen.getByRole("region", { name: "AED monthly activity" })).toBeTruthy();
    expect(screen.getByText("Groceries")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Compare these periods" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Verified balance" })).toBeTruthy();
  });

  it("shows a separate monthly breakdown for each server-provided period", () => {
    render(
      <MonthOverview
        lens={{
          lens: [{ currency: "AED", sent_minor: 1000001, received_minor: 0, net_minor: -1000001, transaction_count: 2 }],
          trend: [
            { period_start: "2026-07-01", currency: "AED", sent_minor: 1, received_minor: 0, net_minor: -1, transaction_count: 1 },
            { period_start: "2026-08-01", currency: "AED", sent_minor: 1000000, received_minor: 0, net_minor: -1000000, transaction_count: 1 },
          ],
        }}
        monthly={{ months: [
          { period_start: "2026-07-01", currency: "AED", sent_minor: 1, received_minor: 0, net_minor: -1, transaction_count: 1, categories: [] },
          { period_start: "2026-08-01", currency: "AED", sent_minor: 1000000, received_minor: 0, net_minor: -1000000, transaction_count: 1, categories: [] },
        ] }}
        balances={{ points: [] }}
        state={{ after: "2026-07-01", before: "2026-09-01" }}
        scope="2026-07-01 to 2026-09-01"
      />,
    );

    expect(screen.getByText("July 2026")).toBeTruthy();
    expect(screen.getByText("August 2026")).toBeTruthy();
  });
});
