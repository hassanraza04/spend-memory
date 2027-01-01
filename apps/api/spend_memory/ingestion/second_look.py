"""Read the dates and amounts of a scanned page again, cut out of the page.

A digit that is misread on the full page is rarely misread the same way in a cutting.
Where two readings agree, the figure is trusted. Where none do, it is marked as doubtful.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from statistics import median
from typing import Protocol

import numpy as np

from spend_memory.ingestion.ocr_words import OcrWord
from spend_memory.ingestion.page_image import INK, runs
from spend_memory.ingestion.values import (
    clean_scanned_date,
    currency_from_token,
    date_parts,
    is_currency_unit,
    is_month,
    parse_amount,
)

UNREAD = "?"
_AGREED = 0.8
_DOUBTFUL = 0.4
# Below this, a word is usually smudged or crossed by another line of print.
_GUESS = 0.3
_FIGURE = re.compile(r"(?P<before>\D*)(?P<number>\d[\d.,']*[.,]\d{2,3})(?P<after>\D*)\Z")
# An amount on a statement that prints no cents.
_WHOLE = re.compile(r"\D*(?P<number>\d{1,3}(?:[.,']\d{3})*|\d{4,7})\D*\Z")
_LOCAL_UNIT = re.compile(
    r"\W*(?:Rs\.?|Dhs?\.?|(?:US|HK|CA|AU|NZ|SG|A|C|S)\$)\s*(?=[\d(+\-−–—])", re.IGNORECASE
)
_MINUS = re.compile(r"[-−–—~_(]")
# Tesseract drops what is not listed, and a 5 or 8 that looks like $ must not vanish.
_FIGURE_CHARACTERS = "0123456789.,-+()$"


class Picture(Protocol):
    """The page at some enlargement, with a way to read pictures cut from it."""

    scale: float

    @property
    def pixels(self) -> np.ndarray: ...

    def read(self, pixels: np.ndarray, characters: str = "") -> Sequence[OcrWord]: ...


@dataclass(frozen=True)
class _Cell:
    x0: float
    y0: float
    x1: float
    y1: float
    words: tuple[int, ...] = ()
    text: str = ""
    confidence: float = 0.0


def look_again(
    words: Sequence[OcrWord], pictures: Sequence[Picture], slope: float
) -> tuple[OcrWord, ...]:
    """Return the words with their figures checked and unread print filled in."""
    if not words:
        return ()
    height = median(word.y1 - word.y0 for word in words)
    words = [_tightened(word, pictures[0].pixels, height) for word in words]
    unread = _unread_cells(words, pictures[0].pixels, slope, height)
    certain = [
        index
        for index, word in enumerate(words)
        if word.confidence >= _GUESS or not any(_overlaps(cell, word) for cell in unread)
    ]
    read = _cells(words, certain, slope, height)
    cells = _merged(
        [_widened(cell, pictures[0].pixels, height) for cell in (*read, *unread)], height
    )
    decimals = _usual_decimals([cell.text for cell in cells])
    figure_bands = _bands([cell for cell in cells if _is_figure(cell.text, decimals)])
    date_bands = _bands([cell for cell in cells if _date(cell.text)])

    figures = [cell for cell in cells if _is_within(cell, figure_bands)]
    others = [cell for cell in cells if cell not in figures]
    dated = [
        cell
        for cell in others
        if _is_within(cell, date_bands)
        # Where hardly any date was legible, any cell with a number may be one.
        or not date_bands and cell.words and re.search(r"\d", cell.text)
    ]
    skipped = [cell for cell in others if cell not in dated and not cell.words]

    changed: dict[_Cell, OcrWord | None] = {}
    letters = _letters([cell.text for cell in figures])
    readings: dict[_Cell, list[str]] = {cell: [] for cell in figures}
    for picture in pictures:
        # The last picture is only for the figures that are still in doubt.
        open_cells = [
            cell
            for cell in figures
            if len(readings[cell]) < 2 or _is_open(changed[cell], cell)
        ]
        found = _read_cells(open_cells, picture, _FIGURE_CHARACTERS + letters)
        for cell, (text, _) in zip(open_cells, found, strict=True):
            readings[cell].append(text)
            changed[cell] = _settle_figure(cell, readings[cell], letters, decimals)
    plain = [*dated, *skipped]
    plain_readings = [_read_cells(plain, picture, "") for picture in pictures[:2]]
    dates = {
        cell: [reading[number][0] for reading in plain_readings]
        for number, cell in enumerate(dated)
    }
    disputed = [
        cell for cell in dated if len({_date(text) for text in (cell.text, *dates[cell])} - {None}) > 1
    ]
    for cell, (text, _) in zip(disputed, _read_cells(disputed, pictures[2], ""), strict=True):
        dates[cell].append(text)
    for number, cell in enumerate(plain):
        found = [reading[number] for reading in plain_readings]
        changed[cell] = (
            _settle_date(cell, dates[cell]) if cell in dates else _settle_text(cell, found)
        )
    replaced = {index for cell, word in changed.items() if word for index in cell.words}
    settled = [word for cell, word in changed.items() if word and cell.words]
    for cell, word in changed.items():
        if word and not cell.words and any(_covers(word, other) for other in settled):
            changed[cell] = None  # The same print, already read in place of a smudged word.
    if date_bands:
        # A number among the dates that never read as a date, such as a lone day.
        unconfirmed = {
            index for cell in dated if not changed[cell] for index in cell.words
        }
        words = [
            replace(word, confidence=min(word.confidence, _DOUBTFUL))
            if index in unconfirmed and re.search(r"\d", word.text)
            else word
            for index, word in enumerate(words)
        ]
    final = [word for word in changed.values() if word]
    replaced |= {
        index
        for index, word in enumerate(words)
        if word.confidence < _GUESS and any(_overlaps(other, word) for other in final)
    }
    return (
        *(word for index, word in enumerate(words) if index not in replaced),
        *(word for word in changed.values() if word),
    )


def _tightened(word: OcrWord, pixels: np.ndarray, height: float) -> OcrWord:
    """Specks can stretch the box around a word, which moves it off its line."""
    if word.y1 - word.y0 <= 1.3 * height:
        return word
    top = max(0, round(word.y0))
    ink = pixels[top : round(word.y1), max(0, round(word.x0)) : round(word.x1)] < INK
    lines = runs(ink.sum(axis=1) >= 2, 2)
    start, stop = max(lines, key=lambda line: line[1] - line[0], default=(0, 0))
    if stop - start < 0.6 * height:
        return word
    return replace(word, y0=float(top + start), y1=float(top + stop))


def _covers(one: OcrWord | _Cell, other: OcrWord) -> bool:
    return (
        min(one.x1, other.x1) - max(one.x0, other.x0) > 0.3 * (other.x1 - other.x0)
        and min(one.y1, other.y1) - max(one.y0, other.y0) > 0.3 * (one.y1 - one.y0)
    )


def _overlaps(one: OcrWord | _Cell, other: OcrWord) -> bool:
    """Whether the smaller of the two lies on the other, such as an amount on a garbled line."""
    return min(one.x1, other.x1) - max(one.x0, other.x0) > 0.3 * min(
        one.x1 - one.x0, other.x1 - other.x0
    ) and min(one.y1, other.y1) - max(one.y0, other.y0) > 0.3 * min(
        one.y1 - one.y0, other.y1 - other.y0
    )


def _is_open(word: OcrWord | None, cell: _Cell) -> bool:
    if word is None:  # Headings have no digits to settle.
        return any(character.isdigit() for character in cell.text)
    return word.confidence <= _DOUBTFUL


# Cells


def _cells(
    words: Sequence[OcrWord], chosen: Sequence[int], slope: float, height: float
) -> list[_Cell]:
    """Join words that stand close together on one line."""

    def middle(index: int) -> float:
        word = words[index]
        return (word.y0 + word.y1) / 2 - slope * word.x0

    lines: list[list[int]] = []
    for index in sorted(chosen, key=middle):
        if lines and middle(index) - middle(lines[-1][0]) <= 0.5 * height:
            lines[-1].append(index)
        else:
            lines.append([index])
    cells = []
    for line in lines:
        group: list[int] = []
        for index in sorted(line, key=lambda item: words[item].x0):
            if group and words[index].x0 - max(words[item].x1 for item in group) > 0.8 * height:
                cells += _without_date(words, group)
                group = []
            group.append(index)
        cells += _without_date(words, group)
    return _with_whole_dates(cells, height)


def _without_date(words: Sequence[OcrWord], group: Sequence[int]) -> list[_Cell]:
    """Cut a date off the description that is printed close behind it."""
    for size in range(min(4, len(group) - 1), 0, -1):
        if _date(" ".join(words[index].text for index in group[:size])) and not is_month(
            words[group[size]].text
        ):
            return [_cell(words, group[:size]), _cell(words, group[size:])]
    return [_cell(words, group)]


def _with_whole_dates(cells: Sequence[_Cell], height: float) -> list[_Cell]:
    """Join a date whose day, month and year stand apart, as in typewriter print."""
    joined: list[_Cell] = []
    index = 0
    while index < len(cells):
        size = 1
        for count in (4, 3, 2):
            group = cells[index : index + count]
            if (
                len(group) == count
                and all(
                    -height < right.x0 - left.x1 <= 1.6 * height
                    for left, right in pairwise(group)
                )
                and _date(" ".join(cell.text for cell in group))
                and not (
                    # "20 Dec 21 Dec" is two dates, not one from 2021.
                    index + count < len(cells) and is_month(cells[index + count].text)
                )
            ):
                size = count
                break
        group = cells[index : index + size]
        joined.append(
            _Cell(
                group[0].x0,
                min(cell.y0 for cell in group),
                group[-1].x1,
                max(cell.y1 for cell in group),
                tuple(word for cell in group for word in cell.words),
                " ".join(cell.text for cell in group),
                min(cell.confidence for cell in group),
            )
        )
        index += size
    return joined


def _cell(words: Sequence[OcrWord], indexes: Sequence[int]) -> _Cell:
    group = [words[index] for index in indexes]
    return _Cell(
        min(word.x0 for word in group),
        min(word.y0 for word in group),
        max(word.x1 for word in group),
        max(word.y1 for word in group),
        tuple(indexes),
        " ".join(word.text for word in group),
        min(word.confidence for word in group),
    )


def _widened(cell: _Cell, pixels: np.ndarray, height: float) -> _Cell:
    """Take in print that touches the cell, such as a first digit that OCR left out."""
    left = max(0, int(cell.x0 - 4 * height))
    ink = pixels[max(0, round(cell.y0)) : round(cell.y1), left : int(cell.x1 + 4 * height)] < INK
    for start, stop in runs(ink.sum(axis=0) >= 2, round(0.4 * height)):
        if left + start < cell.x1 and left + stop > cell.x0:
            cell = replace(
                cell, x0=min(cell.x0, left + start), x1=max(cell.x1, left + stop)
            )
    return cell


def _merged(cells: Sequence[_Cell], height: float) -> list[_Cell]:
    """Make one cell of an amount and its minus or CR, which can be read apart."""
    merged: list[_Cell] = []
    for cell in sorted(cells, key=lambda item: item.x0):
        for index, other in enumerate(merged):
            shared = min(cell.x1, other.x1) - max(cell.x0, other.x0)
            level = min(cell.y1, other.y1) - max(cell.y0, other.y0)
            is_minus = re.fullmatch(r"[-−–—]", other.text) and shared > -0.8 * height
            if level > 0.5 * (cell.y1 - cell.y0) and (
                is_minus or shared > 0.5 * (cell.x1 - cell.x0)
            ):
                merged[index] = _Cell(
                    min(cell.x0, other.x0),
                    min(cell.y0, other.y0),
                    max(cell.x1, other.x1),
                    max(cell.y1, other.y1),
                    other.words + cell.words,
                    " ".join(text for text in (other.text, cell.text) if text),
                    min((c.confidence for c in (other, cell) if c.words), default=0.0),
                )
                break
        else:
            merged.append(cell)
    return merged


def _unread_cells(
    words: Sequence[OcrWord], pixels: np.ndarray, slope: float, height: float
) -> list[_Cell]:
    """Find print of the size of the text that no word covers."""
    left = pixels < INK
    for word in words:
        if word.confidence < _GUESS:
            continue
        x0, y0, x1, y1 = (max(0, round(edge)) for edge in (word.x0, word.y0, word.x1, word.y1))
        left[max(0, y0 - 2) : y1 + 3, max(0, x0 - 3) : x1 + 4] = False
    for start in range(0, left.shape[1], 16):
        shift = -round(slope * (start + 8))
        if shift:
            left[:, start : start + 16] = np.roll(left[:, start : start + 16], shift, axis=0)
    return [
        replace(cell, y0=cell.y0 + drop, y1=cell.y1 + drop)
        for cell in _cut_out(left, height)
        for drop in [slope * (cell.x0 + cell.x1) / 2]
    ]


def _cut_out(ink: np.ndarray, height: float, top: int = 0, left: int = 0) -> list[_Cell]:
    """Cut between lines, then between cells, and again where cells wrap unevenly."""
    cells = []
    for start, stop in runs(ink.sum(axis=1) >= 2, 1):
        if stop - start < 0.45 * height:
            continue
        pieces = runs(ink[start:stop].any(axis=0), round(0.8 * height))
        for first, last in pieces:
            piece = ink[start:stop, first:last]
            inked = np.flatnonzero(piece.any(axis=1))
            tall = inked[-1] + 1 - inked[0]
            if last - first < 1.5 * height or tall < 0.45 * height:
                continue
            if tall <= 1.8 * height:
                y0 = top + start + int(inked[0])
                cells.append(_Cell(left + first, y0, left + last, y0 + int(tall)))
            elif len(pieces) > 1 or len(runs(piece.sum(axis=1) >= 2, 1)) > 1:
                cells += _cut_out(piece, height, top + start, left + first)
    return cells


def _bands(cells: Sequence[_Cell]) -> list[tuple[float, float]]:
    """Where at least three cells of one kind stand below each other."""
    bands: list[tuple[float, float, int]] = []
    for cell in sorted(cells, key=lambda item: item.x0):
        if bands and cell.x0 < bands[-1][1]:
            left, right, size = bands[-1]
            bands[-1] = (left, max(right, cell.x1), size + 1)
        else:
            bands.append((cell.x0, cell.x1, 1))
    return [(left, right) for left, right, size in bands if size >= min(3, len(cells))]


def _is_within(cell: _Cell, bands: Sequence[tuple[float, float]]) -> bool:
    return any(
        min(cell.x1, right) - max(cell.x0, left) >= 0.7 * (cell.x1 - cell.x0)
        for left, right in bands
    )


def _read_cells(
    cells: Sequence[_Cell], picture: Picture, characters: str
) -> list[tuple[str, float]]:
    """Stack the cells in one narrow picture, which reads them all in one go."""
    if not cells:
        return []
    scale = picture.scale
    cuttings = []
    for cell in cells:
        margin = 0.35 * (cell.y1 - cell.y0)
        top, bottom = max(0, int((cell.y0 - 0.5 * margin) * scale)), int((cell.y1 + 0.5 * margin) * scale)
        left, right = max(0, int((cell.x0 - margin) * scale)), int((cell.x1 + margin) * scale)
        cuttings.append(picture.pixels[top : bottom + 1, left : right + 1])
    width = max(cutting.shape[1] for cutting in cuttings) + 80
    starts = []
    pieces = [np.full((20, width), 255, dtype=np.uint8)]
    start = 20
    for cutting in cuttings:
        tall = int(1.6 * cutting.shape[0])
        piece = np.full((tall, width), 255, dtype=np.uint8)
        piece[: cutting.shape[0], 40 : 40 + cutting.shape[1]] = cutting
        pieces.append(piece)
        starts.append(start)
        start += tall
    pieces.append(pieces[0])
    found: list[list[OcrWord]] = [[] for _ in cells]
    for word in picture.read(np.vstack(pieces), characters):
        number = int(np.searchsorted(starts, (word.y0 + word.y1) / 2, side="right")) - 1
        if number >= 0:
            found[number].append(word)
    return [
        (
            " ".join(word.text for word in sorted(group, key=lambda item: item.x0)),
            min((word.confidence for word in group), default=0.0),
        )
        for group in found
    ]


# Agreement


def _is_figure(text: str, decimals: int) -> bool:
    return (_FIGURE if decimals else _WHOLE).match(text.replace(" ", "")) is not None


def _unit(text: str) -> str:
    """A currency printed before the amount, which must never get lost."""
    if match := _LOCAL_UNIT.match(text):
        return match.group()
    match = re.match(r"\W*([A-Za-z]{2,3})\.?\s*(?=[\d(+\-−–—])", text)
    return match.group() if match and is_currency_unit(match[1]) else ""


def _letters(texts: Sequence[str]) -> str:
    """Units and CR or DR printed against the amounts, which a cutting must allow for."""
    counts = Counter(
        character
        for text in texts
        for character in set(re.sub(r"[\d.,()\-+\s'|]", "", text))
        if character.isalpha() or character in "$£€₹₨"
    )
    usual = {key for key, count in counts.items() if count * 5 >= len(texts) and count > 1}
    for text in texts:
        usual |= set(_unit(text)) - set(" .")
    # One refund marked CR among many payments must not lose its mark.
    if any(not text or re.search(r"[A-Za-z]", text) for text in texts):
        usual |= set("CDR")
    return "".join(sorted(usual))


def _usual_decimals(texts: Sequence[str]) -> int:
    lengths: Counter[int] = Counter()
    for text in texts:
        if re.search(r"[^\W\d_]{4}|\d[-/]\d", text):
            continue  # Words and dates.
        compact = text.replace(" ", "")
        if match := _FIGURE.match(compact):
            tail = re.split(r"[.,]", match["number"])[-1]
            # 45,000 has no cents, unless the other amounts print three decimals.
            is_whole = len(tail) == 3 and _WHOLE.match(compact)
            lengths[0 if is_whole and "," in match["number"] else len(tail)] += 1
    return lengths.most_common(1)[0][0] if lengths else 2


def _digits(text: str, letters: str, decimals: int) -> str | None:
    """The digits of a well-formed amount, with ? for one that was read as a letter."""
    usual = re.escape(letters)
    text = text[len(_unit(text)) :]
    compact = re.sub(rf"\A[^\w$]*[{usual}]*[^\w$]*" if letters else r"\A[^\w$]+", "", text.replace(" ", ""))
    compact = re.sub(r"(?:CR|DR)?\W*\Z", "", compact, flags=re.IGNORECASE)
    compact = re.sub(r"[$SBOIlZ§]", "?", compact)
    if not decimals:
        is_whole = re.fullmatch(r"[\d?]{1,3}(?:[.,'][\d?]{3})+|[\d?]{1,7}", compact)
        return re.sub(r"[.,']", "", compact) if is_whole and compact.count("?") < 2 else None
    match = re.fullmatch(r"([\d?][\d?.,']*)[.,]([\d?]{2,3})", compact)
    if match is None or compact.count("?") > 1:
        return None
    whole, cents = re.split(r"[.,']", match[1]), match[2]
    if len(cents) != decimals or len(whole) > 1 and (
        not 1 <= len(whole[0]) <= 3 or any(len(group) not in {2, 3} for group in whole[1:])
    ):
        return None
    return "".join(whole) + "." + cents


def _is_same(one: str | None, other: str | None) -> bool:
    return bool(one and other) and len(one) == len(other) and all(
        a == b or "?" in {a, b} for a, b in zip(one, other, strict=True)
    )


def _sign(text: str) -> str:
    before, after = re.match(r"(\D*).*?(\D*)\Z", text, re.DOTALL).groups()
    if _MINUS.search(before) or re.search(r"[-−–—]", after):
        return "-"
    return "+" if "+" in before + after else ""


def _unit_and_mark(text: str) -> tuple[str | None, str]:
    """The currency, and CR or DR, with ? for letters that are neither."""
    unit = _unit(text)
    # An S or O right beside the digits is one of them, misread.
    text = re.sub(r"(?<![A-Za-z])[SBOIlZ](?=[\d.,])|(?<=[\d.,])[SBOIlZ](?![A-Za-z])", "0", text)
    before, after = (
        re.sub(r"[^A-Za-z]", "", part).upper()
        for part in re.match(r"(\D*).*?(\D*)\Z", text[len(unit) :], re.DOTALL).groups()
    )
    currency = currency_from_token(unit) or re.sub(r"[\W_]", "", unit).upper() if unit else None
    if after and is_currency_unit(after):
        currency, after = currency_from_token(after), ""
    return currency, after if not before and after in {"", "CR", "DR"} else "?"


def _settle_figure(
    cell: _Cell, others: Sequence[str], letters: str, decimals: int
) -> OcrWord | None:
    """Keep what two of the readings agree on, and doubt the rest."""
    texts = [cell.text, *others]
    digits = [_digits(text, letters, decimals) for text in texts]
    votes = [
        sum(_is_same(item, other) for other in digits) if item and "?" not in item else 0
        for item in digits
    ]
    most = max(votes)
    if not most:
        return None
    chosen = 0 if votes[0] and (votes[0] == most or most < 2) else votes.index(most)
    # Two cuttings against a complete but different reading leave the amount open.
    others_read = sum(item is not None for item in digits) - votes[chosen]
    is_agreed = votes[chosen] >= (3 if others_read else 2) and (
        digits[0] is None or _is_same(digits[0], digits[chosen])
    )
    same = [item for item in digits if _is_same(item, digits[chosen])]
    # Every digit needs two readings. One that was read as a letter does not count.
    is_agreed &= all(sum(item[place] != "?" for item in same) > 1 for place in range(len(same[0])))
    agreeing = [
        text for text, item in zip(texts, digits, strict=True) if _is_same(item, digits[chosen])
    ]
    printed = {_unit_and_mark(text) for text in agreeing}
    is_agreed &= len(printed) == 1 and not any(mark == "?" for _, mark in printed)
    if digits[0] is None and printed == {(None, "")}:
        # The lost letters may have been a currency, or a CR that no cutting could show.
        is_agreed &= "C" in letters and len(re.findall(r"[A-Za-z]", cell.text)) < 2
    if chosen == 0 and len(agreeing) > 2 and _unit_and_mark(cell.text) == (None, ""):
        others_printed = {_unit_and_mark(text) for text in agreeing[1:]}
        if len(others_printed) == 1 and others_printed != {(None, "")}:
            chosen = texts.index(agreeing[1], 1)
    signs = [_sign(text) for text in agreeing]
    if chosen == 0 and not signs[0] and len(signs) > 2 and signs[1] and len(set(signs[1:])) == 1:
        # Both cuttings show a sign that the first reading took for a smudge.
        chosen = texts.index(agreeing[1], 1)
        signs = signs[1:] if re.search(r"\d[^\w\s]*[^\w\s]\Z|\A\W", texts[0]) else signs
    if re.match(r"\W*[-−–—]", cell.text):
        signs.append("-")
    text = texts[chosen]
    if chosen and (mark := re.search(r"(?:CR|DR)\.?\Z", cell.text, re.IGNORECASE)):
        text = re.sub(r"[A-Z]+\Z", "", text).strip() + " " + mark.group()
    if chosen and (unit := _unit(cell.text)) and not _unit(text):
        text = unit.strip() + " " + text
    # Smudges beside the number and gaps inside it would hide that it is an amount.
    text = re.sub(r"(?<=[\d.,])\s+(?=[\d.,])", "", re.sub(r"\A[^\w+\-−–—~($£€₹₨]+", "", text))
    if parse_amount(text, scanned=True) is None:
        # Smudges would hide the amount, and with it the whole row.
        text = next((other for other in agreeing if parse_amount(other, scanned=True)), text)
    if is_agreed and len(set(signs)) == 1:
        return _word(cell, text, max(cell.confidence, _AGREED))
    return _word(cell, text, min(cell.confidence, _DOUBTFUL) if cell.words else _DOUBTFUL)


def _date(text: str) -> tuple[str, ...] | None:
    return date_parts(clean_scanned_date(text))


def _settle_date(cell: _Cell, others: Sequence[str]) -> OcrWord | None:
    texts = [cell.text, *others]
    dates = [_date(text) for text in texts]
    known = [item for item in dates if item]
    if not known:
        # Leave a mark, so that the row is not taken to have no date of its own.
        return None if cell.words else _word(cell, UNREAD, 0.0)
    value, votes = Counter(known).most_common(1)[0]
    chosen = 0 if dates[0] and votes < 2 else dates.index(value)
    if votes >= (3 if votes < len(known) else 2) and dates[0] in {None, value}:
        return _word(cell, texts[chosen], max(cell.confidence, _AGREED))
    return _word(cell, texts[chosen], min(cell.confidence, _DOUBTFUL) if cell.words else _DOUBTFUL)


def _settle_text(cell: _Cell, readings: Sequence[tuple[str, float]]) -> OcrWord | None:
    """Print that the first reading skipped counts once it reads as words or numbers."""
    text, confidence = max(readings, key=lambda item: item[1])
    if confidence < 0.3 or not re.search(r"\w{2}", text):
        return None
    is_same = len({re.sub(r"\W", "", other) for other, _ in readings}) == 1
    return _word(cell, text, confidence if is_same else min(confidence, _DOUBTFUL))


def _word(cell: _Cell, text: str, confidence: float) -> OcrWord:
    return OcrWord(cell.x0, cell.y0, cell.x1, cell.y1, text, confidence)
