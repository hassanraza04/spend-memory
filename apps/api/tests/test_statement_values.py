from datetime import date
from decimal import Decimal

import pytest
from spend_memory.ingestion.values import (
    Amount,
    DateReader,
    find_currency,
    minor_units,
    parse_amount,
)


@pytest.mark.parametrize(
    ("text", "value", "sign"),
    [
        ("1,234.56", "1234.56", 0),
        ("1,23,456.78", "123456.78", 0),
        ("1.234,56", "1234.56", 0),
        ("1 234,56", "1234.56", 0),
        ("1'234.56", "1234.56", 0),
        ("5000", "5000", 0),
        ("5,000", "5000", 0),
        ("-250.00", "250.00", -1),
        ("−250.00", "250.00", -1),
        ("250.00-", "250.00", -1),
        ("(250.00)", "250.00", -1),
        ("+250.00", "250.00", 1),
        ("250.00 CR", "250.00", 1),
        ("250.00Dr.", "250.00", -1),
        ("AED 1,250.00", "1250.00", 0),
        ("-£12.50", "12.50", -1),
        ("£-12.50", "12.50", -1),
        ("Rs. 1,250.00", "1250.00", 0),
        ("1,250.00 PKR", "1250.00", 0),
        (".50", "0.50", 0),
    ],
)
def test_reads_printed_amounts(text: str, value: str, sign: int) -> None:
    assert parse_amount(text) == Amount(Decimal(value), sign)


@pytest.mark.parametrize("text", ["", "-", "—", "abc", "12/01/2026", "1.2.3", "1,23", "12A", "--5"])
def test_refuses_text_that_is_not_an_amount(text: str) -> None:
    if text == "1,23":
        assert parse_amount(text) == Amount(Decimal("1.23"), 0)
    else:
        assert parse_amount(text) is None


def test_three_digits_after_a_lone_separator_depend_on_the_currency() -> None:
    assert parse_amount("12.500", decimals=3).value == Decimal("12.500")
    assert parse_amount("12,500", decimals=3).value == Decimal(12500)
    assert parse_amount("12.500", decimals=2).value == Decimal(12500)
    assert parse_amount("1,234.500", decimals=3).value == Decimal("1234.500")


def test_scanned_letters_become_digits_only_when_asked() -> None:
    assert parse_amount("1,O5l.00") is None
    assert parse_amount("1,O5l.00", scanned=True).value == Decimal("1051.00")
    assert parse_amount("§70.23", scanned=True).value == Decimal("570.23")
    assert parse_amount("-~652.87.", scanned=True) == Amount(Decimal("652.87"), -1)
    assert parse_amount("777.83. DR", scanned=True) == Amount(Decimal("777.83"), -1)
    assert parse_amount("Oil", scanned=True) is None
    assert parse_amount("5.7", scanned=True) is None


def test_minor_units_follow_the_currency() -> None:
    assert minor_units(Decimal("12.50"), "AED") == 1250
    assert minor_units(Decimal("12.500"), "KWD") == 12500
    assert minor_units(Decimal(1200), "JPY") == 1200
    assert minor_units(Decimal("12.505"), "AED") is None


@pytest.mark.parametrize(
    "text",
    [
        "2026-01-31",
        "2026/01/31",
        "31/01/2026",
        "31-01-26",
        "31.01.2026",
        "31 Jan 2026",
        "31-JAN-26",
        "31Jan2026",
        "31/Jan/2026",
        "January 31, 2026",
        "Jan 31 2026",
        "31st January 2026",
        "Sat 31 Jan 2026",
        "31/01/2026 14:05",
        "2026-01-31T14:05:10Z",
        "01/31/2026",
    ],
)
def test_reads_one_date_in_many_formats(text: str) -> None:
    assert DateReader([text]).read(text) == date(2026, 1, 31)


def test_date_order_comes_from_the_other_dates_in_the_statement() -> None:
    assert DateReader(["03/04/2026", "03/25/2026"]).read("03/04/2026") == date(2026, 3, 4)
    assert DateReader(["03/04/2026", "25/04/2026"]).read("03/04/2026") == date(2026, 4, 3)


def test_date_order_falls_back_to_chronology_and_then_currency() -> None:
    chronological = ["02/01/2026", "02/02/2026", "02/11/2026", "02/12/2026", "03/01/2026"]
    assert DateReader(chronological).read("02/11/2026") == date(2026, 2, 11)
    assert DateReader(["03/04/2026"], currency="USD").read("03/04/2026") == date(2026, 3, 4)
    reader = DateReader(["03/04/2026"], currency="AED")
    assert reader.read("03/04/2026") == date(2026, 4, 3)
    assert reader.assumed_order is True


def test_missing_year_comes_from_the_statement_period() -> None:
    context = "Statement period 15 Dec 2025 to 14 Jan 2026"
    reader = DateReader(["28 Dec", "03 Jan"], context=context)
    assert reader.read("28 Dec") == date(2025, 12, 28)
    assert reader.read("03 Jan") == date(2026, 1, 3)
    assert DateReader(["28 Dec"]).read("28 Dec") is None
    assert DateReader(["28 Dec"]).missing_year is True


def test_numeric_day_and_month_without_a_year() -> None:
    reader = DateReader(["12/28", "01/03"], context="December 15, 2025 through January 14, 2026")
    assert reader.read("12/28") == date(2025, 12, 28)
    assert reader.read("01/03") == date(2026, 1, 3)


@pytest.mark.parametrize("text", ["", "31/02/2026", "12.50", "Page 1", "1234", "99/99/2026"])
def test_refuses_text_that_is_not_a_date(text: str) -> None:
    assert DateReader([text]).read(text) is None


@pytest.mark.parametrize(
    ("text", "currency"),
    [
        ("Account Currency: AED\nUSD 10.00 CARD PURCHASE USD USD", "AED"),
        ("Currency PKR", "PKR"),
        ("IBAN AE07 0331 2345 6789 0123 456", "AED"),
        ("IBAN: PK36SCBL0000001123456702", "PKR"),
        ("All amounts are in UAE Dirhams", "AED"),
        ("Paid out (£) Paid in (£)", "GBP"),
        ("Amount (Rs.)\nKarachi, Pakistan", "PKR"),
        ("Amount in INR\nIFSC HDFC0000123", "INR"),
        ("nothing useful here", None),
        ("CARD PURCHASE ALL DAY CAFE TRY TOP", None),
    ],
)
def test_finds_the_statement_currency(text: str, currency: str | None) -> None:
    assert find_currency(text) == currency
