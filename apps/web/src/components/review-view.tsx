/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import type { ReviewCandidate } from "../lib/api";
import { formatMoney } from "../lib/format";

export function ReviewView({ review, loadError, onReview }: Readonly<{ review: readonly ReviewCandidate[]; loadError?: string; onReview?: (transactionIds: string[]) => void }>) {
  if (!loadError && review.length === 0) return null;
  return <section className="insight-section" aria-labelledby="review-title"><p className="eyebrow">Review</p><h2 id="review-title">Worth checking</h2><p className="intro">Only suggestions with matching local evidence appear here. Review rows before changing them.</p>
    {loadError ? <p className="empty-note" role="status">{loadError}</p> : <div className="candidate-grid">{review.map((candidate) => <article className="candidate-card" key={candidate.candidate_id}><h3>{candidate.kind === "duplicate" ? "Possible duplicate" : "Unusual activity"}</h3><p><span className="status-badge suggested">Suggested</span></p><dl className="candidate-evidence"><div><dt>Amount</dt><dd>{formatMoney(candidate.amount_minor, candidate.currency)}</dd></div><div><dt>History</dt><dd>{candidate.observation_count} observations</dd></div>{candidate.date_distance_days !== null && <div><dt>Date distance</dt><dd>{candidate.date_distance_days} {candidate.date_distance_days === 1 ? "day" : "days"} apart</dd></div>}</dl>{onReview && <button className="button secondary" type="button" onClick={() => onReview([...candidate.transaction_ids])}>Review selected activity</button>}</article>)}</div>}
  </section>;
}
