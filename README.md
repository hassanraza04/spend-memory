# Spend Memory

Spend Memory turns bank statements into a searchable transaction history on your own computer. Every total links back to the statement rows behind it.

![Monthly overview using demo data](docs/images/this-month.png)

It is a portfolio project, not a production financial service. Statements are parsed and stored locally. There are no accounts, bank connections, cloud storage or hosted models.

## What it does

- Imports supported CSV and PDF statements, including password-protected PDFs.
- Checks each import against running balances or known control totals. Only reconciled transactions count towards totals.
- Searches by description, account, category, amount, date and currency.
- Groups merchants and people, and lets you correct names and categories.
- Flags recurring payments, possible duplicates and unusual spending for review.
- Compares two months and lists the transactions behind the change.
- Exports the current view as CSV.

| Search and filter activity | Trace an entry to its source row |
| --- | --- |
| ![Activity list](docs/images/activity.png) | ![Source evidence for one transaction](docs/images/source-evidence.png) |

All screenshots use the synthetic demo data in this repository.

## Supported statements

| Source | Format | Currency | Status |
| --- | --- | --- | --- |
| UBL account statement | PDF with selectable text | PKR | Supported for one layout: `DATE`, `PARTICULARS`, `DEBIT`, `CREDIT`, `BALANCE` headers on every page. Tested with generated statements. |
| Spend Memory CSV | CSV with the [documented columns](sample_data/DATASET.md#canonical-csv-format) | AED, PKR | Supported |
| Synthetic AED statement | PDF | AED | Demo fixture only |
| Synthetic PKR statement | PDF | PKR | Demo fixture only |
| Other banks' PDFs | PDF | Any | Not supported yet |
| Other banks' CSV exports | CSV | Any | Not supported yet |
| Scanned statements | Image-only PDF | Any | Not supported yet. OCR currently runs only on one demo fixture. |

An imported statement also needs an account number and a balance column that adds up. Without them the import can succeed but its transactions stay out of the activity view.

[Adding a parser](docs/adding-a-parser.md) explains how to support another layout.

## Run it

You need Docker with the Compose plugin.

```sh
git clone https://github.com/hassanraza04/spend-memory.git
cd spend-memory
docker compose up --build -d
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000) and choose **Explore the synthetic demo**, or **Import a statement** to use your own file. Clear the demo before importing personal statements.

`docker compose down` stops the app and keeps your data. `make clean-demo` also deletes the data volume, including any statements you imported.

## How it works

```mermaid
flowchart LR
  file["CSV or PDF"] --> checks["File checks"]
  checks --> worker["Isolated parser process"]
  worker --> raw["Raw rows in DuckDB"]
  raw --> dbt["dbt reconciliation"]
  dbt --> trusted["Trusted transactions"]
  trusted --> enrich["Merchant, recurring and duplicate rules"]
  trusted --> api["FastAPI"]
  enrich --> api
  api --> web["Next.js"]
```

- **Untrusted files stay contained.** Parsing runs in a separate process with time, memory and file limits.
- **Raw rows never change.** Corrections are stored beside the original text, so each value can be traced to its page and row.
- **Money is exact.** Amounts are integers in minor units, with no floating point. Currencies are never combined.
- **Suggestions stay separate.** Matching rules can label or flag a transaction but cannot change its amount.

Built with Python 3.12, FastAPI, DuckDB, dbt, PyMuPDF, Tesseract, Next.js, React and TypeScript.

More detail: [architecture](docs/architecture.md), [data model](docs/data-model.md), [privacy](docs/privacy.md), [threat model](docs/threat-model.md) and [design decisions](docs/adr).

## Accuracy

There is no accuracy figure for real bank statements. The [evaluation report](evaluations/artifacts/REPORT.md) uses made-up data only, and each score should be read with its sample size.

| Check | Sample | Result |
| --- | --- | --- |
| Statement extraction | 864 generated transactions in 3 files, in layouts the parsers were written for | All fields and amounts match |
| Merchant matching | 4 hand-written descriptors | All match |
| Recurring payments | 1 monthly series of 3 payments | Found |
| Duplicates | 1 duplicate pair among 3 payments | Found |
| Search | 50 queries over 5 transactions | All return the expected result |

These checks catch regressions. They do not predict how well the app reads a new bank's statement. OCR accuracy is not measured.

Regenerate the report with:

```sh
PYTHONPATH=apps/api:. uv run python -m evaluations.generate --output evaluations/artifacts
```

## Development

Source development needs Python 3.12, [uv](https://docs.astral.sh/uv/), Node 24, pnpm and Tesseract.

```sh
uv sync --locked
pnpm install --frozen-lockfile
pnpm --dir apps/web exec playwright install chromium
```

```sh
make lint    # Ruff and ESLint
make test    # API and web tests
make e2e     # browser tests with synthetic data
```

```text
apps/api/      API, parsers, storage and tests
apps/web/      web interface and browser tests
analytics/     dbt models and reconciliation tests
evaluations/   evaluation script and report
sample_data/   synthetic statements and expected results
docs/          design and privacy notes
```

Do not commit real statements, exports or screenshots of personal data.

## Licence

[MIT](LICENSE)
