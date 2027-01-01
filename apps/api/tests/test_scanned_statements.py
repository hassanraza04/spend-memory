"""Scans: cleaning the picture, checking each figure twice, and holding what stays unclear."""

from __future__ import annotations

import tracemalloc
from dataclasses import replace
from datetime import date

import fitz
import numpy as np
import pytest
from spend_memory.ingestion.ocr import _picture, _tilt_degrees
from spend_memory.ingestion.ocr_words import OcrWord
from spend_memory.ingestion.page_image import INK, clean, runs
from spend_memory.ingestion.parsers.statement_pdf import StatementTablePdfParser
from spend_memory.ingestion.second_look import (
    _Cell,
    _cells,
    _letters,
    _settle_date,
    _settle_figure,
    look_again,
)
from spend_memory.ingestion.statement import TableRow, build_transactions
from spend_memory.ingestion.table import Page, Word, read_tables
from spend_memory.ingestion.values import DateReader, clean_scanned_date, out_of_order

from evaluations.statement_coverage import CONDITIONS, score
from evaluations.statement_layouts import (
    DEVELOPMENT_LAYOUTS,
    REGIONAL_LAYOUTS,
    Col,
    Layout,
    draw_statement,
    layout_of_kind,
    ledger,
    scan,
)

# Cleaning


def _paper(shade: int = 255) -> np.ndarray:
    return np.full((640, 960), shade, dtype=np.uint8)


def test_shaded_paper_turns_white_and_print_stays_dark() -> None:
    page = np.tile(np.linspace(250, 130, 960), (640, 1))
    page[300:312, 100:860:20] *= 0.3

    cleaned = clean(page.astype(np.uint8))

    assert (cleaned[300:312, 100:860:20] < INK).all()
    assert (cleaned[:290] > 230).all()


def test_light_names_on_a_dark_band_become_dark_on_light() -> None:
    page = _paper()
    page[100:140, 40:920] = 60
    page[112:128, 100:104] = 255

    cleaned = clean(page)

    assert (cleaned[112:128, 100:104] < INK).all()
    assert (cleaned[104:136, 200:800] >= INK).all()


def test_a_rule_is_erased_but_not_the_print_that_touches_it() -> None:
    page = _paper()
    page[200:203, 40:920] = 0
    page[180:203, 300:304] = 0

    cleaned = clean(page)

    assert (cleaned[200:203, 400:900] == 255).all()
    assert (cleaned[180:199, 300:304] < INK).all()


def test_cleaning_an_enlarged_page_fits_the_memory_of_the_import_worker() -> None:
    page = np.full((4_800, 3_400), 200, dtype=np.uint8)
    page[::40, 200:3_200] = 20
    tracemalloc.start()
    try:
        clean(page)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert peak < 10 * page.nbytes


@pytest.mark.parametrize("shape", [(1, 1), (28, 28), (60, 1_600), (1_600, 6)])
def test_a_tiny_page_can_be_cleaned(shape: tuple[int, int]) -> None:
    assert clean(np.full(shape, 90, dtype=np.uint8)).shape == shape


@pytest.mark.parametrize("tilt", [-6.0, -1.5, 0.0, 0.8, 4.0])
def test_tilt_is_measured_from_the_picture(tilt: float) -> None:
    with fitz.open(stream=scan(draw_statement(DEVELOPMENT_LAYOUTS[0]), tilt=tilt), filetype="pdf") as pdf:
        level = _tilt_degrees(_picture(pdf[0], 0.0, 1_200 / pdf[0].rect.height))
        turned_back = _tilt_degrees(_picture(pdf[0], -level, 1_200 / pdf[0].rect.height))

    assert abs(level) == pytest.approx(abs(tilt), abs=0.1)
    assert turned_back == pytest.approx(0.0, abs=0.1)


# Reading every figure again


def _cell(text: str, confidence: float = 0.9) -> _Cell:
    return _Cell(0, 0, 80, 12, (0,), text, confidence)


