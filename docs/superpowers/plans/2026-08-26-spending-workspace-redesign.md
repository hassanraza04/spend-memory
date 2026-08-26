# Spending workspace redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn Spend Memory into a reliable local spending workspace. It must import varied CSV and PDF statements safely, keep tab state independent, make review and category actions deliberate, and show useful balance, recurring, and period-comparison insights.

**Architecture:** Keep imported source files and trusted transaction facts immutable. Add narrowly scoped API projections for balances and explicit per-transaction category changes. Treat each navigation tab as an independent URL namespace. Build the interface around one activity selection workspace, then route review and grouped views into that exact workspace instead of duplicating actions.

**Tech Stack:** FastAPI, Pydantic, DuckDB, dbt marts, PyMuPDF, Next.js, React, TypeScript, Vitest, Playwright, Docker Compose.

## Global constraints

- Never modify source statement rows, import bytes, or inferred evidence automatically.
- Categories are local, user-created labels assigned only to selected individual transactions. Do not create merchant-wide category rules.
- The UI must not display `uncategorized` as a category. An absent category is simply unassigned.
- Passwords for protected PDFs are request-only secrets. They may exist in memory during one import, but are never written to a database, source document, temporary result, log, error response, browser storage, or export.
- Account and currency are never combined in balances or comparisons.
- Every tab owns its search, filters, date range, selected rows, and current source detail. Moving between tabs must not show the first-run screen or carry another tab's state.
- Add a focused failing test before every behaviour change, then make the smallest implementation that passes it.
- Preserve the existing privacy promise. Tests and commentary must use synthetic fixtures, not user statement content.

---

## 1. Make navigation state isolated and remove loading flashes

**Files:**
- Modify: `apps/web/src/lib/url-state.ts`
- Modify: `apps/web/src/lib/url-state.test.ts`
- Modify: `apps/web/src/app/page.tsx`
- Modify: `apps/web/src/app/page.test.tsx`
- Modify: `apps/web/src/components/app-shell.tsx`
- Modify: `apps/web/src/components/app-shell.test.tsx`

- [ ] Write URL-state tests that prove a legacy unscoped URL is read only for the active initial view, and that a search, selected transaction, or date range in `this-month` cannot appear in `all-activity`, `people-places`, `compare`, or `data`.
- [ ] Change `WorkspaceView` and `views` to remove `patterns`. Extend the view-owned state with comparison period fields only where needed, rather than reusing another view's `after` and `before` keys.
- [ ] Replace the global fallback in `workspaceStateFrom` with an explicit one-time legacy migration helper. It should convert an old unprefixed URL into namespaced parameters for its declared view, then leave every other view empty.
- [ ] In `Page`, hold a keyed record of view state or always read/write the selected view's namespaced URL state. `navigateToView` must use only that view's keys. `changeScope` must clear selection only for the view being changed and must never merge a previous view's state.
- [ ] Load workspace context once per app session and retain the prior rendered workspace while a tab's data request changes. Reserve the `Opening your activity` panel for the initial app load when no prior record state exists.
- [ ] Remove the Patterns navigation item and route. Update `AppShell` tests to assert the five approved tabs only.
- [ ] Add page tests that switch tabs after filtering and assert the destination keeps its own filter values and does not render the first-run screen.
- [ ] Run: `npm --prefix apps/web test -- --run src/lib/url-state.test.ts src/app/page.test.tsx src/components/app-shell.test.tsx`
- [ ] Commit: `isolate workspace tabs`

## 2. Provide safe protected-PDF import support

