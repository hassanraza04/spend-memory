"""Read the dates, amounts and currencies that banks print on statements."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

_ZERO_DECIMAL = frozenset({"JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF"})
_THREE_DECIMAL = frozenset({"KWD", "BHD", "OMR", "JOD", "TND"})
_TWO_DECIMAL = frozenset(
    ["AED", "AUD", "BDT", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EGP", "EUR", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "KES", "LKR", "MAD", "MXN", "MYR", "NGN", "NOK", "NPR", "NZD", "PHP", "PKR", "PLN", "QAR", "RON", "SAR", "SEK", "SGD", "THB", "TRY", "TWD", "USD", "ZAR"]
)
CURRENCIES = _TWO_DECIMAL | _ZERO_DECIMAL | _THREE_DECIMAL

_SYMBOLS = {
    "£": "GBP",
    "€": "EUR",
    "₹": "INR",
    "₨": "PKR",
    "৳": "BDT",
    "₺": "TRY",
    "₦": "NGN",
    "₱": "PHP",
    "฿": "THB",
    "د.إ": "AED",
    "US$": "USD",
    "A$": "AUD",
    "C$": "CAD",
    "S$": "SGD",
    "HK$": "HKD",
    "NZ$": "NZD",
}
# Many countries print a bare dollar sign, so it marks money but names no currency.
_UNIT_MARKS = ("$", *_SYMBOLS)
_DOLLARS = frozenset({"USD", "AUD", "CAD", "SGD", "HKD", "NZD", "MXN", "TWD"})
_LOCAL_NAMES = {"DHS": "AED", "DH": "AED", "AED": "AED", "SR": "SAR", "KD": "KWD", "RM": "MYR"}
_IBAN_CURRENCY = {
    "AE": "AED", "PK": "PKR", "SA": "SAR", "GB": "GBP", "KW": "KWD", "BH": "BHD",
    "QA": "QAR", "JO": "JOD", "EG": "EGP", "TR": "TRY", "CH": "CHF", "PL": "PLN",
    "SE": "SEK", "NO": "NOK", "DK": "DKK", "RO": "RON", "CZ": "CZK", "HU": "HUF",
    "IL": "ILS", "TN": "TND", "DE": "EUR", "FR": "EUR", "ES": "EUR", "IT": "EUR",
    "NL": "EUR", "BE": "EUR", "IE": "EUR", "PT": "EUR", "AT": "EUR", "FI": "EUR",
    "GR": "EUR", "LT": "EUR", "LU": "EUR", "CY": "EUR", "MT": "EUR",
}  # fmt: skip
_COUNTRY_HINTS = (
    (r"\bPAKISTAN\b|\bRUPEES? \(PKR\)|\bUBL\b|\bHBL\b|\bMEEZAN\b", "PKR"),
    (r"\bUAE\b|\bU\.A\.E|UNITED ARAB EMIRATES|\bDIRHAMS?\b|\bDUBAI\b|\bABU DHABI\b", "AED"),
    (r"\bSAUDI\b|\bRIYALS?\b.*\bSAUDI\b", "SAR"),
    (r"\bIFSC\b|\bINDIA\b", "INR"),
    (r"\bSRI LANKA\b", "LKR"),
    (r"\bKUWAIT\b", "KWD"),
    (r"\bBAHRAIN\b", "BHD"),
    (r"\bOMAN\b", "OMR"),
    (r"\bQATAR\b", "QAR"),
    (r"\bSORT CODE\b|\bPOUNDS? STERLING\b", "GBP"),
    (r"\bMEMBER FDIC\b|\bROUTING (?:NO\b|NUMBER)", "USD"),
)

_NUMBER = re.compile(r"\d[\d.,' \u00a0\u202f]*\Z|[.,]\d{1,3}\Z")
_MARK = re.compile(r"(?<![A-Z])(CR|DR|C|D)\.?\Z", re.IGNORECASE)
_MINUS = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "‑": "-"})
_SCANNED_DIGITS = str.maketrans(
    {"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "§": "5", "B": "8"}
)


@dataclass(frozen=True)
class Amount:
    """An unsigned amount with the sign the document printed, or 0 for none."""

    value: Decimal
    sign: int

    @property
    def signed(self) -> Decimal:
        return -self.value if self.sign < 0 else self.value


def currency_decimals(currency: str | None) -> int:
    if currency in _ZERO_DECIMAL:
        return 0
    return 3 if currency in _THREE_DECIMAL else 2


def minor_units(value: Decimal, currency: str | None) -> int | None:
    scaled = value.scaleb(currency_decimals(currency))
    return int(scaled) if scaled == scaled.to_integral_value() else None


def parse_amount(
    text: str, *, decimals: int = 2, scanned: bool = False, decimal_mark: str | None = None
) -> Amount | None:
    """Parse one printed amount, or return None when it is not clearly an amount.

    Pass decimal_mark when the other amounts show which separator starts the cents.
    """
    rest = text.strip().translate(_MINUS).removesuffix("/-")
    if scanned:
        # Speckle beside a number reads as punctuation.
        rest = re.sub(r"[~*_:;=]", "", rest).strip(" .,")
        rest = re.sub(r"[.,]{2,}", ".", rest)
    signs: list[int] = []
    if mark := _MARK.search(rest):
        signs.append(1 if mark.group(1).upper().startswith("C") else -1)
        rest = rest[: mark.start()].strip(" .," if scanned else None)
    rest = _strip_currency(rest)
    if rest.startswith("(") and rest.endswith(")"):
        signs.append(-1)
        rest = _strip_currency(rest[1:-1].strip())
    if rest[:1] in {"-", "+"}:
        signs.append(-1 if rest[0] == "-" else 1)
        rest = _strip_currency(rest[1:].strip())
    elif rest[-1:] in {"-", "+"}:
        signs.append(-1 if rest[-1] == "-" else 1)
        rest = rest[:-1].strip()
    if scanned and 2 * sum(character.isdigit() for character in rest) >= len(rest):
        rest = rest.translate(_SCANNED_DIGITS)
        if re.search(r"[.,]\d\Z", rest):
            return None  # A digit after the separator was lost.
    value = _number(rest, decimals, decimal_mark)
    if value is None:
        return None
    return Amount(value, min(signs, default=0))


def _strip_currency(text: str) -> str:
    upper = text.upper()
    tokens = (*CURRENCIES, *_LOCAL_NAMES, "RS.", "RS", "DHS.", *_UNIT_MARKS)
    for token in sorted(tokens, key=len, reverse=True):
        if upper.startswith(token):
            return text[len(token) :].strip()
        if upper.endswith(token) and len(text) > len(token):
            return text[: -len(token)].strip()
    return text


def _number(text: str, decimals: int, decimal_mark: str | None) -> Decimal | None:
    if not _NUMBER.match(text):
        return None
    compact = re.sub(r"[ \u00a0\u202f']", " ", text)
    if " " in compact and not re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d{1,3})?", compact):
        return None
    compact = compact.replace(" ", "")
    separators = [character for character in compact if character in ".,"]
    if not separators:
        return Decimal(compact)
    head, last, tail = compact.rpartition(separators[-1])
    repeated = separators.count(last) > 1
    if len(tail) == 3:
        # 1.234 is a thousands group unless the statement prints three decimals.
        is_decimal = not repeated and (
            len(set(separators)) == 2 or (decimals == 3 and last == ".") or head in {"", "0"}
        )
        if not is_decimal and last == decimal_mark:
            return None
    elif 1 <= len(tail) <= 2:
        is_decimal = True
    else:
        return None
    whole = head if is_decimal else compact
    groups = re.split(r"[.,]", whole)
    if len(groups) > 1 and (
        not 1 <= len(groups[0]) <= 3
        or len(groups[-1]) != 3
        or any(len(group) not in {2, 3} for group in groups[1:-1])
    ):
        return None
    digits = "".join(groups) or "0"
    return Decimal(f"{digits}.{tail}") if is_decimal else Decimal(digits)


_MONTHS = {
    name: number
    for number, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1
    )
}
_MONTH = (
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
    r"aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_TIME = r"(?:[T ,]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:[AP]M)?(?:Z|[+-]\d{2}:?\d{2})?)?"
_WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*[ ,]+)?"
_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_ISO = r"(?P<year>(?:19|20)\d{2})[-/.](?P<month>\d{1,2})[-/.](?P<day>\d{1,2})"
_NUMERIC = r"(?P<first>\d{1,2})(?P<sep>[-/.])(?P<second>\d{1,2})(?P=sep)(?P<year>\d{4}|\d{2})"
_DAY_MONTH = rf"{_DAY}[ \-/.,]*{_MONTH}(?:[ \-/.,']*(?P<year>\d{{4}}|\d{{2}}))?"
_MONTH_DAY = rf"{_MONTH}[ \-]*{_DAY}(?:[ ,\-]+(?P<year>\d{{4}}))?"
_SHORT = r"(?P<first>\d{1,2})[/-](?P<second>\d{1,2})"
_DATE_PATTERNS = tuple(
    re.compile(rf"{_WEEKDAY}{pattern}{_TIME}\Z", re.IGNORECASE)
    for pattern in (_ISO, _NUMERIC, _DAY_MONTH, _MONTH_DAY, _SHORT)
)
_DATES_IN_TEXT = re.compile(
    "|".join(
        re.sub(r"\?P<\w+>", "?:", pattern).replace("(?P=sep)", r"[-/.]")
        for pattern in (
            _ISO,
            _NUMERIC,
            rf"{_DAY}[ \-/.,]*{_MONTH}[ \-/.,']*(?:19|20)\d{{2}}",
            rf"{_MONTH}[ \-]*{_DAY}[ ,\-]+(?:19|20)\d{{2}}",
        )
    ).join((r"(?<![\d])(?:", r")(?!\d)")),
    re.IGNORECASE,
)


def is_month(text: str) -> bool:
    return re.fullmatch(_MONTH.replace("?P<month>", "?:"), text, re.IGNORECASE) is not None


def looks_like_date(text: str) -> bool:
    return any(_possible(parts) for parts in _matches(text))


def date_parts(text: str) -> tuple[str, ...] | None:
    """What a date says, whichever way it is punctuated, or None if it is not a date."""
    for parts in _matches(text):
        if _possible(parts):
            named = (parts.get(key) or "" for key in ("first", "second", "day", "month", "year"))
            return tuple(value.lower()[:4 if value.isdigit() else 3].lstrip("0") for value in named)
    return None


def clean_scanned_date(text: str) -> str:
    """Drop specks read as points, and repair a zero read as the letter O, or as both."""
    text = text.strip(" .,:;'|")
    return re.sub(r"\A[OoQ0]+(?=\d)", "0", text) if re.match(r"[OoQ]", text) else text


def _matches(text: str) -> Iterable[dict[str, str | None]]:
    for pattern in _DATE_PATTERNS:
        if match := pattern.match(text.strip()):
            yield match.groupdict()
            return


def _possible(parts: dict[str, str | None]) -> bool:
    return any(
        _build(parts, order, 2024) is not None for order in ("dmy", "mdy")
    )


def _build(parts: dict[str, str | None], order: str, default_year: int | None) -> date | None:
    year_text = parts.get("year")
    year = int(year_text) if year_text else default_year
    if year is None:
        return None
    if year < 100:
        year += 2000
    if parts.get("first"):
        first, second = int(parts["first"] or 0), int(parts["second"] or 0)
        day, month = (first, second) if order == "dmy" else (second, first)
    else:
        day = int(parts["day"] or 0)
        month_text = str(parts["month"])
        month = int(month_text) if month_text.isdigit() else _MONTHS[month_text[:3].lower()]
    try:
        return date(year, month, day)
    except ValueError:
        return None


_STATEMENT_DATE = re.compile(r"\bstatement\b|\bperiod\b|\bbilling\b|\bcycle\b", re.IGNORECASE)
# Dates that say nothing about when the rows were printed.
_OTHER_DATE = re.compile(
    r"\bvalid|\bexpir|\boffer|\buntil\b|\bsince\b|\bopened\b|\brates?\b|\beffective\b|"
    r"\bterms\b|\bversion\b|\brevised\b",
    re.IGNORECASE,
)
_MONTH_YEAR = re.compile(rf"(?<!\d )(?<!\d)\b{_MONTH}[ ,\-]+(?P<year>20\d{{2}})\b", re.IGNORECASE)
# "From June 2027 your statement will be paperless" does not date the statement.
_FROM_DATE = re.compile(rf"\bfrom\W+(?:\d|{_MONTH}\b)", re.IGNORECASE)
_SAME_STATEMENT = timedelta(days=60)
# What follows the first date of a period whose last date was misread by OCR.
_OPEN_PERIOD = re.compile(
    rf"\A\W*(?:to|until|till|through|[-–—])\s*"
    rf"(?:(?:\S{{1,4}}[ /.\-]+)?{_MONTH}\b|\S{{1,3}}[/.\-]\S{{1,3}}[/.\-]\S{{2,4}})",
    re.IGNORECASE,
)


def _month_ends(line: str) -> list[date]:
    """Read "Statement for January 2026" as the last day of that month."""
    return [
        (date(int(match["year"]), _MONTHS[match["month"][:3].lower()], 28) + timedelta(days=4))
        .replace(day=1) - timedelta(days=1)
        for match in _MONTH_YEAR.finditer(line)
    ]


class DateReader:
    """Resolve day/month order and missing years from the whole statement."""

    def __init__(
        self,
        texts: Iterable[str],
        *,
        context: str = "",
        currency: str | None = None,
        scanned: bool = False,
    ) -> None:
        self._scanned = scanned
        rows = [parts for text in texts for parts in _matches(text)]
        printed = [
            parts
            for text in _DATES_IN_TEXT.findall(context)
            for parts in _matches(text)
        ]
        self.assumed_order = False
        self._order = self._find_order(rows, printed, currency)
        self._latest, self._is_year_doubtful = self._find_latest(rows, context)
        self.missing_year = self._latest is None and any(
            not parts.get("year") for parts in rows
        )

    def _find_latest(
        self, rows: list[dict[str, str | None]], context: str
    ) -> tuple[date | None, bool]:
        """Date the statement, and say whether its printed dates leave the year open."""
        in_rows = [value for parts in rows if (value := _build(parts, self._order, None))]
        # "03 Jan" beside "24 HOUR GYM" reads as a date in 2024, among rows without a year.
        self._has_stray_years = 0 < 2 * len(in_rows) < len(rows)
        if self._has_stray_years:
            in_rows = []
        if in_rows:
            return max(in_rows), False
        periods: list[date] = []
        others: list[date] = []
        is_end_missing = has_whole_period = False
        above = ""
        for line in context.splitlines():
            found = [
                value
                for text in _DATES_IN_TEXT.findall(line)
                for parts in _matches(text)
                if (value := _build(parts, self._order, None)) is not None
            ]
            # A heading can stand above its date, or be nothing but a month.
            is_bare = not re.search(r"[a-z]{3}", _MONTH_YEAR.sub("", _DATES_IN_TEXT.sub("", line)), re.IGNORECASE)
            is_range = len(found) == 2 and 5 <= (found[1] - found[0]).days <= 370
            names_statement = _STATEMENT_DATE.search(line) or is_bare and _STATEMENT_DATE.search(above)
            if not found and (is_bare or names_statement):
                found = _month_ends(line)
                is_range = is_bare
            above = line
            if not found:
                continue
            if is_range and not _OTHER_DATE.search(line):
                has_whole_period = True
            if self._scanned and len(found) == 1 and _OPEN_PERIOD.search(_DATES_IN_TEXT.split(line)[-1]):
                is_end_missing = True
            if len(found) == 1 and _FROM_DATE.search(line):
                names_statement = False
            if (is_range or names_statement) and not _OTHER_DATE.search(line):
                periods.append(max(found))
            else:
                others.extend(found)
        if periods:
            return max(periods), is_end_missing and not has_whole_period or max(periods) - min(periods) > _SAME_STATEMENT
        return max(others, default=None), True

    def is_doubtful(self, text: str) -> bool:
        """Whether this date rests on an assumed day order or year."""
        return any(
            self.assumed_order and parts.get("first")
            or self._is_year_doubtful and not parts.get("year")
            or self._has_stray_years and parts.get("year")
            for parts in _matches(text)
        )

    def read(self, text: str) -> date | None:
        for parts in _matches(text):
            if parts.get("year"):
                return _build(parts, self._order, None)
            if self._latest is None:
                return None
            # Statements print transactions up to their own date, so an undated
            # December row on a January statement belongs to the previous year.
            value = _build(parts, self._order, self._latest.year)
            if value is None or value > self._latest + timedelta(days=7):
                value = _build(parts, self._order, self._latest.year - 1)
            return value
        return None

    def _find_order(
        self,
        rows: list[dict[str, str | None]],
        printed: list[dict[str, str | None]],
        currency: str | None,
    ) -> str:
        for group in (rows, printed):
            numeric = [
                (int(parts["first"] or 0), int(parts["second"] or 0))
                for parts in group
                if parts.get("first")
            ]
            day_first = sum(first > 12 >= second for first, second in numeric)
            month_first = sum(second > 12 >= first for first, second in numeric)
            if day_first != month_first:
                return "dmy" if day_first > month_first else "mdy"
        numeric_rows = [parts for parts in rows if parts.get("first")]
        if not numeric_rows:
            return "dmy"
        spans = {order: _chronological_span(numeric_rows, order) for order in ("dmy", "mdy")}
        if len({numeric_date["first"] for numeric_date in numeric_rows}) > 1 or len(
            {numeric_date["second"] for numeric_date in numeric_rows}
        ) > 1:
            if spans["dmy"] is None and spans["mdy"] is not None:
                self.assumed_order = True  # Rows need not be sorted.
                return "mdy"
            if spans["mdy"] is None and spans["dmy"] is not None:
                return "dmy"
        self.assumed_order = True
        return "mdy" if currency == "USD" else "dmy"


def out_of_order(days: Sequence[date | None]) -> set[int]:
    """Rows whose date breaks a run that is otherwise in order, oldest or newest first.

    Where leaving out either of two rows would restore the order, both are returned.
    Deposits listed before withdrawals start the order again, which is no break.
    """
    known = [(index, day.toordinal()) for index, day in enumerate(days) if day]
    found = min(
        (
            set() if _starts_again(ordered) else _breaks(ordered)
            for way in (1, -1)
            for ordered in [[(index, way * day) for index, day in known]]
        ),
        key=len,
    )
    return found if len(found) * 5 <= len(known) else set()


def _starts_again(days: Sequence[tuple[int, int]]) -> bool:
    """Whether these are two ordered lists. One misread date overlaps only one neighbour."""
    drops = [place for place in range(1, len(days)) if days[place][1] < days[place - 1][1]]
    if len(drops) != 1:
        return False
    first, second = days[: drops[0]], days[drops[0] :]
    return (
        sum(day > second[0][1] for _, day in first) > 1
        and sum(day < first[-1][1] for _, day in second) > 1
    )


def _breaks(days: Sequence[tuple[int, int]]) -> set[int]:
    """Rows that are not in every longest ordered run."""
    before = _run_sizes([day for _, day in days])
    after = _run_sizes([-day for _, day in reversed(days)])[::-1]
    longest = max(before, default=0)
    places = Counter(
        size for size, rest in zip(before, after, strict=True) if size + rest - 1 == longest
    )
    return {
        index
        for (index, _), size, rest in zip(days, before, after, strict=True)
        if size + rest - 1 < longest or places[size] > 1
    }


def _run_sizes(days: Sequence[int]) -> list[int]:
    """For every day, the size of the longest ordered run that ends with it."""
    sizes, last = [], []
    for day in days:
        place = bisect_right(last, day)
        last[place : place + 1] = [day]
        sizes.append(place + 1)
    return sizes


def _chronological_span(rows: list[dict[str, str | None]], order: str) -> int | None:
    values = [_build(parts, order, 2024) for parts in rows]
    days = [value.toordinal() for value in values if value is not None]
    if len(days) != len(rows) or days not in (sorted(days), sorted(days, reverse=True)):
        return None
    return max(days) - min(days)


_ISO_CODES = "|".join(sorted(CURRENCIES))
# "Amounts in USD are converted" is a sentence about other currencies, not a label.
_LABELLED = re.compile(
    rf"\bAMOUNTS?(?: ARE| IS)?(?: IN)?\b[^A-Z0-9\n]{{0,6}}({_ISO_CODES})\b"
    r"(?!\s+[A-Z]{2})"
)
_LABELLED_BEFORE = re.compile(rf"\b({_ISO_CODES})\b\s*(?:ACCOUNT|CURRENCY)\b")
_LABELLED_AFTER = re.compile(rf"\bACCOUNT\b[^A-Z\n]{{0,30}}({_ISO_CODES})\b")
_ADVERT = re.compile(
    r"\b(?:OPEN|APPLY|SEND|EARN|OFFERS?|FEES?|CONVERT\w*|INCUR|CHARGED?|TRAVEL|GET|NEW|OUR|WITH|"
    r"TRANSACTIONS IN|PURCHASES IN)\b"
)
_IBAN = re.compile(r"\b([A-Z]{2})\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
# A scan can space an IBAN wrongly, but its label and country code still show.
_LABELLED_IBAN = re.compile(r"\bIBAN\W*(?:(?:NO|NUMBER)\b\W*)?([A-Z]{2}) ?\d{2}")
# A heading that names the currency outright, one for each account on a statement.
_STATED = re.compile(rf"\b(?:CURRENCY|CCY)\b[^A-Z0-9\n]{{0,6}}({_ISO_CODES})\b")
# Services in other currencies, often advertised on an account that has one.
_OTHER_CURRENCIES = re.compile(
    rf"\b(?:FOREIGN|MULTI|OTHER)[ -]?CURRENC(?:Y|IES)\b(?:\W*\b(?:{_ISO_CODES})\b)*"
)
_BRACKETED = re.compile(rf"[(\[]\s*({_ISO_CODES})\s*[)\]]")
_ROW_AMOUNT = re.compile(r"\d[.,]\d{2,3}\b")


def currency_from_token(text: str) -> str | None:
    """Return the currency a single printed token names, if it names one."""
    token = text.strip(" ()[]:.").upper()
    if token in CURRENCIES:
        return token
    return _LOCAL_NAMES.get(token) or _SYMBOLS.get(token)


def printed_currency(amount: str) -> str | None:
    """The unit printed beside an amount: a currency, or "$" for one of the dollars."""
    unit = re.sub(r"[\d.,'()+\-\s]|\b(?:CR|DR)\b\.?", "", amount.upper().translate(_MINUS))
    return "$" if unit == "$" else currency_from_token(unit)


def is_same_currency(unit: str, currency: str | None) -> bool:
    return unit == currency or unit == "$" and currency in _DOLLARS


def is_currency_unit(text: str) -> bool:
    return text.strip(" ()[]") == "$" or currency_from_token(text) is not None


def stated_currencies(text: str, table_lines: Collection[str] = ()) -> set[str]:
    """Every currency named by a heading outside the rows."""
    lines = (line for line in text.splitlines() if line not in table_lines)
    return set(_STATED.findall(_OTHER_CURRENCIES.sub(" ", "\n".join(lines).upper())))


def find_currency(
    text: str, table_lines: Collection[str] = (), *, scanned: bool = False
) -> str | None:
    """Find the account currency, or None when the wording leaves it open.

    Rows name merchants, places and foreign amounts, so only the wording around the
    table counts, unless nearly every row prints the same currency. An outright label
    wins. Anything weaker must agree with what else is printed, because adverts and
    footers name other currencies and countries.
    """
    rows, others = [], []
    for line in text.splitlines():
        is_row = line in table_lines or _ROW_AMOUNT.search(line)
        (rows if is_row else others).append(line.upper())
    around = "\n".join(others)
    plain = [_OTHER_CURRENCIES.sub(" ", line) for line in others if not _ADVERT.search(line)]
    labels = {
        currency
        for line in plain
        for pattern in (_LABELLED, _LABELLED_BEFORE, _LABELLED_AFTER, _BRACKETED)
        for currency in pattern.findall(line)
    }
    ibans = {
        currency
        for pattern in (_LABELLED_IBAN, _IBAN)
        for country in pattern.findall(around)
        if (currency := _IBAN_CURRENCY.get(country))
    }
    if stated := stated_currencies(around):
        stated |= labels | ibans | _codes(plain)
        return stated.pop() if len(stated) == 1 else None

    # A scanned border or smudge can read as "aed", but rarely in capitals.
    printed = text if scanned else around
    mentioned = _codes(line for line in printed.splitlines() if line.upper() in others)
    codes = _codes(
        _OTHER_CURRENCIES.sub(" ", line)
        for line in printed.splitlines()
        if line.upper() in others
    )
    if re.search(r"\(DHS?\.?\)", around):
        codes.add("AED")
    hints = {currency for pattern, currency in _COUNTRY_HINTS if re.search(pattern, around)}
    in_rows = _repeated_currencies(rows)
    has_dollar_signs = "$" in in_rows
    in_rows -= {"$"}
    symbols = {currency for symbol, currency in _SYMBOLS.items() if symbol in around}
    for named, must_agree in (
        (labels, ibans | mentioned | in_rows),
        (ibans, mentioned | in_rows),
        (codes | in_rows, mentioned | hints),
        (hints, mentioned | symbols),
        # In a scan, a lone symbol is as likely to be a misread letter.
        (set() if scanned else symbols, mentioned),
    ):
        if named:
            candidates = named | must_agree
            currency = candidates.pop() if len(candidates) == 1 else None
            return None if has_dollar_signs and currency not in _DOLLARS else currency
    return None


def _codes(lines: Iterable[str]) -> set[str]:
    """Currency codes, apart from those that are also English words or names."""
    return set(re.findall(rf"\b({_ISO_CODES})\b", "\n".join(lines))) - {"TRY", "RON"}


def _repeated_currencies(rows: Collection[str]) -> set[str]:
    """Currencies, or a bare "$", that most rows print beside their amounts."""
    found: Counter[str] = Counter()
    for row in rows:
        units = set(re.findall(rf"\b({_ISO_CODES}|DHS?)\b", row)) - {"TRY", "RON"}
        names = {_LOCAL_NAMES.get(unit, unit) for unit in units}
        rest = row
        for symbol in sorted(_SYMBOLS, key=len, reverse=True):
            if symbol in rest:
                names.add(_SYMBOLS[symbol])
                rest = rest.replace(symbol, "")
        found.update(names | ({"$"} if "$" in rest else set()))
    return {name for name, count in found.items() if count >= 0.6 * len(rows)}
