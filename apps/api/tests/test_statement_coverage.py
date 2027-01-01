from collections import Counter

from evaluations.statement_coverage import Score, _count_lost, score, summarise
from evaluations.statement_layouts import DEVELOPMENT_LAYOUTS, layout_of_kind


def test_a_text_statement_scores_every_row() -> None:
    result = score(DEVELOPMENT_LAYOUTS[0], "text PDF")

    assert result.is_complete
    assert result.wrong_unflagged == 0


def test_the_summary_counts_refused_statements_as_rows_not_read() -> None:
    scores = [
        Score("one", "clean scan", expected=10, read=10, exact=10),
        Score("two", "clean scan", expected=8, read=0, exact=0, reason="rows_unreadable"),
    ]

    assert summarise(scores)["clean scan"] == {
        "statements": 2,
        "fully_read": 1,
        "refused": 1,
        "rows": 18,
        "exact_rows": 10,
        "rows_lost": 0,
        "rows_held": 0,
        "wrong_rows_not_flagged": 0,
        "asked_for_currency": 0,
    }


def test_an_extra_row_does_not_hide_a_lost_one() -> None:
    missing = Counter([("2026-01-13", "-500", "AED"), ("2026-01-14", "-700", "AED")])
    misread = ("2026-01-13", "-50", "AED")

    assert _count_lost(missing, Counter([misread])) == 1
    assert _count_lost(missing, Counter([misread, (None, "-900", "AED")])) == 1
    assert _count_lost(missing, Counter([misread, (None, "700", "AED")])) == 0


def test_numbers_in_descriptions_under_one_wide_heading_are_not_amounts() -> None:
    # The two headings touch, so "SHELL STATION 114" stands under the amount heading.
    assert score(layout_of_kind(20289, "credit card"), "text PDF").is_complete


def test_a_stacked_heading_is_not_joined_to_the_next_column() -> None:
    # "Transaction" stands above "Date", close to "Remarks".
    assert score(layout_of_kind(70236, "no balance"), "text PDF").is_complete
