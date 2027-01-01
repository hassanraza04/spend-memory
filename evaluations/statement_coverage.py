"""Measure how many made-up statement layouts the importer reads correctly."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from spend_memory.ingestion.parsers.statement_pdf import StatementTablePdfParser
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError

from evaluations.statement_layouts import (
    KINDS,
    REGIONAL_LAYOUTS,
    Layout,
    draw_statement,
    layout_of_kind,
    ledger,
    scan,
)

CONDITIONS: dict[str, Callable[[bytes], bytes]] = {
    "text PDF": lambda document: document,
    "clean scan": lambda document: scan(document, dpi=200),
    "tilted scan": lambda document: scan(document, dpi=200, tilt=1.5, blur=0.6),
    "poor scan": lambda document: scan(document, dpi=150, blur=0.7, noise=12, quality=50),
    "phone photo": lambda document: scan(
        document, dpi=180, tilt=-2.2, blur=0.8, noise=4, quality=60, shadow=0.5
    ),
}

_Row = tuple[str | None, str | None, str | None]


@dataclass(frozen=True)
class Score:
    layout: str
    condition: str
    expected: int
    read: int
    exact: int
    wrong_unflagged: int = 0
    held: int = 0
    asked_currency: bool = False
    kind: str = ""
    reason: str | None = None
    lost: int = 0  # rows missing from a statement that was otherwise accepted

    @property
    def is_complete(self) -> bool:
        """Every row exactly right, and none added."""
        return self.exact == self.expected == self.read


def _count_lost(missing: Counter[_Row], unexplained: Counter[_Row]) -> int:
    """Count the missing rows that no misread row stands for.

    A misread row stands for a missing one when they share a date or an amount.
    """
    left = list(unexplained.elements())
    lost = 0
    for posted, amount, _ in missing.elements():
        match = next((row for row in left if row[0] == posted and row[0]), None) or next(
            (row for row in left if row[1] is not None and row[1].lstrip("-") == amount.lstrip("-")),
            None,
        )
        if match is None:
            lost += 1
        else:
            left.remove(match)
    return lost


def score(layout: Layout, condition: str, kind: str = "") -> Score:
    """Count rows whose date, signed amount and currency are all exactly right."""
    expected = Counter(
        (entry.posted.isoformat(), str(entry.minor), layout.currency)
        for entry in ledger(layout)
    )
    document = CONDITIONS[condition](draw_statement(layout))
    parser = StatementTablePdfParser()
    asked_currency = False
    try:
        try:
            rows = parser.parse(document)
        except StatementParserError as error:
            if error.code is not ParserErrorCode.CURRENCY_NOT_FOUND:
                raise
            # The app asks for the currency and reads the statement again.
            asked_currency = True
            rows = parser.with_currency(layout.currency).parse(document)
    except StatementParserError as error:
        return Score(
            layout.name, condition, expected.total(), 0, 0,
            asked_currency=asked_currency, kind=kind, reason=error.code.value,
        )  # fmt: skip
    read = Counter(
        (row.normalized_date_text, row.normalized_amount_text, row.currency_text)
        for row in rows
    )
    # A misread row is acceptable only when the importer marks it as doubtful.
    unexplained = read - expected
    sure = Counter(
        (row.normalized_date_text, row.normalized_amount_text, row.currency_text)
        for row in rows
        if row.normalized_amount_text is not None
        and row.normalized_date_text is not None
        and row.extraction_confidence > 0.5
    )
    return Score(
        layout.name,
        condition,
        expected.total(),
        read.total(),
        (expected & read).total(),
        (unexplained & sure).total(),
        held=read.total() - sure.total(),
        asked_currency=asked_currency,
        kind=kind,
        lost=_count_lost(expected - read, unexplained),
    )


def score_all(layouts: Sequence[Layout], conditions: Sequence[str]) -> list[Score]:
    return [score(layout, condition) for condition in conditions for layout in layouts]


def _score_seed(job: tuple[int, str, str]) -> Score:
    seed, kind, condition = job
    return score(layout_of_kind(seed, kind), condition, kind)


def _score_regional(job: tuple[int, str]) -> Score:
    number, condition = job
    return score(REGIONAL_LAYOUTS[number], condition, "regional")


def summarise(scores: Sequence[Score]) -> dict[str, dict[str, int]]:
    """Total the scores for each condition."""
    summary: dict[str, dict[str, int]] = {}
    for item in scores:
        totals = summary.setdefault(
            item.condition,
            {
                "statements": 0,
                "fully_read": 0,
                "refused": 0,
                "rows": 0,
                "exact_rows": 0,
                "rows_lost": 0,
                "rows_held": 0,
                "wrong_rows_not_flagged": 0,
                "asked_for_currency": 0,
            },
        )
        totals["statements"] += 1
        totals["fully_read"] += item.is_complete
        totals["refused"] += item.reason is not None
        totals["rows"] += item.expected
        totals["exact_rows"] += item.exact
        totals["rows_lost"] += item.lost
        totals["rows_held"] += item.held
        totals["asked_for_currency"] += item.asked_currency
        totals["wrong_rows_not_flagged"] += item.wrong_unflagged
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--layouts", type=int, default=30)
    parser.add_argument("--conditions", nargs="+", choices=CONDITIONS, default=list(CONDITIONS))
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=list(KINDS))
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    seeds = range(options.first_seed, options.first_seed + options.layouts)
    jobs = [
        (seed, kind, condition)
        for condition in options.conditions
        for kind in options.kinds
        for seed in seeds
    ]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        scores = list(pool.map(_score_seed, jobs))
        regional = list(
            pool.map(
                _score_regional,
                [
                    (number, condition)
                    for condition in options.conditions
                    for number in range(len(REGIONAL_LAYOUTS))
                ],
            )
        )
    report = {
        "first_seed": options.first_seed,
        "layouts": options.layouts,
        "summary": {
            kind: summarise([item for item in scores if item.kind == kind])
            for kind in options.kinds
        }
        | {"regional": summarise(regional)},
        "incomplete": [asdict(item) for item in (*scores, *regional) if not item.is_complete],
    }
    if options.output:
        options.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