**Files:**
- Modify: `apps/api/spend_memory/ingestion/registry.py`
- Modify: `apps/api/spend_memory/ingestion/service.py`
- Modify: `apps/api/spend_memory/storage/repository.py`
- Modify: `apps/api/spend_memory/api/routes/imports.py`
- Modify: `apps/api/spend_memory/api/contracts.py`
- Modify: `apps/api/tests/test_parser_registry.py`
- Modify: `apps/api/tests/test_ingestion_service.py`
- Modify: `apps/api/tests/test_api_imports.py`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/lib/api.test.ts`
- Modify: `apps/web/src/components/first-run.tsx`
- Modify: `apps/web/src/components/first-run.test.tsx`

- [ ] Add parser-registry tests using an encrypted synthetic PDF. Assert no password yields the dedicated `password_required` code, a wrong password yields `invalid_password`, and the correct password reaches parser selection without the password being included in a worker result or recorded parse error.
- [ ] Let `ParserRegistry.select_isolated` accept an optional password only as an in-memory parameter. In the spawned worker, open the PDF, authenticate it, and make an in-memory unencrypted representation available only to parser selection and parsing. Keep the original byte hash for the caller's integrity check. Do not put a password in JSON payloads, temporary files, exceptions, dataclasses with default `repr`, or persisted run metadata.
- [ ] Update repository preflight to classify an encrypted PDF as password-required when no password is supplied and to validate the supplied password before durable storage. Keep the original encrypted source bytes, never a decrypted copy, so the source remains faithful and protected at rest.
- [ ] Thread the optional password through `IngestionService.import_document`. Make reprocess require a newly supplied password for an encrypted stored source. Do not cache or recover it.
- [ ] Accept a `password` form field in the import route, map the two new errors to clear 422 responses, and ensure the route does not include it in logs or response bodies.
- [ ] Update `ApiClient.importStatement(file, password?)` to append the password only when supplied. It must not put it in the URL or local storage.
- [ ] Add an import modal/state in `FirstRun`: select a file, inspect it, then show a password input only after the API reports a locked PDF. Keep it `type="password"`, clear it after every result, and show distinct required/incorrect messages. A normal PDF and CSV flow must remain one click after file selection.
- [ ] Run: `pytest apps/api/tests/test_parser_registry.py apps/api/tests/test_ingestion_service.py apps/api/tests/test_api_imports.py` and `npm --prefix apps/web test -- --run src/lib/api.test.ts src/components/first-run.test.tsx`
- [ ] Commit: `support protected pdf imports`

## 3. Improve generic statement labels and expose verified balances

**Files:**
- Modify: `apps/api/spend_memory/enrichment/statement_labels.py`
- Modify: `apps/api/tests/test_statement_labels.py`
- Modify: `apps/api/spend_memory/enrichment/repository.py`
- Modify: `apps/api/spend_memory/api/contracts.py`
- Modify: `apps/api/spend_memory/api/routes/transactions.py`
- Add: `apps/api/tests/test_api_balances.py`
- Add: `apps/web/src/components/balance-overview.tsx`
- Add: `apps/web/src/components/balance-overview.test.tsx`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/lib/api.test.ts`
- Modify: `apps/web/src/components/month-overview.tsx`

- [ ] Add statement-label fixture tests for generic payment, transfer, bill, and merchant narratives that contain a transaction label followed by bank boilerplate. Assert only structural suffixes such as charge notices, visit-branch notices, bank branding, and location tokens are removed. Preserve the original description as source evidence and never infer a merchant where the grammar has no reliable label.
- [ ] Refine `statement_label` with ordered generic boundaries instead of bank-account-specific strings. It should normalize whitespace and punctuation, stop at recognised boilerplate clauses, and return `None` when a useful label cannot be identified. The transaction serializer should then use the original description rather than inventing an “unresolved statement entry”.
- [ ] Add a `BalancePointResponse` with account, currency, transaction date, transaction id, `balance_minor`, and verification status. Add a repository query that reads running-balance checks and returns only records whose arithmetic check passed. It must order deterministic points by date/source order and filter by account, currency, and optional date range.
- [ ] Add `GET /balances` with validated account/currency/date filters. It must return independent series per account and currency and no aggregate across accounts. Add API tests for ignored failed checks, account/currency separation, and period filtering.
- [ ] Add client types and `getBalances`. Build `BalanceOverview` with a concise latest verified balance and an accessible SVG or HTML chart. Offer Current month, recent months, year, and all history ranges. Every point uses the selected account and currency, and the fallback says when no verified running balance is available.
- [ ] Place the balance overview on This month above monthly activity. Keep the flow summary distinct from balance so spending totals cannot be mistaken for account balance.
- [ ] Run: `pytest apps/api/tests/test_statement_labels.py apps/api/tests/test_api_balances.py` and `npm --prefix apps/web test -- --run src/lib/api.test.ts src/components/balance-overview.test.tsx src/components/month-overview.test.tsx`
- [ ] Commit: `add verified balance insights`

## 4. Replace automatic categories with explicit transaction categories

