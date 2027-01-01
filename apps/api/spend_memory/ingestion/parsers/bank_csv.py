from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from spend_memory.ingestion import columns
from spend_memory.ingestion.base import ParsedRawTransaction, ParserCapabilities
from spend_memory.ingestion.delimited import decode_text, split_records
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError
from spend_memory.ingestion.statement import (
    TableRow,
    balance_agreement,
    build_transactions,
)
from spend_memory.ingestion.values import looks_like_date, parse_amount

_MAX_PREAMBLE_RECORDS = 40
_NOT_POSTED = frozenset({"reverted", "declined", "failed", "cancelled", "canceled", "rejected"})
_DIRECTION_WORDS = frozenset({"debit", "credit", "dr", "cr"})

_Record = tuple[int, list[str]]


@dataclass(frozen=True)
class BankCsvParser:
    """Read a bank's CSV export by its column names, in any order."""

    currency: str | None = None
    parser_id = "bank-csv"
    capabilities = ParserCapabilities(True, False, True, True, True)

    @property
    def version(self) -> str:
        return f"1.0+{self.currency}" if self.currency else "1.0"

    def with_currency(self, currency: str) -> BankCsvParser:
        return replace(self, currency=currency)

    def can_parse(self, document: bytes, filename: str) -> float:
        return 0.5 if filename.lower().endswith(".csv") else 0.0

    def parse(self, document: bytes) -> list[ParsedRawTransaction]:
        text = decode_text(document)
        if text is None:
            raise StatementParserError(ParserErrorCode.MALFORMED)
        records = split_records(text)
        header = _find_header(records)
        if header is not None:
            roles = header[1]
            body = records[header[0] + 1 :]
            context = "\n".join(" ".join(cells) for _, cells in records[: header[0] + 1])
        else:
            roles = _roles_from_values(records)
            body = records
            context = ""
        rows = [
            row
            for line, cells in body
            if (row := _table_row(line, cells, roles)) is not None
        ]
        return build_transactions(
            rows, context=context, method="delimited_text", currency=self.currency
        )


def _find_header(records: Sequence[_Record]) -> tuple[int, list[str | None]] | None:
    for index, (_, cells) in enumerate(records[:_MAX_PREAMBLE_RECORDS]):
        roles = [columns.column_role(cell, is_whole_cell=True) for cell in cells]
        roles = columns.settle_payments(roles)
        if columns.DATE not in roles and columns.VALUE_DATE in roles:
            roles[roles.index(columns.VALUE_DATE)] = columns.DATE
        if columns.DATE in roles and {columns.AMOUNT, columns.DEBIT, columns.CREDIT} & set(roles):
            return index, roles
    return None


def _roles_from_values(records: Sequence[_Record]) -> list[str | None]:
    """Work out columns from their contents when the export names none of them."""
    width = max((len(cells) for _, cells in records), default=0)
    full = [cells for _, cells in records if len(cells) == width]
    if width < 3 or len(full) < 0.9 * len(records):
        raise StatementParserError(ParserErrorCode.NO_TABLE)
    values = list(zip(*full, strict=True))
    dates = [index for index, column in enumerate(values) if all(map(looks_like_date, column))]
    money = [
        index
        for index, column in enumerate(values)
        if index not in dates and all(parse_amount(cell) is not None for cell in column)
    ]
    words = [index for index in range(width) if index not in (*dates, *money)]
    if not dates or not words or len(money) not in {1, 2}:
        raise StatementParserError(ParserErrorCode.NO_TABLE)
    roles: list[str | None] = [None] * width
    roles[dates[0]] = columns.DATE
    for index in words:
        roles[index] = columns.DESCRIPTION
    roles[money[0]] = columns.AMOUNT
    if len(money) == 2:
        roles[money[1]] = columns.BALANCE
        rows = [
            row for line, cells in records if (row := _table_row(line, cells, roles)) is not None
        ]
        agreeing, checked = balance_agreement(rows)
        if checked < 1 or agreeing < 0.9 * checked:
            raise StatementParserError(ParserErrorCode.NO_TABLE)
    return roles


def _table_row(line: int, cells: list[str], roles: Sequence[str | None]) -> TableRow | None:
    values: dict[str, str] = {}
    descriptions: list[str] = []
    for role, cell in zip(roles, cells, strict=False):
        if role is None or not cell:
            continue
        if role == columns.DESCRIPTION:
            if cell.lower() in _DIRECTION_WORDS:
                values[columns.KIND] = cell
            elif cell not in descriptions:
                descriptions.append(cell)
        else:
            values.setdefault(role, cell)
    if values.get(columns.STATUS, "").lower() in _NOT_POSTED:
        return None
    if columns.DATE not in values and not any(
        values.get(role) for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT)
    ):
        return None
    return TableRow(
        date=values.get(columns.DATE, ""),
        description=" ".join(descriptions),
        debit=values.get(columns.DEBIT, ""),
        credit=values.get(columns.CREDIT, ""),
        amount=values.get(columns.AMOUNT, ""),
        balance=values.get(columns.BALANCE, ""),
        kind=values.get(columns.KIND, ""),
        currency=values.get(columns.CURRENCY, ""),
        account=values.get(columns.ACCOUNT, ""),
        row=line,
        source_text=" | ".join(cells),
    )
