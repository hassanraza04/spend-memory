# Statement reading coverage

How many statement layouts the importer reads, measured on made-up statements. No real bank statement was used, so these numbers do not show that any particular bank works.

Each layout is drawn at random: column names, order and spacing, date and number formats, fonts, page breaks, wrapped descriptions, ruled lines and balance style. The same layouts are then drawn without a balance column, as credit cards, and without naming a currency. The random layouts were new to the reader. Their first run found one heading that text PDFs misread. That was fixed and everything was measured again, and no scan figure changed.

### Accounts with a running balance

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,907 of 4,907 (100%) | 0 | 1 | 0 |
| Clean scan, 200 dpi | 40 | 39 | 0 | 647 of 648 (99.8%) | 0 | 6 | 0 |
| Scan tilted by 1.5 degrees | 40 | 40 | 0 | 648 of 648 (100%) | 0 | 6 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 36 | 0 | 638 of 648 (98.4%) | 0 | 52 | 0 |
| Phone photo, tilted, with a shadow | 40 | 38 | 0 | 645 of 648 (99.5%) | 0 | 21 | 0 |

### Accounts without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,907 of 4,907 (100%) | 0 | 37 | 0 |
| Clean scan, 200 dpi | 40 | 38 | 0 | 644 of 648 (99.3%) | 0 | 20 | 0 |
| Scan tilted by 1.5 degrees | 40 | 39 | 0 | 647 of 648 (99.8%) | 0 | 21 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 31 | 0 | 634 of 648 (97.8%) | 2 | 60 | 1 |
| Phone photo, tilted, with a shadow | 40 | 36 | 0 | 644 of 648 (99.3%) | 0 | 54 | 0 |

### Credit cards, without a balance column

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 298 | 2 | 4,879 of 4,907 (99.4%) | 0 | 102 | 0 |
| Clean scan, 200 dpi | 40 | 37 | 1 | 638 of 648 (98.4%) | 0 | 18 | 0 |
| Scan tilted by 1.5 degrees | 40 | 38 | 1 | 639 of 648 (98.6%) | 0 | 15 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 28 | 1 | 619 of 648 (95.5%) | 1 | 62 | 0 |
| Phone photo, tilted, with a shadow | 40 | 35 | 2 | 615 of 648 (94.9%) | 0 | 11 | 0 |

### Accounts that do not name their currency

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 300 | 300 | 0 | 4,907 of 4,907 (100%) | 0 | 1 | 0 |
| Clean scan, 200 dpi | 40 | 40 | 0 | 648 of 648 (100%) | 0 | 3 | 0 |
| Scan tilted by 1.5 degrees | 40 | 40 | 0 | 648 of 648 (100%) | 0 | 5 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 40 | 32 | 0 | 632 of 648 (97.5%) | 0 | 55 | 0 |
| Phone photo, tilted, with a shadow | 40 | 38 | 0 | 645 of 648 (99.5%) | 0 | 20 | 0 |

### Layouts described for banks in Pakistan and the UAE

Six fixed layouts with column names and order taken from public descriptions, such as a guide by Allied Bank. They include Arabic names, mirrored columns and amounts in whole rupees. The reader was built while looking at these six, so the table shows that they work and does not predict how others will do.

| Input | Statements | Fully read | Refused | Rows exactly right | Rows lost | Rows held for review | Wrong rows not flagged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Text PDF | 6 | 6 | 0 | 180 of 180 (100%) | 0 | 0 | 0 |
| Clean scan, 200 dpi | 6 | 5 | 0 | 179 of 180 (99.4%) | 0 | 1 | 0 |
| Scan tilted by 1.5 degrees | 6 | 6 | 0 | 180 of 180 (100%) | 0 | 0 | 0 |
| Poor scan, 150 dpi, blurred and noisy | 6 | 6 | 0 | 180 of 180 (100%) | 0 | 5 | 0 |
| Phone photo, tilted, with a shadow | 6 | 6 | 0 | 180 of 180 (100%) | 0 | 0 | 0 |

How to read the columns:

- **Fully read**: every row of the statement is exactly right and no extra row was added. Some of those rows can still be held for review.
- **Rows exactly right**: the date, signed amount and currency all match. Rows of refused statements count as not read.
- **Rows lost**: missing from a statement that was otherwise accepted, with no misread row sharing their date or amount. Nothing warns about these unless the running balance shows a gap.
- **Rows held for review**: imported as doubtful and kept out of totals until accepted. Many of them are correct.
- **Wrong rows not flagged**: a wrong date, amount or sign that looked right to the importer.

## Limits

- The layouts come from the same generator that was used while building the reader. It draws tidy tables, so a real bank can still print something it has never met.
- A running balance is the strongest check. Without one, every date and amount on a scan is read up to four times, and held unless enough readings agree. A digit that is misread the same way each time still cannot be noticed.
- Scans of Arabic column names are not read, because only English OCR is installed. Such a scan needs a running balance, which shows what each column is.
- A scan of 40 dense pages took about two minutes on four cores, and OCR stops after two and a half. A slower computer may refuse a scan that long.
- For accounts that do not name their currency, it was supplied after the importer asked for it, as the import screen does.
- The generator cannot draw amounts or columns in a second currency, adverts that name another currency, summary lines such as a credit limit below the rows, or a stray date as the only clue to the year. Those have tests, but these figures say nothing about them. Nor do they cover bank CSV exports.
- Screenshots and lists from banking apps that have no table are not supported. They are refused with a reason.

## Measure it again

These two commands gave the figures above. The first one fills the text PDF rows and the second one the scan rows.

```sh
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 70000 --layouts 300 --conditions "text PDF" --output text.json
PYTHONPATH=apps/api:. uv run python -m evaluations.statement_coverage \
  --first-seed 70000 --layouts 40 --conditions "clean scan" "tilted scan" "poor scan" "phone photo" --output scans.json
```

Use a new `--first-seed` after changing the reader. [statement_coverage.json](statement_coverage.json) holds both reports and lists every statement that was not fully read.
