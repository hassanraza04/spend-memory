from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from statistics import median_low

from spend_memory.ingestion import columns
from spend_memory.ingestion.base import ParsedRawTransaction, ParserCapabilities
from spend_memory.ingestion.delimited import decode_text, split_records
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError
from spend_memory.ingestion.statement import (
    TableRow,
    balance_agreement,
    build_transactions,
)
from spend_memory.ingestion.values import (
    currency_from_token,
    looks_like_date,
    parse_amount,
)

_MAX_PREAMBLE_RECORDS = 40
_NOT_POSTED = re.compile(r"\b(?:revert|declin|fail|cancel|reject)", re.IGNORECASE)
_NOT_YET_POSTED = re.compile(r"\b(?:pending|authori[sz]|on hold|processing)", re.IGNORECASE)
_HELD = 0.5
_MONEY = re.compile(r"[-+(]?[\d,]*\d\.\d{2}\)?")
_SIDE_MONEY = re.compile(r"fee|vat|tax|rate|charge|commission|amount", re.IGNORECASE)
_DIRECTION_WORDS = frozenset({"debit", "credit", "dr", "cr"})

_Record = tuple[int, list[str]]
_Header = tuple[int, list[str | None]]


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
            context = "\n".join(
                [*(" ".join(cells) for _, cells in records[: header[0]]), _names_used(header, records)]
            )
        else:
            roles = _roles_from_values(records)
            body = records
            context = ""
        # An export that ends every line with a separator has one cell too many throughout.
        width = max(len(roles), median_low([len(cells) for _, cells in body] or [0]))
        rows = []
        units = _units(header, records)
        stray = _stray_amounts(body, roles, records[header[0]][1]) if header else set()
        for record in body:
            if header is not None and (next_header := _find_header([record])):
                roles = next_header[1]
                context += "\n" + _names_used(next_header, [record])
                units = _units(next_header, [record])
                width = max(len(roles), len(record[1]))
            elif (row := _table_row(*record, roles, units)) is not None:
                if len(record[1]) > width or any(record[1][len(roles) :]):
                    row.confidence = _HELD
                row.is_doubtful |= record[0] in stray
                rows.append(row)
        return build_transactions(
            rows, context=context, method="delimited_text", currency=self.currency
        )


def _units(header: _Header | None, records: Sequence[_Record]) -> dict[str, str]:
    """The currencies that the debit, credit and amount headings name."""
    if header is None:
        return {}
    index, roles = header
    return {
        role: currency
        for cell, role in zip(records[index][1], roles, strict=True)
        if role in {columns.DEBIT, columns.CREDIT, columns.AMOUNT}
        and (currency := columns.named_currency(cell))
    }


def _names_used(header: _Header, records: Sequence[_Record]) -> str:
    """Column names, without the currencies of amounts that are not read."""
    index, roles = header
    return " ".join(
        cell
        for cell, role in zip(records[index][1], roles, strict=True)
        if role not in {None, columns.IGNORED, *columns.OTHER_AMOUNTS} or "amount" not in cell.lower()
    )


def _find_header(records: Sequence[_Record]) -> _Header | None:
    for index, (_, cells) in enumerate(records[:_MAX_PREAMBLE_RECORDS]):
        roles = columns.settle_roles(
            [columns.column_role(cell, is_whole_cell=True) for cell in cells],
            [columns.named_currency(cell) for cell in cells],
        )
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


def _table_row(
    line: int, cells: list[str], roles: Sequence[str | None], units: dict[str, str] | None = None
) -> TableRow | None:
    values: dict[str, str] = {}
    descriptions: list[str] = []
    is_disputed = False
    for role, cell in zip(roles, cells, strict=False):
        if role is None or not cell:
            continue
        if role == columns.DESCRIPTION:
            if cell.lower() in _DIRECTION_WORDS:
                values[columns.KIND] = cell
            elif cell not in descriptions:
                descriptions.append(cell)
        else:
            is_disputed |= role == columns.CURRENCY and values.get(role, cell) != cell
            values.setdefault(role, cell)
    status = values.get(columns.STATUS, "")
    if _NOT_POSTED.search(status):
        return None
    if columns.DATE not in values and not any(
        values.get(role) for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT)
    ):
        return None
    amount, is_doubtful = columns.pick_amount(values)
    role = next((role for role in (columns.DEBIT, columns.CREDIT) if values.get(role)), columns.AMOUNT)
    printed, heading = values.get(columns.CURRENCY, ""), (units or {}).get(role)
    is_disputed |= heading is not None and currency_from_token(printed) not in {None, heading}
    return TableRow(
        date=values.get(columns.DATE, ""),
        description=" ".join(descriptions),
        debit=values.get(columns.DEBIT, ""),
        credit=values.get(columns.CREDIT, ""),
        amount=amount,
        balance=values.get(columns.BALANCE, ""),
        kind=values.get(columns.KIND, ""),
        currency=heading or printed,
        account=values.get(columns.ACCOUNT, ""),
        row=line,
        source_text=" | ".join(cells),
        confidence=_HELD if _NOT_YET_POSTED.search(status) else 1.0,
        is_doubtful=is_doubtful,
        is_disputed=is_disputed,
    )


def _stray_amounts(body: Sequence[_Record], roles: Sequence[str | None], names: Sequence[str]) -> set[int]:
    """Lines with money in a column of words, where a stray comma has shifted the cells."""
    stray: set[int] = set()
    for index, role in enumerate(roles):
        if role not in {None, columns.IGNORED} or _SIDE_MONEY.search(names[index]):
            continue
        cells = [(line, cells[index]) for line, cells in body if index < len(cells) and cells[index]]
        money = {line for line, cell in cells if _MONEY.fullmatch(cell)}
        if len(money) * 2 <= len(body):
            stray |= money
    return stray
