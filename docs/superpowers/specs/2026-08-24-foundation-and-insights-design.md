# Foundation and insights design

## Purpose

Strengthen Spend Memory as a local, flexible record for investigating financial
activity. This change addresses weak search, cross-tab state leakage, a poor
monthly activity section, empty or low-value demo workspaces, inactive review
cards, the onboarding flash during tab changes, and the current inability to
import a UBL statement layout.

The product remains a local learning and portfolio application. It does not
become a hosted financial service.

## Product decisions

- A person can include or exclude an individual trusted transaction from
  insights. Exclusion is reversible.
- An excluded transaction is removed from all normal product results:
  overview totals, activity, people and places, recurring and review patterns,
  comparisons, exports, and search. It remains visible in a dedicated
  Excluded activity view so it can be restored.
- Inclusion does not rewrite a source document, raw row, canonical money fact,
  or reconciliation result. It is a local analytical annotation.
- A duplicate suggestion lets a person choose the individual transaction to
  include or exclude. It never excludes both transactions automatically.
- Each product tab owns its own filters and search state. Switching tabs does
  not carry a search or filter into another tab.
- Search updates after a short debounce while typing. It uses the same matching
  and filtering rules in every view that supports search.
- The synthetic demo must be useful by construction. It contains no generic
  unresolved entry in its normal activity view.
- The first new real-statement format is the supplied UBL PDF layout. New bank
  layouts continue to use the existing parser registry and conformance model.

## Boundaries

- Financial data stays on the device. The supplied statement is private input,
  not a fixture, source-controlled file, screenshot, test artifact, or log.
- All money stays deterministic and uses signed integer minor units in trusted
  analytics. React formats API values and never totals money.
- Product totals only use reconciled transactions. The inclusion state filters
  that trusted set. It must not make an unreconciled row eligible for analysis.
- Browser mutations retain the local-origin rule. Local exclusion and restore
  actions must use strict request contracts and writer locking.
- The existing exact local-data deletion confirmation remains unchanged.

## Experience design

### Navigation and loaded workspace

Tabs use client-side navigation and preserve a loaded workspace shell. A tab
switch shows the destination view's lightweight loading state, not the import
and demo onboarding screen. Onboarding appears only when the workspace check
has positively established that no included local activity exists.

The navigation continues to expose This month, All activity, People and
places, Patterns, Compare, and Data. Data gains a clearly named Excluded
activity section rather than a separate top-level tab. This keeps the primary
navigation focused on investigation.

### Independent tab state

The browser route remains shareable, but state is namespaced by view. A search
or merchant filter in All activity cannot silently constrain People and places
or Patterns. Each view starts from its own sensible default scope.

Date, account, currency, direction, text, pagination, sorting, and detail
selection belong to the view that owns them. A deliberate link from one view
to another may pass a narrow, explicit scope. For example, selecting a person
from People and places opens All activity with that counterparty filter. No
other state is inherited by accident.

### Detailed monthly activity

This month becomes a detailed period exploration instead of a large sparse
line graphic. It contains:

- currency-separated sent, received, and net totals;
- a compact monthly net comparison with a visible baseline;
- sent and received bars for each available month;
- category composition for the selected month, based only on confirmed local
  categories; and
- clear period controls that select a month and can open an exact comparison.

The chart must remain informative with one, two, or many months. A one-month
record shows a meaningful summary and category breakdown instead of empty plot
space. The layout must remain readable at desktop, tablet, and mobile widths.

### Search

Every investigative view has a local search field where it is meaningful:

- All activity searches matching transactions.
- This month searches the selected period without changing another view.
- People and places searches group labels and the activity behind them.
- Patterns searches recurring and review labels and their matching activity.
- Excluded activity searches excluded records for restoration.

Search is debounced in the client and updates results on keypress. The API
matches normalized partial words across the original statement description,
resolved merchant name, merchant aliases, category, counterparty, account,
and review state. Result ranking gives exact and prefix matches priority, then
token overlap. The same query and filter predicate produces the ledger,
summary, group, and pattern scope. Search must not expose raw source text in a
row merely because that text was searched.

### Review actions

Review cards become action surfaces. Each candidate links to its supporting
entries and shows a local decision control for each transaction:

- **Include in insights** returns an excluded transaction to normal results.
- **Exclude from insights** removes that transaction from normal results.
- **Keep reviewing** leaves the transaction unchanged.

The action is transaction-level, even for a duplicate candidate. A person can
exclude one member of a duplicate pair and keep the other. A candidate with no
included members is not shown in normal Review. Excluded activity displays its
original details, the reason it was excluded if supplied, its exclusion time,
and a Restore action.

