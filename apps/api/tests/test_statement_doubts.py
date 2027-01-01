"""Ordinary statements that could be read wrongly without anyone noticing."""

from __future__ import annotations

import fitz
import pytest
from spend_memory.ingestion.parsers.bank_csv import BankCsvParser
from spend_memory.ingestion.parsers.statement_pdf import StatementTablePdfParser
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError
from spend_memory.ingestion.statement import TableRow, build_transactions
from spend_memory.ingestion.table import Page, Word, read_tables
from spend_memory.ingestion.values import find_currency

ABOVE = ("Account Number: 111222333", "Currency: AED", "")
NAMES = ("Date", "Description", "Debit", "Credit")
ROWS = (
    ("13/01/2026", "GROCER", "10.00", ""),
    ("14/01/2026", "SALARY", "", "50.00"),
    ("15/01/2026", "FUEL", "12.00", ""),
    ("16/01/2026", "RENT", "40.00", ""),
)
WITH_BALANCE = tuple(
    (*row, balance) for row, balance in zip(ROWS, ("90.00", "140.00", "128.00", "88.00"), strict=True)
)

Line = str | tuple[str, ...]


def _pdf(*lines: Line, places: tuple[int, ...] = (40, 110, 300, 390, 480)) -> bytes:
    document = fitz.open()
    page = document.new_page()
    for number, line in enumerate(lines):
        cells = (line,) if isinstance(line, str) else line
        for x, cell in zip(places, cells, strict=False):
            page.insert_text((x, 50 + 18 * number), cell, fontsize=9)
    return document.tobytes()


def _read(document: bytes, currency: str | None = None) -> list[tuple[str, str | None, str | None, bool]]:
    """Each row's description, date, amount, and whether it is held for review."""
    rows = StatementTablePdfParser(currency=currency).parse(document)
    return [
        (
            row.description_text,
            row.normalized_date_text,
            row.normalized_amount_text,
            row.extraction_confidence <= 0.5,
        )
        for row in rows
    ]


def _csv(text: str, currency: str | None = None) -> list[tuple[str | None, str | None, bool]]:
    return [
        (row.normalized_amount_text, row.currency_text, row.extraction_confidence <= 0.5)
        for row in BankCsvParser(currency=currency).parse(text.encode())
    ]


def _money(document: bytes) -> list[tuple[str | None, str | None, bool]]:
    return [
        (row.normalized_amount_text, row.currency_text, row.extraction_confidence <= 0.5)
        for row in StatementTablePdfParser().parse(document)
    ]


def _refusal(parse: object, document: bytes) -> ParserErrorCode:
    with pytest.raises(StatementParserError) as error:
        parse.parse(document)  # type: ignore[attr-defined]
    return error.value.code


SURE = [
    ("GROCER", "2026-01-13", "-1000", False),
    ("SALARY", "2026-01-14", "5000", False),
    ("FUEL", "2026-01-15", "-1200", False),
    ("RENT", "2026-01-16", "-4000", False),
]


@pytest.mark.parametrize("description", ["PAYMENT", "CARD PAYMENT", "FEE", "VAT", "Transaction Fee"])
def test_a_first_row_worded_like_a_heading_is_kept(description: str) -> None:
    first = ("12/01/2026", description, "10.00", "")

    assert _read(_pdf(*ABOVE, NAMES, first, *ROWS)) == [
        (description, "2026-01-12", "-1000", False),
        *SURE,
    ]


def test_a_label_line_just_above_the_headings_is_not_a_heading() -> None:
    label = "Account Currency: AED  Account Number: 1234567890"

    assert _read(_pdf("Bank", label, NAMES, *ROWS)) == SURE


@pytest.mark.parametrize("amount", ["10.00*", "1O.00", "12.3456", "10,00.00"])
def test_a_row_with_an_unreadable_amount_is_kept(amount: str) -> None:
    rows = _read(_pdf(*ABOVE, NAMES, *ROWS, ("17/01/2026", "REPAIR", amount, "")))

    assert rows[:4] == SURE
    assert rows[4][1:] == ("2026-01-17", None, True)


