from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import Enum
from itertools import pairwise
from math import atan, ceil, degrees, radians, tan
from statistics import median
from time import monotonic

import fitz
import numpy as np


class OcrErrorCode(str, Enum):
    PAGE_LIMIT = "ocr_page_limit"
    IMAGE_DIMENSIONS = "ocr_image_dimensions"
    IMAGE_PIXELS = "ocr_image_pixels"
    TIMEOUT = "ocr_timeout"
    ENGINE = "ocr_engine"
    NOT_INSTALLED = "ocr_not_installed"
    ENCRYPTED_PDF = "ocr_encrypted_pdf"
    MALFORMED_PDF = "ocr_malformed_pdf"


class OcrError(Exception):
    def __init__(self, code: OcrErrorCode) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True)
class OcrLimits:
    max_pages: int = 20
    render_dpi: int = 200
    max_image_width: int = 2_500
    max_image_height: int = 3_500
    max_image_pixels: int = 8_000_000
    timeout_seconds: float = 15.0


DEFAULT_OCR_LIMITS = OcrLimits()
STATEMENT_OCR_LIMITS = OcrLimits(
    max_pages=40,
    render_dpi=200,
    max_image_width=2_400,
    max_image_height=2_400,
    max_image_pixels=6_000_000,
    timeout_seconds=150.0,
)


@dataclass(frozen=True)
class OcrPageText:
    page_number: int
    text: str
    engine: str = "tesseract"
    extraction_confidence: float = 0.65


@dataclass(frozen=True)
class PdfPageTextResult:
    page_text: tuple[str, ...]
    ocr_pages: tuple[OcrPageText, ...]


OcrRunner = Callable[[bytes, float], str]


def _has_usable_text(text: str) -> bool:
    return sum(character.isalnum() for character in text) >= 3


def _remaining_seconds(deadline: float) -> float:
    remaining_seconds = deadline - monotonic()
    if remaining_seconds <= 0:
        raise OcrError(OcrErrorCode.TIMEOUT)
    return remaining_seconds


def _rendered_dimensions(page: fitz.Page, render_dpi: int) -> tuple[int, int]:
    scale = render_dpi / 72
    return ceil(page.rect.width * scale), ceil(page.rect.height * scale)


def _enforce_image_limits(width: int, height: int, limits: OcrLimits) -> None:
    if width > limits.max_image_width or height > limits.max_image_height:
        raise OcrError(OcrErrorCode.IMAGE_DIMENSIONS)
    if width * height > limits.max_image_pixels:
        raise OcrError(OcrErrorCode.IMAGE_PIXELS)


def _extract_pdf_page_text_in_worker(
    document: bytes,
    *,
    limits: OcrLimits = DEFAULT_OCR_LIMITS,
    runner: OcrRunner | None = None,
) -> PdfPageTextResult:
    """Read PDF text and OCR only within the isolated parser worker.

    This helper performs native PyMuPDF work on untrusted PDF bytes. It is
    intentionally private because callers outside the worker do not have the
    process deadline and resource limits enforced by ``ParserRegistry``.
    """
    deadline = monotonic() + limits.timeout_seconds
    try:
        with fitz.open(stream=document, filetype="pdf") as pdf:
            _remaining_seconds(deadline)
            if pdf.needs_pass:
                raise OcrError(OcrErrorCode.ENCRYPTED_PDF)
            if not pdf.page_count:
                raise OcrError(OcrErrorCode.MALFORMED_PDF)
            if pdf.page_count > limits.max_pages:
                raise OcrError(OcrErrorCode.PAGE_LIMIT)

            for page_index in range(pdf.page_count):
                _remaining_seconds(deadline)
                width, height = _rendered_dimensions(
                    pdf[page_index], limits.render_dpi
                )
                _enforce_image_limits(width, height, limits)
                _remaining_seconds(deadline)

            page_text: list[str] = []
            for page_index in range(pdf.page_count):
                _remaining_seconds(deadline)
                page_text.append(pdf[page_index].get_text())
                _remaining_seconds(deadline)
            textless_pages = [
                index for index, text in enumerate(page_text) if not _has_usable_text(text)
            ]
            if not textless_pages:
                return PdfPageTextResult(tuple(page_text), ())

            ocr_pages: list[OcrPageText] = []
            ocr_runner = runner or _run_tesseract
            for page_index in textless_pages:
                _remaining_seconds(deadline)
                pixmap = pdf[page_index].get_pixmap(
                    dpi=limits.render_dpi,
                    colorspace=fitz.csGRAY,
                    alpha=False,
                    annots=False,
                )
                _remaining_seconds(deadline)
                _enforce_image_limits(pixmap.width, pixmap.height, limits)
                image = pixmap.tobytes("png")
                remaining_seconds = _remaining_seconds(deadline)
                if runner is None:
                    text = ocr_runner(
                        image,
                        remaining_seconds,
                        dpi=limits.render_dpi,
                    )
                else:
                    text = ocr_runner(image, remaining_seconds)
                _remaining_seconds(deadline)
                page_text[page_index] = text
                ocr_pages.append(OcrPageText(page_number=page_index + 1, text=text))
    except OcrError:
        raise
    except (fitz.FileDataError, RuntimeError, ValueError):
        raise OcrError(OcrErrorCode.MALFORMED_PDF) from None
    return PdfPageTextResult(tuple(page_text), tuple(ocr_pages))


