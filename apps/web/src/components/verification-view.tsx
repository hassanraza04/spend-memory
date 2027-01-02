"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useEffect, useState } from "react";

import { ApiClient, ApiClientError, type HeldReason, type HeldRecord, type HeldStatement, type HeldTransaction, type Page, type ReviewDecision, type ReviewedStatement, type ReviewSelection, type TransactionScope } from "../lib/api";
import { formatMoney } from "../lib/format";

const api = new ApiClient();
const pageSize = 50;

const reasonText: Record<HeldReason, string> = {
  invalid_date: "The date could not be read.",
  missing_description: "The description could not be read.",
  unsupported_currency: "The currency could not be read.",
  invalid_amount: "The amount could not be read.",
  balance_mismatch: "The amount does not match the printed balance.",
  statement_balance_mismatch: "The next printed balance does not follow from this entry.",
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
  return `${count} moved back to review. Entries that a printed balance confirms count in your totals.`;
}

export function VerificationNotice({ count, loadFailed = false, href, onOpen }: Readonly<{ count: number; loadFailed?: boolean; href: string; onOpen: () => void }>) {
  if (loadFailed) return <aside className="verification-notice" aria-label="Unverified entries"><p>Entries waiting for review could not be loaded, so your totals may be missing some.</p></aside>;
  if (count === 0) return null;
  const one = count === 1;
  return <aside className="verification-notice" aria-label="Unverified entries"><p>{entries(count)} {one ? "is" : "are"} unverified and not in your totals.</p><a className="quiet-link" href={href} onClick={(event) => { if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; event.preventDefault(); onOpen(); }}>{one ? "Review it" : "Review them"}</a></aside>;
}

export function VerificationView({ held, onReviewed }: Readonly<{ held: HeldRecord | null; onReviewed: () => void }>) {
  const [revision, setRevision] = useState(0);
  const [saving, setSaving] = useState(false);
  const [lastReview, setLastReview] = useState<LastReview>();
  const [problem, setProblem] = useState("");

  async function review(decision: ReviewDecision, selection: ReviewSelection) {
    setSaving(true);
    setProblem("");
    try {
      const result = await api.reviewTransactions(decision, selection);
      setLastReview({ decision, transactionIds: result.transaction_ids });
      setRevision((value) => value + 1);
      onReviewed();
    } catch (error) {
      setLastReview(undefined);
      if (error instanceof ApiClientError && error.code === "local_refresh_failed") {
        setProblem("That review was saved, but some figures may be out of date.");
        setRevision((value) => value + 1);
        onReviewed();
      } else {
        setProblem("That review could not be saved. Nothing changed.");
      }
    } finally {
      setSaving(false);
    }
  }

  return <section className="verification-view" aria-labelledby="verification-title">
    <div className="view-intro"><p className="eyebrow">Your private record</p><h1 id="verification-title">Needs review</h1><p className="intro">These entries were read from your statements but could not be confirmed. They stay out of every total until you accept them.</p></div>
    <p className="save-status" role="status">{problem || (lastReview ? reviewMessage(lastReview) : "")}</p>
    {lastReview && lastReview.decision !== "pending" && lastReview.transactionIds.length > 0 && <button className="button secondary" type="button" disabled={saving} onClick={() => void review("pending", { transaction_ids: lastReview.transactionIds })}>Undo</button>}
    {held === null ? <p className="empty-note">Entries waiting for review could not be loaded.</p> : held.statements.length === 0 ? <p className="empty-note">Nothing needs review.</p> : held.statements.map((statement) => <HeldStatementCard key={statement.import_run_id} statement={statement} revision={revision} saving={saving} onReview={(decision, selection) => void review(decision, selection)} />)}
    {held !== null && held.reviewed.length > 0 && <section className="reviewed-statements" aria-labelledby="reviewed-title">
      <h2 id="reviewed-title">Already reviewed</h2>
      {held.reviewed.map((statement) => <ReviewedStatementCard key={statement.import_run_id} statement={statement} revision={revision} saving={saving} onMoveBack={(selection) => void review("pending", selection)} />)}
    </section>}
  </section>;
}

function useStatementRows<Row>(load: (scope: TransactionScope) => Promise<Page<Row>>, importRunId: string, revision: number) {
  const [rows, setRows] = useState<Row[]>([]);
  const [visibleCount, setVisibleCount] = useState(pageSize);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    let current = true;
    const offsets = Array.from({ length: Math.ceil(visibleCount / pageSize) }, (_, index) => index * pageSize);
    void Promise.all(offsets.map((offset) => load({ import_run_id: importRunId, limit: String(pageSize), offset: String(offset) }))).then((pages) => {
      if (current) { setRows(pages.flatMap((page) => page.items)); setLoadFailed(false); }
    }).catch(() => { if (current) setLoadFailed(true); });
    return () => { current = false; };
  }, [importRunId, load, revision, visibleCount]);

  return { rows, loadFailed, showMore: () => setVisibleCount((count) => count + pageSize) };
}

const loadHeld = (scope: TransactionScope) => api.listUnverifiedTransactions(scope);
const loadReviewed = (scope: TransactionScope) => api.listReviewedTransactions(scope);

