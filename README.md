# Spend Memory

Spend Memory turns bank statements into a searchable transaction history on your own computer. Every transaction can be traced to the statement row it came from.

![Monthly overview using demo data](docs/images/this-month.png)

It is a portfolio project, not a production financial service. Statements are parsed and stored locally. There are no accounts, bank connections, cloud storage or hosted models.

## What it does

- Imports statements from PDFs, scans and bank CSV exports, including password-protected PDFs.
- Uses the running balance to check amounts and signs.
- Holds doubtful entries for review, with the reason. They stay out of totals until you accept them, and any decision can be moved back.
- Searches by description, account, category, amount, date and currency.
- Groups merchants and people, and lets you correct names and categories.
- Flags recurring payments, possible duplicates and unusual spending.
- Compares a month with the one before and shows what drove the change.
- Exports your transactions as CSV.

| Search and filter activity | Trace an entry to its source row |
| --- | --- |
| ![Activity list](docs/images/activity.png) | ![Source evidence for one transaction](docs/images/source-evidence.png) |

This made-up statement has no running balance, so its entries wait for a decision:

![Entries held for review, with one already accepted](docs/images/needs-review.png)

All screenshots use made-up data.

## Supported statements

Import works by layout, not by bank. **No real bank statement has been tested**, so this table does not promise that a particular bank works.

| Input | Support |
| --- | --- |
| Text PDF with a transaction table | Yes, with or without a running balance. Common column names, date formats and number formats are recognised. |
| Scanned PDF with a transaction table | Yes, through local OCR, in English. Expect some misread, held or missing rows. |
| Credit card statement with a transaction table | Yes |
| Bank CSV export | Yes, with common column names and any delimiter. Tested, but not part of the accuracy figures. |
| Spend Memory CSV | Yes, in the [documented format](sample_data/DATASET.md#canonical-csv-format). AED and PKR only. |
| Statement that does not name its currency | Yes. The app asks you to choose one. |
| Screenshots and app lists without a table | No |

Files can be up to 20 MB, and scans up to 40 pages. A statement that cannot be read is refused with a reason.

Know these limits before relying on a total:

- Without a running balance, every entry waits for review and counts in no total until you accept it. This includes most credit card statements and Spend Memory CSV files. You can accept a whole statement at once.
- Scans can lose rows. Without a balance column, a lost row or a misread digit can go unnoticed.
- The amount in the oldest row is not checked unless the statement prints an earlier balance.
- An entry whose printed balance does not add up waits for review. The rest of the statement still counts.

[Adding a parser](docs/adding-a-parser.md) explains how to support another layout.

## Run it

You need Docker with the Compose plugin.

```sh
git clone https://github.com/hassanraza04/spend-memory.git
cd spend-memory
docker compose up --build -d
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000) and choose **Explore the synthetic demo**, or **Import a statement** to use your own file. To add more statements later, choose **Import** at the top of any screen. Clear the demo before importing personal statements.

`docker compose down` stops the app and keeps your data. `make clean-demo` also deletes the data volume, including any statements you imported.

## How it works

```mermaid
flowchart LR
  file["CSV or PDF"] --> checks["File checks"]
  checks --> worker["Isolated parser process"]
  worker --> raw["Raw rows in DuckDB"]
  raw --> dbt["Balance and quality checks in dbt"]
  dbt --> trusted["Trusted transactions"]
  dbt --> held["Held for review"]
  held -->|accepted| trusted
  held --> api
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

There is no accuracy figure for real statements. These results come from randomly drawn, made-up layouts, produced by the same generator used while building the reader. Each text PDF figure covers 300 statements (4,907 rows), and each scan figure covers 40 statements (648 rows).

Rows read exactly right, counting date, signed amount and currency. Percentages are rounded down.

| Statement type | Text PDF | Clean scan | Tilted scan | Poor scan | Phone photo |
| --- | ---: | ---: | ---: | ---: | ---: |
| Account with a running balance | 100% | 99.8% | 100% | 98.4% | 99.5% |
| Account without a balance column | 100% | 99.3% | 99.8% | 97.8% | 99.3% |
| Credit card without a balance column | 99.4% | 98.4% | 98.6% | 95.5% | 94.9% |
| Account that does not name its currency | 100% | 100% | 100% | 97.5% | 99.5% |

Rows from refused statements count as not read. Scans can still go wrong without a warning. Over all 10,368 scanned rows, 1 was wrong and not flagged, and 3 were missing. The text PDF tests had no lost rows and no unflagged wrong rows. The [coverage report](evaluations/artifacts/STATEMENT_COVERAGE.md) has every count, the limits and the commands to measure it again.

Merchant matching, recurring payments, duplicates and search have only small hand-written checks of 3 to 5 records. The [evaluation report](evaluations/artifacts/REPORT.md) lists them. They catch regressions and do not measure accuracy.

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
apps/api/      API, statement readers, storage and tests
apps/web/      web interface and browser tests
analytics/     dbt models and reconciliation tests
evaluations/   evaluation scripts and reports
sample_data/   synthetic statements and expected results
docs/          design and privacy notes
```

Do not commit real statements, exports or screenshots of personal data.

## Licence

[MIT](LICENSE)
