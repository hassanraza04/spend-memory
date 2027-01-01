# Statement reading coverage

How many statement layouts the importer reads, measured on made-up statements. No real bank statement was used, so these numbers do not show that any particular bank works.

Each layout is drawn at random: column names, order and spacing, date and number formats, fonts, page breaks, wrapped descriptions, ruled lines and balance style. The same layouts are then drawn without a balance column, as credit cards, and without naming a currency. These layouts were measured once, after the last change to the reader.

### Accounts with a running balance

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,789 of 4,789 (100%) | 0 | 0 | 0 |
| Clean scan, 200 dpi | 40 | 35 | 1 | 628 of 658 (95.4%) | 3 | 48 | 0 |
| Scan tilted by 1.5 degrees | 40 | 36 | 0 | 645 of 658 (98.0%) | 3 | 31 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 24 | 4 | 573 of 658 (87.0%) | 8 | 81 | 0 |

### Accounts without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,789 of 4,789 (100%) | 0 | 12 | 0 |
| Clean scan, 200 dpi | 40 | 30 | 4 | 568 of 658 (86.3%) | 1 | 27 | 1 |
| Scan tilted by 1.5 degrees | 40 | 28 | 2 | 592 of 658 (89.9%) | 7 | 30 | 2 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 22 | 3 | 552 of 658 (83.8%) | 9 | 93 | 5 |

### Credit cards, without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 299 | 1 | 4,768 of 4,789 (99.5%) | 0 | 111 | 0 |
| Clean scan, 200 dpi | 40 | 31 | 1 | 618 of 658 (93.9%) | 8 | 17 | 2 |
| Scan tilted by 1.5 degrees | 40 | 31 | 1 | 616 of 658 (93.6%) | 4 | 27 | 1 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 16 | 4 | 510 of 658 (77.5%) | 13 | 82 | 3 |

### Accounts that do not name their currency

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,789 of 4,789 (100%) | 0 | 0 | 0 |
| Clean scan, 200 dpi | 40 | 35 | 3 | 601 of 658 (91.3%) | 1 | 27 | 0 |
| Scan tilted by 1.5 degrees | 40 | 37 | 1 | 629 of 658 (95.5%) | 1 | 32 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 26 | 2 | 588 of 658 (89.3%) | 15 | 81 | 1 |

How to read the columns:

- **Fully read**: every row of the statement is exactly right and no extra row was added. Some of those rows can still be held for review.
- **Rows exactly right**: the date, signed amount and currency all match. Rows of refused statements count as not read.
- **Rows lost**: missing from a statement that was otherwise accepted, with no misread row sharing their date or amount. Nothing warns about these unless the running balance shows a gap.
- **Rows held for review**: imported as doubtful and kept out of totals until accepted. Many of them are correct.
- **Wrong rows not flagged**: a wrong date, amount or sign that looked right to the importer.

## Limits

- The layouts come from the same generator that was used while building the reader. It draws tidy tables, so a real bank can still print something it has never met.
- A running balance is the strongest check. Without one, a digit that OCR misreads as another digit cannot be noticed.
- The currency in the last table was supplied after the importer asked for it, as the import screen does.
- The generator cannot draw amounts or columns in a second currency, adverts that name another currency, summary lines such as a credit limit below the rows, or a stray date as the only clue to the year. Those have tests, but these figures say nothing about them. Nor do they cover bank CSV exports.
- Screenshots and lists from banking apps that have no table are not supported. They are refused with a reason.

## Measure it again

These two commands gave the figures above. The first one fills the text PDF rows and the second one the scan rows.

```sh
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 30000 --layouts 300 --conditions "text PDF" --output text.json
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 30000 --layouts 40 --conditions "clean scan" "tilted scan" "poor scan" --output scans.json
```

Use a new `--first-seed` after changing the reader. [statement_coverage.json](statement_coverage.json) holds both reports and lists every statement that was not fully read.