@pytest.mark.parametrize(
    ("first", "others", "text", "is_sure"),
    [
        ("512.40", ("512.40", "512.40"), "512.40", True),
        ("512.40", ("512.40", "572.40"), "512.40", False),
        ("512.40", ("572.40", "572.40"), "572.40", False),
        ("S12.40", ("512.40", "512.40"), "512.40", True),
        ("512.40", ("$12.40", "$12.40"), "512.40", False),
        ("", ("512.40", "512.40"), "512.40", True),
        ("garbled", ("512.40", "512.40"), "512.40", False),
        ("garbled", ("512.40", "572.40"), "512.40", False),
        ("512.40", ("-512.40", "512.40"), "512.40", False),
        ("512.40 CR", ("512.40CR", "512.40CR"), "512.40 CR", True),
        ("512.40 CR", ("512.40", "512.40"), "512.40 CR", False),
        ("512.40", ("512.40 CR", "512.40 CR"), "512.40 CR", False),
        ("512.40 GR", ("512.40", "512.40"), "512.40", False),
        ("512.40 DR", ("512.40 CR", "512.40 CR"), "512.40 DR", False),
        ("USD 12.50", ("USD12.50", "USD12.50"), "USD 12.50", True),
        ("12.50", ("USD 12.50", "USD 12.50"), "USD 12.50", False),
        ("U5D 12.50", ("12.50", "12.50"), "12.50", False),
        ("—«-847.61 DR", ("847.61DR", "847.61DR"), "847.61DR", False),
    ],
)
def test_a_figure_is_certain_only_when_the_readings_agree(
    first: str, others: tuple[str, ...], text: str, is_sure: bool
) -> None:
    word = _settle_figure(_cell(first), others, "CDR", 2)

    assert word is not None
    assert word.text == text
    assert (word.confidence > 0.5) is is_sure


@pytest.mark.parametrize(
    ("first", "others", "text", "is_sure"),
    [
        ("07/05/2026", ("07/05/2026", "garbled"), "07/05/2026", True),
        ("07/05/2026", ("07/05/2026", "07/06/2026"), "07/05/2026", False),
        ("07/05/2026", ("07/05/2026", "07/06/2026", "07/05/2026"), "07/05/2026", True),
        ("07/08/2026", ("07/05/2026", "07/05/2026"), "07/05/2026", False),
        ("0744/2026", ("07/05/2026", "07/05/2026"), "07/05/2026", True),
        ("0744/2026", ("07/05/2026", "garbled"), "07/05/2026", False),
    ],
)
def test_a_date_is_certain_only_when_the_readings_agree(
    first: str, others: tuple[str, ...], text: str, is_sure: bool
) -> None:
    word = _settle_date(_cell(first), others)

    assert word is not None
    assert word.text == text
    assert (word.confidence > 0.5) is is_sure


class _Silent:
    """A picture with print on it that nothing can read."""

    scale = 1.0

    def __init__(self, pixels: np.ndarray) -> None:
        self.pixels = pixels

    def read(self, pixels: np.ndarray, characters: str = "") -> list[OcrWord]:
        return []


def test_without_cr_in_reach_a_lost_reading_stays_doubtful() -> None:
    word = _settle_figure(_cell(""), ("512.40", "512.40"), "", 2)

    assert word is not None
    assert word.confidence <= 0.5


def test_one_cr_among_many_payments_is_looked_for() -> None:
    assert set("CDR") <= set(_letters(["10.00"] * 30 + ["67.55 CR"]))
    assert _letters(["10.00"] * 30) == ""


def test_a_date_printed_with_wide_spaces_is_one_cell() -> None:
    words = [
        OcrWord(x, 0, x + 20, 10, text, 0.9)
        for x, text in ((0, "03"), (33, "January"), (66, "2026"), (140, "SHOP"))
    ]

    assert [cell.text for cell in _cells(words, range(4), 0.0, 10)] == ["03 January 2026", "SHOP"]


