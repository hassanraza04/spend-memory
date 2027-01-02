# Architecture

Spend Memory is a local monorepo. A Next.js web app talks only to a FastAPI service on the same device. The API stores data in DuckDB and a local document directory. No financial data is sent to a cloud service.

```mermaid
flowchart TD
  file["Untrusted local statement"] --> ingress["IngestionService"]
  ingress --> parser["Spawned parser or OCR worker"]
  parser --> storage["Source document + raw transaction rows"]
  storage --> checks["Verification views, built by dbt"]
  checks --> trusted["analytics.mart_transactions"]
  checks --> held["analytics.mart_unverified_transactions"]
  held --> decision["Accept or dismiss"]
  decision --> checks
  trusted --> enrichment["Local annotations and review candidates"]
  held --> api
  trusted --> api["Versioned local API"]
  api --> ui["Next.js interface"]
```

## Import boundary

`IngestionService.import_document` is the only production entry point for statement bytes. It validates the file before parser selection. Parser selection and extraction run in spawned workers with time, file-descriptor, transaction-count, and platform-appropriate memory limits. The repository receives typed source-faithful rows only after that boundary succeeds.

An exact retry is idempotent through the document SHA-256 and parser identity. A parser version change is intentionally a new import run. Corrections and review decisions are copied to the rows of the new run that have the same page, printed text, date, amount, and currency. Imports, raw rows, and source locations are immutable.

## Trusted-data boundary

dbt derives canonical amounts, directions, reconciliation controls, and analytics marts. Product totals, search, lenses, comparisons, and charts read `analytics.mart_transactions`, never an unreconciled raw import.

Each printed balance is compared with the previous one plus every amount in between, so rows without their own balance are covered by the next one. A row that no later balance covers is held. The amount in the first row cannot be checked, because statements rarely give the importer an opening balance; that row is trusted when the next printed balance follows from it.

Each row is judged on its own evidence. A failed balance check holds that row, and any row without a printed balance that it leaves uncovered. Rows whose own balances follow from each other still count. Where a statement prints no balance at all, rows count in totals with the status `unchecked`, unless the reading itself was doubtful. Moving a decision back to review clears it, so a row that needs no review then counts. Held rows are listed in `analytics.mart_unverified_transactions` with a reason and stay out of every total. Accepting a row moves it into the trusted mart. Rows without a readable date, description, currency, or amount cannot be accepted, only dismissed. Every decision stays listed under Needs review, where it can be moved back.

The models are views, so imports and decisions appear without a dbt run. dbt runs when the analytics sources change or the workspace is new, normally in the background at startup.

## Enrichment boundary

Confirmed merchant aliases, category assignments, and counterparties are local annotations. Recurring payments, possible duplicates, and unusual spend are review candidates. None of these changes a raw source value, a canonical amount, or a financial total.

Recurring candidates use immutable generations. Membership is validated before a single active-generation pointer changes, so a failed refresh keeps the previous local evidence available.

## API and interface boundary

The API is versioned under `/api/v1`, binds to `127.0.0.1`, uses strict request and response contracts, and returns safe error envelopes. Reads run beside imports. Writes take turns, and only a dbt build or a data deletion needs the database to itself. A filesystem lock keeps other local processes out. Browser-originated mutations must come from the local web app.

The web app keeps route state in the URL and only harmless preferences in browser storage. It displays formatted money but performs no monetary arithmetic. Every transaction can be traced to its source document and location.

## Why this shape

The design separates facts from interpretations. It makes imports auditable, lets people correct ambiguous names without rewriting statements, and keeps exact calculations deterministic. The extra boundaries also make it practical to add a statement format without changing storage, analytics, or the interface contract.
