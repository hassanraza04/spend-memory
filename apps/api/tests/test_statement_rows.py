"""Rules for rows that OCR read badly."""

import numpy as np
import pytest
from spend_memory.ingestion.page_image import separate_uneven_cells
from spend_memory.ingestion.statement import TableRow, build_transactions
from spend_memory.ingestion.table import Page, Word, read_tables


def _row(number: int, debit: str, balance: str, credit: str = "") -> TableRow:
    return TableRow(
        date=f"{number + 12}/01/2026",
        description="SHOP",
        debit=debit,
        credit=credit,
        balance=balance,
        page=1,
        row=number,
        source_text=f"SHOP {debit} {balance}",
    )


def _build(rows: list[TableRow], *, scanned: bool = True):
    return build_transactions(
        rows, context="Currency: AED 2026", method="ocr", scanned=scanned
    )


def _page(number: int, *lines: str, scanned: bool = False) -> Page:
    """Lay out lines whose cells are separated by | at fixed places."""
    words = []
    for index, line in enumerate(lines):
        for column, cell in enumerate(line.split("|")):
            x = 40 + 130 * column
            for text in cell.split():
                words.append(Word(x, 40 + 20 * index, x + 6 * len(text), 50 + 20 * index, text))
                x += 6 * len(text) + 4
    return Page(number=number, words=tuple(words), scanned=scanned)


def test_an_amount_without_its_decimal_point_is_taken_from_the_balances() -> None:
    rows = _build(
        [
            _row(1, "10.00", "990.00"),
            _row(2, "20.00", "970.00"),
            _row(3, "3050", "939.50"),
            _row(4, "9.50", "930.00"),
        ]
    )

    assert [row.normalized_amount_text for row in rows] == ["-1000", "-2000", "-3050", "-950"]
    assert rows[2].amount_text == "3050"
    assert rows[2].extraction_confidence == 0.5


def test_an_unreadable_amount_beside_a_zero_is_kept_as_unreadable() -> None:
    rows = _build(
        [_row(number, "10.00", "", "0.00") for number in range(1, 6)] + [_row(6, "3050", "", "0.00")]
    )

    assert len(rows) == 6
    assert rows[-1].normalized_amount_text is None


def test_an_amount_that_contradicts_the_balance_is_marked_doubtful() -> None:
    rows = _build(
        [
            _row(1, "10.00", "990.00"),
            _row(2, "20.00", "970.00"),
            _row(3, "30.00", "900.00"),
            _row(4, "10.00", "890.00"),
        ],
        scanned=False,
    )

    assert [row.extraction_confidence <= 0.5 for row in rows] == [False, False, True, False]


def test_a_row_with_an_unreadable_date_does_not_borrow_the_date_above() -> None:
    lines = [f"{day:02}/01/2026|SHOP|10.00|{1000 - 10 * day}.00" for day in range(1, 9)]
    lines.insert(4, "O4/x1/2O26|SHOP|5.00|955.00")
    page = _page(1, "Date|Description|Debit|Balance", *lines, scanned=True)

    rows = read_tables([page]).rows

    assert len(rows) == 9
    assert [row.date for row in rows].count("") == 1


def test_a_page_with_illegible_column_names_uses_the_names_on_the_next_page() -> None:
    first = [f"{day:02}/01/2026|SHOP|10.00|{1000 - 10 * day}.00" for day in range(1, 6)]
    second = [f"{day:02}/01/2026|SHOP|10.00|{1000 - 10 * day}.00" for day in range(6, 9)]

    rows = read_tables(
        [
            _page(1, "Dxtx|Dxscrxx|Dxbx|Bxlxnx", *first, scanned=True),
            _page(2, "Date|Description|Debit|Balance", *second, scanned=True),
        ]
    ).rows

    assert [row.page for row in rows] == [1] * 5 + [2] * 3


def test_wrapped_cells_are_moved_below_the_cell_beside_them() -> None:
    page = np.full((200, 400), 255, dtype=np.uint8)
    for top in (20, 60):
        page[top : top + 20, 20:380] = 0  # ordinary lines
    page[110:130, 20:100] = 0  # a date, halfway between two lines
    page[98:118, 200:380] = 0
    page[122:142, 200:380] = 0

    strips = separate_uneven_cells(page)

    assert [strip.top for strip in strips] == [0, 98, 98, 142]
    assert (strips[1].pixels[:, 200:] == 255).all()
    assert (strips[2].pixels[:, :100] == 255).all()


