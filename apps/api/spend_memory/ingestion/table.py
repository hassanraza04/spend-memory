"""Find the transaction table on a page of positioned words.

The same code reads embedded PDF text and OCR output. It relies on three things
that hold across banks: columns have names, each row starts with a date, and the
numbers in one column line up with each other.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import combinations, pairwise, permutations
from statistics import median

from spend_memory.ingestion import columns
from spend_memory.ingestion.statement import (
    TableRow,
    balance_agreement,
    is_balance_label,
)
from spend_memory.ingestion.values import (
    currency_from_token,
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


@dataclass(frozen=True)
class _Header:
    columns: tuple[Column, ...]
    first_line: int = 0
    last_line: int = 0
    coverage: float = 1.0
    named_words: int = 0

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
_CENTS = re.compile(r"[.,]\d{2,3}\b")
_BULLETS = "|[]{}_~`‘’“”\"'"


def read_tables(pages: Sequence[Page]) -> TableResult:
    """Read every transaction row, using one header for the pages that follow it."""
    repeated = _repeated_lines(pages)
    rows: list[TableRow] = []
    header: _Header | None = None
    found_header = False
    for page in pages:
        lines = group_lines(page.words)
        start = 0
        for next_header in (*_find_headers(lines), None):
            stop = len(lines) if next_header is None else next_header.first_line
            if header is not None:
                body = [
                    line for line in lines[start:stop] if _fingerprint(line) not in repeated
                ]
                rows.extend(_read_body(body, header, page))
            if next_header is not None:
                header, found_header = next_header, True
                start = next_header.last_line + 1
    if not rows:
        rows = _read_without_header(pages, repeated)
    return TableResult(tuple(rows), found_header)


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
    """Page furniture: the same wording at the same height, outside the rows."""
    if len(pages) < 2:
        return set()
    counts: Counter[tuple[str, int]] = Counter()
    for page in pages:
        lines = group_lines(page.words)
        kinds = [{token.kind for token in _tokens(line.words)} for line in lines]
        dated = [index for index, kind in enumerate(kinds) if {"date", "money"} <= kind]
        first, last = (dated[0], dated[-1]) if dated else (len(lines), -1)
        counts.update(
            {
                _fingerprint(line)
                for index, line in enumerate(lines)
                if not first <= index <= last and not kinds[index] & {"date", "money"}
            }
        )
    return {key for key, count in counts.items() if count >= max(2, len(pages) / 2)}


# Headers


def _find_headers(lines: Sequence[Line]) -> Iterator[_Header]:
    candidates = [
        header
        for start in range(len(lines))
        for size in (1, 2, 3)
        if start + size <= len(lines)
        and (header := _header_from(lines[start : start + size], start))
    ]
    while candidates:
        first = candidates[0]
        # Windows that share a line are rival readings of the same header.
        rivals = [item for item in candidates if item.first_line <= first.last_line + 1]
        best = max(
            rivals, key=lambda item: (len(item.columns), item.coverage, item.named_words)
        )
        yield best
        candidates = [item for item in candidates if item.first_line > best.last_line]


def _header_from(lines: Sequence[Line], first_line: int) -> _Header | None:
    words = [word for line in lines for word in line.words]
    if len(words) > 30:
        return None
    height = _text_height(words)
    if len(lines) > 1 and any(
        below.middle - above.middle > 2.2 * height
        for above, below in pairwise(lines)
    ):
        return None
    if len(lines) == 1:
        found, named = _names_in_line(lines[0].words, height)
    else:
        found, named = _names_in_stack(lines, height)
    if named * 10 < len(words) * 6:
        return None
    roles = Counter(column.role for column in found)
    has_date = roles[columns.DATE] or roles[columns.VALUE_DATE]
    has_money = any(roles[role] for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT))
    if not has_date or not has_money or len(found) < 3:
        return None
    return _Header(
        tuple(_settle_duplicates(found)),
        first_line,
        first_line + len(lines) - 1,
        named / len(words),
        named,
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
                found.append(Column(role, group[0].x0, group[-1].x1))
                named += size
                index += size
                break
        else:
            # Units like "(AED)" belong to the name on their left.
            if found and currency_from_token(words[index].text):
                named += 1
            index += 1
    return found, named


def _names_in_stack(lines: Sequence[Line], height: float) -> tuple[list[Column], int]:
    """Join names that wrap onto a second or third line within one column."""
    cells: list[list[Word]] = []
    for line in lines:
        pieces: list[list[Word]] = []
        for word in line.words:
            if pieces and word.x0 - pieces[-1][-1].x1 <= 0.7 * height:
                pieces[-1].append(word)
            else:
                pieces.append([word])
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
        role = columns.column_role(" ".join(word.text for word in cell))
        if role is not None:
            found.append(
                Column(role, min(w.x0 for w in cell), max(w.x1 for w in cell))
            )
            named += len(cell)
    return found, named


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
                " ".join(word.text for word in group),
                min(word.confidence for word in group),
            )
        )
        index += size
    return tokens


def _match_size(words: Sequence[Word], kind: str, height: float, scanned: bool) -> int:
    reach = 1
    while (
        reach < len(words) and words[reach].x0 - words[reach - 1].x1 <= 1.2 * height
    ):
        reach += 1
    for size in range(reach, 0, -1):
        text = " ".join(word.text for word in words[:size])
        if kind == "date":
            if looks_like_date(text):
                return size
        elif parse_amount(text, scanned=scanned) is not None and not (
            # "4471 250.00" is a reference beside an amount, not one number.
            size > 1 and all(re.search(r"\d", word.text) for word in words[:size])
        ):
            return size
    return 0


def _distance(token: _Token, column: Column) -> float:
    gap = max(column.x0 - token.x1, token.x0 - column.x1, 0.0)
    centers = abs((token.x0 + token.x1) - (column.x0 + column.x1)) / 2
    return gap + 0.1 * centers


def _read_body(lines: Sequence[Line], header: _Header, page: Page) -> list[TableRow]:
    if not lines:
        return []
    tokenized = [_tokens(line.words, scanned=page.scanned) for line in lines]
    numeric = header.of(*columns.NUMERIC)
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
    best: tuple[tuple[int, float], list[TableRow]] | None = None
    for cost, placement in _placements(bands, numeric):
        rows = _assemble(
            [
                _place(line, tokens, header, placement, page)
                for line, tokens in zip(lines, tokenized, strict=True)
            ],
            page.number,
            height,
        )
        agreeing, _checked = balance_agreement(rows, scanned=page.scanned)
        score = (agreeing, -cost)
        if best is None or score > best[0]:
            best = (score, rows)
    rows = [] if best is None else best[1]
    if page.scanned:
        # A scan can lose a date or number, so keep the row and let it be reported.
        undated = [row for row in rows if row.date_is_carried]
        if len(undated) * 10 <= len(rows):
            for row in undated:
                row.date = ""
        return rows
    return [row for row in rows if row.debit_or_credit() or row.balance]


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


def _row_date(tokens: Sequence[_Token], header: _Header) -> _Token | None:
    """The token under the date column, if this line starts a row."""
    others = [column for column in header.columns if column.role != columns.VALUE_DATE]
    found = []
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
                role = None
        elif last_role and re.fullmatch(r"(?:CR|DR)\.?", token.text, re.IGNORECASE):
            cells[last_role].append(token.text)
            continue
        if role is None:
            role = _text_role(token, header)
        else:
            last_role = role
            used.append(token)
        if role == columns.DESCRIPTION and left is None:
            left = token.x0
        cells.setdefault(role, []).append(token.text)
    confidence = min((token.confidence for token in used), default=1.0)
    return _ReadLine(
        middle=line.middle,
        text=line.text,
        confidence=confidence if page.scanned else 1.0,
        cells={role: " ".join(texts) for role, texts in cells.items()},
        left=line.words[0].x0 if left is None else left,
    )


def _text_role(token: _Token, header: _Header) -> str:
    """Side columns claim only text that starts under their own name."""
    if token.kind == "date" and header.of(columns.VALUE_DATE):
        nearest = min(header.columns, key=lambda column: _distance(token, column))
        if nearest.role == columns.VALUE_DATE:
            return columns.VALUE_DATE
    ordered = sorted(header.columns, key=lambda column: column.x0)
    for index, column in enumerate(ordered):
        if column.role in {columns.DESCRIPTION, columns.DATE, *columns.NUMERIC}:
            continue
        following = ordered[index + 1].x0 if index + 1 < len(ordered) else float("inf")
        slack = 0.15 * (column.x1 - column.x0)
        if column.x0 - slack <= token.x0 < min(following, column.x1 + slack):
            return column.role
    return columns.DESCRIPTION


# Rows


def _assemble(lines: Sequence[_ReadLine], page_number: int, height: float) -> list[TableRow]:
    """Join wrapped lines to the row they belong to."""
    anchors: list[tuple[int, TableRow]] = []
    for index, line in enumerate(lines):
        cells = line.cells
        description = cells.get(columns.DESCRIPTION, "")
        has_amount = any(
            cells.get(role) for role in (columns.DEBIT, columns.CREDIT, columns.AMOUNT)
        )
        if columns.DATE in cells or is_balance_label(description) and (has_amount or columns.BALANCE in cells):
            anchors.append((index, _row(line, page_number)))
        elif _FOOTER.match(line.text):
            continue
        elif has_amount and anchors:
            previous = anchors[-1][1]
            if not previous.debit_or_credit() and not is_balance_label(previous.description):
                previous.debit = cells.get(columns.DEBIT, "")
                previous.credit = cells.get(columns.CREDIT, "")
                previous.amount = cells.get(columns.AMOUNT, "")
                previous.balance = previous.balance or cells.get(columns.BALANCE, "")
                previous.kind = previous.kind or cells.get(columns.KIND, "")
                previous.confidence = min(previous.confidence, line.confidence)
                _append(previous, line)
            elif previous.date:
                # Some banks print a date once for all of that day's rows.
                row = _row(line, page_number)
                row.date, row.date_is_carried = previous.date, True
                anchors.append((index, row))
    _attach_wrapped_text(lines, anchors, height)
    rows = [row for _, row in anchors]
    for number, row in enumerate(rows, start=1):
        row.row = number
    return rows


def _row(line: _ReadLine, page_number: int) -> TableRow:
    cells = line.cells
    return TableRow(
        date=cells.get(columns.DATE, ""),
        description=cells.get(columns.DESCRIPTION, ""),
        debit=cells.get(columns.DEBIT, ""),
        credit=cells.get(columns.CREDIT, ""),
        amount=cells.get(columns.AMOUNT, ""),
        balance=cells.get(columns.BALANCE, ""),
        kind=cells.get(columns.KIND, ""),
        currency=cells.get(columns.CURRENCY, ""),
        page=page_number,
        source_text=line.text,
        confidence=line.confidence,
    )


def _append(row: TableRow, line: _ReadLine, *, before: bool = False) -> None:
    extra = line.cells.get(columns.DESCRIPTION, "")
    parts = (extra, row.description) if before else (row.description, extra)
    row.description = " ".join(part for part in parts if part)
    texts = (line.text, row.source_text) if before else (row.source_text, line.text)
    row.source_text = "\n".join(texts)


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
        for index in between[:split]:
            if lines[index].middle - reach > limit:
                break
            _append(above, lines[index])
            reach = lines[index].middle
        reach = lines[stop].middle if below else 0.0
        for index in reversed(between[split:]):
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
                agreeing, _ = balance_agreement(candidate, scanned=page.scanned)
                if best is None or agreeing > best[0]:
                    best = (agreeing, candidate)
            if best is not None:
                rows.extend(best[1])
        agreeing, checked = balance_agreement(
            rows, scanned=any(page.scanned for page in pages)
        )
        if checked >= 3 and agreeing >= 0.9 * checked:
            return rows
    return []
