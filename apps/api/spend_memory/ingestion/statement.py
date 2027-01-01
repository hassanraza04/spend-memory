"""Turn table rows from any source into signed, dated transactions."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from spend_memory.ingestion.base import ParsedRawTransaction
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError
from spend_memory.ingestion.values import (
    Amount,
    DateReader,
    clean_scanned_date,
    currency_decimals,
    currency_from_token,
    find_currency,
    is_same_currency,
    minor_units,
    out_of_order,
    parse_amount,
    printed_currency,
    stated_currencies,
)


@dataclass
class TableRow:
    """One statement row, still exactly as printed."""

    date: str = ""
    description: str = ""
    debit: str = ""
    credit: str = ""
    amount: str = ""
    balance: str = ""
    kind: str = ""
    currency: str = ""
    account: str = ""
    page: int | None = None
    row: int | None = None
    source_text: str = ""
    confidence: float = 1.0
    date_is_carried: bool = False
    # Held for review unless the running balance confirms the amount.
    is_doubtful: bool = False
    has_value_date: bool = False
    has_other_amount: bool = False  # only in a currency that is not the account's
    is_disputed: bool = False  # held whatever the balance says

    def debit_or_credit(self) -> str:
        """Return the printed amount, whichever column the bank put it in."""
        return " ".join(text for text in (self.debit, self.credit, self.amount) if text)


_MAX_UNREADABLE_SHARE = 0.2
_ASSUMED_CONFIDENCE = 0.5
_BALANCE_LABEL = re.compile(
    r"\W*(?:(?:opening|closing|previous|starting|ending|beginning|available) (?:ledger )?balance|"
    r"balance (?:b/?f|c/?f|brought|carried|forward|as (?:of|on|at))|brought forward|carried forward|"
    r"b/f\b|c/f\b)",
    re.IGNORECASE,
)
_CARD = re.compile(
    r"credit card|card statement|minimum (?:payment|amount)|payment due|credit limit|card member",
    re.IGNORECASE,
)
# Wording that can name a card on an account's statement.
_NOT_A_CARD = re.compile(
    r"\b(?:current|savings?|checking|deposit) account|\boverdraft", re.IGNORECASE
)
_ADVERT = re.compile(
    r"\b(?:apply|offers?|our|new|ask|get|open|earn|call|visit|pay your|upgrade|increase|customers)\b", re.IGNORECASE
)
_CARD_PAYMENT = re.compile(
    r"payment.{0,20}(?:received|thank)|thank you|\bauto ?pay|\brefund|\breversal|\bcashback", re.IGNORECASE
)
# Wording that only a card prints on a payment that it receives.
_CARD_THANKS = re.compile(r"payment.{0,20}(?:received|thank)|thank you", re.IGNORECASE)
# Lines that sum up a statement, often printed near its rows.
_SUMMARY = re.compile(
    r"\blimit\b|\bdue\b|\bminimum\b|\bavailable\b|\boutstanding\b", re.IGNORECASE
)
_MONEY_IN = re.compile(
    r"\bsalary|\bdeposit|\brefund|\breversal|\bcredit|\breceived|\binward|\bprofit\b|\binterest paid",
    re.IGNORECASE,
)
# Money that a card never receives. A deposit or a transfer can be a purchase on one.
_INCOME = re.compile(
    r"\bsalary|\bpayroll|\bwages\b|\binward\b|\b(?:cash|cheque) deposit", re.IGNORECASE
)
_ACCOUNT_LABEL = re.compile(
    r"(?:\b(?:ACCOUNT|ACCT|A/C|CARD)\s*(?:NO\b\.?|NUMBER|NUM\b|#|ID\b)|\bIBAN(?:\s*(?:NO\b\.?|NUMBER))?)"
    r"\s*[:#.\-]*\s*((?:[A-Z0-9*][A-Z0-9*\-/]*[ ]?){1,8})",
    re.IGNORECASE,
)


def _is_card(heading: str) -> bool:
    lines = [line for line in heading.splitlines() if not _ADVERT.search(line)]
    return any(map(_CARD.search, lines)) and not any(map(_NOT_A_CARD.search, lines))


def is_balance_label(description: str) -> bool:
    return _BALANCE_LABEL.match(description) is not None


def _is_balance_only(
    rows: Sequence[TableRow], index: int, *, scanned: bool, moves_balance: bool
) -> bool:
    """A dated opening or closing line, which some banks label in their own words."""
    row = rows[index]
    if row.debit_or_credit() or not row.balance:
        return False
    if re.search(r"balance|forward|opening|closing", row.description, re.IGNORECASE):
        return True
    return not scanned and not moves_balance and index in {0, len(rows) - 1}


def find_account(text: str) -> str | None:
    for match in _ACCOUNT_LABEL.finditer(text):
        kept: list[str] = []
        for token in match.group(1).split():
            if not re.search(r"\d|[*X]{2}", token, re.IGNORECASE):
                break
            kept.append(token)
        identity = " ".join(kept)
        if sum(character.isdigit() for character in identity) >= 3:
            return identity
    return None


def build_transactions(
    rows: Sequence[TableRow],
    *,
    context: str,
    heading: str | None = None,
    method: str,
    currency: str | None = None,
    scanned: bool = False,
) -> list[ParsedRawTransaction]:
    """Validate rows together, because signs and dates depend on their neighbours.

    The heading is the part of the context printed before the rows.
    """
    table_lines = {line for row in rows for line in row.source_text.splitlines()}
    printed = {printed_currency(row.debit_or_credit()) for row in rows if row.debit_or_credit()}
    statement_currency = currency or find_currency(context, table_lines, scanned=scanned)
    has_two_currencies = len(stated_currencies(context, table_lines)) > 1
    if statement_currency is None and not has_two_currencies and len(printed) == 1:
        statement_currency = (printed - {"$"} or {None}).pop()
    row_currencies = [
        currency_from_token(row.currency) or statement_currency for row in rows
    ]
    if not rows:
        raise StatementParserError(ParserErrorCode.NO_TRANSACTIONS)
    if None in row_currencies:
        raise StatementParserError(ParserErrorCode.CURRENCY_NOT_FOUND)

    date_texts = [clean_scanned_date(row.date) if scanned else row.date for row in rows]
    dates = DateReader(
        date_texts, context=context, currency=statement_currency, scanned=scanned
    )
    if dates.missing_year:
        raise StatementParserError(ParserErrorCode.YEAR_NOT_FOUND)
    reader = _MoneyReader(rows, [currency_decimals(code) for code in row_currencies], scanned)
    is_card = _is_card(context if heading is None else heading)
    signed, guessed = reader.signed_amounts(is_card=is_card)
    prints_every_date = any(
        above.date == below.date and not (above.date_is_carried or below.date_is_carried)
        for above, below in pairwise(rows)
        if above.date
    )
    # One undated row may be a summary. Undated rows on several days are the bank's habit.
    carried = [
        row for row in rows if row.date_is_carried and not _SUMMARY.search(row.description)
    ]
    prints_dates_once = not prints_every_date and (
        len({row.date for row in carried}) > 1 or any(row.has_value_date for row in carried)
    )
    read_dates = sorted(found for text in date_texts if (found := dates.read(text)))
    usual = read_dates[len(read_dates) // 2] if read_dates else None
    newest_likely = datetime.now(tz=UTC).date() + timedelta(days=31)
    corrected = reader.correct_misread_amounts() if scanned else {}
    for index, change in corrected.items():
        known = signed[index]
        if known:
            signed[index] = abs(change) if known > 0 else -abs(change)
        else:
            # A card's balance is money owed, so it moves the other way.
            signed[index] = -change if is_card else change
    misplaced = _misplaced(rows, [dates.read(text) for text in date_texts]) if scanned else set()
    # Some banks print 0.00 on the side that has no amount.
    fills_both_sides = scanned and 2 * sum(bool(row.debit and row.credit) for row in rows) > len(rows)
    account = find_account(context)

    transactions: list[ParsedRawTransaction] = []
    unreadable = 0
    for index, row in enumerate(rows):
        if is_balance_label(row.description) or _is_balance_only(
            rows, index, scanned=scanned, moves_balance=bool(reader.change(index))
        ):
            continue
        row_currency = row_currencies[index]
        posted = dates.read(date_texts[index])
        value = signed[index]
        minor = None if value is None else minor_units(value, row_currency)
        if minor == 0:
            if not (fills_both_sides and bool(row.debit) != bool(row.credit)):
                continue
            minor = None  # The amount beside this 0.00 was not read.
        if posted is None or minor is None:
            unreadable += 1
        confidence = row.confidence
        is_doubtful = row.is_doubtful or row.date_is_carried and (
            not prints_dates_once or _SUMMARY.search(row.description) is not None
        )
        if (
            index in guessed
            or index in corrected
            or row.is_disputed
            or has_two_currencies and not row.currency
            or statement_currency not in {None, row_currency}
            or not is_same_currency(
                printed_currency(row.debit_or_credit()) or row_currency, row_currency
            )
            or is_doubtful and not reader.confirms(index, signed[index], is_card=is_card)
            or dates.is_doubtful(date_texts[index])
            or posted is None
            or index in misplaced
            or posted > newest_likely
            or scanned and abs(posted - usual) > timedelta(days=200)
            or reader.contradicts_balance(index, signed[index], is_card=is_card)
        ):
            confidence = min(confidence, _ASSUMED_CONFIDENCE)
        transactions.append(
            ParsedRawTransaction(
                date_text=row.date,
                description_text=row.description or "No description",
                amount_text=row.debit_or_credit(),
                currency_text=row_currency,
                source_page=row.page,
                source_row=row.row,
                source_text=row.source_text,
                extraction_method=method,
                raw_account_identity=row.account or account,
                raw_balance_text=row.balance or None,
                extraction_confidence=confidence if minor is not None else 0.0,
                normalized_amount_text=None if minor is None else str(minor),
                normalized_date_text=None if posted is None else posted.isoformat(),
            )
        )
    if not transactions:
        raise StatementParserError(ParserErrorCode.NO_TRANSACTIONS)
    if unreadable > len(transactions) * _MAX_UNREADABLE_SHARE:
        raise StatementParserError(ParserErrorCode.ROWS_UNREADABLE)
    return transactions


def _misplaced(rows: Sequence[TableRow], days: Sequence[date | None]) -> set[int]:
    """Rows with a date that is out of place among the rows of the same list."""
    lists: dict[tuple[str | None, str], list[int]] = {}
    for index, row in enumerate(rows):
        lists.setdefault((row.account, row.kind), []).append(index)
    return {
        places[place]
        for places in lists.values()
        for place in out_of_order([days[index] for index in places])
    }


def balance_agreement(
    rows: Sequence[TableRow], *, scanned: bool = False, decimals: int = 2
) -> tuple[int, int]:
    """Count rows whose debit, credit or amount explains the change in balance."""
    reader = _MoneyReader(rows, [decimals] * len(rows), scanned)
    return reader.agreement()


class _MoneyReader:
    def __init__(
        self, rows: Sequence[TableRow], decimals: Sequence[int], scanned: bool
    ) -> None:
        self._rows = rows

        def has_cents(text: str, index: int) -> bool:
            pattern = rf"[.,]\s?\d{{{decimals[index]}}}(?!\d)"
            return not decimals[index] or re.search(pattern, text) is not None

        printed = [
            has_cents(row.debit_or_credit(), index)
            for index, row in enumerate(rows)
            if row.debit_or_credit()
        ]
        # Where amounts show cents, OCR lost the point in any that seem to have none.
        needs_cents = scanned and sum(printed) * 2 > len(printed)

        marks = {
            match.group(1)
            for row in rows
            for text in (row.debit, row.credit, row.amount, row.balance)
            if (match := re.search(r"([.,])\d{2}\D*\Z", text))
        }
        decimal_mark = marks.pop() if len(marks) == 1 else None

        def read(text: str, index: int) -> Amount | None:
            if needs_cents and not has_cents(text, index):
                return None
            return parse_amount(
                text, decimals=decimals[index], scanned=scanned, decimal_mark=decimal_mark
            )

        self._scanned = scanned
        # Nothing else on the statement shows whether 1.234 is a thousand or a fraction.
        self._unclear = {
            index
            for index, row in enumerate(rows)
            if decimals[index] == 2 and not decimal_mark
            and re.search(r"(?<![\d.,])[1-9]\d{0,2}\.\d{3}\D*\Z", row.debit_or_credit())
        }

        self._debits = [read(row.debit, index) for index, row in enumerate(rows)]
        self._credits = [read(row.credit, index) for index, row in enumerate(rows)]
        self._amounts = [read(row.amount, index) for index, row in enumerate(rows)]
        balances = [
            read(row.balance, index)
            or (self._amounts[index] if is_balance_label(row.description) else None)
            for index, row in enumerate(rows)
        ]
        self._balances = [None if item is None else item.signed for item in balances]
        self._changes = self._balance_changes()

    def change(self, index: int) -> Decimal | None:
        return self._changes[index]

    def confirms(self, index: int, signed: Decimal | None, *, is_card: bool) -> bool:
        change = self._changes[index]
        if change is None or signed is None:
            return False
        return abs(change) == abs(signed) if is_card else change == signed

    def _unsigned(self, index: int) -> Decimal | None:
        """The row's one non-zero amount, or None when there is none or several."""
        found = [
            item.value
            for item in (self._debits[index], self._credits[index], self._amounts[index])
            if item is not None and item.value
        ]
        return found[0] if len(found) == 1 else None

    def _balance_changes(self) -> list[Decimal | None]:
        """Read balance movements in whichever direction the statement is sorted."""

        labels = [is_balance_label(row.description) for row in self._rows]

        def changes(step: int) -> list[Decimal | None]:
            result: list[Decimal | None] = []
            for index, balance in enumerate(self._balances):
                other = index + step
                previous = self._balances[other] if 0 <= other < len(self._balances) else None
                result.append(
                    None if balance is None or previous is None else balance - previous
                )
            return result

        def matches(candidate: list[Decimal | None]) -> int:
            return sum(
                change is not None and abs(change) == self._unsigned(index)
                for index, change in enumerate(candidate)
            )

        forward, backward = changes(-1), changes(1)
        if matches(backward) <= matches(forward):
            return forward
        # Newest first, a printed opening or closing balance sits at the wrong end.
        return [
            None if label or any(labels[index + 1 : index + 2]) else change
            for index, (change, label) in enumerate(zip(backward, labels, strict=True))
        ]

    def correct_misread_amounts(self) -> dict[int, Decimal]:
        """Take an amount from the balances when the printed one was misread.

        The rows on both sides must match their own balances, which shows that the
        two balances around this amount were read correctly. A readable amount is
        only replaced when a single digit differs.
        """
        corrected = {}
        agrees = [
            change is not None and abs(change) == self._unsigned(index)
            for index, change in enumerate(self._changes)
        ]
        for index, change in enumerate(self._changes):
            if agrees[index] or not change or is_balance_label(self._rows[index].description):
                continue
            neighbours = [other for other in (index - 1, index + 1) if 0 <= other < len(agrees)]
            if not all(
                agrees[other] or is_balance_label(self._rows[other].description)
                for other in neighbours
            ) or not any(agrees[other] for other in neighbours):
                continue
            value = self._unsigned(index)
            if value is not None:
                read, expected = f"{value:.3f}", f"{abs(change):.3f}"
                if len(read) != len(expected) or (
                    sum(a != b for a, b in zip(read, expected, strict=True)) != 1
                ):
                    continue
            elif not self._rows[index].debit_or_credit():
                continue
            corrected[index] = change
        return corrected

    def contradicts_balance(self, index: int, signed: Decimal | None, *, is_card: bool) -> bool:
        change = self._changes[index]
        if change is None:
            return False
        if is_card or signed is None:  # Spending raises the balance owed on a card.
            return abs(change) != self._unsigned(index)
        return change != signed

    def agreement(self) -> tuple[int, int]:
        agreeing = checked = 0
        for index, change in enumerate(self._changes):
            value = self._unsigned(index)
            if change is None or value is None:
                continue
            checked += 1
            if self._debits[index] is not None and self._debits[index].value:
                agreeing += change == -value
            elif self._credits[index] is not None and self._credits[index].value:
                agreeing += change == value
            else:
                agreeing += abs(change) == value
        return agreeing, checked

    def signed_amounts(self, *, is_card: bool) -> tuple[list[Decimal | None], set[int]]:
        """Return signed values, and the rows whose direction had to be guessed."""
        signed: list[Decimal | None] = []
        guessed: set[int] = set(self._unclear)
        if self._scanned:
            guessed |= self._misread_digits()
        kinds = [_kind_sign(row.kind) for row in self._rows]
        names_direction = sum(map(bool, kinds)) * 2 > len(kinds)
        reversed_rows = self._reversals(kinds)
        unmarked: list[int] = []
        for index, row in enumerate(self._rows):
            value = self._unsigned(index)
            amount = self._amounts[index]
            if value is None:
                cells = (
                    (row.debit, self._debits[index]),
                    (row.credit, self._credits[index]),
                    (row.amount, amount),
                )
                printed = [item for text, item in cells if re.search(r"\w", text)]
                is_zero = bool(printed) and all(item and not item.value for item in printed)
                signed.append(Decimal(0) if is_zero else None)
            elif amount is None or not amount.value:
                is_debit = self._debits[index] is not None and self._debits[index].value
                signed.append(-value if is_debit else value)
            elif kinds[index]:
                signed.append(value * kinds[index])
            elif names_direction and not amount.sign:
                # The other rows say debit or credit, and here the word was not legible.
                signed.append(value)
                self._guess(index, signed, guessed, is_card)
            else:
                signed.append(amount.signed if amount.sign else value)
                unmarked.append(index)
            if index in reversed_rows:
                signed[index] = -signed[index]
                if self._changes[index] != signed[index]:
                    guessed.add(index)
            if value is not None and not self._scanned and self._has_stray_text(index):
                guessed.add(index)
        self._resolve_single_column(signed, unmarked, guessed, is_card)
        return signed, guessed

    def _misread_digits(self) -> set[int]:
        """Scanned amounts that parse, but look as if a digit was lost or changed."""
        texts = [row.debit_or_credit() for row in self._rows]
        # A $ is a misread 8 where the other amounts have no dollar sign.
        odd = r"(?<![\d.,])0\d+[.,]|\d[.,]{2,}\d"
        if sum("$" in text for text in texts) * 2 < len(texts):
            odd += r"|\$"
        return {
            index
            for index, text in enumerate(texts)
            if re.search(odd, text)
            and (self._changes[index] is None or abs(self._changes[index]) != self._unsigned(index))
        }

    def _has_stray_text(self, index: int) -> bool:
        """Words in one amount column mean that the row's cells have shifted."""
        row = self._rows[index]
        return any(
            amount is None and re.search(r"\d|[^\W\d_]{4}", text)
            for text, amount in (
                (row.debit, self._debits[index]),
                (row.credit, self._credits[index]),
                (row.amount, self._amounts[index]),
            )
        )

    def _reversals(self, kinds: Sequence[int]) -> set[int]:
        """Rows whose printed sign goes against the debit or credit that they are named.

        A minus on every debit only repeats what the column says. A minus on some of
        them is money coming back. A credit has no such habit, except where every
        credit is marked as one and has a minus that the debits do not have.
        """
        has_plain_debits = any(
            kind < 0 and amount and amount.value and amount.sign >= 0
            for kind, amount in zip(kinds, self._amounts, strict=True)
        )
        reversed_rows: set[int] = set()
        for direction, column in ((-1, self._debits), (1, self._credits)):
            amounts = {
                index: (text, amount)
                for index, row in enumerate(self._rows)
                for text, amount in (
                    (row.debit if direction < 0 else row.credit, column[index]),
                    (row.amount if kinds[index] == direction else "", self._amounts[index]),
                )
                if text and amount and amount.value
            }
            minus = {
                index
                for index, (text, amount) in amounts.items()
                if amount.sign < 0 and not re.search(r"D", text, re.IGNORECASE)
            }
            plain = set(amounts) - minus
            # One returned cheque looks the same, so a lone credit needs its wording.
            is_notation = len(minus) > 1 or any(
                _CARD_THANKS.search(self._rows[index].description) for index in minus
            )
            if (
                direction > 0
                and is_notation
                and not plain
                and has_plain_debits
                and all(kinds[index] for index in minus)
            ):
                continue
            if direction > 0 or plain and len(minus) <= len(plain):
                reversed_rows |= minus
            elif plain:
                reversed_rows |= plain
        return reversed_rows

    def _resolve_single_column(
        self,
        signed: list[Decimal | None],
        rows: list[int],
        guessed: set[int],
        is_card: bool,
    ) -> None:
        rows = [index for index in rows if not is_balance_label(self._rows[index].description)]
        if not rows:
            return
        checked = [
            index
            for index in rows
            if self._changes[index] is not None
            and abs(self._changes[index]) == self._unsigned(index)
        ]
        signs = {index: self._amounts[index].sign for index in rows}
        has_minus = any(sign < 0 for sign in signs.values())
        has_plus = any(sign > 0 for sign in signs.values())

        if len(checked) * 2 >= len(rows) and len(checked) >= 1:
            # The balance column settles direction better than any convention.
            relation, is_doubtful = self._balance_relation(checked, rows, signs, is_card)
            marks = {index: signs[index] or (1 if has_minus else -1) for index in rows}
            follows = sum(marks[index] * self._changes[index] > 0 for index in checked)
            direction = -relation if follows * 2 < len(checked) else relation
            for index in rows:
                if index in checked:
                    signed[index] = relation * self._changes[index]
                elif signs[index] or has_minus != has_plus:
                    signed[index] = self._unsigned(index) * marks[index] * direction
                else:
                    self._guess(index, signed, guessed, is_card)
            if is_doubtful:
                guessed.update(rows)
            return
        if has_minus and has_plus:
            for index in rows:
                if not signs[index]:
                    self._guess(index, signed, guessed, is_card)
            return
        if has_minus:
            is_inverted, is_doubtful = self._convention(rows, signs, is_card)
            if is_inverted:
                for index in rows:
                    signed[index] = -signed[index]
            if is_doubtful:
                guessed.update(rows)
            if self._scanned:
                # OCR drops minus signs, so a row without one needs its wording to agree.
                words = _CARD_PAYMENT if is_inverted else _MONEY_IN
                guessed.update(
                    index
                    for index in rows
                    if not signs[index]
                    and is_inverted == bool(words.search(self._rows[index].description))
                )
            return
        if has_plus:
            for index in rows:
                if not signs[index]:
                    signed[index] = -self._unsigned(index)
            return
        if is_card:
            for index in rows:
                self._guess(index, signed, guessed, is_card)
            return
        raise StatementParserError(ParserErrorCode.DIRECTION_NOT_FOUND)

    def _balance_relation(
        self, checked: Sequence[int], rows: Sequence[int], signs: dict[int, int], is_card: bool
    ) -> tuple[int, bool]:
        """Say whether the balance is money held (1) or owed (-1), and whether that is in doubt."""
        marked = [index for index in checked if signs[index]]
        follows = sum(signs[index] * self._changes[index] > 0 for index in marked)
        if marked and follows * 2 < len(marked):
            return (-1, False) if is_card else (1, False)
        if any(sign < 0 for sign in signs.values()):
            # Printed signs that follow the balance fit an account, and a card whose
            # charges are printed without a minus.
            if self._convention(rows, signs, is_card=False) == (False, False):
                return 1, False
            is_inverted, is_doubtful = self._convention(rows, signs, is_card)
            pays_card = any(
                signs[index] < 0 and _CARD_THANKS.search(self._rows[index].description)
                for index in rows
            )
            if is_card or pays_card:
                return -1 if is_inverted else 1, is_doubtful
            return 1, False
        if not is_card or marked:
            return 1, False
        rising = sum(self._changes[index] > 0 for index in checked)
        return -1, rising * 2 <= len(checked)

    def _convention(
        self, rows: Sequence[int], signs: dict[int, int], is_card: bool
    ) -> tuple[bool, bool]:
        """Say whether a minus means money in, and whether that is in doubt.

        Accounts print spending with a minus. Many cards print it without one, and a
        minus on payments instead. Descriptions alone never settle it: the heading or
        most of the rows must point the same way.
        """
        spent = plain = income = paid = unpaid = 0
        for index in rows:
            description, is_minus = self._rows[index].description, signs[index] < 0
            if _CARD_PAYMENT.search(description):
                paid, unpaid = paid + is_minus, unpaid + (not is_minus)
            elif is_minus:
                spent += 1
            elif _INCOME.search(description):
                income += 1
            else:
                plain += 1
        if spent > plain or income and spent == plain and paid <= unpaid:
            return False, is_card and bool(income or paid > unpaid)
        if is_card and plain > spent and not income:
            return paid >= unpaid, paid < unpaid
        if not spent and not plain and not paid:
            return False, is_card
        return paid > unpaid or is_card and not unpaid, True

    def _guess(
        self, index: int, signed: list[Decimal | None], guessed: set[int], is_card: bool
    ) -> None:
        money_in = (_CARD_PAYMENT if is_card else _MONEY_IN).search(
            self._rows[index].description
        )
        value = self._unsigned(index)
        signed[index] = value if money_in else -value
        guessed.add(index)


def _kind_sign(kind: str) -> int:
    name = re.sub(r"[^a-z]", "", kind.lower())
    if name in {"dr", "d", "debit", "db", "withdrawal", "purchase", "moneyout", "out"}:
        return -1
    if name in {"cr", "c", "credit", "deposit", "moneyin", "in"}:
        return 1
    return 0