def test_a_last_row_with_an_unreadable_amount_is_not_a_closing_balance() -> None:
    last = ("17/01/2026", "REPAIR", "60.00*", "", "28.00")
    rows = _read(_pdf(*ABOVE, (*NAMES, "Balance"), *WITH_BALANCE, last))

    assert rows[:4] == SURE
    assert rows[4][1:] == ("2026-01-17", None, True)


def test_rupee_amounts_can_end_with_a_dash_mark() -> None:
    rows = _read(_pdf(*ABOVE, NAMES, *ROWS, ("17/01/2026", "REPAIR", "PKR 1,00,000.00/-", "")))

    assert rows[4] == ("REPAIR", "2026-01-17", "-10000000", False)


@pytest.mark.parametrize("has_balance", [True, False])
def test_a_summary_below_the_table_is_held(has_balance: bool) -> None:
    names = (*NAMES, "Balance") if has_balance else NAMES
    rows = WITH_BALANCE if has_balance else ROWS
    read = _read(_pdf(*ABOVE, names, *rows, ("", "Credit limit", "45,000.00")))

    assert read[:4] == SURE
    assert all(is_held for *_, is_held in read[4:])


def test_rows_under_a_date_printed_once_a_day_are_trusted() -> None:
    extra = [("BOOKS", "5.00"), ("FUEL", "6.00")]
    undated = [("", name, amount, "") for name, amount in extra]
    rows = (ROWS[0], undated[0], ROWS[1], undated[1], *ROWS[2:])

    assert _read(_pdf(*ABOVE, NAMES, *rows)) == [
        SURE[0],
        ("BOOKS", "2026-01-13", "-500", False),
        SURE[1],
        ("FUEL", "2026-01-14", "-600", False),
        *SURE[2:],
    ]


@pytest.mark.parametrize("prints_dates_once", [False, True])
def test_a_summary_line_above_a_dated_row_is_held(prints_dates_once: bool) -> None:
    undated = (("", "BOOKS", "-5.00"),) if prints_dates_once else ()
    document = _pdf(
        "Statement 01/01/2026 to 31/01/2026 AED",
        ("Date", "Description", "Amount"),
        ("13/01/2026", "SHOP", "-45.00"),
        *undated,
        ("14/01/2026", "LULU", "-25.00"),
        *undated,
        ("15/01/2026", "RENT", "-35.00"),
        ("", "Cash limit", "9,000.00"),
        ("16/01/2026", "Payment due", "150.00"),
    )
    held = {row[0]: row[3] for row in _read(document)}
    assert held["Cash limit"]
    assert not held["SHOP"] and not held["RENT"] and not held.get("BOOKS")


YEARLESS = tuple((row[0][:5], *row[1:]) for row in ROWS)


@pytest.mark.parametrize(
    "other", ["Profit rates valid until 31/12/2027", "Card expiry 31/12/2028", "Printed 05/06/2027"]
)
def test_the_year_comes_from_the_statement_period(other: str) -> None:
    period = "Statement period 01/01/2026 to 31/01/2026"

    assert _read(_pdf(*ABOVE[:2], period, "", NAMES, *YEARLESS, "", other)) == SURE


def test_rows_are_held_when_the_printed_dates_leave_the_year_open() -> None:
    rows = _read(_pdf(*ABOVE, "Opened 01/02/2024", "Printed 31/01/2026", "", NAMES, *YEARLESS))

    assert all(is_held for *_, is_held in rows)


SIGNED = (
    ("13/01/2026", "SALARY", "5,000.00"),
    ("14/01/2026", "CREDIT CARD PAYMENT", "-1,000.00"),
    ("15/01/2026", "GROCER", "-200.00"),
)