**Files:**
- Modify: `apps/api/spend_memory/api/contracts.py`
- Modify: `apps/api/spend_memory/api/routes/entities.py`
- Modify: `apps/api/spend_memory/api/routes/transactions.py`
- Modify: `apps/api/spend_memory/enrichment/repository.py`
- Modify: `apps/api/spend_memory/enrichment/categories.py`
- Modify: `apps/api/spend_memory/enrichment/search.py`
- Modify: `apps/api/tests/test_api_entities.py`
- Modify: `apps/api/tests/test_api_transactions.py`
- Modify: `apps/api/tests/test_enrichment_repository.py`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/lib/api.test.ts`
- Add: `apps/web/src/components/category-editor.tsx`
- Add: `apps/web/src/components/category-editor.test.tsx`

- [ ] First add API tests that assert a transaction without a user assignment serializes `category: null`, a created category can be applied to one exact transaction, and removal makes only that transaction unassigned. Assert merchant category assignments do not appear as transaction categories in the normal ledger.
- [ ] Change `TransactionResponse.category` and the client type to nullable. Remove the repository `coalesce(..., 'uncategorized')` and make search and monthly category summaries handle a missing assignment naturally.
- [ ] Add a trusted, transaction-scoped `DELETE /transactions/{transaction_id}/category` endpoint. It deletes only the override and returns the standard mutation response. Keep existing merchant correction APIs separate from this workflow.
- [ ] Add an API endpoint for creating a category if absent from the current route surface, with duplicate/empty validation and a deterministic category list. Add `createCategory`, `setTransactionCategory`, and `clearTransactionCategory` client methods.
- [ ] Implement `CategoryEditor` for one or more selected IDs: select an existing category, create one inline, apply to exactly the selected count, remove the current assignment, and report the outcome. The component must disable submission with no selection and not create future matching rules.
- [ ] Run: `pytest apps/api/tests/test_api_entities.py apps/api/tests/test_api_transactions.py apps/api/tests/test_enrichment_repository.py` and `npm --prefix apps/web test -- --run src/lib/api.test.ts src/components/category-editor.test.tsx`
- [ ] Commit: `make categories transaction scoped`

## 5. Turn All activity into the deliberate action workspace

**Files:**
- Modify: `apps/web/src/components/transaction-ledger.tsx`
- Modify: `apps/web/src/components/transaction-ledger.test.tsx`
- Modify: `apps/web/src/components/filter-controls.tsx`
- Modify: `apps/web/src/components/filter-controls.test.tsx`
- Modify: `apps/web/src/components/source-panel.tsx`
- Modify: `apps/web/src/components/source-panel.test.tsx`
- Modify: `apps/web/src/components/counterparty-editor.tsx`
- Modify: `apps/web/src/components/counterparty-editor.test.tsx`
- Add: `apps/web/src/components/selection-action-bar.tsx`
- Add: `apps/web/src/components/selection-action-bar.test.tsx`
- Modify: `apps/web/src/app/page.tsx`
- Modify: `apps/web/src/app/globals.css`

- [ ] Write component tests for select-all matching the currently filtered result set, clearing selection when the query changes, and all action controls being absent or disabled with zero selected rows.
- [ ] Make the ledger checkbox header select every loaded matching result. If the API is paginated, request all matching IDs through a dedicated lightweight endpoint or clearly select the current page only. The label must tell the user which scope is selected and never silently select unseen data.
- [ ] Replace `groupIds` with a selection owned by All activity state. It must be cleared when filters/search change, stored only in that tab's state, and never mount an editor until at least one exact row is selected.
- [ ] Add a persistent `SelectionActionBar` below the table header or at the bottom of the viewport. It shows selected count and offers category assignment, group as person/account, exclude from insights, restore when viewing exclusions, and clear selection. Each action operates only on the explicit IDs.
- [ ] Remove the category column from the default ledger layout. Show a compact category chip only when the transaction has a user assignment, and expose category editing in the source panel and selection action bar.
- [ ] Make `FilterControls` controlled rather than `defaultValue` driven, preserve immediate debounced search, and reset only the All activity selection on a query/filter change. Do not let a Data exclusion search call this component's change handler.
- [ ] Keep counterparty grouping explicitly separate from categories. The grouping editor must state the exact selected count and refuse to call the API for an empty selection. On save, refresh the ledger and clear its selection.
- [ ] Run: `npm --prefix apps/web test -- --run src/components/transaction-ledger.test.tsx src/components/filter-controls.test.tsx src/components/selection-action-bar.test.tsx src/components/source-panel.test.tsx src/components/counterparty-editor.test.tsx src/app/page.test.tsx`
- [ ] Commit: `improve activity selection actions`

## 6. Focus review and recurring insights on evidence, not duplicate pages

**Files:**
- Modify: `apps/web/src/components/review-view.tsx`
- Modify: `apps/web/src/components/review-view.test.tsx`
- Modify: `apps/web/src/components/recurring-view.tsx`
- Modify: `apps/web/src/components/recurring-view.test.tsx`
- Modify: `apps/web/src/components/month-overview.tsx`
- Modify: `apps/web/src/components/month-overview.test.tsx`
- Modify: `apps/web/src/app/page.tsx`
- Modify: `apps/web/src/app/globals.css`

- [ ] Add tests that an empty review queue is not rendered as a large empty section, review cards do not mutate activity directly, and clicking review opens All activity with the exact candidate transaction IDs selected or visibly focused.
- [ ] Move recurring candidates into a compact This month section. Render it only with supported local evidence. If none exist, omit the section instead of presenting a large no-results page.
- [ ] Move review into a compact This month section after the summary and balance insights. Show only high-signal candidate types with evidence. Each card has `Review selected activity`, which opens All activity scoped to those exact IDs. Do not show a separate Review block in People & places.
- [ ] Remove exclusion buttons from review cards. Excluding or restoring must happen through the explicit activity selection bar, where the affected rows are visible.
- [ ] Update route data loading so review and recurring only fetch for This month. Remove the old Patterns route entirely.
- [ ] Run: `npm --prefix apps/web test -- --run src/components/review-view.test.tsx src/components/recurring-view.test.tsx src/components/month-overview.test.tsx src/app/page.test.tsx`
- [ ] Commit: `focus review insights`

## 7. Make People & places and Compare useful and bounded

**Files:**
- Modify: `apps/web/src/components/merchant-view.tsx`
- Modify: `apps/web/src/components/merchant-view.test.tsx`
- Modify: `apps/web/src/components/comparison-view.tsx`
- Modify: `apps/web/src/components/comparison-view.test.tsx`
- Modify: `apps/web/src/app/page.tsx`
- Modify: `apps/web/src/lib/url-state.ts`
- Modify: `apps/web/src/lib/url-state.test.ts`
- Modify: `apps/web/src/app/globals.css`
- Modify: `apps/web/tests/e2e/comparison.spec.ts`

- [ ] Add a People & places test that its search affects only the grouped list and `Show activity` forwards an exact place/person filter to a clean All activity state. It must not contain review controls or category actions.
- [ ] Simplify People & places to an evidence-backed grouped exploration view. Use readable labels, counts, sent/received totals, and a single `Show activity` action. Preserve account/currency filters that belong to this tab only.
- [ ] Add comparison tests for the default period pair: latest fully completed calendar month and the preceding full calendar month, for the selected account/currency. Also test a user-selected complete month and a clear insufficient-history empty state.
- [ ] Add comparison-specific namespaced period controls. Do not borrow This month's range or show the counterparty grouping editor below compare.
- [ ] In `Page`, derive default compare dates from workspace context once it has a selected valid account/currency. Request comparison only for a valid complete pair. Render totals, direction of change, and evidence-backed contributors when available.
- [ ] Run: `npm --prefix apps/web test -- --run src/components/merchant-view.test.tsx src/components/comparison-view.test.tsx src/lib/url-state.test.ts src/app/page.test.tsx` then `npm --prefix apps/web run test:e2e -- tests/e2e/comparison.spec.ts`
- [ ] Commit: `improve grouped comparisons`

## 8. Compact Data and finish visual quality

**Files:**
- Modify: `apps/web/src/components/data-view.tsx`
- Modify: `apps/web/src/components/data-view.test.tsx`
- Modify: `apps/web/src/app/globals.css`
- Modify: `apps/web/tests/e2e/activity-layout.spec.ts`
- Modify: `apps/web/tests/e2e/data.spec.ts`
- Modify: `apps/web/tests/e2e/import.spec.ts`
- Add: `apps/web/tests/e2e/workspace-navigation.spec.ts`

- [ ] Add Data tests that export, excluded-search, and delete-record controls have separate labelled groups, and the exclusion search stays local to Data.
- [ ] Rebuild Data as compact blocks: export current activity, collapsed/compact excluded activity with restore actions, and a visually distinct destructive local-data section. Place headings before controls and maintain consistent spacing at desktop and narrow widths.
- [ ] Adjust global layout rules for the monthly timeline, ledger columns, action bar, card grids, and page intros. Use responsive grid/flex sizing and overflow-safe numeric columns. Do not use fixed empty-height spacers.
- [ ] Add e2e coverage for no first-run flash after tab navigation, search/filter isolation between tabs, protected-PDF password prompt using a synthetic fixture, select-all then categorise exact filtered rows, no action with zero selection, and default comparison period selection.
- [ ] Run the full API suite: `pytest apps/api/tests`. Run web quality gates: `npm --prefix apps/web run lint`, `npm --prefix apps/web test -- --run`, and `npm --prefix apps/web run test:e2e`.
- [ ] Build and smoke test locally: `docker compose up --build -d`; verify health endpoints and exercise the synthetic demo without printing any transaction data; then `docker compose down` only if it was not already serving the user's local session.
- [ ] Inspect `git diff --check`, confirm no source statement, password, database volume, or `.DS_Store` is staged, then commit: `polish spending workspace`

## Final verification

- [ ] Re-read `docs/superpowers/specs/2026-08-26-spending-workspace-redesign.md` and check every acceptance criterion against an automated test or a manual local smoke test.
- [ ] Verify imported PDF, locked PDF, CSV, synthetic demo, no-data, no-balance, no-review, and insufficient-history compare states.
- [ ] Verify the Git history contains small direct commits only and the working tree has no task-related uncommitted changes.
