import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { HeldRecord, HeldStatement, HeldTransaction } from "../lib/api";
import { VerificationView } from "./verification-view";

const statement: HeldStatement = {
  import_run_id: "run-1", document: "january.pdf", transaction_count: 2, acceptable_count: 1,
  reasons: [{ reason: "balance_mismatch", transaction_count: 1 }, { reason: "invalid_amount", transaction_count: 1 }],
};

const held: HeldTransaction = {
  transaction_id: "tx-1", import_run_id: "run-1", document: "january.pdf", source_ordinal: 3, source_page: 1, source_row: 3, source_text: "03 Jan Coffee", date_text: "03-Jan-2026", description: "COFFEE", amount_text: "99.99", currency_text: "AED", balance_text: "965.00", transaction_date: "2026-01-03", account: "Daily", currency: "AED", amount_minor: 9999, direction: "debit", reason: "balance_mismatch", can_accept: true, expected_balance_minor: 87501, printed_balance_minor: 96500,
};

const unreadable: HeldTransaction = {
  ...held, transaction_id: "tx-2", description: "SMUDGED", amount_text: "1?.00", amount_minor: null, direction: null, reason: "invalid_amount", can_accept: false, expected_balance_minor: null, printed_balance_minor: null,
};

const record = (patch: Partial<HeldRecord> = {}): HeldRecord => ({ hasImports: true, statements: [statement], reviewed: [], ...patch });

function stubApi() {
  const reviews: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string, init?: { method?: string; body?: string }) => {
    if (init?.method === "POST") {
      reviews.push(JSON.parse(init.body ?? "{}"));
      return Promise.resolve(new Response(JSON.stringify({ transaction_ids: ["tx-1"] }), { status: 200 }));
    }
    return Promise.resolve(new Response(JSON.stringify({ items: [held, unreadable], total: 2, limit: 50, offset: 0 }), { status: 200 }));
  }));
  return reviews;
}

describe("VerificationView", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("marks each held entry as unverified and says why", async () => {
    stubApi();
    render(<VerificationView held={record()} onReviewed={vi.fn()} />);

    const row = (await screen.findByText("COFFEE")).closest("tr")!;
    expect(within(row).getByText("Unverified")).toBeTruthy();
    expect(within(row).getByText(/does not match the printed balance/)).toBeTruthy();
    expect(within(row).getByText(/875\.01/)).toBeTruthy();
    expect(within(row).getByText(/965\.00/)).toBeTruthy();
  });

  it("offers only dismissal for an entry that could not be read", async () => {
    stubApi();
    render(<VerificationView held={record()} onReviewed={vi.fn()} />);

    const row = (await screen.findByText("SMUDGED")).closest("tr")!;
    expect(within(row).getByText("1?.00")).toBeTruthy();
    expect(within(row).queryByRole("button", { name: /Accept/ })).toBeNull();
    expect(within(row).getByRole("button", { name: "Dismiss SMUDGED" })).toBeTruthy();
  });

  it("accepts one entry, reports it, and can undo", async () => {
    const reviews = stubApi();
    const onReviewed = vi.fn();
    render(<VerificationView held={record()} onReviewed={onReviewed} />);

    fireEvent.click(await screen.findByRole("button", { name: "Accept COFFEE" }));
    expect(await screen.findByText("1 entry accepted and added to your totals.")).toBeTruthy();
    expect(reviews).toEqual([{ decision: "accepted", transaction_ids: ["tx-1"] }]);

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(reviews).toHaveLength(2));
    expect(reviews[1]).toEqual({ decision: "pending", transaction_ids: ["tx-1"] });
    await waitFor(() => expect(onReviewed).toHaveBeenCalledTimes(2));
  });

  it("accepts every readable entry in a statement at once", async () => {
    const reviews = stubApi();
    render(<VerificationView held={record()} onReviewed={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Accept 1 readable entry from january.pdf" }));
    await waitFor(() => expect(reviews).toEqual([{ decision: "accepted", import_run_id: "run-1" }]));
  });

  it("keeps the entry and explains when a review cannot be saved", async () => {
    stubApi();
    render(<VerificationView held={record()} onReviewed={vi.fn()} />);
    const accept = await screen.findByRole("button", { name: "Accept COFFEE" });
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{}", { status: 500 }))));

    fireEvent.click(accept);

    expect((await screen.findByRole("status")).textContent).toContain("could not be saved");
    expect(screen.getByText("COFFEE")).toBeTruthy();
  });

  it("says so when nothing is waiting", () => {
    render(<VerificationView held={record({ statements: [] })} onReviewed={vi.fn()} />);
    expect(screen.getByText("Nothing needs review.")).toBeTruthy();
  });

  it("treats a saved review as saved when the refresh after it fails", async () => {
    stubApi();
    const onReviewed = vi.fn();
    render(<VerificationView held={record()} onReviewed={onReviewed} />);
    const accept = await screen.findByRole("button", { name: "Accept COFFEE" });
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ error: { code: "local_refresh_failed", message: "Saved." } }), { status: 503 }))));

    fireEvent.click(accept);

    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("was saved"));
    expect(onReviewed).toHaveBeenCalledTimes(1);
  });

  it("does not claim that nothing needs review when the list failed to load", () => {
    render(<VerificationView held={null} onReviewed={vi.fn()} />);
    expect(screen.getByText("Entries waiting for review could not be loaded.")).toBeTruthy();
    expect(screen.queryByText("Nothing needs review.")).toBeNull();
  });

  it("lists earlier decisions and moves them back to review", async () => {
    const reviews: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn((_url: string, init?: { method?: string; body?: string }) => {
      if (init?.method === "POST") {
        reviews.push(JSON.parse(init.body ?? "{}"));
        return Promise.resolve(new Response(JSON.stringify({ transaction_ids: ["tx-1"] }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ items: [{ ...held, decision: "dismissed" }], total: 1, limit: 50, offset: 0 }), { status: 200 }));
    }));
    render(<VerificationView held={record({ statements: [], reviewed: [{ import_run_id: "run-1", document: "january.pdf", accepted_count: 0, dismissed_count: 1 }] })} onReviewed={vi.fn()} />);

    expect(await screen.findByText("Dismissed. It stays out of your totals.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Move COFFEE back to review" }));
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("1 entry moved back to review. Entries that a printed balance confirms count in your totals."));
    fireEvent.click(screen.getByRole("button", { name: "Move 1 entry from january.pdf back to review" }));
    await waitFor(() => expect(reviews).toEqual([{ decision: "pending", transaction_ids: ["tx-1"] }, { decision: "pending", import_run_id: "run-1" }]));
  });
});