@pytest.mark.parametrize("below", ["", "Apply for our new credit card today"])
def test_an_account_that_mentions_a_credit_card_keeps_its_signs(below: str) -> None:
    rows = _read(_pdf(*ABOVE, ("Date", "Description", "Amount"), *SIGNED, "", below))

    assert [row[2:] for row in rows] == [("500000", False), ("-100000", False), ("-20000", False)]


def test_a_card_heading_above_an_income_row_holds_the_signs() -> None:
    rows = _read(_pdf("Credit Card Statement", *ABOVE, ("Date", "Description", "Amount"), *SIGNED))

    assert all(is_held for *_, is_held in rows)


@pytest.mark.parametrize("payment", ["AMEX PAYMENT THANK YOU", "REVERSAL OF CHEQUE DEPOSIT"])
def test_a_csv_description_does_not_turn_an_account_into_a_card(payment: str) -> None:
    text = f"Date,Description,Amount (USD)\n2026-01-13,SALARY,5000\n2026-01-14,{payment},-500\n2026-01-15,GROCER,-20\n"

    assert _csv(text) == [("500000", "USD", False), ("-50000", "USD", False), ("-2000", "USD", False)]


@pytest.mark.parametrize("payment", ["AUTOPAY 889", "889"])
def test_a_csv_with_mostly_positive_spending_is_held(payment: str) -> None:
    text = f"Date,Description,Amount (USD)\n2026-01-13,GROCER,20\n2026-01-14,{payment},-500\n2026-01-15,FUEL,30\n"

    assert all(is_held for *_, is_held in _csv(text))


def test_the_billed_amount_wins_over_the_foreign_one() -> None:
    text = (
        "Transaction Date,Description,Transaction Amount,Transaction Currency,Billing Amount (AED)\n"
        "2026-01-13,AMAZON US,-100.00,USD,-367.50\n"
    )
    pdf = _pdf(
        *ABOVE,
        ("Date", "Description", "Transaction Amount", "Billing Amount"),
        ("13/01/2026", "AMAZON US", "-100.00", "-367.50"),
        places=(40, 110, 300, 420),
    )

    assert _csv(text) == [("-36750", "AED", False)]
    assert _read(pdf) == [("AMAZON US", "2026-01-13", "-36750", False)]


def test_two_plain_amount_columns_that_differ_are_held() -> None:
    text = "Date,Description,Amount,Total Amount\n2026-01-13,SHOP,-10.00,-10.50\n2026-01-14,SHOP,-5.00,-5.00\n"

    assert [is_held for *_, is_held in _csv(text, "AED")] == [True, False]


def test_a_bare_dollar_sign_names_no_currency() -> None:
    rows = [tuple(f"${cell}" if "." in cell else cell for cell in row) for row in ROWS]
    document = _pdf("Maple Bank Toronto Canada", "Your balance is in $", "", NAMES, *rows)

    assert _refusal(StatementTablePdfParser(), document) is ParserErrorCode.CURRENCY_NOT_FOUND
    assert _read(document, "CAD") == SURE


def test_wording_inside_the_rows_does_not_set_the_currency() -> None:
    lines = ("Habib Bank Pakistan", "Statement date 31/01/2026", "", NAMES)
    document = _pdf(*lines, ROWS[0], ("", "PURCHASE IN USD"), *ROWS[1:])

    assert {row.currency_text for row in StatementTablePdfParser().parse(document)} == {"PKR"}


def test_two_accounts_in_different_currencies_are_never_trusted() -> None:
    document = _pdf(*ABOVE, NAMES, *ROWS, "", "Savings account - Currency: USD", "", NAMES, *ROWS)

    assert _refusal(StatementTablePdfParser(), document) is ParserErrorCode.CURRENCY_NOT_FOUND
    assert all(is_held for *_, is_held in _read(document, "AED"))


def test_a_lone_symbol_in_a_scan_names_no_currency() -> None:
    assert find_currency("Statement\nS€TZG", scanned=True) is None


