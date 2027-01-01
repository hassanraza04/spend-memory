# Statement reading coverage

How many statement layouts the importer reads, measured on made-up statements. No real bank statement was used, so these numbers do not show that any particular bank works.

Each layout is drawn at random: column names, order and spacing, date and number formats, fonts, page breaks, wrapped descriptions, ruled lines and balance style. The layouts below were measured once, after the last change to the reader. They come from the same generator as the layouts used while building it, so a real bank can still print something it has never met.

| Input | Statements | Fully read | Refused with a reason | Rows exactly right | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,695 of 4,695 (100%) | 0 |
| Clean scan, 200 dpi | 40 | 34 | 0 | 602 of 611 (98.5%) | 0 |
| Scan tilted by 1.5 degrees | 40 | 33 | 1 | 595 of 611 (97.4%) | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 29 | 4 | 547 of 611 (89.5%) | 1 |

A row is exactly right when its date, signed amount and currency all match. A row that disagrees with the running balance, or that OCR could not finish, is imported as doubtful instead of being trusted. Statements without a running balance have no such check.

Not supported: screenshots and lists from banking apps that have no table. They are refused with a reason.

## Measure it again

```sh
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 2000 --layouts 40 --output coverage.json
```

Use a new `--first-seed` after changing the reader. [statement_coverage.json](statement_coverage.json) lists every statement that was not fully read.
