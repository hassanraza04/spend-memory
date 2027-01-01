import type { BalancePoint } from "../lib/api";
import { formatMoney } from "../lib/format";

export function BalanceOverview({ points }: Readonly<{ points: readonly BalancePoint[] }>) {
  const ordered = [...points].sort((left, right) => (
    `${left.transaction_date}:${left.transaction_id}`.localeCompare(`${right.transaction_date}:${right.transaction_id}`)
  ));
  const latest = ordered.at(-1);

  return <section className="balance-overview" aria-labelledby="balance-title">
    <p className="eyebrow">Account balance</p><h2 id="balance-title">Verified balance</h2>
    {latest ? <><dl className="balance-summary"><div><dt>Latest verified balance</dt><dd>{formatMoney(latest.balance_minor, latest.currency)}</dd></div><div><dt>As of</dt><dd><time dateTime={latest.transaction_date}>{latest.transaction_date}</time></dd></div></dl><ol className="balance-chart" aria-label="Verified balance history">{ordered.map((point) => <li key={point.transaction_id}><time dateTime={point.transaction_date}>{point.transaction_date}</time><strong>{formatMoney(point.balance_minor, point.currency)}</strong></li>)}</ol><p className="chart-alternative">{ordered.length} verified balance {ordered.length === 1 ? "point" : "points"}</p></> : <p className="empty-note">No verified running balance is available for this scope.</p>}
  </section>;
}
