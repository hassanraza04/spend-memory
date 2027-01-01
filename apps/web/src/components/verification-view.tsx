"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useEffect, useState } from "react";

import { ApiClient, type HeldReason, type HeldStatement, type HeldTransaction, type ReviewDecision, type ReviewSelection } from "../lib/api";
import { formatMoney } from "../lib/format";

const api = new ApiClient();
const pageSize = 50;

const reasonText: Record<HeldReason, string> = {
  invalid_date: "The date could not be read.",
  missing_description: "The description could not be read.",
  unsupported_currency: "The currency could not be read.",
  invalid_amount: "The amount could not be read.",
  balance_mismatch: "The amount does not match the printed balance.",
  statement_balance_mismatch: "Another entry in this statement does not match its printed balance.",
  statement_total_mismatch: "The entries do not add up to the expected statement total.",
  uncertain_reading: "Part of this entry was hard to read. Check it against the statement.",
  missing_account: "No account number was found on the statement.",
  missing_balance: "No printed balance confirms this entry.",
  single_transaction: "It is the only entry, so there is no earlier balance to check it against.",
  no_running_balance: "The statement has no running balance to check it against.",
};

const entries = (count: number) => `${count} ${count === 1 ? "entry" : "entries"}`;

type LastReview = { decision: ReviewDecision; transactionIds: string[] };

function reviewMessage({ decision, transactionIds }: LastReview): string {
  const count = entries(transactionIds.length);
  if (decision === "accepted") return `${count} accepted and added to your totals.`;
  if (decision === "dismissed") return `${count} dismissed. ${transactionIds.length === 1 ? "It stays" : "They stay"} out of your totals.`;
  return `${count} moved back to review.`;
}

export function VerificationNotice({ count, href, onOpen }: Readonly<{ count: number; href: string; onOpen: () => void }>) {
  if (count === 0) return null;
  const one = count === 1;
  return <aside className="verification-notice" aria-label="Unverified entries"><p>{entries(count)} {one ? "is" : "are"} unverified and not in your totals.</p><a className="quiet-link" href={href} onClick={(event) => { if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; event.preventDefault(); onOpen(); }}>{one ? "Review it" : "Review them"}</a></aside>;
}