class _Reader(_Silent):
    """A picture on which every cutting reads the same."""

    def read(self, pixels: np.ndarray, characters: str = "") -> list[OcrWord]:
        lines = runs((pixels < INK).any(axis=1), 2)
        return [OcrWord(40, top, 100, bottom, "512.40", 0.9) for top, bottom in lines]


def test_an_amount_under_a_garbled_line_is_read_again() -> None:
    page = _paper()
    words = []
    for top in (100, 140, 180):
        page[top : top + 12, 400:460] = 0
        words.append(OcrWord(400, top, 460, top + 12, "512.40", 0.95))
    words[2] = OcrWord(40, 180, 900, 192, "16JAN17JAN-HOMERENT", 0.0)

    found = look_again(words, [_Reader(page)] * 3, 0.0)

    assert [word.text for word in found] == ["512.40"] * 3


def test_figures_that_cannot_be_read_again_are_doubtful() -> None:
    page = _paper()
    words = []
    for top in (100, 140, 180):
        page[top : top + 12, 400:460] = 0
        words.append(OcrWord(400, top, 460, top + 12, "512.40", 0.95))

    found = look_again(words, [_Silent(page)] * 3, 0.0)

    assert [word.text for word in found] == ["512.40"] * 3
    assert all(word.confidence <= 0.5 for word in found)


# Rows that stay unclear


PLACES = (40, 140, 300, 390, 480)
NAMES = ("Date", "Description", "Debit", "Credit", "Balance")


def _page(*rows: tuple[str, ...], number: int = 1) -> Page:
    words = [
        Word(x, 20 * index, x + 6 * len(cell), 20 * index + 10, cell, 0.95)
        for index, cells in enumerate(rows)
        for x, cell in zip(PLACES, cells, strict=False)
        if cell
    ]
    return Page(number, words, scanned=True)


def test_the_first_row_of_a_page_is_kept_when_its_date_is_unreadable() -> None:
    found = read_tables(
        [
            _page(
                NAMES,
                ("0244/2026", "SALARY", "", "50.00", "150.00"),
                ("O3//2026", "GROCER", "10.00", "", "140.00"),
                ("04/02/2026", "FUEL", "12.00", "", "128.00"),
            )
        ]
    )

    assert [(row.date, row.debit or row.credit) for row in found.rows] == [
        ("", "50.00"),
        ("", "10.00"),
        ("04/02/2026", "12.00"),
    ]


def test_a_page_whose_column_names_are_illegible_is_held() -> None:
    names = ("Date", "Description", "Debit", "Credit")
    found = read_tables(
        [
            _page(("D4t", "De5c", "D3b", "Cr3"), ("02/02/2026", "GROCER", "10.00"), number=1),
            _page(names, ("04/02/2026", "FUEL", "12.00"), ("05/02/2026", "PAY", "", "9.00"), number=2),
        ]
    )

    assert [(row.description, row.is_disputed) for row in found.rows] == [
        ("GROCER", True),
        ("FUEL", False),
        ("PAY", False),
    ]


@pytest.mark.parametrize("mark", ["OR", "0R", "GR"])
def test_an_unreadable_cr_or_dr_holds_the_row(mark: str) -> None:
    rows = [("DR", "SHOP"), ("DR", "FUEL"), (mark, "PAID IN"), ("CR", "REFUND"), ("DR", "RENT")]
    words = [Word(0, 0, 24, 10, "Date"), Word(90, 0, 156, 10, "Description"), Word(300, 0, 336, 10, "Amount")]
    for number, (shown, name) in enumerate(rows, start=1):
        top = 20 * number
        words += [
            Word(0, top, 60, top + 10, f"1{number}/05/2026"),
            Word(90, top, 130, top + 10, name),
            Word(300, top, 330, top + 10, "50.00"),
            Word(336, top, 348, top + 10, shown),
        ]
    found = read_tables([Page(1, tuple(words), scanned=True)]).rows

    read = build_transactions(found, context="Currency: AED", method="test", scanned=True)

    assert [row.extraction_confidence <= 0.5 for row in read] == [False, False, True, False, False]


