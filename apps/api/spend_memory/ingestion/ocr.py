from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from itertools import pairwise
from math import atan, ceil, degrees
from statistics import median
from time import monotonic

import fitz


class OcrErrorCode(str, Enum):
    PAGE_LIMIT = "ocr_page_limit"
    IMAGE_DIMENSIONS = "ocr_image_dimensions"
    IMAGE_PIXELS = "ocr_image_pixels"
    TIMEOUT = "ocr_timeout"
    ENGINE = "ocr_engine"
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
    render_dpi=300,
    max_image_width=3_600,
    max_image_height=3_600,
    max_image_pixels=13_000_000,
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

    def read(jobs: Sequence[tuple[int, float]], *, tolerance: float = 1.0) -> None:
        # Rendering stays on this thread because MuPDF is not thread safe.
        images = [_render(pdf[index], turn, deadline, limits) for index, turn in jobs]
        results = pool.map(lambda image: _recognise(image, deadline), images)
        for (index, turn), words in zip(jobs, results, strict=True):
            current = best.get(index)
            if current is None or _page_score(words) > tolerance * _page_score(current[1]):
                best[index] = (turn, words)

    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for batch in _batches(page_indexes, 8):
            read([(index, 0.0) for index in batch])
            unsure = [index for index in batch if not _is_confident(best[index][1])]
            for index in unsure:
                read([(index, float(turn)) for turn in _OTHER_TURNS])
            tilted = [
                (index, turn - skew)
                for index in batch
                for turn, words in [best[index]]
                if _MIN_SKEW_DEGREES <= abs(skew := _skew_degrees(words)) <= _MAX_SKEW_DEGREES
            ]
            read(tilted, tolerance=0.9)
    return {index: words for index, (_turn, words) in best.items()}


def _batches(items: Sequence[int], size: int) -> Iterator[Sequence[int]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _is_confident(words: tuple[OcrWord, ...]) -> bool:
    return (
        len(words) >= _MIN_CONFIDENT_WORDS
        and sum(word.confidence for word in words) / len(words) >= _CONFIDENT_PAGE
    )


def _page_score(words: tuple[OcrWord, ...]) -> float:
    """Favour long, certain words, since a sideways page reads as short guesses."""
    return sum(
        word.confidence * len(word.text)
        for word in words
        if len(word.text) >= 3 and word.confidence >= _CONFIDENT_PAGE
    )


def _render(
    page: fitz.Page, turn: float, deadline: float, limits: OcrLimits
) -> tuple[bytes, int]:
    longest = max(page.rect.width, page.rect.height)
    zoom = min(limits.render_dpi / 72, limits.max_image_height / longest)
    _remaining_seconds(deadline)
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom).prerotate(turn),
        colorspace=fitz.csGRAY,
        alpha=False,
    )
    return pixmap.tobytes("png"), max(70, round(zoom * 72))


def _recognise(image: tuple[bytes, int], deadline: float) -> tuple[OcrWord, ...]:
    content, dpi = image
    tsv = _run_tesseract(content, _remaining_seconds(deadline), dpi=dpi, output="tsv")
    return tuple(_words_from_tsv(tsv))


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
    """Estimate tilt from how far neighbouring words drift up or down."""
    slopes: list[float] = []
    for left, right in pairwise(words):
        across = right.x0 - left.x0
        if across > 3 * (left.y1 - left.y0) and left.text[-1:].isalnum():
            slopes.append((right.y1 - left.y1) / across)
    return degrees(atan(median(slopes))) if len(slopes) >= 8 else 0.0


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
