import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DataView } from "./data-view";

describe("DataView", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("links the active scope to a safe CSV export", () => {
    render(<DataView scope={{ account: "Daily", currency: "AED" }} />);
    expect(screen.getByRole("link", { name: "Export current CSV" }).getAttribute("href")).toContain("account=Daily");
  });

  it("keeps export and excluded search in separately labelled groups", () => {
    render(<DataView scope={{ account: "Daily" }} />);

    expect(screen.getByRole("region", { name: "Export activity" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Excluded activity" })).toBeTruthy();
  });

  it("requires the exact typed confirmation and closes with Escape", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(new Response(JSON.stringify({ status: "deleted" }), { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);
    render(<DataView scope={{}} />);

    fireEvent.click(screen.getByRole("button", { name: "Delete local data" }));
    expect(screen.getByRole("dialog", { name: "Delete local data" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Delete local data" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Delete local data" }));
    fireEvent.change(screen.getByLabelText("Type DELETE LOCAL DATA"), { target: { value: "DELETE LOCAL DATA" } });
    fireEvent.click(screen.getByRole("button", { name: "Permanently delete local data" }));

    expect(await screen.findByText("Local data deleted.")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/local-data", expect.objectContaining({ method: "DELETE" }));
  });

  it("keeps the local API error in the delete result", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ error: { code: "unsafe_local_data_path", message: "Local data could not be deleted safely." } }), { status: 409 }))));
    render(<DataView scope={{}} />);

    fireEvent.click(screen.getByRole("button", { name: "Delete local data" }));
    fireEvent.change(screen.getByLabelText("Type DELETE LOCAL DATA"), { target: { value: "DELETE LOCAL DATA" } });
    fireEvent.click(screen.getByRole("button", { name: "Permanently delete local data" }));

    expect(await screen.findByText("Local data was not deleted. Local data could not be deleted safely.")).toBeTruthy();
  });

  it("shows excluded activity separately and restores a chosen entry", async () => {
    const excluded = {
      transaction_id: "entry-1", transaction_date: "2026-06-27", account: "Daily",
      description: "Personal transfer", currency: "AED", amount_minor: 1200,
      direction: "debit", merchant: null, category: "Transfers", counterparty: null,
      state: "confirmed", source: { document: "june.csv", ordinal: 1, page: null, row: 2, text: "Personal transfer", extraction_confidence: 1 },
    };
    const fetchMock = vi.fn((url: string, init?: { method?: string }) => Promise.resolve(new Response(JSON.stringify(
      init?.method === "PATCH" ? { status: "saved" } : { items: [excluded], total: 1, limit: 100, offset: 0 },
    ), { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);
    render(<DataView scope={{}} />);

    expect(await screen.findByText("Personal transfer")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Restore Personal transfer" }));

    expect(await screen.findByText("Personal transfer restored to insights.")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/transactions/entry-1/insight-state",
      expect.objectContaining({ method: "PATCH" }),
    );
  });
});