@pytest.mark.parametrize(("name", "cell"), [("Channel", "POS"), ("Card", "1234")])
def test_an_unknown_text_column_does_not_hold_a_one_sided_statement(name: str, cell: str) -> None:
    rows = [(f"{day}/05/2026", "SHOP", cell, "10.00") for day in (13, 14, 15)]
    page = replace(_page(("Date", "Description", name, "Debit"), *rows), scanned=False)

    assert not any(row.is_doubtful for row in read_tables([page]).rows)


def test_a_period_with_an_illegible_end_leaves_the_year_open() -> None:
    period = "Statement period 15 Dec 2025 to {} Feb 2026"

    for end, is_open in (("1$", True), ("15", False)):
        reader = DateReader(["20 Dec"], context=period.format(end), scanned=True)
        assert reader.is_doubtful("20 Dec") is is_open


@pytest.mark.parametrize(
    "line",
    [
        "Statement date 15 Feb 2026 - Page 1 of 2",
        "Statement date 15 Feb 2026\nPlease pay by 10 Mar 2026 to avoid a fee of 30.00",
        "Statement period 15 Dec 2025 to 15 Feb 2026\nPayment due 10 Mar 2026 - minimum 150.00",
    ],
)
def test_ordinary_wording_after_a_date_does_not_open_the_year(line: str) -> None:
    for scanned in (True, False):
        assert not DateReader(["20 Dec"], context=line, scanned=scanned).is_doubtful("20 Dec")


def test_a_number_read_as_a_year_does_not_date_the_statement() -> None:
    texts = ["02 Jan", "03 Jan 24", "04 Jan", "05 Jan"]
    reader = DateReader(texts, context="Statement period 15 Dec 2025 to 15 Feb 2026")

    assert reader.read("04 Jan") == date(2026, 1, 4)
    assert [reader.is_doubtful(text) for text in texts] == [False, True, False, False]


def test_an_unread_amount_beside_a_zero_is_not_dropped() -> None:
    sides = [("10.00", "0.00"), ("0.00", "50.00"), ("", "0.00"), ("12.00", "0.00"), ("9.00", "0.00")]
    rows = [
        TableRow(date=f"1{day}/05/2026", description="SHOP", debit=debit, credit=credit)
        for day, (debit, credit) in enumerate(sides)
    ]

    read = build_transactions(rows, context="Currency: AED", method="test", scanned=True)

    assert [row.normalized_amount_text for row in read] == ["-1000", "5000", None, "-1200", "-900"]
    assert read[2].extraction_confidence == 0


@pytest.mark.parametrize(
    ("days", "found"),
    [
        ([1, 2, 2, 3, 5, 8], set()),
        ([8, 5, 3, 2, 2, 1], set()),
        ([1, 2, 28, 4, 5, 6], {2}),
        ([1, 2, 3, 5, 4, 6, 7, 8, 9, 10], {3, 4}),
        ([1, 2, None, 4, 3, 5], set()),  # Two doubtful rows out of five is no clear order.
        ([9, 2, 7, 1, 8, 3], set()),
        ([5, 18, 27, *range(3, 29)], set()),  # Deposits, then withdrawals.
        ([1, 2, 3, 4, 5, 6, 1, 8, 9, 10], {6}),
        ([], set()),
    ],
)
def test_a_date_that_breaks_the_order_is_found(days: list[int | None], found: set[int]) -> None:
    assert out_of_order([day and date(2026, 1, day) for day in days]) == found


@pytest.mark.parametrize("scanned", [True, False])
def test_a_scanned_date_out_of_order_is_held(scanned: bool) -> None:
    days = ("05/05/2026", "06/05/2026", "07/08/2026", "09/05/2026", "10/05/2026", "13/05/2026")
    rows = [TableRow(date=day, description="SHOP", debit="10.00") for day in days]

    read = build_transactions(rows, context="Currency: AED", method="test", scanned=scanned)

    assert [row.extraction_confidence <= 0.5 for row in read] == [
        scanned and day == "07/08/2026" for day in days
    ]