def test_three_digits_after_the_decimal_mark_are_not_thousands() -> None:
    rows = "".join(f"2026-01-{day},SHOP,-10.00\n" for day in range(10, 20))
    text = f"Date,Description,Amount (AED)\n{rows}2026-01-20,A,-0.500\n2026-01-21,B,-12.345\n"

    assert _csv(text)[-2:] == [("-50", "AED", False), (None, "AED", True)]
    assert _csv("Date,Description,Amount (AED)\n2026-01-20,A,-12.345\n") == [("-1234500", "AED", True)]


def test_csv_rows_with_shifted_cells_are_held() -> None:
    rows = "2026-01-13,SALARY,,5000.00\n{}2026-01-15,FUEL,20.00,\n2026-01-16,FUEL,20.00,\n"
    text = "Date,Description,Debit (AED),Credit\n" + rows

    assert [held for *_, held in _csv(text.format("2026-01-14,SHOP, DUBAI,234.56,\n"))] == [
        False, True, False, False,
    ]  # fmt: skip
    assert not any(held for *_, held in _csv(text.format("").replace("\n", ",\n")))


def test_a_minus_among_plain_debits_or_in_credits_takes_the_money_back() -> None:
    text = (
        "Date,Description,Debit (AED),Credit\n2026-01-13,SALARY,,5000.00\n2026-01-14,SHOP,234.56,\n"
        "2026-01-15,SHOP REVERSAL,-234.56,\n2026-01-16,CHQ RETURN,,-100.00\n"
    )

    assert _csv(text) == [
        ("500000", "AED", False), ("-23456", "AED", False),
        ("23456", "AED", True), ("-10000", "AED", True),
    ]  # fmt: skip


def test_a_minus_on_every_debit_only_repeats_the_column_name() -> None:
    text = "Date,Description,Debit (AED),Credit\n2026-01-13,A,-5.00,\n2026-01-14,B,-10.00,\n2026-01-15,C,,9.00\n"

    assert _csv(text) == [("-500", "AED", False), ("-1000", "AED", False), ("900", "AED", False)]


def test_a_second_csv_table_uses_its_own_column_order() -> None:
    text = (
        "Date,Description,Amount (AED)\n2026-01-13,A,-5.00\n\n"
        "Date,Description,Balance,Amount (AED)\n2026-01-14,B,100.00,-7.00\n"
    )

    assert _csv(text) == [("-500", "AED", False), ("-700", "AED", False)]


def test_a_payment_that_has_not_posted_is_held_and_a_declined_one_is_skipped() -> None:
    text = (
        "Date,Description,Amount (AED),Status\n2026-01-13,A,-5.00,Pending\n"
        "2026-01-14,B,-9.00,DECLINED BY BANK\n2026-01-15,C,-7.00,Completed\n"
    )

    assert _csv(text) == [("-500", "AED", True), ("-700", "AED", False)]


def test_a_date_far_in_the_future_is_held() -> None:
    assert _csv("Date,Description,Amount (AED)\n25/12/99,A,-5.00\n") == [("-500", "AED", True)]


def test_numbers_under_neither_heading_are_held() -> None:
    rows = [("13/01/2026", "SHOP", "", "", "10.00"), ("14/01/2026", "RENT", "", "", "20.00")]
    document = _pdf(*ABOVE, NAMES, *rows, places=(40, 110, 360, 430, 390))

    assert all(is_held for *_, is_held in _read(document))


def _scanned(*rows: tuple[str, str, str]) -> list[tuple[str | None, bool]]:
    table = [
        TableRow(date=f"{day}/01/2026", description=name, amount=amount, kind=kind)
        for day, (name, amount, kind) in enumerate(rows, start=13)
    ]
    read = build_transactions(table, context="Currency: AED", method="ocr", scanned=True)
    return [(row.normalized_amount_text, row.extraction_confidence <= 0.5) for row in read]


