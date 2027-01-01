import { readFileSync } from "node:fs";

import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FirstRun } from "./first-run";

describe("FirstRun", () => {
  const storage = new Map<string, string>();

  beforeEach(() => {
    storage.clear();
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => storage.set(key, value),
        removeItem: (key: string) => storage.delete(key),
      },
    });
  });

  afterEach(() => vi.unstubAllGlobals());

  it("explains that statements stay on this device", () => {
    render(<FirstRun />);

    expect(screen.getByText("Your statements stay on this device.")).toBeTruthy();
  });

  it("offers an import beside a clearly synthetic demo", () => {
    render(<FirstRun />);

    expect(screen.getByRole("button", { name: "Import a statement" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Explore the synthetic demo" })).toBeTruthy();
  });

  it("waits for the local record check before starting an import or demo", () => {
    render(<FirstRun ready={false} />);

    expect(screen.getByRole("button", { name: "Import a statement" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Explore the synthetic demo" })).toHaveProperty("disabled", true);
  });

  it("explains when a chosen file is unsupported", () => {
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["hello"], "notes.txt", { type: "text/plain" })] },
    });

    expect(screen.getByText("Choose a CSV or PDF statement.")).toBeTruthy();
  });

  it("shows detected synthetic CSV rows and warnings before importing", async () => {
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File([
        "transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type\nSYN-00001,2026-01-01,AED-SYNTH-001,AED,-1200,Synthetic lunch,debit\n",
      ], "statement.csv", { type: "text/csv" })] },
    });

    expect(await screen.findByRole("heading", { name: "Preview before import" })).toBeTruthy();
    expect(await screen.findByText("Synthetic lunch")).toBeTruthy();
    expect(screen.getByText("Source row 2")).toBeTruthy();
    expect(screen.getByText("Preview only. Import validates this file again and never corrects rows automatically.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import selected statement" })).toBeTruthy();
  });

  it("describes a partial import without guessing a completion percentage", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            document_id: "11111111-1111-1111-1111-111111111111",
            run_id: "22222222-2222-2222-2222-222222222222",
            transaction_count: 0,
            was_already_imported: false,
          }),
          { status: 201 },
        ),
      ),
    );
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["date,amount"], "statement.csv", { type: "text/csv" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));

    expect(await screen.findByText("The statement was read, but no transactions could be reconciled.")).toBeTruthy();
  });

  it("keeps import failures plain and actionable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 500 })));
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["date,amount"], "statement.csv", { type: "text/csv" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));

    expect(await screen.findByText("We could not import that statement. Try another supported file.")).toBeTruthy();
  });

  it("shows why a statement could not be read", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: "no_transaction_table", message: "We could not find a transaction table." } }), { status: 422 })));
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["letter"], "letter.pdf", { type: "application/pdf" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));

    expect(await screen.findByText("We could not find a transaction table.")).toBeTruthy();
  });

  it("asks for the currency when the statement does not name one", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "currency_not_found", message: "Choose it to continue." } }), { status: 422 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ document_id: "11111111-1111-1111-1111-111111111111", run_id: "22222222-2222-2222-2222-222222222222", transaction_count: 1, was_already_imported: false }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["date,amount"], "statement.csv", { type: "text/csv" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));
    fireEvent.change(await screen.findByLabelText("Statement currency"), { target: { value: "GBP" } });
    fireEvent.click(screen.getByRole("button", { name: "Use this currency" }));

    expect(await screen.findByText(/entry read from/)).toBeTruthy();
    expect((fetchMock.mock.calls[1][1].body as FormData).get("currency")).toBe("GBP");
  });

  it("offers every currency the importer accepts", async () => {
    const source = readFileSync("../api/spend_memory/ingestion/values.py", "utf8");
    const definitions = source.slice(source.indexOf("_ZERO_DECIMAL ="), source.indexOf("CURRENCIES ="));
    const accepted = [...definitions.matchAll(/"([A-Z]{3})"/g)].map((match) => match[1]).sort();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: "currency_not_found", message: "Choose it to continue." } }), { status: 422 })));
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["date,amount"], "statement.csv", { type: "text/csv" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));

    const choices = within(await screen.findByLabelText("Statement currency")).getAllByRole("option").slice(1);
    expect(accepted.length).toBeGreaterThan(25);
    expect(choices.map((choice) => choice.textContent)).toEqual(accepted);
  });

  it("asks for a locked PDF password and clears it after the local import", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "password_required", message: "This PDF is password-protected. Enter its password to continue." } }), { status: 422 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "invalid_password", message: "That PDF password is incorrect." } }), { status: 422 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ document_id: "11111111-1111-1111-1111-111111111111", run_id: "22222222-2222-2222-2222-222222222222", transaction_count: 1, was_already_imported: false }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<FirstRun />);

    fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), {
      target: { files: [new File(["locked"], "statement.pdf", { type: "application/pdf" })] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Import selected statement" }));

    const password = await screen.findByLabelText("Statement password");
    expect(screen.getByText("This PDF is password-protected. Enter its password to continue.")).toBeTruthy();
    fireEvent.change(password, { target: { value: "temporary-secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock and import" }));

    expect(await screen.findByText("That PDF password is incorrect. Try again.")).toBeTruthy();
    expect((screen.getByLabelText("Statement password") as HTMLInputElement).value).toBe("");
    fireEvent.change(screen.getByLabelText("Statement password"), { target: { value: "correct-secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock and import" }));

    expect(await screen.findByText(/entry read from/)).toBeTruthy();
    expect(screen.queryByLabelText("Statement password")).toBeNull();
    expect((fetchMock.mock.calls[1][1].body as FormData).get("password")).toBe("temporary-secret");
  });

  it("requires demo data to be cleared before a personal import", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "reset" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "deleted" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<FirstRun />);

    fireEvent.click(screen.getByRole("button", { name: "Explore the synthetic demo" }));

    expect(await screen.findByRole("button", { name: "Clear demo data" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Import a statement" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear demo data" }));

    expect(await screen.findByRole("button", { name: "Import a statement" })).toBeTruthy();
    expect(storage.get("spend-memory-demo-workspace")).toBeUndefined();
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/demo",
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("explains a blocked demo reset without using import failure copy", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "non_demo_imports_present",
              message: "Demo reset is unavailable while local imports are present.",
            },
          }),
          { status: 409 },
        ),
      ),
    );
    render(<FirstRun />);

    fireEvent.click(screen.getByRole("button", { name: "Explore the synthetic demo" }));

    expect(await screen.findByText("The demo cannot replace your imported records.")).toBeTruthy();
    expect(screen.queryByText("We could not import that statement. Try another supported file.")).toBeNull();
  });

  it("keeps personal import unavailable when clearing demo data fails", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "reset" }), { status: 200 }))
      .mockResolvedValueOnce(new Response("", { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<FirstRun />);

    fireEvent.click(screen.getByRole("button", { name: "Explore the synthetic demo" }));
    expect(await screen.findByRole("button", { name: "Clear demo data" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear demo data" }));

    expect(await screen.findByText("We could not clear demo data. Your personal data was not changed.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Clear demo data" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Import a statement" })).toBeNull();
    expect(storage.get("spend-memory-demo-workspace")).toBe("true");
  });

  it("restores the demo safety gate after a reload", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: "reset" }), { status: 200 })));
    const firstRender = render(<FirstRun />);

    fireEvent.click(screen.getByRole("button", { name: "Explore the synthetic demo" }));
    expect(await screen.findByRole("button", { name: "Clear demo data" })).toBeTruthy();
    expect(storage.get("spend-memory-demo-workspace")).toBe("true");
    firstRender.unmount();

    render(<FirstRun />);

    expect(screen.getByRole("button", { name: "Clear demo data" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Import a statement" })).toBeNull();
  });

  it("keeps real statements when the demo marker is stale", async () => {
    storage.set("spend-memory-demo-workspace", "true");
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: "non_demo_imports_present", message: "Real statements are present." } }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    const onReady = vi.fn();
    render(<FirstRun onReady={onReady} />);

    fireEvent.click(screen.getByRole("button", { name: "Clear demo data" }));

    expect(await screen.findByText("This record holds your own statements, so nothing was deleted.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import a statement" })).toBeTruthy();
    expect(storage.has("spend-memory-demo-workspace")).toBe(false);
    expect(onReady).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/v1/demo"]);
  });

  it("does not import the previous file after an unsupported one is chosen", async () => {
    render(<FirstRun />);
    const input = screen.getByLabelText("Choose a CSV or PDF");
    fireEvent.change(input, { target: { files: [new File(["date,amount"], "statement.csv", { type: "text/csv" })] } });
    await screen.findByRole("button", { name: "Import selected statement" });

    fireEvent.change(input, { target: { files: [new File(["hello"], "notes.txt", { type: "text/plain" })] } });

    expect(screen.getByText("Choose a CSV or PDF statement.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Import selected statement" })).toBeNull();
  });
});
