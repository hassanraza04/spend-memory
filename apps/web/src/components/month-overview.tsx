import type { ReactNode } from "react";
import type { Balances, MonthlyInsight, MonthlyInsights, WorkspaceLens } from "../lib/api";
import { formatMoney } from "../lib/format";
import { toWorkspaceHref, type WorkspaceState } from "../lib/url-state";
import { LensSummary } from "./lens-summary";
import { BalanceOverview } from "./balance-overview";

export function MonthOverview({ lens, monthly, balances, state, scope, insights }: Readonly<{ lens: WorkspaceLens; monthly: MonthlyInsights; balances: Balances; state: WorkspaceState; scope: string; insights?: ReactNode }>) {
  return (
    <section className="month-overview" aria-labelledby="monthly-question">
      <p className="eyebrow">Your private record</p>
      <div className="overview-heading"><div><h1 id="monthly-question">What happened this month?</h1><p className="intro">Here is the exact trusted activity in your current scope.</p><p className="scope-note">Scope: {scope}</p></div><a className="quiet-link" href={toWorkspaceHref(state, "compare")}>Compare these periods</a></div>
      <LensSummary flows={lens.lens} />
      <BalanceOverview points={balances.points} />
      <ActivityTimeline months={monthly.months} />
      {insights}
    </section>
  );
}

function ActivityTimeline({ months }: Readonly<{ months: readonly MonthlyInsight[] }>) {
  const byCurrency = new Map<string, MonthlyInsight[]>();
  for (const month of months) byCurrency.set(month.currency, [...(byCurrency.get(month.currency) ?? []), month]);
  return (
    <section className="monthly-activity" aria-labelledby="activity-trend-title">
      <div><p className="eyebrow">Through time</p><h2 id="activity-trend-title">Monthly activity</h2></div>
      {months.length === 0 ? <p className="empty-note">No monthly activity matches this scope.</p> : Array.from(byCurrency, ([currency, currencyMonths]) => <CurrencyTimeline key={currency} currency={currency} months={currencyMonths} />)}
    </section>
  );
}

function CurrencyTimeline({ currency, months }: Readonly<{ currency: string; months: readonly MonthlyInsight[] }>) {
  return <section className="monthly-currency" aria-label={`${currency} monthly activity`}><h3>{currency}</h3><ol className="month-list">{[...months].reverse().map((month) => <li key={month.period_start}><div className="month-summary"><time dateTime={month.period_start}>{new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" }).format(new Date(`${month.period_start}T00:00:00`))}</time><dl><div><dt>Sent</dt><dd>{formatMoney(month.sent_minor, currency)}</dd></div><div><dt>Received</dt><dd>{formatMoney(month.received_minor, currency)}</dd></div><div><dt>Net</dt><dd>{formatMoney(month.net_minor, currency)}</dd></div><div><dt>Entries</dt><dd>{month.transaction_count}</dd></div></dl></div>{month.categories.length > 0 && <div className="monthly-categories"><h4>By category</h4><ul>{[...month.categories].sort((left, right) => right.sent_minor - left.sent_minor).map((category) => <li key={category.label}><span>{category.label}</span><strong>{formatMoney(category.net_minor, currency)} net</strong><small>{category.transaction_count} entries</small></li>)}</ul></div>}</li>)}</ol></section>;
}