def test_scanned_rows_that_lost_a_sign_are_held() -> None:
    assert _scanned(("SALARY", "50.00", ""), ("SHOP", "-9.00", ""), ("FUEL", "7.00", "")) == [
        ("5000", False), ("-900", False), ("700", True),
    ]  # fmt: skip
    assert _scanned(("SALARY", "50.00", "CR"), ("SHOP", "9.00", "DR"), ("FUEL", "7.00", "OR")) == [
        ("5000", False), ("-900", False), ("-700", True),
    ]  # fmt: skip


@pytest.mark.parametrize("amount", ["-$70.40", "-07.98", "-125..10"])
def test_scanned_amounts_with_a_misread_first_digit_are_held(amount: str) -> None:
    assert [held for _, held in _scanned(("A", "-5.00", ""), ("B", "-6.00", ""), ("C", amount, ""))] == [
        False, False, True,
    ]  # fmt: skip


def test_a_scanned_date_far_from_the_others_is_held() -> None:
    table = [
        TableRow(date=f"24/12/{year}", description="SHOP", amount="-5.00")
        for year in (2025, 2025, 2008)
    ]
    rows = build_transactions(table, context="Currency: AED", method="ocr", scanned=True)

    assert [row.extraction_confidence <= 0.5 for row in rows] == [False, False, True]


def test_a_scanned_row_with_an_illegible_date_does_not_take_the_one_above() -> None:
    lines = (
        ("Date", "Description", "Debit", "Credit"),
        ("13/01/2026", "GROCER", "10.00", ""),
        ("epesie-es", "FUEL", "12.00", ""),
        ("15/01/2026", "RENT", "40.00", ""),
    )
    words = tuple(
        Word(x, 40 + 20 * line, x + 6 * len(cell), 50 + 20 * line, cell)
        for line, cells in enumerate(lines)
        for x, cell in zip((40, 170, 300, 430), cells, strict=True)
        if cell
    )

    rows = read_tables([Page(number=1, words=words, scanned=True)]).rows
    assert [row.date for row in rows] == ["13/01/2026", "", "15/01/2026"]


PERIOD = "Statement 01/01/2026 to 31/01/2026 AED"


@pytest.mark.parametrize(
    "wording", ["HOTEL DEPOSIT", "BALANCE TRANSFER FROM CITI", "GIFT CARD RECEIVED"]
)
@pytest.mark.parametrize("is_pdf", [False, True])
def test_income_wording_does_not_settle_the_signs_of_a_card(wording: str, is_pdf: bool) -> None:
    rows = [
        ("01/01/2026", "CARREFOUR", "45.50"),
        ("02/01/2026", wording, "400.00"),
        ("14/01/2026", "PAYMENT RECEIVED - THANK YOU", "-1000.00"),
        ("15/01/2026", "UBER", "10.00"),
    ]
    if is_pdf:
        held = [row[3] for row in _read(_pdf(PERIOD, ("Date", "Description", "Amount"), *rows))]
    else:
        text = "\n".join(",".join(row) for row in rows)
        held = [row[2] for row in _csv("Date,Description,Amount\n" + text, "AED")]
    assert held == [True] * 4


def test_ordinary_accounts_are_trusted() -> None:
    rows = [
        ("13/01/2026", "SALARY", "9000.00", "9100.00"),
        ("14/01/2026", "CARD PAYMENT CARREFOUR", "-25.00", "9075.00"),
        ("15/01/2026", "TRANSFER FROM ALI", "200.00", "9275.00"),
        ("16/01/2026", "RENT", "-30.00", "9245.00"),
        ("17/01/2026", "ATM", "-50.00", "9195.00"),
    ]
    expected = [("900000", "AED", False), ("-2500", "AED", False), ("20000", "AED", False),
                ("-3000", "AED", False), ("-5000", "AED", False)]  # fmt: skip
    for width, names in ((3, "Date,Description,Amount"), (4, "Date,Description,Amount,Balance")):
        cells = [row[:width] for row in rows]
        assert _csv("\n".join([names, *map(",".join, cells)]), "AED") == expected
        document = _pdf("Current Account Statement", PERIOD, tuple(names.split(",")), *cells)
        assert _money(document) == expected


