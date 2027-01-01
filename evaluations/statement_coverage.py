"""Measure how many made-up statement layouts the importer reads correctly."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from spend_memory.ingestion.parsers.statement_pdf import StatementTablePdfParser
from spend_memory.ingestion.registry import StatementParserError

from evaluations.statement_layouts import (
    Layout,
    draw_statement,
    ledger,
    scan,
)

CONDITIONS: dict[str, Callable[[bytes], bytes]] = {
    "text PDF": lambda document: document,
    "clean scan": lambda document: scan(document, dpi=200),
    "tilted scan": lambda document: scan(document, dpi=200, tilt=1.5, blur=0.6),
    "poor scan": lambda document: scan(document, dpi=150, blur=0.7, noise=12, quality=50),
}


@dataclass(frozen=True)
class Score:
    layout: str
    condition: str
    expected: int
    read: int
    exact: int
    reason: str | None = None

    @property
    def is_complete(self) -> bool:
        return self.exact == self.expected == self.read


def score(layout: Layout, condition: str) -> Score:
    """Count rows whose date, signed amount and currency are all exactly right."""
    expected = Counter(
        (entry.posted.isoformat(), str(entry.minor), layout.currency)
        for entry in ledger(layout)
    )
    document = CONDITIONS[condition](draw_statement(layout))
    try:
        rows = StatementTablePdfParser().parse(document)
    except StatementParserError as error:
        return Score(layout.name, condition, expected.total(), 0, 0, error.code.value)
    read = Counter(
        (row.normalized_date_text, row.normalized_amount_text, row.currency_text)
        for row in rows
    )
    return Score(
        layout.name, condition, expected.total(), read.total(), (expected & read).total()
    )


def score_all(layouts: Sequence[Layout], conditions: Sequence[str]) -> list[Score]:
    return [score(layout, condition) for condition in conditions for layout in layouts]