def _run_tesseract(
    image: bytes,
    timeout_seconds: float,
    *,
    executable: str = "tesseract",
    dpi: int = 200,
    output: str | None = None,
) -> str:
    """Run Tesseract for the private parser-worker OCR helper."""
    command = [
        executable,
        "stdin",
        "stdout",
        "--dpi",
        str(dpi),
        "--psm",
        "6",
        "-l",
        "eng",
        *([output] if output else []),
    ]
    try:
        completed = subprocess.run(
            command,
            input=image,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
            # Tesseract's own threads spin against each other on a busy machine and
            # can turn a one second page into minutes.
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except subprocess.TimeoutExpired:
        raise OcrError(OcrErrorCode.TIMEOUT) from None
    except FileNotFoundError:
        raise OcrError(OcrErrorCode.NOT_INSTALLED) from None
    except OSError:
        raise OcrError(OcrErrorCode.ENGINE) from None
    if completed.returncode:
        raise OcrError(OcrErrorCode.ENGINE)
    return completed.stdout.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class OcrWord:
    """One recognised word, positioned in rendered pixels."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    confidence: float


_OTHER_TURNS = (90, 270, 180)
_CONFIDENT_PAGE = 0.6
_MIN_CONFIDENT_WORDS = 10
# Above this, a second look at the page rarely changes anything.
_SURE_PAGE = 0.9
_ENLARGEMENT = 1.5
_MIN_SKEW_DEGREES = 0.4
_MAX_SKEW_DEGREES = 12.0


def _read_scanned_pages_in_worker(
    pdf: fitz.Document,
    page_indexes: Sequence[int],
    *,
    limits: OcrLimits = STATEMENT_OCR_LIMITS,
) -> dict[int, tuple[OcrWord, ...]]:
    """OCR pages side by side, turning each one upright and level when needed."""
    if len(page_indexes) > limits.max_pages:
        raise OcrError(OcrErrorCode.PAGE_LIMIT)
    deadline = monotonic() + limits.timeout_seconds
    best: dict[int, tuple[float, tuple[OcrWord, ...]]] = {}

    def read(
        turns: Sequence[tuple[int, float]],
        *,
        simplified: bool = False,
        enlarged: bool = False,
        required_gain: float = 1.0,
    ) -> None:
        # Rendering stays on this thread because MuPDF is not thread safe.
        jobs = [
            (index, turn, image)
            for index, turn in turns
            if (image := _render(pdf[index], turn, deadline, limits, simplified, enlarged))
        ]
        results = pool.map(lambda job: _recognise(job[2], deadline), jobs)
        for (index, turn, _image), words in zip(jobs, results, strict=True):
            current = best.get(index)
            if current is None or (
                _page_score(words) > required_gain * _page_score(current[1])
            ):
                best[index] = (turn, words)

    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for batch in _batches(page_indexes, 8):
            read([(index, 0.0) for index in batch])
            for index in batch:
                if not _is_confident(best[index][1]):
                    read([(index, float(turn)) for turn in _OTHER_TURNS])
            tilted = []
            for index in batch:
                turn, words = best[index]
                skew = _skew_degrees(words)
                skew += _remaining_tilt(pdf[index], turn - skew)
                if abs(skew) >= _MIN_SKEW_DEGREES:
                    tilted.append((index, turn - skew))
            # Rows only line up on a level page, so accept a slightly worse reading.
            read(tilted, required_gain=0.8)
            read([(index, best[index][0]) for index in batch], simplified=True)
            # Small or faint type reads better enlarged, and thin type reads worse.
            unsure = [
                (index, turn)
                for index in batch
                for turn, words in [best[index]]
                if _confidence(words) < _SURE_PAGE
            ]
            read(unsure, enlarged=True)
            read(unsure, simplified=True, enlarged=True)
    return {
        index: _level_words(words, _remaining_tilt(pdf[index], turn))
        for index, (turn, words) in best.items()
    }


def _batches(items: Sequence[int], size: int) -> Iterator[Sequence[int]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _is_confident(words: tuple[OcrWord, ...]) -> bool:
    return len(words) >= _MIN_CONFIDENT_WORDS and _confidence(words) >= _CONFIDENT_PAGE


def _confidence(words: tuple[OcrWord, ...]) -> float:
    return sum(word.confidence for word in words) / len(words) if words else 0.0


def _page_score(words: tuple[OcrWord, ...]) -> float:
    """Favour long, certain words, since a sideways page reads as short guesses."""
    return sum(
        word.confidence * len(word.text)
        for word in words
        if len(word.text) >= 3 and word.confidence >= _CONFIDENT_PAGE
    )


@dataclass(frozen=True)
class _Image:
    content: bytes
    dpi: int
    enlargement: float = 1.0
    # Height of each strip, and the page row it came from, when strips were moved.
    strips: tuple[tuple[int, int], ...] = ()


def _render(
    page: fitz.Page,
    turn: float,
    deadline: float,
    limits: OcrLimits,
    simplified: bool,
    enlarged: bool,
) -> _Image | None:
    """Return the page as an image, or None if there was nothing to simplify."""
    longest = max(page.rect.width, page.rect.height)
    usual_zoom = min(limits.render_dpi / 72, limits.max_image_height / longest)
    enlargement = _ENLARGEMENT if enlarged else 1.0
    zoom = usual_zoom * enlargement
    _remaining_seconds(deadline)
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom).prerotate(turn),
        colorspace=fitz.csGRAY,
        alpha=False,
    )
    dpi = max(70, round(zoom * 72))
    if not simplified:
        return _Image(pixmap.tobytes("png"), dpi, enlargement)
    erased = _erase_ruled_lines(pixmap)
    strips = _separate_uneven_cells(_pixels(pixmap))
    if len(strips) == 1 and not erased:
        return None
    content = _as_png(np.vstack([strip.pixels for strip in strips]))
    return _Image(content, dpi, enlargement, tuple((len(strip.pixels), strip.top) for strip in strips))


def _pixels(pixmap: fitz.Pixmap) -> np.ndarray:
    return np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(
        pixmap.height, pixmap.stride
    )


def _as_png(pixels: np.ndarray) -> bytes:
    height, width = pixels.shape
    return fitz.Pixmap(fitz.csGRAY, width, height, pixels.tobytes(), False).tobytes("png")


@dataclass(frozen=True)
class _Strip:
    """Rows of pixels, and where their first row sat on the page."""

    pixels: np.ndarray
    top: int


def _separate_uneven_cells(pixels: np.ndarray) -> list[_Strip]:
    """Move wrapped cells below the single-line cells printed beside them.

    When a date sits halfway between two lines of description, OCR reads all three
    as one garbled line. Giving the wrapped cells their own strip avoids that.
    """
    ink = pixels < _INK
    blocks = [
        (top, bottom) for top, bottom in _runs(ink.sum(axis=1) >= 3, 2) if bottom - top >= 6
    ]
    if not blocks:
        return [_Strip(pixels, 0)]
    line = float(np.percentile([bottom - top for top, bottom in blocks], 25))
    strips: list[_Strip] = []
    done = 0
    for top, bottom in blocks:
        if not 1.5 * line < bottom - top < 8 * line:
            continue
        wrapped = []
        single_lines = 0
        for left, right in _runs(ink[top:bottom].any(axis=0), round(0.9 * line)):
            inked = np.flatnonzero(ink[top:bottom, left:right].any(axis=1))
            if inked[-1] - inked[0] > 1.5 * line:
                wrapped.append((left, right))
            elif inked[-1] - inked[0] > 0.5 * line:
                single_lines += 1
        if not wrapped or not single_lines:
            continue
        beside, below = pixels[top:bottom].copy(), np.full_like(pixels[top:bottom], 255)
        for left, right in wrapped:
            below[:, left:right] = pixels[top:bottom, left:right]
            beside[:, left:right] = 255
        space = np.full((round(line), pixels.shape[1]), 255, dtype=np.uint8)
        strips += [
            _Strip(pixels[done:top], done),
            _Strip(np.vstack([beside, space]), top),
            _Strip(np.vstack([below, space]), top),
        ]
        done = bottom
    return [*strips, _Strip(pixels[done:], done)]


def _runs(marked: np.ndarray, largest_gap: int) -> list[tuple[int, int]]:
    """Start and end of each marked stretch, joining those a small gap apart."""
    places = np.flatnonzero(marked)
    if not len(places):
        return []
    breaks = np.flatnonzero(np.diff(places) > largest_gap)
    starts = [places[0], *places[breaks + 1]]
    ends = [*places[breaks], places[-1]]
    return [(int(start), int(end) + 1) for start, end in zip(starts, ends, strict=True)]


_INK = 160
_MAX_RULE_THICKNESS = 9
# A line or two under the headings does no harm. A ruled table has far more.
_MIN_RULE_WIDTHS = 12


def _erase_ruled_lines(pixmap: fitz.Pixmap) -> bool:
    """Whiten table rules, which OCR otherwise reads as part of the text."""
    pixels = _pixels(pixmap)
    ink = pixels < _INK
    across = _run_lengths(ink)
    down = _run_lengths(ink.T).T
    shortest_rule = max(pixmap.width, pixmap.height) // 30
    rules = ((across >= shortest_rule) & (down <= _MAX_RULE_THICKNESS)) | (
        (down >= shortest_rule) & (across <= _MAX_RULE_THICKNESS)
    )
    if rules.sum() < _MIN_RULE_WIDTHS * pixmap.width:
        return False
    # Anti-aliased edges are paler than ink, so clear one pixel around each rule.
    edges = rules.copy()
    edges[1:] |= rules[:-1]
    edges[:-1] |= rules[1:]
    edges[:, 1:] |= rules[:, :-1]
    edges[:, :-1] |= rules[:, 1:]
    cleaned = np.where(edges & ~(ink & ~rules), 255, pixels).astype(np.uint8)
    pixmap.samples_mv[:] = cleaned.tobytes()
    return True


def _run_lengths(ink: np.ndarray) -> np.ndarray:
    """For every dark pixel, the length of the horizontal dark run it sits in."""
    height, width = ink.shape
    padded = np.zeros((height, width + 2), dtype=np.int8)
    padded[:, 1:-1] = ink
    steps = np.diff(padded, axis=1).ravel()
    starts = np.flatnonzero(steps == 1)
    ends = np.flatnonzero(steps == -1)
    lengths = np.zeros(height * (width + 1) + 1, dtype=np.int32)
    lengths[starts] = ends - starts
    lengths[ends] -= ends - starts
    return np.cumsum(lengths[:-1]).reshape(height, width + 1)[:, :width]


def _recognise(image: _Image, deadline: float) -> tuple[OcrWord, ...]:
    tsv = _run_tesseract(
        image.content, _remaining_seconds(deadline), dpi=image.dpi, output="tsv"
    )
    return tuple(_to_page(word, image) for word in _words_from_tsv(tsv))


def _to_page(word: OcrWord, image: _Image) -> OcrWord:
    """Undo moved strips and enlargement, so that every page uses one scale."""
    moved = start = 0
    for height, top in image.strips:
        if (word.y0 + word.y1) / 2 < start + height:
            moved = top - start
            break
        start += height
    scale = image.enlargement
    return replace(
        word,
        x0=word.x0 / scale,
        y0=(word.y0 + moved) / scale,
        x1=word.x1 / scale,
        y1=(word.y1 + moved) / scale,
    )


def _words_from_tsv(tsv: str) -> list[OcrWord]:
    words: list[OcrWord] = []
    for line in tsv.splitlines()[1:]:
        cells = line.split("\t")
        if len(cells) != 12 or cells[0] != "5" or not cells[11].strip():
            continue
        left, top, width, height = (float(cell) for cell in cells[6:10])
        words.append(
            OcrWord(
                left,
                top,
                left + width,
                top + height,
                cells[11].strip(),
                max(0.0, float(cells[10])) / 100,
            )
        )
    return words


def _skew_degrees(words: tuple[OcrWord, ...]) -> float:
    """Roughly estimate tilt from how far neighbouring words drift up or down."""
    slopes: list[float] = []
    for left, right in pairwise(words):
        across = right.x0 - left.x0
        if across > 3 * (left.y1 - left.y0) and left.text[-1:].isalnum():
            slopes.append((right.y1 - left.y1) / across)
    if len(slopes) < 8:
        return 0.0
    skew = degrees(atan(median(slopes)))
    return skew if abs(skew) <= _MAX_SKEW_DEGREES else 0.0


def _remaining_tilt(page: fitz.Page, turn: float) -> float:
    """Measure tilt from the picture, since a wide row needs better than half a degree.

    Sliding narrow slices of the page up or down by the right slope packs the ink
    into the sharpest lines.
    """
    zoom = 1_200 / max(page.rect.width, page.rect.height)
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom).prerotate(turn), colorspace=fitz.csGRAY, alpha=False
    )
    ink = _pixels(pixmap) < _INK
    width = 16
    slices = [
        ink[:, left : left + width].sum(axis=1).astype(float)
        for left in range(0, ink.shape[1] - width, width)
    ]

    def sharpness(slope: float) -> float:
        profile = np.zeros(ink.shape[0])
        for number, piece in enumerate(slices):
            profile += np.roll(piece, -round(slope * number * width))
        return float(profile @ profile)

    slopes = np.linspace(-0.02, 0.02, 81)
    scores = [sharpness(slope) for slope in slopes]
    if max(scores) <= 1.02 * sharpness(0.0):
        return 0.0
    return degrees(atan(float(slopes[int(np.argmax(scores))])))


def _level_words(words: tuple[OcrWord, ...], tilt: float) -> tuple[OcrWord, ...]:
    slope = tan(radians(tilt))
    return tuple(
        replace(word, y0=word.y0 - slope * word.x0, y1=word.y1 - slope * word.x0)
        for word in words
    )


def normalize_ocr_amount_token(source: str) -> str:
    if re.fullmatch(r"[+-]?[0-9OIl]+", source) is None:
        return source
    if not any(character.isdigit() or character in "Il" for character in source):
        return source
    normalized = source.translate(str.maketrans({"O": "0", "I": "1", "l": "1"}))
    if re.fullmatch(r"[+-]?(?:0|[1-9]\d*)", normalized) is None:
        return source
    if int(normalized) == 0:
        return source
    return normalized