@pytest.mark.parametrize(
    ("names", "cells"),
    [
        ("Foreign Amount,Currency,Amount (AED)", "-100,USD,-367.30"),
        ("Original Amount,Currency,Amount (AED)", "-100,USD,-367.30"),
        ("Foreign Amount,Currency,Debit (AED),Credit (AED)", "100,USD,367.30,"),
        ("Amount,Currency,Amount (AED)", "-100,USD,-367.30"),
    ],
)
def test_the_currency_in_the_amount_heading_wins(names: str, cells: str) -> None:
    assert _csv(f"Date,Description,{names}\n13/01/2026,AMZN,{cells}") == [("-36730", "AED", False)]


@pytest.mark.parametrize("name", ["Transaction Currency", "Currency"])
def test_a_currency_column_that_disagrees_with_the_heading_is_held(name: str) -> None:
    text = f"Date,Description,{name},Amount (AED)\n13/01/2026,AMZN,USD,-367.30"
    assert _csv(text) == [("-36730", "AED", True)]


def test_an_account_and_a_transaction_currency_that_differ_are_held() -> None:
    read = _csv(
        "Date,Description,Account Currency,Amount,Transaction Currency\n"
        "13/01/2026,SHOP,AED,-5.00,AED\n"
        "14/01/2026,AMZN,AED,-6.00,USD\n"
    )
    assert read == [("-500", "AED", False), ("-600", "AED", True)]


def test_the_currency_in_a_pdf_amount_heading_wins() -> None:
    document = _pdf(
        "Statement 01/01/2026 to 31/01/2026",
        ("Date", "Description", "Foreign Amount", "Currency", "Amount (AED)"),
        ("13/01/2026", "AMZN", "-100.00", "USD", "-367.30"),
        ("14/01/2026", "NOON", "", "", "-20.00"),
    )
    assert _money(document) == [
        ("-36730", "AED", False), ("-2000", "AED", False),
    ]  # fmt: skip


def test_a_us_dollar_heading_is_an_amount() -> None:
    assert _csv("Date,Description,Amount (US$)\n13/01/2026,AMZN,-5.00") == [("-500", "USD", False)]


@pytest.mark.parametrize(
    ("text", "currency"),
    [
        ("Habib Bank Pakistan\nTransactions in USD incur a 3% fee", None),
        ("IBAN AE070331234567890123456\nPurchases in USD are converted", None),
        ("Current account AED\nSend money to Pakistan", "AED"),
        ("IBAN AE070331234567890123456\nForeign Currency USD/EUR/GBP accounts", None),
        ("All amounts in AED\nMulti currency USD GBP card", None),
        ("IBAN AE070331234567890123456\nForeign currency (USD) cash withdrawals cost 4%", None),
        ("Habib Bank Pakistan\nForeign currency (USD) cash withdrawals cost 4%", None),
        ("Habib Bank Pakistan\nAmounts in USD shown at mid-market", None),
        ("Currency: USD\nIBAN AE070331234567890123456", None),
        ("Foreign currency (USD) cash withdrawals cost 4%", None),
        ("Currency: AED\nIBAN AE070331234567890123456\nForeign currency: USD", "AED"),
        ("HBL United Arab Emirates", None),
        ("UBL UAE", None),
        ("Sort code 20-00-00\nVisit our branch in Dubai", None),
        ("Currency: AED\nOpen a USD account", "AED"),
        ("Dubai Islamic Bank\nUAE", "AED"),
        ("Emirates Bank Dubai\nIBAN PK36SCBL0000001123456702", "PKR"),
    ],
)
def test_wording_that_conflicts_names_no_currency(text: str, currency: str | None) -> None:
    assert find_currency(text) == currency


