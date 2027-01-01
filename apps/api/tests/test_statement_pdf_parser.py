from dataclasses import replace
from io import BytesIO

import fitz
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from spend_memory.ingestion.parsers.statement_pdf import StatementTablePdfParser
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError

from evaluations.statement_layouts import (
    DEVELOPMENT_LAYOUTS,
    SECOND_LAYOUTS,
    THIRD_LAYOUTS,
    Col,
    Layout,
    draw_statement,
    ledger,
    random_layout,
    scan,
)

ALL_LAYOUTS = {
    layout.name: layout for layout in (*DEVELOPMENT_LAYOUTS, *SECOND_LAYOUTS, *THIRD_LAYOUTS)
}
APP_LIST = ALL_LAYOUTS.pop("app list without a table")
LAYOUTS = {layout.name: layout for layout in DEVELOPMENT_LAYOUTS}
SIMPLE = LAYOUTS["debit credit balance"]


def _expected(layout: Layout) -> list[tuple[str, str, str]]:
    entries = ledger(layout)
    if layout.newest_first:
        entries.reverse()
    return [
        (entry.posted.isoformat(), str(entry.minor), layout.currency) for entry in entries
    ]


def _read(document: bytes) -> list[tuple[str | None, str | None, str | None]]:
    return [
        (row.normalized_date_text, row.normalized_amount_text, row.currency_text)
        for row in StatementTablePdfParser().parse(document)
    ]


def _error(document: bytes) -> ParserErrorCode:
    with pytest.raises(StatementParserError) as error:
        StatementTablePdfParser().parse(document)
    return error.value.code


def _lines_pdf(*lines: str) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, pagesize=A4)
    for index, line in enumerate(lines):
        canvas.drawString(40, 790 - 20 * index, line)
    canvas.save()
    return output.getvalue()


@pytest.mark.parametrize("name", ALL_LAYOUTS)
def test_reads_every_row_of_a_text_statement(name: str) -> None:
    layout = ALL_LAYOUTS[name]

    assert sorted(_read(draw_statement(layout))) == sorted(_expected(layout))


@pytest.mark.parametrize(
    "seed",
    [
        pytest.param(10, id="two dates without a year side by side"),
        pytest.param(55, id="one date name on two lines beside one on a single line"),
        pytest.param(126, id="two column names printed almost touching"),
        pytest.param(209, id="dash for an empty cell beside a number"),
        pytest.param(238, id="date printed once a day but value date on every row"),
    ],
)
def test_reads_awkward_columns(seed: int) -> None:
    layout = random_layout(seed)

    assert sorted(_read(draw_statement(layout))) == sorted(_expected(layout))


def test_a_list_of_cards_from_an_app_is_refused_with_a_reason() -> None:
    assert _error(draw_statement(APP_LIST)) is ParserErrorCode.NO_TABLE


def test_reads_a_scan_whose_dates_sit_between_two_lines_of_description() -> None:
    layout = random_layout(1)

    assert sorted(_read(scan(draw_statement(layout), dpi=200))) == sorted(_expected(layout))


@pytest.mark.parametrize("name", LAYOUTS)
def test_keeps_descriptions_apart_from_neighbouring_columns(name: str) -> None:
    layout = LAYOUTS[name]
    rows = StatementTablePdfParser().parse(draw_statement(layout))
    entries = ledger(layout)
    if layout.newest_first:
        entries.reverse()

    for number, (row, entry) in enumerate(zip(rows, entries, strict=True), start=1):
        expected = entry.description
        if layout.wrap != "none":
            expected += f" REF {7000 + number} CARD XX{1000 + number}"
        assert row.description_text == expected


def test_reads_a_scan_and_records_how_sure_it_is() -> None:
    layout = replace(SIMPLE, count=10)
    document = scan(draw_statement(layout))

    rows = StatementTablePdfParser().parse(document)

    assert _read(document) == _expected(layout)
    assert {row.extraction_method for row in rows} == {"ocr:tesseract"}
    assert all(0 < row.extraction_confidence < 1 for row in rows)


@pytest.mark.parametrize("changes", [{"turn": 90}, {"tilt": 2.5}], ids=["sideways", "tilted"])
def test_straightens_a_scan_before_reading_it(changes: dict[str, float]) -> None:
    layout = replace(SIMPLE, count=10)

    assert _read(scan(draw_statement(layout), **changes)) == _expected(layout)


def test_scans_a_picture_page_that_only_has_a_watermark_as_text() -> None:
    layout = replace(SIMPLE, count=10)
    with fitz.open(stream=scan(draw_statement(layout)), filetype="pdf") as pdf:
        pdf[0].insert_text((40, 820), "Scanned with an app")
        document = pdf.tobytes()

    assert _read(document) == _expected(layout)


def test_balance_lines_are_not_transactions() -> None:
    layout = replace(
        SIMPLE, count=4, opening_row="Balance b/f", closing_rows=("Closing Balance", "Total")
    )

    assert len(_read(draw_statement(layout))) == 4


def test_account_comes_from_the_statement() -> None:
    rows = StatementTablePdfParser().parse(draw_statement(SIMPLE))

    assert {row.raw_account_identity for row in rows} == {"0012-345678-01"}


def test_a_table_without_column_names_is_read_only_when_balances_prove_it() -> None:
    unnamed = replace(SIMPLE, columns=tuple(replace(col, title="") for col in SIMPLE.columns))

    assert _read(draw_statement(unnamed)) == _expected(unnamed)

    unprovable = replace(unnamed, balance=lambda minor, money: money(abs(minor) % 977))
    assert _error(draw_statement(unprovable)) is ParserErrorCode.NO_TABLE


def test_a_document_without_a_table_says_so() -> None:
    letter = _lines_pdf(
        "Dear customer, thank you for banking with us.",
        "Your new card will arrive by 12/01/2026 and costs AED 25.00 a year.",
        "Please call us if you have any questions about this letter.",
    )

    assert _error(letter) is ParserErrorCode.NO_TABLE


def test_an_empty_scan_says_it_is_unreadable() -> None:
    assert _error(scan(_lines_pdf(""))) is ParserErrorCode.SCAN_UNREADABLE


def test_a_missing_currency_can_be_supplied() -> None:
    layout = replace(SIMPLE, preamble=("Account Statement", "Account No: 0012-345678-01"))
    document = draw_statement(layout)

    assert _error(document) is ParserErrorCode.CURRENCY_NOT_FOUND
    parser = StatementTablePdfParser().with_currency("AED")
    assert {row.currency_text for row in parser.parse(document)} == {"AED"}
    assert parser.version != StatementTablePdfParser().version


def test_dates_without_any_year_are_refused() -> None:
    layout = replace(SIMPLE, date_format="%d %b")

    assert _error(draw_statement(layout)) is ParserErrorCode.YEAR_NOT_FOUND


def test_unsigned_amounts_without_a_balance_are_refused() -> None:
    layout = replace(
        SIMPLE,
        columns=(
            Col("date", "Date", 40),
            Col("description", "Description", 120),
            Col("amount", "Amount", 450, "right"),
        ),
        signed=lambda minor, money: money(abs(minor)),
        opening_row=None,
    )

    assert _error(draw_statement(layout)) is ParserErrorCode.DIRECTION_NOT_FOUND
