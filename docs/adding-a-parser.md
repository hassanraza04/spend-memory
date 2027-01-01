# Adding a parser

Spend Memory parses statements only on the local device. A parser turns one supported document into source-faithful `ParsedRawTransaction` rows. It does not calculate balances, resolve merchants, or write to storage.

1. Add a picklable parser with a stable `parser_id`, `version`, `can_parse`, `parse`, and `ParserCapabilities` value.
2. Keep dates, descriptions, and amounts as source text. When a statement uses decimal display amounts, retain that source amount and put its exact signed integer-minor-unit form in `normalized_amount_text`. Supply account identity, source page or row, and a safe `StatementParserError` for malformed input.
3. Add a `ParserFixture` and run `assert_parser_conforms(parser, fixture)` in `apps/api/tests/test_parser_conformance.py`.
4. Register a supported parser in `get_ingestion_service`. The only production entry point for document bytes is `IngestionService.import_document`.

Start with a synthetic fixture that covers dates, debit and credit amounts, account identity, source locations, malformed input, and the expected transaction count. Run the focused conformance test before the full suite:

```sh
uv run pytest apps/api/tests/test_parser_conformance.py -q
```

Parser selection and parsing run in the existing isolated worker. The repository only receives typed rows after validation. Do not call storage methods directly from a parser and do not add canonical amount fields to parser output.

Receipt-image and transaction-screenshot fixture adapters are intentionally experimental. Their capability metadata sets `experimental=True`, so `ParserRegistry` excludes them even when they are manually supplied. Keep new experimental adapters out of the default registry until their safe ingress rules and synthetic conformance coverage are approved.

The import screen can preview recognized synthetic CSV source rows before a user confirms import. It is a display-only preview. The local API validates and parses the chosen file again at import time, and it never silently corrects a row.

## Check the general readers first

Most banks do not need a parser of their own. Two general readers handle any layout that has a transaction table:

- `statement-table-pdf` reads text PDFs and scans. It finds the column names, lines up the numbers under them, and uses the running balance to confirm the layout and the sign of each amount.
- `bank-csv` reads CSV exports with any delimiter and common column names.

Both keep the printed text and also store `normalized_date_text` (ISO date) and `normalized_amount_text` (signed minor units). A row that could be misread gets an `extraction_confidence` of 0.5 or less, which holds it for review. Prefer that to a cleverer guess, and never drop a row. A statement that cannot be read raises a `StatementParserError` whose code says why, and the import screen shows that reason.

If a bank uses a column name the readers do not know, add it to `VOCABULARY` in `ingestion/columns.py`. If the layout itself is new, add a made-up copy of it to `evaluations/statement_layouts.py`, then fix the reader until the test passes. [The coverage report](../evaluations/artifacts/STATEMENT_COVERAGE.md) says what is measured and how to run it again.

Never add a real statement to the repository.