function amount(row: Pick<HeldTransaction, "amount_minor" | "amount_text" | "currency" | "direction">): string {
  return row.amount_minor !== null && row.currency ? `${row.direction === "debit" ? "Sent" : "Received"} ${formatMoney(row.amount_minor, row.currency)}` : row.amount_text;
}

function HeldStatementCard({ statement, revision, saving, onReview }: Readonly<{ statement: HeldStatement; revision: number; saving: boolean; onReview: (decision: ReviewDecision, selection: ReviewSelection) => void }>) {
  const { import_run_id: importRunId, document, acceptable_count: acceptable, transaction_count: total } = statement;
  const { rows, loadFailed, showMore } = useStatementRows(loadHeld, importRunId, revision);

  return <article className="data-block held-statement" aria-label={document}>
    <div className="ledger-heading"><div><h2>{document}</h2><p className="ledger-count">{entries(total)} not in your totals</p></div><div className="held-actions">
      {acceptable > 0 && <button className="button primary" type="button" disabled={saving} aria-label={`Accept ${acceptable} readable ${acceptable === 1 ? "entry" : "entries"} from ${document}`} onClick={() => onReview("accepted", { import_run_id: importRunId })}>{acceptable === total ? "Accept all" : `Accept ${acceptable} readable`}</button>}
      <button className="button secondary" type="button" disabled={saving} aria-label={`Dismiss ${total} ${total === 1 ? "entry" : "entries"} from ${document}`} onClick={() => onReview("dismissed", { import_run_id: importRunId })}>Dismiss all</button>
    </div></div>
    {loadFailed ? <p className="empty-note">These entries could not be loaded.</p> : <div className="ledger-scroll"><table><caption className="visually-hidden">Unverified entries from {document}</caption><thead><tr><th scope="col">Date</th><th scope="col">Entry</th><th scope="col">Amount</th><th scope="col">Decision</th></tr></thead><tbody>
      {rows.map((row) => <tr key={row.transaction_id}>
        <td>{row.transaction_date ?? row.date_text}</td>
        <td><strong>{row.description}</strong><p className="held-reason"><em className="status-badge unverified">Unverified</em> {reasonText[row.reason]}{balanceDetail(row)}</p></td>
        <td>{amount(row)}</td>
        <td><div className="held-actions">{row.can_accept && <button className="button secondary" type="button" disabled={saving} aria-label={`Accept ${row.description}`} onClick={() => onReview("accepted", { transaction_ids: [row.transaction_id] })}>Accept</button>}<button className="button secondary" type="button" disabled={saving} aria-label={`Dismiss ${row.description}`} onClick={() => onReview("dismissed", { transaction_ids: [row.transaction_id] })}>Dismiss</button></div></td>
      </tr>)}
    </tbody></table></div>}
    {rows.length > 0 && rows.length < total && <button className="button secondary" type="button" onClick={showMore}>Show more entries</button>}
  </article>;
}

function ReviewedStatementCard({ statement, revision, saving, onMoveBack }: Readonly<{ statement: ReviewedStatement; revision: number; saving: boolean; onMoveBack: (selection: ReviewSelection) => void }>) {
  const { import_run_id: importRunId, document, accepted_count: accepted, dismissed_count: dismissed } = statement;
  const total = accepted + dismissed;
  const { rows, loadFailed, showMore } = useStatementRows(loadReviewed, importRunId, revision);

  return <article className="data-block held-statement" aria-label={`Reviewed entries from ${document}`}>
    <div className="ledger-heading"><div><h3>{document}</h3><p className="ledger-count">{[accepted > 0 && `${accepted} accepted`, dismissed > 0 && `${dismissed} dismissed`].filter(Boolean).join(", ")}</p></div><div className="held-actions">
      <button className="button secondary" type="button" disabled={saving} aria-label={`Move ${entries(total)} from ${document} back to review`} onClick={() => onMoveBack({ import_run_id: importRunId })}>Move all back to review</button>
    </div></div>
    {loadFailed ? <p className="empty-note">These entries could not be loaded.</p> : <div className="ledger-scroll"><table><caption className="visually-hidden">Reviewed entries from {document}</caption><thead><tr><th scope="col">Date</th><th scope="col">Entry</th><th scope="col">Amount</th><th scope="col">Decision</th></tr></thead><tbody>
      {rows.map((row) => <tr key={row.transaction_id}>
        <td>{row.transaction_date ?? row.date_text}</td>
        <td><strong>{row.description}</strong><p className="held-reason">{row.decision === "accepted" ? "Accepted. It counts in your totals." : "Dismissed. It stays out of your totals."}</p></td>
        <td>{amount(row)}</td>
        <td><button className="button secondary" type="button" disabled={saving} aria-label={`Move ${row.description} back to review`} onClick={() => onMoveBack({ transaction_ids: [row.transaction_id] })}>Move back to review</button></td>
      </tr>)}
    </tbody></table></div>}
    {rows.length > 0 && rows.length < total && <button className="button secondary" type="button" onClick={showMore}>Show more entries</button>}
  </article>;
}

function balanceDetail(row: HeldTransaction): string {
  if (row.reason !== "balance_mismatch" || row.expected_balance_minor === null || row.printed_balance_minor === null || !row.currency) return "";
  return ` It leads to ${formatMoney(row.expected_balance_minor, row.currency)}, but the statement shows ${formatMoney(row.printed_balance_minor, row.currency)}.`;
}