export function VerificationView({ statements, onReviewed }: Readonly<{ statements: readonly HeldStatement[]; onReviewed: () => void }>) {
  const [revision, setRevision] = useState(0);
  const [saving, setSaving] = useState(false);
  const [lastReview, setLastReview] = useState<LastReview>();
  const [failed, setFailed] = useState(false);

  async function review(decision: ReviewDecision, selection: ReviewSelection) {
    setSaving(true);
    setFailed(false);
    try {
      const result = await api.reviewTransactions(decision, selection);
      setLastReview({ decision, transactionIds: result.transaction_ids });
      setRevision((value) => value + 1);
      onReviewed();
    } catch {
      setLastReview(undefined);
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return <section className="verification-view" aria-labelledby="verification-title">
    <div className="view-intro"><p className="eyebrow">Your private record</p><h1 id="verification-title">Needs review</h1><p className="intro">These entries were read from your statements but could not be confirmed. They stay out of every total until you accept them.</p></div>
    <p className="save-status" role="status">{failed ? "That review could not be saved. Nothing changed." : lastReview ? reviewMessage(lastReview) : ""}</p>
    {lastReview && lastReview.decision !== "pending" && lastReview.transactionIds.length > 0 && <button className="button secondary" type="button" disabled={saving} onClick={() => void review("pending", { transaction_ids: lastReview.transactionIds })}>Undo</button>}
    {statements.length === 0 ? <p className="empty-note">Nothing needs review.</p> : statements.map((statement) => <HeldStatementCard key={statement.import_run_id} statement={statement} revision={revision} saving={saving} onReview={(decision, selection) => void review(decision, selection)} />)}
  </section>;
}

function HeldStatementCard({ statement, revision, saving, onReview }: Readonly<{ statement: HeldStatement; revision: number; saving: boolean; onReview: (decision: ReviewDecision, selection: ReviewSelection) => void }>) {
  const [rows, setRows] = useState<HeldTransaction[]>([]);
  const [visibleCount, setVisibleCount] = useState(pageSize);
  const [loadFailed, setLoadFailed] = useState(false);
  const { import_run_id: importRunId, document, acceptable_count: acceptable, transaction_count: total } = statement;

  useEffect(() => {
    let current = true;
    const offsets = Array.from({ length: Math.ceil(visibleCount / pageSize) }, (_, index) => index * pageSize);
    void Promise.all(offsets.map((offset) => api.listUnverifiedTransactions({ import_run_id: importRunId, limit: String(pageSize), offset: String(offset) }))).then((pages) => {
      if (current) { setRows(pages.flatMap((page) => page.items)); setLoadFailed(false); }
    }).catch(() => { if (current) setLoadFailed(true); });
    return () => { current = false; };
  }, [importRunId, revision, visibleCount]);

  return <article className="data-block held-statement" aria-label={document}>
    <div className="ledger-heading"><div><h2>{document}</h2><p className="ledger-count">{entries(total)} not in your totals</p></div><div className="held-actions">
      {acceptable > 0 && <button className="button primary" type="button" disabled={saving} aria-label={`Accept ${acceptable} readable ${acceptable === 1 ? "entry" : "entries"} from ${document}`} onClick={() => onReview("accepted", { import_run_id: importRunId })}>{acceptable === total ? "Accept all" : `Accept ${acceptable} readable`}</button>}
      <button className="button secondary" type="button" disabled={saving} aria-label={`Dismiss ${total} ${total === 1 ? "entry" : "entries"} from ${document}`} onClick={() => onReview("dismissed", { import_run_id: importRunId })}>Dismiss all</button>
    </div></div>
    {loadFailed ? <p className="empty-note">These entries could not be loaded.</p> : <div className="ledger-scroll"><table><caption className="visually-hidden">Unverified entries from {document}</caption><thead><tr><th scope="col">Date</th><th scope="col">Entry</th><th scope="col">Amount</th><th scope="col">Decision</th></tr></thead><tbody>
      {rows.map((row) => <tr key={row.transaction_id}>
        <td>{row.transaction_date ?? row.date_text}</td>
        <td><strong>{row.description}</strong><p className="held-reason"><em className="status-badge unverified">Unverified</em> {reasonText[row.reason]}{balanceDetail(row)}</p></td>
        <td>{row.amount_minor !== null && row.currency ? `${row.direction === "debit" ? "Sent" : "Received"} ${formatMoney(row.amount_minor, row.currency)}` : row.amount_text}</td>
        <td><div className="held-actions">{row.can_accept && <button className="button secondary" type="button" disabled={saving} aria-label={`Accept ${row.description}`} onClick={() => onReview("accepted", { transaction_ids: [row.transaction_id] })}>Accept</button>}<button className="button secondary" type="button" disabled={saving} aria-label={`Dismiss ${row.description}`} onClick={() => onReview("dismissed", { transaction_ids: [row.transaction_id] })}>Dismiss</button></div></td>
      </tr>)}
    </tbody></table></div>}
    {rows.length > 0 && rows.length < total && <button className="button secondary" type="button" onClick={() => setVisibleCount((count) => count + pageSize)}>Show more entries</button>}
  </article>;
}

function balanceDetail(row: HeldTransaction): string {
  if (row.reason !== "balance_mismatch" || row.expected_balance_minor === null || row.printed_balance_minor === null || !row.currency) return "";
  return ` It leads to ${formatMoney(row.expected_balance_minor, row.currency)}, but the statement shows ${formatMoney(row.printed_balance_minor, row.currency)}.`;
}
