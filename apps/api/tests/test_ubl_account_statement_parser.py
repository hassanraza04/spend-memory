from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from spend_memory.ingestion.parsers.ubl_account_statement import (
    UblAccountStatementParser,
)
from spend_memory.ingestion.registry import ParserRegistry


def _statement_pdf() -> bytes:
    output = BytesIO()
    canvas = Canvas(output, pagesize=A4)
    for rows in (
        (("01-Jan-2026", "SYNTHETIC WRAPPED", "DETAIL", "5,000", "", "95,000"),),
        (("02-Jan-2026", "SYNTHETIC CREDIT", "", "", "12,500", "107,500"),),
    ):
        canvas.drawString(50, 790, "UBL Account Statement")
        for x, label in ((50, "DATE"), (130, "PARTICULARS"), (350, "DEBIT"), (430, "CREDIT"), (510, "BALANCE")):
            canvas.drawString(x, 760, label)
        for date_text, first, second, debit, credit, balance in rows:
            canvas.drawString(50, 730, date_text)
            canvas.drawString(130, 730, first)
            canvas.drawString(130, 715, second)
            canvas.drawString(350, 730, debit)
            canvas.drawString(430, 730, credit)
            canvas.drawString(510, 730, balance)
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def test_parser_joins_wrapped_particulars_and_preserves_debit_credit_columns() -> None:
    rows = UblAccountStatementParser().parse(_statement_pdf())

    assert [(row.date_text, row.amount_text) for row in rows] == [
        ("01-Jan-2026", "-5000"),
        ("02-Jan-2026", "12500"),
    ]
    assert rows[0].description_text == "SYNTHETIC WRAPPED DETAIL"
    assert [row.source_page for row in rows] == [1, 2]


def test_registry_selects_the_ubl_parser_only_for_its_table_layout() -> None:
    parser = UblAccountStatementParser()

    selected = ParserRegistry([parser])._select_for_isolated_worker(
        _statement_pdf(), "synthetic-ubl-account-statement.pdf"
    )

    assert selected.parser_id == "ubl-account-statement-pdf"
