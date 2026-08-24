/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import type { RecurringCandidate } from "../lib/api";
import { formatMoney } from "../lib/format";
import { LiveSearch } from "./live-search";
const noOp = () => {};

export function RecurringView({ scope, recurring, query, onSearch, loadError }: Readonly<{ scope: string; recurring: readonly RecurringCandidate[]; query?: string; onSearch?: (query?: string) => void; loadError?: string }>) {
  return <section className="record-view" aria-labelledby="patterns-title"><p className="eyebrow">Patterns</p><h1 id="patterns-title">The payments that keep coming back</h1><p className="scope-note">Scope: {scope}</p><p className="intro">Recurring candidates in this scope are based on your trusted local activity.</p>
    <LiveSearch label="Search patterns and review" value={query} onSearch={onSearch ?? noOp} />
    {loadError ? <p className="empty-note" role="status">{loadError}</p> : recurring.length ? <div className="candidate-grid">{recurring.map((candidate) => <article className="candidate-card" key={candidate.candidate_id}><h2>{candidate.label}</h2><p><span className={`status-badge ${candidate.status}`}>{candidate.status === "confirmed" ? "Confirmed pattern" : "Suggested pattern"}</span> {candidate.cadence} cadence</p><dl className="candidate-evidence"><div><dt>Amount range</dt><dd>{formatMoney(candidate.amount_min_minor, candidate.currency)} to {formatMoney(candidate.amount_max_minor, candidate.currency)}</dd></div><div><dt>History</dt><dd>{candidate.observation_count} observations</dd></div></dl><p className="expected-date">Expected next: {candidate.expected_next_start} to {candidate.expected_next_end}</p></article>)}</div> : <p className="empty-note">No recurring patterns match this scope yet.</p>}
  </section>;
}
