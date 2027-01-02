"""Find the transaction table on a page of positioned words.

The same code reads embedded PDF text and OCR output. It relies on three things
that hold across banks: columns have names, each row starts with a date, and the
numbers in one column line up with each other.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations, pairwise, permutations
from statistics import median, median_low

from spend_memory.ingestion import columns
from spend_memory.ingestion.statement import (
    TableRow,
    balance_agreement,
    is_balance_label,
)
from spend_memory.ingestion.values import (
    clean_scanned_date,
    currency_from_token,
    is_currency_unit,
    is_month,
    looks_like_date,
    parse_amount,
)


@dataclass(frozen=True)
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    confidence: float = 1.0

    @property
    def middle(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass(frozen=True)
class Page:
    number: int
    words: tuple[Word, ...]
    scanned: bool = False
    decimals: int = 2


@dataclass(frozen=True)
class Line:
    words: tuple[Word, ...]

    @property
    def middle(self) -> float:
        return median(word.middle for word in self.words)

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


@dataclass(frozen=True)
class Column:
    role: str
    x0: float
    x1: float
    title: str = ""


@dataclass(frozen=True)
class _Header:
    columns: tuple[Column, ...]
    first_line: int = 0
    last_line: int = 0
    coverage: float = 1.0
    named_words: int = 0
    dates_aligned: bool = False
    currency: str | None = None  # the one its amount columns are headed with
    is_guessed: bool = False  # a column was worked out from its numbers, not its name

    @property
    def useful(self) -> int:
        return len({column.role for column in self.columns} - {columns.IGNORED, columns.UNKNOWN})

    def of(self, *roles: str) -> list[Column]:
        return [column for column in self.columns if column.role in roles]


@dataclass(frozen=True)
class _Token:
    kind: str  # "date", "money" or "text"
    x0: float
    x1: float
    text: str
    confidence: float


@dataclass
class _ReadLine:
    """One printed line after its numbers have been placed in columns."""

    middle: float
    text: str
    confidence: float
    cells: dict[str, str] = field(default_factory=dict)
    left: float = 0.0
    has_unread_date: bool = False
    has_second_amount: bool = False
    has_stray_amount: bool = False  # printed among the amounts, but not read as one


@dataclass(frozen=True)
class TableResult:
    rows: tuple[TableRow, ...]
    found_header: bool


_MAX_DATE_WORDS = 6
# "Total" alone is a footer, but it also starts the name of a fuel company.
_FOOTER = re.compile(
    r"\W*(?:page \d|(?:sub|grand|page)[ -]?total|totals?(?:\W*\Z|[\s:]*[\d(]|\s+(?:aed|pkr|"
    r"debits?|credits?|withdrawals?|deposits?|amount|balance|for|of|transactions?|payments?|"
    r"charges?|paid|money|turnover|number)\b)|end of statement|this is a (?:computer|system)|"
    r"continued\b|turnover)",
    re.IGNORECASE,
)
# A number OCR could not finish. Its row must not borrow the next row's amount.
_GARBLED_NUMBER = re.compile(r"\d[^\w\s]+\d{2}\W*(?:\s|\Z)")
_CENTS = re.compile(r"[.,]\d{2,3}\b")
# How a bank tells customers to reach it, in print that can end in a phone or page number.
_CONTACT = re.compile(
    r"\bwww\.|https?://|\S@\S+\.\w|\bpage\W*\d+(?:\s*(?:of|/)\s*\d+)?\W*\Z|"
    r"\b(?:call (?:us|at|on)|help ?line|hot ?line|uan|whats ?app|toll[- ]free|"
    r"visit (?:us|your|our|any)|customer (?:care|support))\b",
    re.IGNORECASE,
)
_BULLETS = "|[]{}_~`‘’“”\"'"


def read_tables(pages: Sequence[Page]) -> TableResult:
    """Read every transaction row, using one header for the pages that follow it."""
    repeated = _repeated_lines(pages)
    rows: list[TableRow] = []
    header: _Header | None = None
    found_header = False
    section = ""
    unnamed: list[Page] = []
    for page in pages:
        lines = group_lines(page.words)
        start = 0
        for next_header in (*_find_headers(lines, scanned=page.scanned), None):
            stop = len(lines) if next_header is None else next_header.first_line
            if header is not None:
                body = [
                    line for line in lines[start:stop] if _fingerprint(line) not in repeated
                ]
                body_rows, header = _settle_body(body, header, page)
                found = _in_section(body_rows, section)
                if not page.scanned:
                    _carry_date(rows, found)
                _name_currency(found, header)
                rows.extend(found)
            if next_header is not None:
                if header is None and start == 0:
                    rows.extend(_read_earlier(unnamed, next_header, repeated))
                above = lines[max(start, next_header.first_line - 3) : next_header.first_line]
                section = _section_direction(above) or ("" if start else section)
                header, found_header = next_header, True
                start = next_header.last_line + 1
        if header is None:
            unnamed.append(page)
    if not rows:
        rows = _read_without_header(pages, repeated)
    return TableResult(tuple(rows), found_header)


def _name_currency(rows: Sequence[TableRow], header: _Header) -> None:
    """A currency in the heading of the amounts wins over one printed in the row."""
    for row in rows:
        if header.currency:
            row.is_disputed = currency_from_token(row.currency) not in {None, header.currency}
            row.currency = header.currency


def _read_earlier(
    pages: Sequence[Page], header: _Header, repeated: set[tuple[str, int]]
) -> list[TableRow]:
    """Read pages whose own column names were illegible.

    Balances that add up prove the columns. Without them, a scanned row is held for
    review, because leaving it out would lose it without a word.
    """
    rows = []
    for page in pages:
        lines = [line for line in group_lines(page.words) if _fingerprint(line) not in repeated]
        found = _read_body(lines, header, page)
        agreeing, checked = balance_agreement(
            found, scanned=page.scanned, decimals=page.decimals
        )
        if checked and agreeing * 2 > checked:
            rows.extend(found)
        elif page.scanned:
            for row in found:
                row.is_disputed = True
            rows.extend(found)
    return rows


def _carry_date(earlier: Sequence[TableRow], rows: Sequence[TableRow]) -> None:
    date = next((row.date for row in reversed(earlier) if row.date), "")
    for row in rows:
        if row.date:
            return
        if row.date_is_carried:
            row.date = date


_MONEY_IN_TITLE = re.compile(r"\b(?:deposits?|additions|credits?(?! (?:card|limit))|money in|paid in)\b", re.IGNORECASE)
_MONEY_OUT_TITLE = re.compile(
    r"\b(?:withdrawals?|debits?|checks? paid|cheques? paid|purchases|payments made|"
    r"money out|paid out|fees)\b",
    re.IGNORECASE,
)


def _section_direction(lines: Sequence[Line]) -> str:
    """Some banks print money in and money out as separate, titled tables."""
    for line in reversed(lines):
        is_in = _MONEY_IN_TITLE.search(line.text) is not None
        is_out = _MONEY_OUT_TITLE.search(line.text) is not None
        has_number = any(character.isdigit() for character in line.text)
        if is_in != is_out and len(line.words) <= 6 and not has_number:
            return "CR" if is_in else "DR"
    return ""


def _in_section(rows: list[TableRow], section: str) -> list[TableRow]:
    for row in rows:
        if section and row.amount and not row.balance and not row.kind:
            row.kind = section
    return rows


def group_lines(words: Sequence[Word]) -> list[Line]:
    cleaned = [
        Word(word.x0, word.y0, word.x1, word.y1, text, word.confidence)
        for word in words
        if (text := word.text.strip(_BULLETS + " \u00a0"))
    ]
    if not cleaned:
        return []
    tolerance = 0.35 * _text_height(cleaned)
    groups: list[list[Word]] = []
    for word in sorted(cleaned, key=lambda item: item.middle):
        if groups and word.middle - median(w.middle for w in groups[-1]) <= tolerance:
            groups[-1].append(word)
        else:
            groups.append([word])
    return [Line(tuple(sorted(group, key=lambda item: item.x0))) for group in groups]


def _text_height(words: Sequence[Word]) -> float:
    return median(word.y1 - word.y0 for word in words)


def _fingerprint(line: Line) -> tuple[str, int]:
    height = _text_height(line.words)
    return re.sub(r"\d+", "#", line.text.lower()), round(line.middle / height)


def _repeated_lines(pages: Sequence[Page]) -> set[tuple[str, int]]:
    """Page furniture: the same wording at the same height, outside the rows.

    Where every number in the rows prints cents, a line further below whose numbers
    have none can be furniture too.
    """
    if len(pages) < 2:
        return set()
    counts: Counter[tuple[str, int]] = Counter()
    for page in pages:
        lines = group_lines(page.words)
        tokens = [_tokens(line.words) for line in lines]
        kinds = [{token.kind for token in found} for found in tokens]
        dated = [index for index, kind in enumerate(kinds) if {"date", "money"} <= kind]
        first, last = (dated[0], dated[-1]) if dated else (len(lines), -1)
        margin = _bottom_margin(lines, tokens, page.decimals)
        counts.update(
            {
                _fingerprint(line)
                for index, line in enumerate(lines)
                if not first <= index <= last
                and "date" not in kinds[index]
                and (
                    "money" not in kinds[index]
                    or index >= margin and not _CENTS.search(line.text)
                )
            }
        )
    return {key for key, count in counts.items() if count >= max(2, len(pages) / 2)}


def _prints_cents(text: str, decimals: int) -> bool:
    """Unlike "1,500", where the mark only groups thousands."""
    mark = "[.,]" if decimals == 2 else "[.]"
    return decimals > 0 and re.search(rf"{mark}\d{{{decimals}}}(?!\d)", text) is not None


def _bottom_margin(
    lines: Sequence[Line], tokens: Sequence[Sequence[_Token]], decimals: int
) -> int:
    """The first line that is set apart below rows whose numbers all print cents."""
    dated = [
        index for index, found in enumerate(tokens) if any(token.kind == "date" for token in found)
    ]
    numbers = [
        [token.text for token in tokens[index] if token.kind == "money"] for index in dated
    ]
    if not dated or not numbers[-1] or not all(
        _prints_cents(text, decimals) for texts in numbers for text in texts
    ):
        return len(lines)
    height = _text_height([word for line in lines for word in line.words])
    return next(
        (
            index
            for index in range(dated[-1] + 1, len(lines))
            if lines[index].middle - lines[index - 1].middle > 2.5 * height
        ),
        len(lines),
    )


# Headers


def _find_headers(lines: Sequence[Line], *, scanned: bool = False) -> Iterator[_Header]:
    candidates = [
        header
        for start in range(len(lines))
        for size in (1, 2, 3)
        if start + size <= len(lines)
        and (header := _header_from(lines[start : start + size], start, scanned=scanned))
    ]
    while candidates:
        first = candidates[0]
        # Windows that share a line are rival readings of the same header.
        rivals = [item for item in candidates if item.first_line <= first.last_line + 1]
        best = max(
            rivals, key=lambda item: (item.useful, item.coverage, item.named_words)
        )
        yield best
        candidates = [item for item in candidates if item.first_line > best.last_line]


def _header_from(
    lines: Sequence[Line], first_line: int, *, scanned: bool = False
) -> _Header | None:
    words = [word for line in lines for word in line.words]
    if len(words) > 30:
        return None
    if len(lines) > 1 and any(_has_values(line) for line in lines):
        return None  # A first row can describe itself in the same words as a heading.
    height = _text_height(words)
    # OCR measures the letters alone, and a PDF the full height of their line.
    reach = (2.8 if scanned else 2.2) * height
    if len(lines) > 1 and any(
        below.middle - above.middle > reach
        for above, below in pairwise(lines)
    ):
        return None
    if len(lines) == 1:
        found, named = _names_in_line(lines[0].words, height)
    else:
        found, named = _names_in_stack(lines, height)
    if named * 10 < len(words) * 6:
        return None
    found = _settle_meanings(found)
    roles = Counter(column.role for column in found)
    has_date = roles[columns.DATE] or roles[columns.VALUE_DATE]
    has_money = any(
        roles[role]
        for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT)
    )
    if not has_date or not has_money or len(found) - roles[columns.UNKNOWN] < 3:
        return None
    return _Header(
        tuple(_settle_duplicates(found)),
        first_line,
        first_line + len(lines) - 1,
        named / len(words),
        named,
        currency=_heading_currency(found),
    )


def _heading_currency(found: Sequence[Column]) -> str | None:
    named = {
        columns.named_currency(column.title) for column in found if column.role in _AMOUNTS
    } - {None}
    return named.pop() if len(named) == 1 else None


def _has_values(line: Line) -> bool:
    return any(re.search(r"\d\D?\d\D?\d", word.text) for word in line.words) or any(
        token.kind == "date" for token in _tokens(line.words)
    )


def _names_in_line(words: Sequence[Word], height: float) -> tuple[list[Column], int]:
    """Match the longest known column names, ignoring how far apart they are."""
    found: list[Column] = []
    named = index = 0
    while index < len(words):
        for size in range(min(columns.LONGEST_NAME + 1, len(words) - index), 0, -1):
            group = words[index : index + size]
            if any(
                right.x0 - left.x1 > 1.5 * height
                for left, right in pairwise(group)
            ):
                continue
            role = columns.column_role(" ".join(word.text for word in group))
            if role is not None:
                title = " ".join(word.text for word in group)
                found.append(Column(role, group[0].x0, group[-1].x1, title))
                named += size
                index += size
                break
        else:
            # Units like "(AED)" belong to the name on their left.
            if found and is_currency_unit(words[index].text):
                named += 1
                found[-1] = replace(found[-1], title=f"{found[-1].title} {words[index].text}")
            else:
                found.append(Column(columns.UNKNOWN, words[index].x0, words[index].x1))
            index += 1
    return found, named


def _names_in_stack(lines: Sequence[Line], height: float) -> tuple[list[Column], int]:
    """Join names that wrap onto a second or third line within one column."""
    cells: list[list[Word]] = []
    for line in lines:
        pieces: list[list[Word]] = []
        for word in line.words:
            # Apart, "Paid" and "in" would each name a column, and the wrong one.
            is_pair = bool(pieces) and (
                columns.is_split_name(pieces[-1][-1].text, word.text)
                or columns.column_role(" ".join(w.text for w in (*pieces[-1], word)))
                in {columns.DATE, columns.VALUE_DATE}
            )
            if pieces and word.x0 - pieces[-1][-1].x1 <= (1.5 if is_pair else 0.7) * height:
                pieces[-1].append(word)
            else:
                pieces.append([word])
        pieces = [part for piece in pieces for part in _split_names(piece)]
        for piece in pieces:
            overlapping = [
                cell
                for cell in cells
                if min(piece[-1].x1, max(w.x1 for w in cell))
                > max(piece[0].x0, min(w.x0 for w in cell))
            ]
            if overlapping:
                overlapping[0].extend(piece)
            else:
                cells.append(piece)
    found: list[Column] = []
    named = 0
    for cell in sorted(cells, key=lambda item: min(word.x0 for word in item)):
        title = " ".join(word.text for word in cell)
        role = columns.column_role(title, is_whole_cell=True)
        if role is not None:
            found.append(
                Column(role, min(w.x0 for w in cell), max(w.x1 for w in cell), title)
            )
            named += len(cell)
        else:
            found.append(
                Column(columns.UNKNOWN, min(w.x0 for w in cell), max(w.x1 for w in cell))
            )
    return found, named


def _split_names(words: list[Word]) -> list[list[Word]]:
    """Separate crowded neighbours such as "Credit" and "Ledger Balance"."""

    def role(group: Sequence[Word]) -> str | None:
        return columns.column_role(" ".join(word.text for word in group))

    if role(words) is None:
        for index in range(1, len(words)):
            left, right = role(words[:index]), role(words[index:])
            if left and right and left != right:
                return [words[:index], words[index:]]
    return [words]


def _settle_meanings(found: list[Column]) -> list[Column]:
    roles = columns.settle_roles(
        [column.role for column in found],
        [columns.named_currency(column.title) for column in found],
    )
    return [replace(column, role=role) for role, column in zip(roles, found, strict=True)]


def _settle_duplicates(found: list[Column]) -> list[Column]:
    """Keep one column per role so that every cell has a single meaning."""
    settled: list[Column] = []
    seen: set[str] = set()
    roles = {column.role for column in found}
    for column in found:
        role = column.role
        if role == columns.VALUE_DATE and columns.DATE not in roles and role not in seen:
            seen.add(role)
            role = columns.DATE
        elif role == columns.DATE and role in seen:
            role = columns.VALUE_DATE
        elif role == columns.DESCRIPTION and role in seen:
            role = columns.DESCRIPTION
        elif role in columns.NUMERIC and role in seen:
            role = columns.IGNORED
        seen.add(role)
        settled.append(Column(role, column.x0, column.x1))
    return settled


# Lines and cells


def _tokens(words: Sequence[Word], *, scanned: bool = False) -> list[_Token]:
    tokens: list[_Token] = []
    height = _text_height(words) if words else 0.0
    index = 0
    while index < len(words):
        for kind, longest in (("date", _MAX_DATE_WORDS), ("money", 4)):
            size = _match_size(words[index : index + longest], kind, height, scanned)
            if size:
                break
        else:
            kind, size = "text", 1
        group = words[index : index + size]
        tokens.append(
            _Token(
                kind,
                group[0].x0,
                group[-1].x1,
                ("" if scanned and _is_split_number(group) else " ").join(
                    word.text for word in group
                ),
                min(word.confidence for word in group),
            )
        )
        index += size
    return tokens


def _match_size(words: Sequence[Word], kind: str, height: float, scanned: bool) -> int:
    reach = 1
    # Letter-spaced type leaves wide gaps inside a date.
    widest_gap = (1.6 if kind == "date" else 1.2) * height
    while (
        reach < len(words) and words[reach].x0 - words[reach - 1].x1 <= widest_gap
    ):
        reach += 1
    for size in range(reach, 0, -1):
        text = " ".join(word.text for word in words[:size])
        if (
            size > 1
            and words[0].text in {"-", "–", "—"}
            and words[1].x0 - words[0].x1 > 0.5 * height
        ):
            continue  # A dash standing for an empty cell, not a minus sign.
        if kind == "date":
            following = words[size].text if size < reach else ""
            if re.search(r"[a-z]\W+\d{2}\Z", text, re.IGNORECASE) and is_month(following):
                continue  # "20 Dec 21 Dec" is two dates, not one from 2021.
            if looks_like_date(clean_scanned_date(text) if scanned else text):
                return size
        elif scanned and _is_split_number(words[:size]) or parse_amount(text, scanned=scanned) is not None and not (
            # "4471 250.00" is a reference beside an amount, not one number.
            size > 1
            and all(re.search(r"\d", word.text) for word in words[:size])
            and not _is_spaced_number(words[:size], height)
        ):
            return size
    return 0


def _is_spaced_number(words: Sequence[Word], height: float) -> bool:
    """Countries that write a decimal comma often put spaces between thousands."""
    text = " ".join(word.text for word in words)
    return re.fullmatch(r"[-+]?\d{1,3}(?: \d{3})+,\d{2}[-+]?", text) is not None and all(
        right.x0 - left.x1 <= 0.6 * height for left, right in pairwise(words)
    )


def _is_split_number(words: Sequence[Word]) -> bool:
    """OCR can read "586.77" as "586.7 7" when the letters are widely spaced."""
    joined = "".join(word.text for word in words)
    return (
        len(words) > 1
        and re.search(r"\d[.,]\d?\Z", words[0].text) is not None
        and re.search(r"\d[.,]\d{2}\D{0,3}\Z", joined) is not None
        and parse_amount(joined, scanned=True) is not None
    )


def _distance(token: _Token, column: Column) -> float:
    gap = max(column.x0 - token.x1, token.x0 - column.x1, 0.0)
    centers = abs((token.x0 + token.x1) - (column.x0 + column.x1)) / 2
    return gap + 0.1 * centers


def _read_body(lines: Sequence[Line], header: _Header, page: Page) -> list[TableRow]:
    return _settle_body(lines, header, page)[0]


def _settle_body(
    lines: Sequence[Line], header: _Header, page: Page
) -> tuple[list[TableRow], _Header]:
    """Read rows, working out any column whose name is not in the vocabulary.

    The header comes back with the columns that were worked out, for the pages that
    follow without names of their own.
    """
    rows = _read_named(lines, _without_unknown(header), page)
    missing = [
        role
        for role in (columns.DEBIT, columns.CREDIT, columns.BALANCE)
        if not header.of(role) and not (role != columns.BALANCE and header.of(columns.AMOUNT))
    ]
    unknown = [column for column in header.of(columns.UNKNOWN) if _holds_numbers(lines, column, header)]
    # "1234" under "Card" is no amount where the amounts print cents.
    prints_cents = any(_CENTS.search(row.debit_or_credit()) for row in rows)
    has_amounts = any(
        not prints_cents or _holds_numbers(lines, column, header, with_cents=True)
        for column in unknown
    )
    if not missing or not unknown:
        if header.is_guessed or has_amounts:
            _doubt_lone_side(rows, header)
        return rows, header

    def quality(candidate: list[TableRow]) -> tuple[int, int]:
        agreeing, _ = balance_agreement(
            candidate, scanned=page.scanned, decimals=page.decimals
        )
        # An amount of 0.00 stands for an empty cell.
        return agreeing, sum(
            re.search(r"[1-9]", row.debit_or_credit()) is not None for row in candidate
        )

    best, settled = quality(rows), header
    size = min(len(missing), len(unknown))
    for chosen in combinations(unknown, size):
        for roles in permutations(missing, size):
            named = dict(zip(chosen, roles, strict=True))
            guess = replace(
                header,
                columns=tuple(
                    replace(column, role=named[column]) if column in named else column
                    for column in header.columns
                ),
                is_guessed=True,
            )
            candidate = _read_named(lines, _without_unknown(guess), page)
            if quality(candidate) > best:
                rows, best, settled = candidate, quality(candidate), guess
    if settled.is_guessed or has_amounts:
        _doubt_lone_side(rows, settled)
    return rows, settled


def _doubt_lone_side(rows: Sequence[TableRow], header: _Header) -> None:
    """Only a balance can show that amounts beside an unknown name are on the right side."""
    is_lone = bool(header.of(columns.DEBIT)) != bool(header.of(columns.CREDIT))
    if header.is_guessed or is_lone:
        for row in rows:
            row.is_doubtful = True


def _without_unknown(header: _Header) -> _Header:
    return replace(
        header,
        columns=tuple(
            replace(column, role=columns.IGNORED) if column.role == columns.UNKNOWN else column
            for column in header.columns
        ),
    )


def _holds_numbers(
    lines: Sequence[Line], column: Column, header: _Header, *, with_cents: bool = False
) -> bool:
    """Whether numbers stand under this heading, or nearer to it than to any other."""
    return any(
        token.kind == "money"
        and (not with_cents or _CENTS.search(token.text))
        and (
            token.x1 > column.x0
            and token.x0 < column.x1
            or _CENTS.search(token.text)
            and min(header.columns, key=lambda item: _distance(token, item)) is column
        )
        for line in lines
        for token in _tokens(line.words)
    )


def _read_named(lines: Sequence[Line], header: _Header, page: Page) -> list[TableRow]:
    if not lines:
        return []
    tokenized = [_tokens(line.words, scanned=page.scanned) for line in lines]
    header = _align_dates(header, tokenized)
    numeric = header.of(*columns.NUMERIC, *columns.OTHER_AMOUNTS)
    height = _text_height([word for line in lines for word in line.words])
    left_edge = min(column.x0 for column in numeric) - 2 * height
    bands = _number_bands(
        (
            token
            for tokens in tokenized
            for has_date in [_row_date(tokens, header) is not None]
            for token in tokens
            if has_date or _CENTS.search(token.text)
        ),
        left_edge,
        height,
    )
    bands = _without_numbered_names(bands, numeric, tokenized)
    best: tuple[tuple[int, float], list[TableRow], _Placement] | None = None
    for cost, placement in _placements(bands, numeric):
        rows = _assemble(
            [
                _place(line, tokens, header, placement, page)
                for line, tokens in zip(lines, tokenized, strict=True)
            ],
            page,
            height,
        )
        agreeing, _checked = balance_agreement(
            rows, scanned=page.scanned, decimals=page.decimals
        )
        score = (agreeing, -cost)
        if best is None or score > best[0]:
            best = (score, rows, placement)
    rows = [] if best is None else best[1]
    if best is not None and _is_side_unclear(rows, best[2], header):
        for row in rows:
            row.is_doubtful = True
    if page.scanned:
        # A scan can lose a date or number, so keep the row and let it be reported.
        undated = [row for row in rows if row.date_is_carried]
        if len(undated) * 10 <= len(rows):
            for row in undated:
                row.is_disputed = True
        return rows
    return [
        row for row in rows if row.debit_or_credit() or row.balance or row.has_other_amount
    ]


def _is_side_unclear(rows: Sequence[TableRow], placement: _Placement, header: _Header) -> bool:
    """Numbers in only one of two columns, under neither name or under both, may be in either."""
    if header.of(columns.BALANCE) or not (header.of(columns.DEBIT) and header.of(columns.CREDIT)):
        return False
    if any(row.debit for row in rows) == any(row.credit for row in rows):
        return False
    sides = header.of(columns.DEBIT, columns.CREDIT)
    for x0, x1, role in placement:
        under = [column.role for column in sides if x0 < column.x1 and x1 > column.x0]
        if under == [role]:
            return False
    return True


def _number_bands(
    tokens: Iterator[_Token], left_edge: float, height: float
) -> list[tuple[float, float]]:
    """Merge numbers that overlap horizontally, which gives one band per column."""
    bands: list[tuple[float, float]] = []
    spans = sorted(
        (token.x0, token.x1)
        for token in tokens
        if token.kind == "money" and token.x1 > left_edge
    )
    for x0, x1 in spans:
        if bands and x0 < bands[-1][1] + 0.1 * height:
            bands[-1] = (bands[-1][0], max(bands[-1][1], x1))
        else:
            bands.append((x0, x1))
    return bands


def _without_numbered_names(
    bands: list[tuple[float, float]], numeric: Sequence[Column], lines: Sequence[Sequence[_Token]]
) -> list[tuple[float, float]]:
    """Drop whole numbers such as "STATION 114" that share a wide heading with the amounts."""
    amounts = {
        band
        for band in bands
        for tokens in lines
        for token in tokens
        if token.x0 < band[1] and token.x1 > band[0] and _CENTS.search(token.text)
    }
    return [
        band
        for band in bands
        if band in amounts
        or not any(
            all(column.x0 < x1 and column.x1 > x0 for x0, x1 in (band, other))
            for column in numeric
            for other in amounts
        )
    ]


_Placement = tuple[tuple[float, float, str], ...]


def _placements(
    bands: Sequence[tuple[float, float]], numeric: Sequence[Column]
) -> list[tuple[float, _Placement]]:
    """Every left-to-right match of number bands to named columns, cheapest first."""
    numeric = sorted(numeric, key=lambda column: column.x0)
    if len(bands) > 9:
        bands = bands[-9:]
    size = min(len(bands), len(numeric))
    options: list[tuple[float, _Placement]] = []
    for chosen in combinations(bands, size):
        for named in combinations(numeric, size):
            cost = sum(
                _distance(_Token("money", x0, x1, "", 1.0), column)
                for (x0, x1), column in zip(chosen, named, strict=True)
            )
            options.append(
                (
                    cost,
                    tuple(
                        (x0, x1, column.role)
                        for (x0, x1), column in zip(chosen, named, strict=True)
                    ),
                )
            )
    return sorted(options, key=lambda option: option[0])[:12]


def _align_dates(header: _Header, lines: Sequence[Sequence[_Token]]) -> _Header:
    """Move the two date columns to where rows with both dates print them."""
    if not (header.of(columns.DATE) and header.of(columns.VALUE_DATE)):
        return header
    pairs = [
        dates
        for tokens in lines
        if len(dates := [token for token in tokens if token.kind == "date"]) == 2
    ]
    if not pairs:
        return header
    first, second = (
        (
            median_low([pair[side].x0 for pair in pairs]),
            median_low([pair[side].x1 for pair in pairs]),
        )
        for side in (0, 1)
    )
    left_role = min(
        header.of(columns.DATE, columns.VALUE_DATE), key=lambda column: column.x0
    ).role
    return replace(
        header,
        columns=tuple(
            Column(column.role, *(first if column.role == left_role else second))
            if column.role in {columns.DATE, columns.VALUE_DATE}
            else column
            for column in header.columns
        ),
        dates_aligned=True,
    )


def _row_date(tokens: Sequence[_Token], header: _Header) -> _Token | None:
    """The token under the date column, if this line starts a row."""
    others = [
        column
        for column in header.columns
        if header.dates_aligned or column.role != columns.VALUE_DATE
    ]
    found = []
    if not header.of(columns.VALUE_DATE):
        # The first of two adjacent dates is the transaction's own date.
        dates = [token for token in tokens if token.kind == "date"]
        if len(dates) == 2 and tokens[tokens.index(dates[0]) + 1] is dates[1]:
            tokens = dates[:1]
    for token in tokens:
        if token.kind != "date":
            continue
        nearest = min(others, key=lambda column: _distance(token, column))
        if nearest.role == columns.DATE:
            found.append((_distance(token, nearest), token))
    return min(found, key=lambda item: item[0])[1] if found else None


def _place(
    line: Line,
    tokens: Sequence[_Token],
    header: _Header,
    placement: _Placement,
    page: Page,
) -> _ReadLine:
    row_date = _row_date(tokens, header)
    cells: dict[str, list[str]] = {}
    left = None
    used = [token for token in tokens if token is row_date]
    last_role = None
    has_second_amount = False
    for token in tokens:
        if token is row_date:
            cells[columns.DATE] = [token.text]
            continue
        if not re.search(r"\w", token.text):
            continue  # Dashes stand for an empty cell.
        role = None
        if token.kind == "money":
            role = next(
                (role for x0, x1, role in placement if token.x0 < x1 and token.x1 > x0), None
            )
            if role in cells:
                role, has_second_amount = None, True
        elif last_role and re.fullmatch(r"(?:CR|DR)\.?", token.text, re.IGNORECASE):
            cells[last_role].append(token.text)
            continue
        elif last_role and page.scanned and re.fullmatch(r"[O0QG]R\.?", token.text):
            has_second_amount = True  # CR or DR, and nothing shows which.
            continue
        if role is None:
            role = _text_role(token, header)
        else:
            last_role = role
            used.append(token)
        if role == columns.DESCRIPTION and left is None:
            left = token.x0
        cells.setdefault(role, []).append(token.text)
    if row_date is not None and not any(role in cells for role in _AMOUNTS):
        for token in tokens:
            if role := _unread_amount_role(token, header, placement):
                cells[role] = [token.text]
                has_second_amount |= token.kind == "money"
                break
    confidence = min((token.confidence for token in used), default=1.0)
    return _ReadLine(
        middle=line.middle,
        text=line.text,
        confidence=confidence if page.scanned else 1.0,
        cells={role: " ".join(texts) for role, texts in cells.items()},
        left=line.words[0].x0 if left is None else left,
        has_second_amount=has_second_amount,
        has_stray_amount=page.scanned
        and any(
            token not in used
            and re.search(r"\d[.,]\d{2}\b", token.text)
            and token.x0 < x1
            and token.x1 > x0
            for token in tokens
            for x0, x1, _ in placement
        ),
        has_unread_date=row_date is None
        and any(
            # OCR can turn a whole date into letters.
            re.search(r"[\w?]" if page.scanned else r"\d", token.text)
            and token.x0 < column.x1
            and token.x1 > column.x0
            for token in tokens
            for column in header.of(columns.DATE)
        ),
    )


_AMOUNTS = (columns.DEBIT, columns.CREDIT, columns.AMOUNT)


def _unread_amount_role(token: _Token, header: _Header, placement: _Placement) -> str | None:
    """The amount column over text with digits that was not placed in any column."""
    if token.kind == "date" or not re.search(r"\d", token.text):
        return None
    if _text_role(token, header) != columns.DESCRIPTION:
        return None
    spans = [*placement, *((column.x0, column.x1, column.role) for column in header.columns)]
    return next(
        (
            role
            for x0, x1, role in spans
            if role in _AMOUNTS and token.x0 < x1 and token.x1 > x0
        ),
        None,
    )


def _text_role(token: _Token, header: _Header) -> str:
    """Side columns claim only text that starts under their own name."""
    if token.kind == "date" and header.of(columns.VALUE_DATE):
        nearest = min(header.columns, key=lambda column: _distance(token, column))
        if nearest.role == columns.VALUE_DATE:
            return columns.VALUE_DATE
    ordered = sorted(header.columns, key=lambda column: column.x0)
    for index, column in enumerate(ordered):
        if column.role in {
            columns.DESCRIPTION, columns.DATE, *columns.NUMERIC, *columns.OTHER_AMOUNTS
        }:  # fmt: skip
            continue
        following = ordered[index + 1].x0 if index + 1 < len(ordered) else float("inf")
        slack = 0.15 * (column.x1 - column.x0)
        if column.x0 - slack <= token.x0 < min(following, column.x1 + slack):
            return column.role
    return columns.DESCRIPTION


# Rows


def _amount_text(line: _ReadLine) -> str:
    return " ".join(line.cells[role] for role in _AMOUNTS if role in line.cells)


def _is_notice(line: _ReadLine, *, prints_cents: bool, scanned: bool) -> bool:
    """A line of contact details, whose phone or page number sits under an amount."""
    if not prints_cents or _CENTS.search(line.text):
        return False
    # A scan can lose the date and decimal point of a real row, so ask for more there.
    return len(_CONTACT.findall(line.text)) >= (2 if scanned else 1)


def _is_summary(line: _ReadLine) -> bool:
    """Totals of both sides, with no balance. A transaction only ever fills one side."""
    if columns.BALANCE in line.cells:
        return False
    return re.match(r"\W*(?:grand |sub[ -]?)?totals?\b", line.text, re.IGNORECASE) is not None and all(
        re.search(r"[1-9]", line.cells.get(role, "")) for role in (columns.DEBIT, columns.CREDIT)
    )


def _assemble(lines: Sequence[_ReadLine], page: Page, height: float) -> list[TableRow]:
    """Join wrapped lines to the row they belong to."""
    anchors: list[tuple[int, TableRow]] = []
    borrowed: list[TableRow] = []
    dated_amounts = [
        text for line in lines if columns.DATE in line.cells and (text := _amount_text(line))
    ]
    prints_cents = bool(dated_amounts) and all(
        _prints_cents(text, page.decimals) for text in dated_amounts
    )
    for index, line in enumerate(lines):
        cells = line.cells
        description = cells.get(columns.DESCRIPTION, "")
        has_amount = any(
            cells.get(role) for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT)
        )
        if columns.DATE in cells or is_balance_label(description) and (has_amount or columns.BALANCE in cells):
            anchors.append((index, _row(line, page.number)))
        elif (
            _FOOTER.match(line.text)
            or _is_summary(line)
            or has_amount
            and (not anchors or anchors[-1][1].debit_or_credit())
            and _is_notice(line, prints_cents=prints_cents, scanned=page.scanned)
        ):
            continue
        elif has_amount and anchors:
            previous = anchors[-1][1]
            if (
                not previous.debit_or_credit()
                and not is_balance_label(previous.description)
                and not _GARBLED_NUMBER.search(previous.source_text)
            ):
                previous.debit = cells.get(columns.DEBIT, "")
                previous.credit = cells.get(columns.CREDIT, "")
                previous.amount = cells.get(columns.AMOUNT, "")
                previous.balance = previous.balance or cells.get(columns.BALANCE, "")
                previous.kind = previous.kind or cells.get(columns.KIND, "")
                previous.confidence = min(previous.confidence, line.confidence)
                _append(previous, line)
                borrowed.append(previous)
            elif (
                previous.date
                or line.has_unread_date
                or not is_balance_label(previous.description)
            ):
                # Some banks print a date once for all of that day's rows.
                row = _row(line, page.number)
                if previous.date and not line.has_unread_date:
                    row.date, row.date_is_carried = previous.date, True
                anchors.append((index, row))
        elif has_amount and columns.VALUE_DATE in cells:
            # The day started on the page before, which read_tables looks up.
            row = _row(line, page.number)
            row.date_is_carried = True
            anchors.append((index, row))
        elif has_amount and (line.has_unread_date or page.scanned):
            anchors.append((index, _row(line, page.number)))
    _attach_wrapped_text(lines, anchors, height)
    rows = [row for _, row in anchors]
    if page.scanned or len(borrowed) * 2 <= len(rows):
        # Elsewhere the amount is on the line with the date, so this one may be a summary.
        # On a tilted scan it may belong to the row above or below.
        for row in borrowed:
            row.is_doubtful = True
    for row in reversed(rows):
        if not row.date_is_carried:
            if row.debit_or_credit():
                break
            continue
        # No dated amount follows, so this may be a summary printed below the table.
        row.is_doubtful |= not (row.kind or row.has_value_date)
    for number, row in enumerate(rows, start=1):
        row.row = number
    return rows


def _row(line: _ReadLine, page_number: int) -> TableRow:
    cells = line.cells
    amount, is_disputed = columns.pick_amount(cells)
    return TableRow(
        date=cells.get(columns.DATE, ""),
        description=cells.get(columns.DESCRIPTION, ""),
        debit=cells.get(columns.DEBIT, ""),
        credit=cells.get(columns.CREDIT, ""),
        amount=amount,
        balance=cells.get(columns.BALANCE, ""),
        kind=cells.get(columns.KIND, ""),
        currency=cells.get(columns.CURRENCY, ""),
        page=page_number,
        source_text=line.text,
        confidence=line.confidence,
        is_doubtful=line.has_second_amount or is_disputed,
        has_other_amount=columns.FOREIGN in cells,
        has_value_date=columns.VALUE_DATE in cells,
    )


def _append(row: TableRow, line: _ReadLine, *, before: bool = False) -> None:
    extra = line.cells.get(columns.DESCRIPTION, "")
    parts = (extra, row.description) if before else (row.description, extra)
    row.description = " ".join(part for part in parts if part)
    texts = (line.text, row.source_text) if before else (row.source_text, line.text)
    row.source_text = "\n".join(texts)
    row.is_doubtful |= line.has_stray_amount


def _attach_wrapped_text(
    lines: Sequence[_ReadLine], anchors: Sequence[tuple[int, TableRow]], height: float
) -> None:
    """Give each loose line to the row above or below, splitting at the widest gap."""
    taken = {index for index, _ in anchors}
    described = [lines[index].left for index in taken if columns.DESCRIPTION in lines[index].cells]
    left_limit = min(described) - height if described else 0.0

    def is_loose(index: int) -> bool:
        line = lines[index]
        return (
            index not in taken
            and set(line.cells) <= {columns.DESCRIPTION, columns.REFERENCE, columns.IGNORED, columns.KIND}
            and columns.DESCRIPTION in line.cells
            and line.left >= left_limit
            and not _FOOTER.match(line.text)
        )

    stops = [(-1, None), *anchors, (len(lines), None)]
    for (start, above), (stop, below) in pairwise(stops):
        between = [index for index in range(start + 1, stop) if is_loose(index)]
        if not between:
            continue
        chain = ([start] if above else []) + between + ([stop] if below else [])
        gaps = [
            lines[right].middle - lines[left].middle
            for left, right in pairwise(chain)
        ]
        if not gaps:
            continue
        limit = max(2.2 * height, 1.3 * min(gaps)) if above else 1.6 * height
        if above and below:
            widest = max(range(len(gaps)), key=lambda item: gaps[item])
            split = widest if gaps[widest] > 1.25 * min(gaps) else len(between)
        elif above:
            split = len(between)
        else:
            split = 0
        reach = lines[start].middle if above else 0.0
        for index in between[:split] if above else ():
            if lines[index].middle - reach > limit:
                break
            _append(above, lines[index])
            reach = lines[index].middle
        reach = lines[stop].middle if below else 0.0
        for index in reversed(between[split:]) if below else ():
            if reach - lines[index].middle > limit:
                break
            _append(below, lines[index], before=True)
            reach = lines[index].middle


# Tables without a readable header


def _read_without_header(
    pages: Sequence[Page], repeated: set[tuple[str, int]]
) -> list[TableRow]:
    """Accept an unnamed table only when its balance column proves the layout."""
    for roles in (
        (columns.DEBIT, columns.CREDIT, columns.BALANCE),
        (columns.AMOUNT, columns.BALANCE),
    ):
        rows: list[TableRow] = []
        for page in pages:
            lines = [
                line for line in group_lines(page.words) if _fingerprint(line) not in repeated
            ]
            tokenized = [_tokens(line.words, scanned=page.scanned) for line in lines]
            dated = [
                tokens
                for tokens in tokenized
                if any(token.kind == "date" for token in tokens[:2])
                and any(token.kind == "money" for token in tokens[2:])
            ]
            if not dated:
                continue
            height = _text_height([word for line in lines for word in line.words])
            first_dates = [
                next(token for token in tokens if token.kind == "date") for tokens in dated
            ]
            date_column = Column(
                columns.DATE,
                min(token.x0 for token in first_dates),
                max(token.x1 for token in first_dates),
            )
            bands = _number_bands(
                (
                    token
                    for tokens in dated
                    for token in tokens
                    if _CENTS.search(token.text)
                ),
                date_column.x1,
                height,
            )[-len(roles) :]
            if len(bands) < len(roles):
                continue
            best: tuple[int, list[TableRow]] | None = None
            for order in permutations(roles):
                named = [
                    Column(role, x0, x1)
                    for role, (x0, x1) in zip(order, bands, strict=True)
                ]
                text = Column(columns.DESCRIPTION, date_column.x1 + 1, bands[0][0] - 1)
                header = _Header((date_column, text, *named))
                candidate = _read_body(lines, header, page)
                agreeing, _ = balance_agreement(
                    candidate, scanned=page.scanned, decimals=page.decimals
                )
                if best is None or agreeing > best[0]:
                    best = (agreeing, candidate)
            if best is not None:
                rows.extend(best[1])
        agreeing, checked = balance_agreement(
            rows,
            scanned=any(page.scanned for page in pages),
            decimals=pages[0].decimals,
        )
        if checked >= 3 and agreeing >= 0.9 * checked:
            return rows
    return []