_NAMES = "Date|Description|Debit|Credit|Balance"
_CONTACT = (
    "|For details visit your branch or call at|(021)||Page {0}",
    "|www.bank.example help@bank.example WhatsApp||1786786|{0}",
)


@pytest.mark.parametrize("scanned", [False, True])
@pytest.mark.parametrize("pages", [1, 3])
def test_contact_details_below_the_table_are_not_transactions(pages: int, scanned: bool) -> None:
    rows = read_tables(
        [
            _page(
                number,
                _NAMES,
                *(f"{day:02}/0{number}/2026|SHOP|10.00||{1000 - 10 * day}.00" for day in range(1, 6)),
                "", "",
                *(line.format(number) for line in _CONTACT),
                scanned=scanned,
            )
            for number in range(1, pages + 1)
        ]
    ).rows

    assert [(row.page, row.description, row.debit) for row in rows] == [
        (number, "SHOP", "10.00") for number in range(1, pages + 1) for _ in range(5)
    ]


def test_a_repeated_line_without_contact_wording_is_not_a_transaction() -> None:
    rows = read_tables(
        [
            _page(
                number,
                _NAMES,
                *(f"{day:02}/0{number}/2026|SHOP|10.00||{1000 - 10 * day}.00" for day in range(1, 6)),
                "", "",
                f"|Form 12B|4471||{number}",
            )
            for number in (1, 2, 3)
        ]
    ).rows

    assert {row.description for row in rows} == {"SHOP"}


def test_totals_of_both_sides_are_not_transactions() -> None:
    rows = read_tables(
        [
            _page(
                1,
                _NAMES,
                "01/01/2026|SHOP|10.00|0.00|990.00",
                "02/01/2026|SALARY|0.00|50.00|1,040.00",
                "|Total # of Transactions|1|1",
                "|Total Volume|10.00|50.00",
            )
        ]
    ).rows

    assert [row.description for row in rows] == ["SHOP", "SALARY"]


def test_entries_that_only_look_like_notices_are_kept() -> None:
    rows = read_tables(
        [
            _page(
                1,
                _NAMES,
                "01/01/2026|SHOP|10.00|0.00|990.00",
                "|WWW.SHOP.EXAMPLE|20.00|0.00|970.00",
                "|TOTAL PARCO FUEL|30.00|0.00|940.00",
                "02/01/2026|WHATSAPP CALL CREDIT|5|0.00|935.00",
            )
        ]
    ).rows

    assert [row.debit for row in rows] == ["10.00", "20.00", "30.00", "5"]


@pytest.mark.parametrize(
    ("lines", "amounts"),
    [
        pytest.param(
            ("01/01/2026|SHOP|1,500||98,500", "|WWW.SHOP.EXAMPLE|500||98,000"),
            ["1,500", "500"],
            id="whole numbers",
        ),
        pytest.param(
            ("01/01/2026|SHOP|10.00||990.00", "02/01/2026|ONLINE", "|WWW.SHOP.EXAMPLE|500||"),
            ["10.00", "500"],
            id="amount below its date",
        ),
        pytest.param(
            ("01/01/2026|SHOP|10.00||990.00", "|HELPLINE CHARGE|5||985.00"),
            ["10.00", "5"],
            id="printed balance",
        ),
        pytest.param(
            ("01/01/2026|TRANSFER|1,500||", "|TRANSFER FEE|25||"),
            ["1,500", "25"],
            id="the same fee on every page",
        ),
        pytest.param(
            ("01/01/2026|SHOP|10.00||990.00", "|TOTAL PARCO|30.00|30.00|960.00"),
            ["10.00", "30.00"],
            id="a shop called total",
        ),
    ],
)
def test_an_entry_that_resembles_a_footer_is_never_dropped(
    lines: tuple[str, ...], amounts: list[str]
) -> None:
    rows = read_tables([_page(number, _NAMES, *lines) for number in (1, 2)]).rows

    assert [row.debit for row in rows] == amounts * 2


def test_a_reference_wrapped_below_the_last_entry_stays_in_its_description() -> None:
    rows = read_tables(
        [_page(number, _NAMES, "01/01/2026|SHOP|10.00||990.00", "|CARD 4471") for number in (1, 2)]
    ).rows

    assert [row.description for row in rows] == ["SHOP CARD 4471"] * 2
