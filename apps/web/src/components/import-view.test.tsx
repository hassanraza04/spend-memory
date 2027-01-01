import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ImportView } from "./import-view";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const imported = (fields = {}) => json({ document_id: "document-1", run_id: "run-1", transaction_count: 2, was_already_imported: false, ...fields }, 201);

function stubApi({ isDemo = () => false, importResult = () => Promise.resolve(imported()) }: { isDemo?: () => boolean; importResult?: () => Promise<Response> } = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string | URL, init?: { method?: string }) => {
    calls.push(`${init?.method ?? "GET"} ${String(url)}`);
    if (String(url).endsWith("/workspace-context")) return Promise.resolve(json({ accounts: [], isDemo: isDemo() }));
    if (init?.method === "DELETE") return Promise.resolve(json({ status: "deleted" }));
    return importResult();
  }));
  return calls;
}

async function chooseStatement(name = "march.csv") {
  await waitFor(() => expect(screen.getByRole("button", { name: "Import a statement" })).toHaveProperty("disabled", false));
  fireEvent.change(screen.getByLabelText("Choose a CSV or PDF"), { target: { files: [new File(["date,amount"], name, { type: "text/csv" })] } });
  return screen.findByRole("button", { name: "Import selected statement" });
}

describe("ImportView", () => {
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

  it("reports the result and is ready for the next statement", async () => {
    stubApi();
    const onImported = vi.fn();
    render(<ImportView onImported={onImported} />);

    fireEvent.click(await chooseStatement());

    expect(await screen.findByText("2 entries read from march.csv. Your record is ready to review.")).toBeTruthy();
    expect(onImported).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Import selected statement" })).toBeNull();
    expect(await chooseStatement("april.csv")).toBeTruthy();
    expect(screen.queryByText(/march.csv/)).toBeNull();
  });

  it("says when a statement is already in the record", async () => {
    stubApi({ importResult: () => Promise.resolve(imported({ was_already_imported: true })) });
    render(<ImportView />);

    fireEvent.click(await chooseStatement());

    expect(await screen.findByText("march.csv is already in your record.")).toBeTruthy();
  });

  it("does not send the same statement twice while it is being read", async () => {
    const calls = stubApi({ importResult: () => new Promise<Response>(() => {}) });
    render(<ImportView />);

    const submit = await chooseStatement();
    fireEvent.click(submit);

    expect(submit).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Import a statement" })).toHaveProperty("disabled", true);
    fireEvent.click(submit);
    expect(calls.filter((call) => call.startsWith("POST"))).toHaveLength(1);
  });

  it("asks for demo data to be cleared even when this browser did not start the demo", async () => {
    let demo = true;
    const calls = stubApi({ isDemo: () => demo });
    const onCleared = vi.fn(() => { demo = false; });
    render(<ImportView onCleared={onCleared} />);

    fireEvent.click(await screen.findByRole("button", { name: "Clear demo data" }));

    expect(await screen.findByRole("button", { name: "Import a statement" })).toBeTruthy();
    expect(onCleared).toHaveBeenCalledOnce();
    expect(calls).toContain("DELETE /api/v1/local-data");
  });

  it("never clears a record that gained a real statement after the page opened", async () => {
    let demo = true;
    const calls = stubApi({ isDemo: () => demo });
    render(<ImportView />);

    const clear = await screen.findByRole("button", { name: "Clear demo data" });
    demo = false;
    fireEvent.click(clear);

    expect(await screen.findByRole("button", { name: "Import a statement" })).toBeTruthy();
    expect(calls.some((call) => call.startsWith("DELETE"))).toBe(false);
  });

  it("drops a stale demo marker when the record holds real statements", async () => {
    storage.set("spend-memory-demo-workspace", "true");
    stubApi();
    render(<ImportView />);

    await chooseStatement();

    expect(screen.queryByRole("button", { name: "Clear demo data" })).toBeNull();
    expect(storage.has("spend-memory-demo-workspace")).toBe(false);
  });

  it("offers another try when the record cannot be checked", async () => {
    let fail = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(fail ? json({}, 500) : json({ accounts: [], isDemo: false }))));
    render(<ImportView />);

    const retry = await screen.findByRole("button", { name: "Try again" });
    expect(screen.queryByRole("button", { name: "Import a statement" })).toBeNull();
    fail = false;
    fireEvent.click(retry);

    await waitFor(() => expect(screen.getByRole("button", { name: "Import a statement" })).toHaveProperty("disabled", false));
  });
});
