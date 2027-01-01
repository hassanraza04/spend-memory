from evaluations.statement_coverage import Score, score, summarise
from evaluations.statement_layouts import DEVELOPMENT_LAYOUTS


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
