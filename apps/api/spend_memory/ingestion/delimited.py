"""Decode and split the CSV files that banks and spreadsheets export."""

from __future__ import annotations

import csv
from io import StringIO


def decode_text(document: bytes) -> str | None:
    """Decode text in the encodings spreadsheets write, or return None for binary."""
    if document.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp1252")
    for encoding in encodings:
        try:
            text = document.decode(encoding)
        except UnicodeDecodeError:
            continue
        if any(ord(character) < 32 and character not in "\t\r\n" for character in text):
            return None
        return text
    return None


def split_records(text: str) -> list[tuple[int, list[str]]]:
    """Return non-empty records with the line each one ends on."""
    best: list[tuple[int, list[str]]] = []
    best_cells = 0
    for delimiter in ",;\t|":
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter)
        try:
            records = [
                (reader.line_num, [_clean(cell) for cell in record])
                for record in reader
                if any(cell.strip() for cell in record)
            ]
        except csv.Error:
            continue
        # The true delimiter splits the most records into several cells.
        cells = sum(len(record) for _, record in records if len(record) >= 3)
        if cells > best_cells or not best:
            best, best_cells = records, cells
    return best


def _clean(cell: str) -> str:
    text = " ".join(cell.split())
    if text.startswith('="') and text.endswith('"'):
        text = text[2:-1]
    return text.removeprefix("'")