No review action deletes source evidence or changes original amounts. A person
can always restore the same trusted transaction.

## Data and API design

### Insight inclusion annotation

Add a local annotation relation keyed by `raw_transaction_id`. It stores an
included or excluded state, an optional short local reason, and timestamps.
Transactions without an annotation are included. The repository has one
shared method that returns included trusted search rows. Every normal route
uses that method. A separate method returns only excluded trusted rows for the
Data screen.

The API exposes a strict transaction-insight mutation and a paged excluded
transaction endpoint. Mutation responses report the saved analytical state.
The existing category correction route remains separate from this new action.
All endpoint responses continue to carry source evidence only for an explicitly
selected transaction.

The export route and monthly, lens, comparison, entity, recurring, and review
queries use included rows by default. The database remains the sole source for
totals and group calculations.

### View-specific query state

Replace the single broad workspace query object with a small state model keyed
by view. URL serialization uses prefixed query keys so links remain inspectable
and no state accidentally leaks. Explicit navigation helpers construct the
destination state and only pass a scope requested by the action.

The page uses a persistent workspace-status state. It distinguishes loading,
empty, ready, and error conditions. A ready workspace cannot render onboarding
while a different view is loading.

### Monthly insights read model

Add a server-side monthly insights response. It accepts the selected view's
scope and returns monthly sent, received, net, entry count, and confirmed
category totals. It excludes excluded transactions and keeps currencies
separate. It is a read model only. It does not introduce browser aggregation,
budgets, forecasts, or currency conversion.

## Demo contract

The synthetic demo remains a compact canonical CSV imported through the normal
ingestion flow. It includes a single synthetic account and currency over at
least six consecutive calendar months. It provides varied, resolved local
merchant and category data, recurring payments, ordinary variable spending,
incoming transfers, a clear actionable duplicate, and at least one unusual
spend signal.

All normal demo activity has a resolved merchant or intentionally useful
counterparty label. Generic `Unresolved statement entry` labels do not appear
in the primary demo ledger. If an unresolved demonstration is retained for
alias correction, it appears only in a focused review path and has a usable
correction action.

`reset_demo` verifies the post-refresh workspace before declaring success. It
requires trusted activity across the expected months, resolved merchant and
category coverage, a recurring candidate, a duplicate candidate, unusual
activity, non-empty monthly insights, and a valid comparison. If the contract
is not met, the reset returns a safe error and clears the failed demo workspace
instead of presenting a broken or empty demo.

## UBL parser extension

Add a dedicated parser for the text-based UBL account-statement layout. It
recognizes its stable account-statement heading and repeated transaction-table
headers. It parses the repeated columns for date, particulars, instrument,
debit, credit, and running balance across page breaks. Multi-line particulars
belong to their preceding transaction. The opening balance is preserved only
when the source model requires it and is not treated as a payment transaction.

The parser produces source-faithful PKR rows with source page and row evidence.
It derives debit or credit direction from which source column holds the amount.
It never sends the file anywhere, uses no outside enrichment, and never uses
the user's statement as a checked-in fixture. Tests use a redacted synthetic
UBL-style PDF that covers page breaks, wrapped particulars, debit, credit,
opening balance, malformed tables, and reconciliation.

Parser registration remains explicit. New bank formats add another parser and
synthetic fixture rather than weakening recognition rules or accepting an
arbitrary PDF.

## Error handling

- A search request failing locally keeps the prior stable results visible and
  identifies the affected view.
- A parser rejection tells a person that the layout is not supported without
  exposing document content, parser internals, or file paths.
- A failed demo quality check never leaves a partial demo marked ready.
- An insight mutation refreshes every affected included result. If the refresh
  fails after the state is stored, the UI states that clearly and offers a
  reload.
- Exclusion and restore are idempotent. Repeating either action produces the
  same final state.

## Verification

API tests cover included and excluded read sets, exclusion from every normal
aggregate and export, restore, transaction-level duplicate decisions, shared
search predicates, partial and alias search, monthly insights, demo quality
validation, UBL parser conformance, UBL page-break parsing, and safe parser
rejection.

Component tests cover independent view state, live search, no onboarding flash
for a loaded workspace, one-month and multi-month activity states, review
actions, and excluded activity restoration. Browser tests exercise the demo,
tab switches, every search surface, review actions, detailed monthly activity,
the excluded view, desktop and mobile layouts, and UBL-style import using only
synthetic data.

The final suite includes API tests, web unit tests, lint, production build,
and synthetic Playwright flows. No test, screenshot, log, or commit contains a
real financial statement.
