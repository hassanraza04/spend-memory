import pytest
from spend_memory.ingestion.parsers.bank_csv import BankCsvParser
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError

# Each export uses a column arrangement that banks offer. All rows are made up.
EXPORTS = {
    "signed amount": (
        ("Date,Description,Amount,Currency,Balance\n"
        "2026-01-05,COFFEE SHOP,-4.50,GBP,95.50\n"
        "2026-01-06,SALARY,1000.00,GBP,1095.50\n"),
        [("2026-01-05", "-450", "GBP"), ("2026-01-06", "100000", "GBP")],
    ),
    "debit and credit columns": (
        ("Transaction Date,Transaction Type,Sort Code,Account Number,"
        "Transaction Description,Debit Amount,Credit Amount,Balance\n"
        "05/01/2026,DEB,'11-22-33,12345678,COFFEE SHOP,4.50,,95.50\n"
        "16/01/2026,FPI,'11-22-33,12345678,SALARY,,1000.00,1095.50\n"),
        [("2026-01-05", "-450", "GBP"), ("2026-01-16", "100000", "GBP")],
    ),
    "month first with direction word": (
        ("Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        "DEBIT,01/05/2026,COFFEE SHOP,-4.50,DEBIT_CARD,95.50,,\n"
        "CREDIT,01/16/2026,SALARY,1000.00,ACH_CREDIT,1095.50,,\n"),
        [("2026-01-05", "-450", "USD"), ("2026-01-16", "100000", "USD")],
    ),
    "preamble, semicolons and decimal comma": (
        ("Kontoauszug;IBAN DE89370400440532013000\n\n"
        "Booking Date;Value Date;Payee;Amount;Currency\n"
        '05.01.2026;05.01.2026;"COFFEE; SHOP";-1.004,50;EUR\n'
        "16.01.2026;16.01.2026;SALARY;1.000,00;EUR\n"),
        [("2026-01-05", "-100450", "EUR"), ("2026-01-16", "100000", "EUR")],
    ),
    "reverted rows": (
        ("Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
        "CARD_PAYMENT,Current,2026-01-05 10:00:00,2026-01-06 11:00:00,COFFEE,-4.50,0.00,AED,COMPLETED,95.50\n"
        "CARD_PAYMENT,Current,2026-01-07 10:00:00,,TAXI,-9.00,0.00,AED,REVERTED,\n"),
        [("2026-01-06", "-450", "AED")],
    ),
    "amount with a Dr/Cr column": (
        ("Txn Date,Narration,Amount (PKR),Dr/Cr\n"
        '05-Jan-2026,COFFEE SHOP,"1,004.50",DR\n'
        '06-Jan-2026,SALARY,"10,000.00",CR\n'),
        [("2026-01-05", "-100450", "PKR"), ("2026-01-06", "1000000", "PKR")],
    ),
    "card where charges are positive": (
        ("Date,Description,Card Member,Amount (USD)\n"
        "01/15/2026,COFFEE SHOP,A PERSON,4.50\n"
        "01/20/2026,AUTOPAY PAYMENT RECEIVED - THANK YOU,A PERSON,-100.00\n"),
        [("2026-01-15", "-450", "USD"), ("2026-01-20", "10000", "USD")],
    ),
    "several currencies": (
        ("Date,Description,Amount,Currency\n"
        "2026-01-05,COFFEE SHOP,-4.50,AED\n"
        "2026-01-06,RAMEN,-900,JPY\n"),
        [("2026-01-05", "-450", "AED"), ("2026-01-06", "-900", "JPY")],
    ),
    "no header row": (
        '05/01/2026,COFFEE SHOP,-4.50\n16/01/2026,SALARY,"1,000.00"\n',
        [("2026-01-05", "-450", "GBP"), ("2026-01-16", "100000", "GBP")],
    ),
}  # fmt: skip


def _read(document: bytes, currency: str | None = None) -> list[tuple]:
    parser = BankCsvParser(currency)
    return [
        (row.normalized_date_text, row.normalized_amount_text, row.currency_text)
        for row in parser.parse(document)
    ]


def _error(text: str) -> ParserErrorCode:
    with pytest.raises(StatementParserError) as error:
        BankCsvParser().parse(text.encode())
    return error.value.code


# These exports never name their currency, so the person importing them must.
SUPPLIED_CURRENCY = {
    "debit and credit columns": "GBP",
    "month first with direction word": "USD",
    "no header row": "GBP",
}


@pytest.mark.parametrize("name", EXPORTS)
def test_reads_common_export_shapes(name: str) -> None:
    text, expected = EXPORTS[name]

    assert _read(text.encode(), SUPPLIED_CURRENCY.get(name)) == expected


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_reads_spreadsheet_encodings_and_line_endings(encoding: str, newline: str) -> None:
    text = "Date,Description,Amount (£)\n2026-01-05,CAFÉ,-4.50\n2026-01-06,PAY,10.00\n"

    rows = BankCsvParser().parse(text.replace("\n", newline).encode(encoding))

    assert [(row.description_text, row.normalized_amount_text) for row in rows] == [
        ("CAFÉ", "-450"),
        ("PAY", "1000"),
    ]


def test_keeps_the_source_row_and_account() -> None:
    row = BankCsvParser().parse(EXPORTS["debit and credit columns"][0].encode())[0]

    assert (row.source_row, row.raw_account_identity) == (2, "12345678")
    assert row.description_text == "COFFEE SHOP"
    assert row.amount_text == "4.50"
    assert row.raw_balance_text == "95.50"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("name,colour\napple,red\n", ParserErrorCode.NO_TABLE),
        ("Date,Description,Amount\n", ParserErrorCode.NO_TRANSACTIONS),
        ("Date,Description,Amount\n2026-01-05,COFFEE,-4.50\n", ParserErrorCode.CURRENCY_NOT_FOUND),
        (
            "Date,Description,Amount (AED)\n2026-01-05,COFFEE,4.50\n",
            ParserErrorCode.DIRECTION_NOT_FOUND,
        ),
        ("Date,Description,Amount (AED)\nsoon,COFFEE,lots\n", ParserErrorCode.ROWS_UNREADABLE),
    ],
)
def test_says_why_a_file_cannot_be_read(text: str, code: ParserErrorCode) -> None:
    assert _error(text) is code
