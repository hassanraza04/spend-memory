import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClient } from "./api";

describe("ApiClient", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends a chosen statement only to the local versioned import route", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          document_id: "11111111-1111-1111-1111-111111111111",
          run_id: "22222222-2222-2222-2222-222222222222",
          transaction_count: 2,
          was_already_imported: false,
        }),
        { status: 201 },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new ApiClient().importStatement(new File(["date,amount"], "statement.csv", { type: "text/csv" }));

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/imports",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("sends a supplied statement password in the local form body only", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      document_id: "11111111-1111-1111-1111-111111111111", run_id: "22222222-2222-2222-2222-222222222222", transaction_count: 2, was_already_imported: false,
    }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    await new ApiClient().importStatement(new File(["locked"], "statement.pdf", { type: "application/pdf" }), "temporary-secret");

    const body = fetchMock.mock.calls[0][1].body as FormData;
    expect(body.get("password")).toBe("temporary-secret");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/imports");
  });

  it("uses the exact local-data confirmation when clearing demo records", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: "deleted" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await new ApiClient().deleteLocalData();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/local-data",
      expect.objectContaining({ method: "DELETE", body: JSON.stringify({ confirmation: "DELETE LOCAL DATA" }) }),
    );
  });

  it("gets workspace context from the local versioned route", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      firstTransactionDate: "2026-01-01",
      lastTransactionDate: "2026-04-30",
      latestMonthStart: "2026-04-01",
      latestMonthEnd: "2026-05-01",
      accounts: [{ account: "Everyday account", currencies: ["AED"] }],
    }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(new ApiClient().getWorkspaceContext()).resolves.toEqual({
      firstTransactionDate: "2026-01-01",
      lastTransactionDate: "2026-04-30",
      latestMonthStart: "2026-04-01",
      latestMonthEnd: "2026-05-01",
      accounts: [{ account: "Everyday account", currencies: ["AED"] }],
    });

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/workspace-context", { cache: "no-store" });
  });

  it("gets verified balance points with the active account and currency scope", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ points: [{ transaction_id: "11111111-1111-1111-1111-111111111111", transaction_date: "2026-04-12", account: "Daily", currency: "AED", balance_minor: 12811055 }] }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(new ApiClient().getBalances({ after: "2026-04-01", before: "2026-05-01", account: "Daily", currency: "AED" })).resolves.toEqual({ points: [{ transaction_id: "11111111-1111-1111-1111-111111111111", transaction_date: "2026-04-12", account: "Daily", currency: "AED", balance_minor: 12811055 }] });

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/balances?after=2026-04-01&before=2026-05-01&account=Daily&currency=AED", { cache: "no-store" });
  });

  it("lists typed people and places with the shared query scope", async () => {
    const grouped = {
      items: [{
        key: "merchant:11111111-1111-1111-1111-111111111111",
        label: "MetroMart",
        kind: "place",
        status: "confirmed",
        transactionCount: 3,
        lastActivityDate: "2026-04-12",
        flows: [{ currency: "AED", sent_minor: 1200, received_minor: 0, net_minor: -1200, transaction_count: 3 }],
        recentTransactionIds: ["22222222-2222-2222-2222-222222222222"],
      }],
      limit: 50,
      offset: 0,
      total: 1,
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(grouped), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await new ApiClient().listPeoplePlaces({
      after: "2026-04-01",
      before: "2026-05-01",
      account: "Everyday",
      currency: "AED",
      direction: "debit",
      query: "metro",
    });

    expect(result).toEqual(grouped);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/people-places?after=2026-04-01&before=2026-05-01&account=Everyday&currency=AED&direction=debit&query=metro",
      { cache: "no-store" },
    );
  });

  it("creates and applies a category only to explicit transaction ids", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ category_id: "11111111-1111-1111-1111-111111111111", label: "Food" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "saved" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const client = new ApiClient();
    await client.createCategory("Food");
    await client.setTransactionCategory("22222222-2222-2222-2222-222222222222", "11111111-1111-1111-1111-111111111111");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/v1/categories", expect.objectContaining({ method: "POST", body: JSON.stringify({ label: "Food" }) }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/v1/transactions/22222222-2222-2222-2222-222222222222", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ category_id: "11111111-1111-1111-1111-111111111111" }) }));
  });
});