def test_specks_beside_a_scanned_date_are_dropped() -> None:
    assert clean_scanned_date("26-Dec-2025.") == "26-Dec-2025"
    assert clean_scanned_date("'O3/02/2026") == "03/02/2026"


# Whole statements


def _regional(name: str) -> Layout:
    return next(layout for layout in REGIONAL_LAYOUTS if layout.name == name)


@pytest.mark.parametrize("layout", REGIONAL_LAYOUTS, ids=lambda layout: layout.name)
def test_reads_layouts_described_for_banks_in_pakistan_and_the_uae(layout: Layout) -> None:
    result = score(layout, "text PDF")

    assert result.is_complete
    assert result.held == 0


@pytest.mark.parametrize(
    ("layout", "condition"),
    [
        (_regional("mirrored columns with names in English and Arabic"), "phone photo"),
        (_regional("card with a foreign amount and Arabic names"), "poor scan"),
        # The first reading of this page is so garbled that it hides which way the page leans.
        (layout_of_kind(58002, "no balance"), "tilted scan"),
        (layout_of_kind(9024, "credit card"), "poor scan"),  # Two payments in, marked CR.
        (layout_of_kind(9027, "no balance"), "poor scan"),  # A smudge beside an amount.
    ],
    ids=["phone photo", "poor scan", "tilted scan", "rare CR", "smudge"],
)
def test_reads_poor_pictures_of_statements(layout: Layout, condition: str) -> None:
    result = score(layout, condition)

    assert result.exact == result.expected
    assert result.wrong_unflagged == result.lost == 0


def test_a_photo_that_is_misread_has_no_wrong_row_without_a_mark() -> None:
    result = score(layout_of_kind(58001, "no balance"), "phone photo")

    assert result.reason is None
    assert result.wrong_unflagged == result.lost == 0


_PLAIN = Layout(
    "plain",
    (Col("date", "Date", 40), Col("description", "Description", 130),
     Col("debit", "Debit", 400, "right"), Col("credit", "Credit", 500, "right")),
    "AED", "%d/%m/%Y", ("Statement of Account", "Account No 1012345678901", "Currency: AED"),
    count=12, seed=321,
)  # fmt: skip


@pytest.mark.parametrize(
    "layout",
    [
        replace(
            _PLAIN,
            columns=(_PLAIN.columns[0], Col("description", "Description", 91), *_PLAIN.columns[2:]),
        ),
        replace(_PLAIN, money=lambda minor: f"Rs.{minor / 100:,.2f}", currency="PKR", preamble=_PLAIN.preamble[:2]),
        replace(_PLAIN, money=lambda minor: f"US${minor / 100:,.2f}", currency="USD", preamble=_PLAIN.preamble[:2]),
        replace(_PLAIN, merchants={"NETFLIX.COM": "NETFLIX.COM USD 12.50", "UBER TRIP": "UBER TRIP @3.67"}),
    ],
    ids=["date close to the description", "Rs.", "US$", "numbers in descriptions"],
)
def test_a_clean_scan_of_an_ordinary_statement_is_not_held(layout: Layout) -> None:
    rows = StatementTablePdfParser(currency=layout.currency).parse(scan(draw_statement(layout), dpi=200))

    assert [(row.normalized_date_text, row.normalized_amount_text) for row in rows] == [
        (entry.posted.isoformat(), str(entry.minor)) for entry in ledger(layout)
    ]
    assert not [row.source_text for row in rows if row.extraction_confidence <= 0.5]


def test_every_condition_is_drawn_differently() -> None:
    document = draw_statement(DEVELOPMENT_LAYOUTS[0])

    assert len({make(document) for make in CONDITIONS.values()}) == len(CONDITIONS)
