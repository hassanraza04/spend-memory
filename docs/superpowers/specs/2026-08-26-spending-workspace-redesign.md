# Spending Workspace Redesign

## Goal

Make Spend Memory a clear, private workflow for understanding spending, correcting imported activity, and taking deliberate actions on transactions.

## Navigation

The workspace has five sections:

1. This month
2. All activity
3. People & places
4. Compare
5. Data

The Patterns section is removed. Review content is not duplicated between People & places and recurring insights.

Each section has independent URL state. A search, filter, selected transaction, or date range in one section never changes another section. Links into All activity carry only their explicit target selection.

## This month

This month presents:

- A concise inflow, outflow, and net summary for the selected month.
- A latest verified account balance.
- A balance-over-time insight that can show the selected month, recent months, a year, or all available history.
- A compact recurring-insight area only when recurring evidence exists.
- A compact high-signal review area only when review candidates exist.

Balances remain separated by account and currency. The application does not synthesize a combined balance unless a later explicit product decision adds it.

## All activity and selection

All activity is the source of truth for activity search and actions.

- Search updates as the user types.
- Filters and search apply only to the All activity URL state.
- The ledger offers a select-all control for the currently matching result set.
- The action bar appears only after at least one transaction is selected.
- The action bar shows the selected count and offers: assign category, create category, remove category, group as person or account, and exclude from insights.
- The grouping editor receives only the currently selected transaction IDs. It is closed and cleared whenever selection becomes empty or the visible result set changes.
- A review link opens All activity with the exact reviewed transaction selected and its evidence panel open. It does not carry a broad filter from the originating page.

## Categories

Categories are explicit, per-transaction user decisions.

- The ledger does not display an `uncategorized` column.
- A category column appears only when the user chooses a category-oriented view or there is an assigned category to show.
- Creating a category assigns it immediately to the selected transactions.
- Assigning, changing, or removing a category affects only those selected transactions.
- Categories never create future automatic matching rules.
- Category labels are local user data and can be reused in later individual assignments.

## People & places and review

People & places shows readable statement-derived names, user-created people, and user-created account groups. It provides a single `View activity` action per group.

Review is a small, separate area surfaced only when an insight has enough local evidence. Each candidate identifies the exact affected entries and offers actions that affect only a deliberate selection. Empty review areas are hidden.

## Compare

Compare defaults to the latest completed month versus the preceding completed month for the selected account and currency.

The user can choose an account, currency, and comparison period. The screen explains unavailable comparisons in terms of missing history and never renders a group editor or unrelated action surface.

## Data

Data has three compact groups:

1. Export the current scope.
2. Excluded activity, only expanded when exclusions exist or the user opens it.
3. The destructive local-data removal control, visually isolated from normal workflow actions.

Search excluded activity belongs inside the excluded-activity group and does not share the All activity search state.

## Imported statement quality

Readable activity labels should remove bank boilerplate while preserving original statement evidence. The parser must not invent a category or person when there is not enough evidence.

## Password-protected PDFs

On selecting an encrypted PDF, the application detects its protected state and asks for the password for that selected file.

- The password is used only in memory for the current preview or import request.
- The password is never stored in the browser, database, import metadata, logs, exports, or error records.
- An incorrect password gives a specific retry message.
- A successful import stores the original statement according to the existing local-only import policy, not the password.

## Quality and acceptance criteria

- No tab can change another tab's filters, search, selection, or date range.
- No category action can run without an explicit selection.
- Select all matching selects exactly the entries represented by the current result set.
- Review links show the intended entry in All activity.
- A user can create, assign, change, and remove a category without leaving All activity.
- Compare has a useful completed-month default when sufficient history exists.
- Balance insights use only verified statement balance evidence.
- Password handling is in-memory only and covered by tests.
- Empty surfaces are compact and do not use oversized headings or duplicate calls to action.
