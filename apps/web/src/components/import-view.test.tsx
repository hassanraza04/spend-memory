import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ImportView } from "./import-view";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const imported = (fields = {}) => json({ document_id: "document-1", run_id: "run-1", transaction_count: 2, was_already_imported: false, ...fields }, 201);

const refusal = (code: string, message = "Refused.", status = 409) => json({ error: { code, message } }, status);

function stubApi({ isDemo = () => false, held = 0, importResult = () => Promise.resolve(imported()), clearResult = () => json({ status: "deleted" }) }: { isDemo?: () => boolean; held?: number; importResult?: () => Promise<Response>; clearResult?: () => Response } = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string | URL, init?: { method?: string }) => {
    calls.push(`${init?.method ?? "GET"} ${String(url)}`);
    if (String(url).endsWith("/workspace-context")) return Promise.resolve(json({ accounts: [], isDemo: isDemo() }));
    if (String(url).endsWith("/unverified-statements")) return Promise.resolve(json({ has_imports: true, statements: held ? [{ import_run_id: "run-1", document: "march.csv", transaction_count: held, acceptable_count: held, reasons: [] }] : [], reviewed: [] }));
    if (init?.method === "DELETE") return Promise.resolve(clearResult());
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
    expect(document.activeElement?.textContent).toMatch(/2 entries read/);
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
    expect(calls).toContain("DELETE /api/v1/demo");
  });

  it("keeps a record that gained a real statement after the page opened", async () => {
    const calls = stubApi({ isDemo: () => true, clearResult: () => refusal("non_demo_imports_present") });
    const onImported = vi.fn();
    const onCleared = vi.fn();
    render(<ImportView onImported={onImported} onCleared={onCleared} />);

    fireEvent.click(await screen.findByRole("button", { name: "Clear demo data" }));

    expect(await screen.findByText("This record holds your own statements, so nothing was deleted.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import a statement" })).toHaveProperty("disabled", false);
    expect(onImported).toHaveBeenCalledOnce();
    expect(onCleared).not.toHaveBeenCalled();
    expect(calls.filter((call) => call.startsWith("DELETE"))).toEqual(["DELETE /api/v1/demo"]);
  });

  it("switches to the clear prompt when the server says the demo is loaded", async () => {
    stubApi({ importResult: () => Promise.resolve(refusal("demo_workspace")) });
    render(<ImportView />);

    fireEvent.click(await chooseStatement());

    expect(await screen.findByRole("button", { name: "Clear demo data" })).toBeTruthy();
    expect(screen.getByText("Synthetic demo data is ready. Clear it before importing personal data.")).toBeTruthy();
    expect(storage.get("spend-memory-demo-workspace")).toBe("true");
  });

  it("says how many entries wait for review", async () => {
    stubApi({ held: 2 });
    render(<ImportView />);

    fireEvent.click(await chooseStatement());

    expect(await screen.findByText("2 entries read from march.csv. 2 need review before they count in your totals.")).toBeTruthy();
  });

  it("refreshes the record when the statement was saved but activity was not updated", async () => {
    stubApi({ importResult: () => Promise.resolve(refusal("local_refresh_failed", "The statement was saved.", 503)) });
    const onImported = vi.fn();
    render(<ImportView onImported={onImported} />);

    fireEvent.click(await chooseStatement());

    expect(await screen.findByText("The statement was saved.")).toBeTruthy();
    expect(onImported).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Import selected statement" })).toBeNull();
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
