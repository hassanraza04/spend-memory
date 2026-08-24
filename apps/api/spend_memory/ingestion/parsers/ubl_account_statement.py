from __future__ import annotations

import re
from datetime import datetime

import fitz

from spend_memory.ingestion.base import ParsedRawTransaction, ParserCapabilities
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError

_DATE = re.compile(r"\d{2}[-/]?(?:[A-Za-z]{3}|\d{2})[-/]\d{4}\Z")
_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})*|\d+")


class UblAccountStatementParser:
    parser_id = "ubl-account-statement-pdf"
    version = "1.0"
    capabilities = ParserCapabilities(True, False, True, True, True)

    def can_parse(self, document: bytes, filename: str) -> float:
        if not filename.lower().endswith(".pdf"):
            return 0.0
        try:
            with fitz.open(stream=document, filetype="pdf") as pdf:
                if not pdf.page_count:
                    return 0.0
                text = pdf[0].get_text().upper()
        except (fitz.FileDataError, RuntimeError, ValueError):
            return 0.0
        return float(
            "ACCOUNT STATEMENT" in text
            and all(label in text for label in ("DATE", "PARTICULARS", "DEBIT", "CREDIT", "BALANCE"))
        )

    def parse(self, document: bytes) -> list[ParsedRawTransaction]:
        try:
            with fitz.open(stream=document, filetype="pdf") as pdf:
                if pdf.needs_pass:
                    raise StatementParserError(ParserErrorCode.ENCRYPTED)
                transactions = [
                    transaction
                    for page_number, page in enumerate(pdf, start=1)
                    for transaction in self._parse_page(page, page_number)
                ]
        except StatementParserError:
            raise
        except (fitz.FileDataError, RuntimeError, ValueError):
            raise StatementParserError(ParserErrorCode.MALFORMED) from None
        if not transactions:
            raise StatementParserError(ParserErrorCode.MALFORMED)
        return transactions

    @staticmethod
    def _parse_page(page: fitz.Page, page_number: int) -> list[ParsedRawTransaction]:
        words = sorted(page.get_text("words"), key=lambda word: (word[1], word[0]))
        labels = {word[4].upper(): word for word in words}
        if not all(label in labels for label in ("DATE", "PARTICULARS", "DEBIT", "CREDIT", "BALANCE")):
            raise StatementParserError(ParserErrorCode.MALFORMED)
        header_y = labels["DATE"][1]
        columns = {
            "date": labels["DATE"][0],
            "particulars": labels["PARTICULARS"][0],
            "debit": labels["DEBIT"][0],
            "credit": labels["CREDIT"][0],
            "balance": labels["BALANCE"][0],
        }
        rows: dict[int, list[tuple[float, str]]] = {}
        for x0, y0, _x1, _y1, text, *_ in words:
            if y0 <= header_y + 3:
                continue
            rows.setdefault(round(y0), []).append((x0, text))
        parsed: list[ParsedRawTransaction] = []
        current: dict[str, object] | None = None
        for _y, row_words in sorted(rows.items()):
            values = _column_values(sorted(row_words), columns)
            date_text = values["date"]
            if _DATE.fullmatch(date_text or ""):
                if current is not None:
                    parsed.append(UblAccountStatementParser._transaction(current, page_number, len(parsed) + 1))
                _validate_date(date_text)
                current = {
                    "date": date_text,
                    "description": values["particulars"],
                    "debit": values["debit"],
                    "credit": values["credit"],
                    "balance": values["balance"],
                }
            elif current is not None and values["particulars"]:
                current["description"] = f"{current['description']} {values['particulars']}".strip()
        if current is not None:
            parsed.append(UblAccountStatementParser._transaction(current, page_number, len(parsed) + 1))
        return parsed

    @staticmethod
    def _transaction(
        row: dict[str, object], page_number: int, source_row: int
    ) -> ParsedRawTransaction:
        debit = _amount(str(row["debit"]))
        credit = _amount(str(row["credit"]))
        description = str(row["description"]).strip()
        if not description or (debit is None) == (credit is None):
            raise StatementParserError(ParserErrorCode.MALFORMED)
        amount = -(debit or 0) if debit is not None else credit
        assert amount is not None
        return ParsedRawTransaction(
            date_text=str(row["date"]),
            description_text=description,
            amount_text=str(amount),
            currency_text="PKR",
            source_page=page_number,
            source_row=source_row,
            source_text="\n".join(
                value for value in (str(row["date"]), description, str(row["debit"]), str(row["credit"]), str(row["balance"])) if value
            ),
            extraction_method="embedded_text",
        )


def _column_values(
    words: list[tuple[float, str]], columns: dict[str, float]
) -> dict[str, str]:
    result = {"date": [], "particulars": [], "debit": [], "credit": [], "balance": []}
    for x0, text in words:
        if x0 < columns["particulars"]:
            result["date"].append(text)
        elif x0 < columns["debit"]:
            result["particulars"].append(text)
        elif x0 < columns["credit"]:
            result["debit"].append(text)
        elif x0 < columns["balance"]:
            result["credit"].append(text)
        else:
            result["balance"].append(text)
    return {key: " ".join(value) for key, value in result.items()}


def _amount(value: str) -> int | None:
    compact = value.replace(",", "")
    if not compact:
        return None
    if not _AMOUNT.fullmatch(value):
        raise StatementParserError(ParserErrorCode.MALFORMED)
    amount = int(compact)
    if amount == 0:
        return None
    return amount


def _validate_date(value: str) -> None:
    for format_string in ("%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            datetime.strptime(value, format_string).date()  # noqa: DTZ007
            return
        except ValueError:
            continue
    raise StatementParserError(ParserErrorCode.MALFORMED)
