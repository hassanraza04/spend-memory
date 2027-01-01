"use client";
import { useEffect, useState } from "react";

import { ApiClient, localErrorMessage, type Transaction, type TransactionScope } from "../lib/api";
import { formatMoney } from "../lib/format";
import { LiveSearch } from "./live-search";

const api = new ApiClient();
const confirmation = "DELETE LOCAL DATA";

export function DataView({ scope, onDeleted }: Readonly<{ scope: TransactionScope; onDeleted?: () => void }>) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [status, setStatus] = useState<"ready" | "deleting" | "deleted" | "failed">("ready");
  const [failure, setFailure] = useState("");
  const [excluded, setExcluded] = useState<Transaction[]>([]);
  const [excludedError, setExcludedError] = useState("");
  const [restoreStatus, setRestoreStatus] = useState("");
  const [revision, setRevision] = useState(0);
  const [excludedQuery, setExcludedQuery] = useState("");
  useEffect(() => { const close = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); }; window.addEventListener("keydown", close); return () => window.removeEventListener("keydown", close); }, []);
  useEffect(() => {
    let current = true;
    void api.listExcludedTransactions({ ...scope, query: excludedQuery || undefined, limit: "100" }).then((page) => {
      if (current) { setExcluded(Array.isArray(page.items) ? page.items : []); setExcludedError(""); }
    }).catch((error) => { if (current) setExcludedError(localErrorMessage(error, "Excluded activity could not be loaded.")); });
    return () => { current = false; };
  }, [excludedQuery, revision, scope]);
  async function remove() { if (typed !== confirmation) return; setStatus("deleting"); try { await api.deleteLocalData(); setStatus("deleted"); setOpen(false); onDeleted?.(); } catch (error) { setFailure(localErrorMessage(error, "Local data was not deleted.")); setStatus("failed"); } }
  async function restore(transaction: Transaction) {
    try {
      await api.setTransactionInsightState(transaction.transaction_id, "included");
      setRestoreStatus(`${label(transaction)} restored to insights.`);
      setRevision((value) => value + 1);
    } catch (error) {
      setRestoreStatus(localErrorMessage(error, "This entry could not be restored."));
    }
  }
  return <section className="record-view" aria-labelledby="data-title"><p className="eyebrow">Data</p><h1 id="data-title">Your record stays here</h1><p className="intro">Exports and imports stay on this device. No upload is sent to a hosted service.</p><section aria-label="Export activity" className="data-block"><h2>Export activity</h2><p>Download the current visible activity as CSV.</p><a className="button secondary" href={api.transactionsExportUrl({ ...scope, query: undefined })}>Export current CSV</a></section><section className="excluded-activity data-block" aria-labelledby="excluded-title"><h2 id="excluded-title">Excluded activity</h2><p>Excluded entries stay on this device and are omitted from normal insights until you restore them.</p><LiveSearch label="Search excluded activity" value={excludedQuery} onSearch={(query) => setExcludedQuery(query ?? "")} />{excludedError ? <p className="empty-note" role="status">{excludedError}</p> : excluded.length ? <ul>{excluded.map((transaction) => <li key={transaction.transaction_id}><div><strong>{label(transaction)}</strong><span>{transaction.transaction_date} · {formatMoney(transaction.amount_minor, transaction.currency)}</span></div><button className="button secondary" type="button" onClick={() => void restore(transaction)}>Restore {label(transaction)}</button></li>)}</ul> : <p className="empty-note">No activity is currently excluded.</p>}{restoreStatus && <p className="save-status" role="status">{restoreStatus}</p>}</section><section className="danger-zone"><h2>Remove this local record</h2><p>This permanently removes the local database and imported files from this computer.</p><button className="button danger" type="button" onClick={() => { setTyped(""); setOpen(true); }}>Delete local data</button></section>{open && <div className="confirmation-dialog" role="dialog" aria-modal="true" aria-label="Delete local data"><div><h2>Delete local data</h2><p>Type the exact phrase to continue. This cannot be undone.</p><label>Type DELETE LOCAL DATA<input aria-label="Type DELETE LOCAL DATA" value={typed} onChange={(event) => setTyped(event.target.value)} /></label><div className="dialog-actions"><button className="button secondary" type="button" onClick={() => setOpen(false)}>Cancel</button><button className="button danger" type="button" disabled={typed !== confirmation || status === "deleting"} onClick={() => void remove()}>Permanently delete local data</button></div></div></div>}{status === "deleted" && <p className="save-status" role="status">Local data deleted.</p>}{status === "failed" && <p className="save-status" role="status">{failure}</p>}</section>;
}

function label(transaction: Transaction): string {
  return transaction.merchant ?? transaction.counterparty ?? transaction.description;
}
