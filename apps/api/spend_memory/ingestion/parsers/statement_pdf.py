from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import takewhile

import fitz

from spend_memory.ingestion.base import ParsedRawTransaction, ParserCapabilities
from spend_memory.ingestion.ocr import (
    OcrError,
    OcrErrorCode,
    _read_scanned_pages_in_worker,
)
from spend_memory.ingestion.registry import ParserErrorCode, StatementParserError
from spend_memory.ingestion.statement import TableRow, build_transactions
from spend_memory.ingestion.table import Page, Word, group_lines, read_tables
from spend_memory.ingestion.values import currency_decimals, find_currency

_OCR_ERRORS = {
    OcrErrorCode.TIMEOUT: ParserErrorCode.TIME_LIMIT,
    OcrErrorCode.PAGE_LIMIT: ParserErrorCode.SCAN_TOO_LONG,
    OcrErrorCode.NOT_INSTALLED: ParserErrorCode.OCR_UNAVAILABLE,
    OcrErrorCode.ENGINE: ParserErrorCode.OCR_FAILED,
}
# Raise this when the same file would be read differently, so that it can be read again.
_VERSION = "1.1"
_MIN_TEXT_WORDS = 12
_MIN_READABLE_SHARE = 0.85


@dataclass(frozen=True)
class StatementTablePdfParser:
    """Read any statement PDF that prints its transactions as a table."""

    currency: str | None = None
    parser_id = "statement-table-pdf"
    capabilities = ParserCapabilities(True, True, True, True, True)

    @property
    def version(self) -> str:
        return f"{_VERSION}+{self.currency}" if self.currency else _VERSION

    def with_currency(self, currency: str) -> StatementTablePdfParser:
        return replace(self, currency=currency)

    def can_parse(self, document: bytes, filename: str) -> float:
        return 0.5 if document.startswith(b"%PDF-") else 0.0

    def parse(self, document: bytes) -> list[ParsedRawTransaction]:
        try:
            with fitz.open(stream=document, filetype="pdf") as pdf:
                if pdf.needs_pass:
                    raise StatementParserError(ParserErrorCode.ENCRYPTED)
                return self._parse_pdf(pdf)
        except OcrError as error:
            code = _OCR_ERRORS.get(error.code, ParserErrorCode.MALFORMED)
            raise StatementParserError(code) from None
        except (fitz.FileDataError, RuntimeError, ValueError):
            raise StatementParserError(ParserErrorCode.MALFORMED) from None

    def _parse_pdf(self, pdf: fitz.Document) -> list[ParsedRawTransaction]:
        pages = [_text_page(page) for page in pdf]
        unreadable = [
            index for index, page in enumerate(pages) if not _has_usable_text(page)
        ]
        if unreadable:
            _scan(pdf, pages, unreadable)
        rows = self._read(pages)
        pictures = [
            index
            for index, page in enumerate(pages)
            if not page.scanned and _is_picture(pdf[index])
        ]
        if not rows and pictures:
            # Some scans carry a broken text layer, so read the picture instead.
            _scan(pdf, pages, pictures)
            rows = self._read(pages)
        scanned = any(page.scanned for page in pages)
        if not rows:
            if scanned and sum(len(page.words) for page in pages) < _MIN_TEXT_WORDS:
                raise StatementParserError(ParserErrorCode.SCAN_UNREADABLE)
            raise StatementParserError(ParserErrorCode.NO_TABLE)
        return build_transactions(
            rows,
            context=_text(pages),
            heading=_heading(pages, rows),
            method="ocr:tesseract" if scanned else "embedded_text",
            currency=self.currency,
            scanned=scanned,
        )

    def _read(self, pages: list[Page]) -> tuple[TableRow, ...]:
        text = _text(pages)
        scanned = any(page.scanned for page in pages)
        decimals = currency_decimals(self.currency or find_currency(text, scanned=scanned))
        rows = read_tables([replace(page, decimals=decimals) for page in pages]).rows
        # Once the rows are known, foreign currencies named inside them no longer count.
        known = currency_decimals(
            self.currency or find_currency(text, _table_lines(rows), scanned=scanned)
        )
        if known == decimals:
            return rows
        return read_tables([replace(page, decimals=known) for page in pages]).rows


def _table_lines(rows: Sequence[TableRow]) -> set[str]:
    return {line for row in rows for line in row.source_text.splitlines()}


def _heading(pages: list[Page], rows: Sequence[TableRow]) -> str:
    """The wording above the first row, without the adverts that can follow the table."""
    table_lines = _table_lines(rows)
    return "\n".join(takewhile(lambda line: line not in table_lines, _text(pages).splitlines()))


def _text(pages: list[Page]) -> str:
    return "\n".join(line.text for page in pages for line in group_lines(page.words))


def _text_page(page: fitz.Page) -> Page:
    words = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        box = fitz.Rect(x0, y0, x1, y1) * page.rotation_matrix
        box.normalize()
        words.append(Word(box.x0, box.y0, box.x1, box.y1, text))
    return Page(page.number + 1, tuple(words))


def _has_usable_text(page: Page) -> bool:
    """Blank, watermark-only and wrongly encoded text layers all need OCR."""
    if len(page.words) < _MIN_TEXT_WORDS:
        return False
    text = "".join(word.text for word in page.words)
    readable = sum(character.isprintable() and character != "\ufffd" and not (
        "\ue000" <= character <= "\uf8ff"
    ) for character in text)
    return readable >= _MIN_READABLE_SHARE * len(text)


def _is_picture(page: fitz.Page) -> bool:
    area = page.rect.width * page.rect.height
    return any(
        fitz.Rect(image["bbox"]).get_area() >= 0.5 * area
        for image in page.get_image_info()
    )


def _scan(pdf: fitz.Document, pages: list[Page], indexes: list[int]) -> None:
    # A short closing page of plain text has nothing for OCR to add.
    indexes = [
        index
        for index in indexes
        if pdf[index].get_image_info() or not pages[index].words or not _is_plain(pages[index])
    ]
    for index, words in _read_scanned_pages_in_worker(pdf, indexes).items():
        pages[index] = Page(
            index + 1,
            tuple(
                Word(word.x0, word.y0, word.x1, word.y1, word.text, word.confidence)
                for word in words
            ),
            scanned=True,
        )


def _is_plain(page: Page) -> bool:
    return all(character.isprintable() for word in page.words for character in word.text)