def test_domestic_rows_of_a_card_with_two_amount_columns_are_kept() -> None:
    document = _pdf(
        "Credit Card Statement 01/01/2026 to 31/01/2026",
        ("Date", "Description", "Transaction Amount", "Amount in AED"),
        ("13/01/2026", "AMZN", "100.00 USD", "367.30"),
        ("14/01/2026", "CARREFOUR", "", "45.00"),
        ("15/01/2026", "LULU", "", "25.00"),
        ("16/01/2026", "PAYMENT RECEIVED", "", "-90.00"),
        places=(40, 110, 290, 430),
    )
    assert _money(document) == [
        ("-36730", "AED", False), ("-4500", "AED", False),
        ("-2500", "AED", False), ("9000", "AED", False),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "summary",
    [
        (("16/01/2026", "PROFIT RATE CHANGED", ""), ("", "Available limit", "45,000.00")),
        (("", "Credit limit", "45,000.00"), ("31/01/2026", "Next statement date", "")),
    ],
)
def test_a_dated_line_without_an_amount_does_not_vouch_for_a_summary(
    summary: tuple[Line, ...],
) -> None:
    document = _pdf(
        PERIOD,
        ("Date", "Description", "Amount"),
        ("14/01/2026", "SHOP", "-45.00"),
        ("15/01/2026", "LULU", "-25.00"),
        *summary,
    )
    assert [row[3] for row in _read(document)] == [False, False, True]


@pytest.mark.parametrize(
    ("lines", "year", "held"),
    [
        (("Customer since 12/05/2019", "Statement for January 2026"), "2026", False),
        (("Rates effective from 01/07/2025", "Statement for January 2026"), "2026", False),
        (("Rates effective from 01/07/2027", "01/01/2026 to 31/01/2026"), "2026", False),
        (("Customer since 12/05/2019",), "2019", True),
        (("Transactions from 01/07/2025",), "2025", True),
        (("From June 2027 your statement will be paperless",), "2027", True),
    ],
)
def test_only_a_statement_date_settles_the_year(
    lines: tuple[str, ...], year: str, held: bool
) -> None:
    document = _pdf(
        *lines, "Currency AED", ("Date", "Description", "Amount"), ("14 Jan", "SHOP", "-45.00")
    )
    assert [(row[1], row[3]) for row in _read(document)] == [(f"{year}-01-14", held)]


def test_a_sign_against_the_dr_or_cr_mark_is_held() -> None:
    read = _csv(
        "Date,Description,Amount,Dr/Cr\n"
        "13/01/2026,SHOP,50.00,DR\n"
        "14/01/2026,REVERSAL,-6.00,DR\n"
        "15/01/2026,LULU,9.00,DR\n"
        "16/01/2026,CHQ RETURN,-90.00,CR\n"
        "17/01/2026,SALARY,900.00,CR\n",
        "AED",
    )
    assert [(amount, held) for amount, _, held in read] == [
        ("-5000", False), ("600", True), ("-900", False), ("-9000", True), ("90000", False),
    ]  # fmt: skip


def test_money_in_the_notes_column_holds_the_row() -> None:
    read = _csv(
        "Date,Description,Amount,Notes\n"
        "13/01/2026,SHOP,-5.00,lunch\n"
        "14/01/2026,SHOP,12,-7.00\n"
        "15/01/2026,LULU,-9.00,\n",
        "AED",
    )
    assert [held for *_, held in read] == [False, True, False]


def test_month_first_dates_known_only_from_their_order_are_held() -> None:
    read = _csv(
        "Date,Description,Amount\n01/02/2026,A,-5.00\n01/05/2026,B,-5.00\n01/09/2026,C,-6.00\n",
        "AED",
    )
    assert [held for *_, held in read] == [True] * 3


