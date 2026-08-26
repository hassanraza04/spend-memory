import type { RecurringCandidate } from "../lib/api";
import { formatMoney } from "../lib/format";

export function RecurringView({ recurring, loadError }: Readonly<{ recurring: readonly RecurringCandidate[]; loadError?: string }>) {
  if (!loadError && recurring.length === 0) return null;
  return <section className="insight-section" aria-labelledby="recurring-title"><p className="eyebrow">Recurring</p><h2 id="recurring-title">Recurring payments</h2><p className="intro">Possible recurring payments are based on repeated local activity.</p>
    {loadError ? <p className="empty-note" role="status">{loadError}</p> : <div className="candidate-grid">{recurring.map((candidate) => <article className="candidate-card" key={candidate.candidate_id}><h3>{candidate.label}</h3><p><span className={`status-badge ${candidate.status}`}>{candidate.status === "confirmed" ? "Confirmed pattern" : "Suggested pattern"}</span> {candidate.cadence} cadence</p><dl className="candidate-evidence"><div><dt>Amount range</dt><dd>{formatMoney(candidate.amount_min_minor, candidate.currency)} to {formatMoney(candidate.amount_max_minor, candidate.currency)}</dd></div><div><dt>History</dt><dd>{candidate.observation_count} observations</dd></div></dl><p className="expected-date">Expected next: {candidate.expected_next_start} to {candidate.expected_next_end}</p></article>)}</div>}
  </section>;
}
