"use client";

import { useRef, useState } from "react";

import { ApiClient, ApiClientError } from "../lib/api";
import { ParserDebug, parserDebugFor } from "./parser-debug";

type ImportState = "empty" | "loading" | "unsupported" | "password-required" | "invalid-password" | "currency-required" | "partial" | "failed" | "ready" | "clearing-demo" | "clear-failed";

const api = new ApiClient();
// The same currencies as CURRENCIES in the API. A test compares the two.
const currencies = ["AED", "AUD", "BDT", "BHD", "BRL", "CAD", "CHF", "CLP", "CNY", "CZK", "DKK", "EGP", "EUR", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JOD", "JPY", "KES", "KRW", "KWD", "LKR", "MAD", "MXN", "MYR", "NGN", "NOK", "NPR", "NZD", "OMR", "PHP", "PKR", "PLN", "QAR", "RON", "SAR", "SEK", "SGD", "THB", "TND", "TRY", "TWD", "UGX", "USD", "VND", "XAF", "XOF", "ZAR"];
const defaultFailure = "We could not import that statement. Try another supported file.";

function supported(file: File): boolean {
  return /\.(csv|pdf)$/i.test(file.name) || ["text/csv", "application/pdf"].includes(file.type);
}

export function StatementImport({ ready = true, demoIsActive, onClearDemo, onImported }: Readonly<{ ready?: boolean; demoIsActive: boolean; onClearDemo: () => Promise<void>; onImported?: () => void }>) {
  const input = useRef<HTMLInputElement>(null);
  const [importState, setImportState] = useState<ImportState>("empty");
  const [selectedFile, setSelectedFile] = useState<File>();
  const [password, setPassword] = useState("");
  const [currency, setCurrency] = useState("");
  const [failure, setFailure] = useState(defaultFailure);
  const [result, setResult] = useState("");
  const [debugRows, setDebugRows] = useState<{ description: string; sourceRow: number }[]>([]);
  const loading = importState === "loading";

  async function importFile(file: File, secret?: string, chosenCurrency?: string) {
    setImportState("loading");
    try {
      const imported = await api.importStatement(file, secret, chosenCurrency);
      setPassword("");
      if (imported.transaction_count === 0) {
        setImportState("partial");
        return;
      }
      setSelectedFile(undefined);
      setResult(imported.was_already_imported
        ? `${file.name} is already in your record.`
        : `${imported.transaction_count} ${imported.transaction_count === 1 ? "entry" : "entries"} read from ${file.name}. Your record is ready to review.`);
      setImportState("ready");
      onImported?.();
    } catch (error) {
      if (error instanceof ApiClientError && error.code === "currency_not_found") {
        // Keep the password, because the same file is about to be sent again.
        setImportState("currency-required");
        return;
      }
      setPassword("");
      if (error instanceof ApiClientError && error.code === "password_required") {
        setImportState("password-required");
        return;
      }
      if (error instanceof ApiClientError && error.code === "invalid_password") {
        setImportState("invalid-password");
        return;
      }
      setFailure(error instanceof ApiClientError && error.code !== "request_failed" ? error.message : defaultFailure);
      setImportState("failed");
    }
  }

  async function chooseFile(file: File) {
    if (!supported(file)) {
      setImportState("unsupported");
      return;
    }
    setSelectedFile(file);
    setPassword("");
    setCurrency("");
    setImportState("empty");
    setDebugRows(await parserDebugFor(file));
  }

  async function clearDemo() {
    setImportState("clearing-demo");
    try {
      await onClearDemo();
      setImportState("empty");
    } catch {
      setImportState("clear-failed");
    }
  }

  return (
    <>
      {demoIsActive ? (
        <button className="button primary" type="button" onClick={() => void clearDemo()} disabled={importState === "clearing-demo"}>
          Clear demo data
        </button>
      ) : (
        <>
          <button className="button primary" type="button" onClick={() => input.current?.click()} disabled={!ready || loading}>
            Import a statement
          </button>
          <input
            ref={input}
            className="visually-hidden"
            id="statement-file"
            type="file"
            accept=".csv,.pdf,text/csv,application/pdf"
            aria-label="Choose a CSV or PDF"
            disabled={!ready || loading}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void chooseFile(file);
              event.currentTarget.value = "";
            }}
          />
          {selectedFile && <>
            <ParserDebug rows={debugRows} />
            {importState === "password-required" || importState === "invalid-password" ? (
              <div className="password-import">
                <label>Statement password<input aria-label="Statement password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>
                <button className="button primary" type="button" onClick={() => void importFile(selectedFile, password)} disabled={!password}>Unlock and import</button>
              </div>
            ) : importState === "currency-required" ? (
              <div className="password-import">
                <label>Statement currency<select aria-label="Statement currency" value={currency} onChange={(event) => setCurrency(event.target.value)}><option value="">Choose</option>{currencies.map((code) => <option key={code}>{code}</option>)}</select></label>
                <button className="button primary" type="button" onClick={() => void importFile(selectedFile, password || undefined, currency)} disabled={!currency}>Use this currency</button>
              </div>
            ) : (
              <button className="button primary" type="button" onClick={() => void importFile(selectedFile)} disabled={loading}>
                Import selected statement
              </button>
            )}
          </>}
        </>
      )}
      <p className="import-status" aria-live="polite">
        {loading && "Checking file, reading statement, and reconciling import."}
        {importState === "unsupported" && "Choose a CSV or PDF statement."}
        {importState === "password-required" && "This PDF is password-protected. Enter its password to continue."}
        {importState === "invalid-password" && "That PDF password is incorrect. Try again."}
        {importState === "partial" && "The statement was read, but no transactions could be reconciled."}
        {importState === "failed" && failure}
        {importState === "currency-required" && "This statement does not say which currency it uses. Choose it to continue."}
        {importState === "ready" && result}
        {importState === "empty" && demoIsActive && "Synthetic demo data is ready. Clear it before importing personal data."}
        {importState === "clearing-demo" && "Clearing synthetic demo data."}
        {importState === "clear-failed" && "We could not clear demo data. Your personal data was not changed."}
      </p>
    </>
  );
}