def test_a_card_advert_does_not_hold_an_account_whose_balance_proves_the_signs() -> None:
    document = _pdf(
        PERIOD,
        "Credit limit up to 50,000 on request",
        ("Date", "Description", "Amount", "Balance"),
        ("13/01/2026", "SHOP", "-45.00", "955.00"),
        ("14/01/2026", "FUEL", "-25.00", "930.00"),
        ("15/01/2026", "SALARY", "100.00", "1,030.00"),
        ("16/01/2026", "RENT", "-30.00", "1,000.00"),
    )
    assert [(row[2], row[3]) for row in _read(document)] == [
        ("-4500", False), ("-2500", False), ("10000", False), ("-3000", False),
    ]  # fmt: skip


@pytest.mark.parametrize(("heading", "held"), [("Credit Card Statement", False), ("Summary", True)])
def test_a_balance_of_money_owed_does_not_turn_charges_into_income(heading: str, held: bool) -> None:
    document = _pdf(
        heading,
        PERIOD,
        ("Date", "Description", "Amount", "Balance"),
        ("13/01/2026", "SHOP", "45.00", "145.00"),
        ("14/01/2026", "UBER", "25.00", "170.00"),
        ("15/01/2026", "PAYMENT RECEIVED THANK YOU", "-100.00", "70.00"),
    )
    assert [(row[2], row[3]) for row in _read(document)] == [
        ("-4500", held), ("-2500", held), ("10000", held),
    ]  # fmt: skip


def test_a_smudge_in_a_scan_names_no_currency() -> None:
    assert find_currency("Account statement\noe Ie aed Bea eet", scanned=True) is None
    assert find_currency("Account statement\nTotals AED", scanned=True) == "AED"


def test_the_local_amount_of_a_purchase_abroad_is_not_the_billed_one() -> None:
    assert _csv(
        "Date,Description,Amount,Currency,Local amount,Local currency\n"
        "13/01/2026,CAFE PARIS,-8.60,GBP,-10.00,EUR\n"
        "14/01/2026,TESCO,-5.00,GBP,-5.00,GBP\n"
    ) == [("-860", "GBP", False), ("-500", "GBP", False)]


def test_a_local_amount_that_may_be_the_billed_one_is_held() -> None:
    text = "Date,Description,Amount,Local amount\n13/01/2026,CAFE,-8.60,-10.00"
    assert [held for *_, held in _csv(text, "AED")] == [True]


@pytest.mark.parametrize(
    "names", ["Transaction Amount,Charged Amount (AED)", "Amount FCY,Amount LCY"]
)
def test_other_names_for_the_billed_amount(names: str) -> None:
    text = f"Date,Description,{names}\n13/01/2026,AMZN,-100.00,-367.30"
    assert _csv(text, "AED") == [("-36730", "AED", False)]


def test_an_account_follows_its_balance_whatever_the_payments_are_called() -> None:
    document = _pdf(
        "Current Account",
        PERIOD,
        ("Date", "Description", "Amount", "Balance"),
        ("13/01/2026", "AUTOPAY DEWA", "-50.00", "950.00"),
        ("14/01/2026", "SARA", "300.00", "1,250.00"),
        ("15/01/2026", "ALI", "100.00", "1,350.00"),
        ("16/01/2026", "CAFE", "-10.00", "1,340.00"),
    )
    assert [(row[2], row[3]) for row in _read(document)] == [
        ("-5000", False), ("30000", False), ("10000", False), ("-1000", False),
    ]  # fmt: skip


def test_a_minus_on_every_credit_only_repeats_the_mark() -> None:
    read = _csv(
        "Date,Description,Amount,Type\n"
        "13/01/2026,SHOP,50.00,Debit\n"
        "14/01/2026,PAYMENT RECEIVED,-500.00,Credit\n"
        "15/01/2026,LULU,9.00,Debit\n",
        "AED",
    )
    assert [(amount, held) for amount, _, held in read] == [
        ("-5000", False), ("50000", False), ("-900", False),
    ]  # fmt: skip
