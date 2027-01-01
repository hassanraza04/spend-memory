# Statement reading coverage

How many statement layouts the importer reads, measured on made-up statements. No real bank statement was used, so these numbers do not show that any particular bank works.

Each layout is drawn at random: column names, order and spacing, date and number formats, fonts, page breaks, wrapped descriptions, ruled lines and balance style. The same layouts are then drawn without a balance column, as credit cards, and without naming a currency. These layouts were measured once, after the last change to the reader.

### Accounts with a running balance

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 299 | 0 | 4,769 of 4,772 (99.9%) | 0 | 3 | 0 |
| Clean scan, 200 dpi | 40 | 31 | 0 | 668 of 683 (97.8%) | 1 | 45 | 0 |
| Scan tilted by 1.5 degrees | 40 | 34 | 0 | 675 of 683 (98.8%) | 1 | 41 | 1 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 21 | 2 | 622 of 683 (91.0%) | 8 | 120 | 0 |

### Accounts without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,772 of 4,772 (100%) | 0 | 29 | 0 |
| Clean scan, 200 dpi | 40 | 26 | 2 | 624 of 683 (91.3%) | 3 | 33 | 2 |
| Scan tilted by 1.5 degrees | 40 | 28 | 2 | 648 of 683 (94.8%) | 2 | 19 | 2 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 20 | 3 | 594 of 683 (86.9%) | 15 | 58 | 3 |

### Credit cards, without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 299 | 1 | 4,764 of 4,772 (99.8%) | 0 | 162 | 0 |
| Clean scan, 200 dpi | 40 | 21 | 2 | 607 of 683 (88.8%) | 5 | 89 | 1 |
| Scan tilted by 1.5 degrees | 40 | 23 | 1 | 636 of 683 (93.1%) | 4 | 79 | 3 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 14 | 3 | 556 of 683 (81.4%) | 17 | 148 | 4 |

### Accounts that do not name their currency

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 299 | 0 | 4,769 of 4,772 (99.9%) | 0 | 3 | 0 |
| Clean scan, 200 dpi | 40 | 33 | 0 | 671 of 683 (98.2%) | 3 | 37 | 0 |
| Scan tilted by 1.5 degrees | 40 | 33 | 1 | 662 of 683 (96.9%) | 1 | 27 | 1 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 21 | 2 | 634 of 683 (92.8%) | 7 | 102 | 0 |

How to read the columns:

- **Rows exactly right**: the date, signed amount and currency all match. Rows of refused statements count as not read.
- **Rows lost**: missing from a statement that was otherwise accepted. Nothing warns about these unless the running balance shows a gap.
- **Rows held for review**: imported as doubtful and kept out of totals until accepted. Many of them are correct.
- **Wrong rows not flagged**: a wrong date, amount or sign that looked right to the importer.

## Limits

- The layouts come from the same generator that was used while building the reader. It draws tidy tables, so a real bank can still print something it has never met.
- A running balance is the strongest check. Without one, a digit that OCR misreads as another digit cannot be noticed.
- The currency in the last table was supplied after the importer asked for it, as the import screen does.
- Bank CSV exports, tables in several currencies and foreign amount columns have tests, but are not measured here.
- Screenshots and lists from banking apps that have no table are not supported. They are refused with a reason.

## Measure it again

```sh
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 13000 --layouts 40 --output coverage.json
```

Use a new `--first-seed` after changing the reader. [statement_coverage.json](statement_coverage.json) lists every statement that was not fully read.
