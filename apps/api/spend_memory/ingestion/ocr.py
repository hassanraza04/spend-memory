from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import Enum
from functools import cached_property
from math import atan, ceil, degrees, radians, tan
from time import monotonic

import fitz
import numpy as np

from spend_memory.ingestion.ocr_words import OcrWord
from spend_memory.ingestion.page_image import (
    INK,
    Strip,
    as_pnm,
    clean,
    on_white_paper,
    separate_uneven_cells,
)
from spend_memory.ingestion.second_look import look_again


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
    characters: str = "",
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
        *(["-c", f"tessedit_char_whitelist={characters}"] if characters else []),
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


_OTHER_TURNS = (90, 270, 180)
_CONFIDENT_PAGE = 0.6
_MIN_CONFIDENT_WORDS = 10
# Above this, a second look at the page rarely changes anything.
_SURE_PAGE = 0.9
_ENLARGEMENT = 1.5
_MIN_TILT_DEGREES = 0.4
_MAX_TILT_DEGREES = 12.0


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
    read_pages: dict[int, tuple[OcrWord, ...]] = {}
    renders: dict[tuple[int, float, float], _Render] = {}
    tilts: dict[tuple[int, float], float] = {}

    def render(index: int, turn: float, enlargement: float) -> _Render:
        # Rendering stays on this thread because MuPDF is not thread safe.
        key = index, turn, enlargement
        if key not in renders:
            renders[key] = _Render(pdf[index], turn, enlargement, limits, deadline)
        return renders[key]

    def levelled(turns: Sequence[tuple[int, int]]) -> list[tuple[int, float]]:
        """Correct each turn for the tilt of the page, and note any tilt too small to matter."""
        pictures = [
            _picture(pdf[index], turn, 1_200 / max(pdf[index].rect.width, pdf[index].rect.height))
            for index, turn in turns
        ]
        level = []
        for (index, turn), tilt in zip(turns, pool.map(_tilt_degrees, pictures), strict=True):
            is_level = abs(tilt) < _MIN_TILT_DEGREES
            level.append((index, float(turn) if is_level else turn - tilt))
            tilts[level[-1]] = tilt if is_level else 0.0
        return level

    def read(
        turns: Sequence[tuple[int, float]],
        *,
        simplified: bool = False,
        enlarged: bool = False,
    ) -> None:
        jobs = [render(index, turn, _ENLARGEMENT if enlarged else 1.0) for index, turn in turns]
        results = pool.map(lambda job: _recognise(job, simplified), jobs)
        for (index, turn), words in zip(turns, results, strict=True):
            current = best.get(index)
            if current is None or _page_score(words) > _page_score(current[1]):
                best[index] = (turn, words)

    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for batch in _batches(page_indexes, 4):
            renders.clear()
            read(levelled([(index, 0) for index in batch]))
            for index in batch:
                if not _is_confident(best[index][1]):
                    read(levelled([(index, turn) for turn in _OTHER_TURNS]))
            read([(index, best[index][0]) for index in batch], simplified=True)
            for index, turn, enlargement in list(renders):
                if turn != best[index][0]:
                    del renders[index, turn, enlargement]
            # Small or faint type reads better enlarged, and thin type reads worse.
            unsure = [
                (index, turn)
                for index in batch
                for turn, words in [best[index]]
                if _confidence(words) < _SURE_PAGE
            ]
            read(unsure, enlarged=True)
            read(unsure, simplified=True, enlarged=True)
            checks = {}
            for index in batch:
                turn, words = best[index]
                pictures = [
                    render(index, turn, enlargement)
                    for enlargement in (1.0, _ENLARGEMENT, 2.0)
                ]
                checks[index] = pool.submit(_check, words, pictures, tilts[index, turn])
            read_pages |= {index: check.result() for index, check in checks.items()}
    return read_pages


def _check(
    words: tuple[OcrWord, ...], pictures: Sequence[_Render], tilt: float
) -> tuple[OcrWord, ...]:
    return _level_words(look_again(words, pictures, tan(radians(tilt))), tilt)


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


class _Render:
    """One page at one turn and enlargement, cleaned on the thread that first needs it."""

    def __init__(
        self, page: fitz.Page, turn: float, enlargement: float, limits: OcrLimits, deadline: float
    ) -> None:
        longest = max(page.rect.width, page.rect.height)
        zoom = min(limits.render_dpi / 72, limits.max_image_height / longest) * enlargement
        _remaining_seconds(deadline)
        self._raw = _picture(page, turn, zoom)
        self._deadline = deadline
        self._dpi = max(70, round(zoom * 72))
        self.scale = enlargement

    @cached_property
    def pixels(self) -> np.ndarray:
        pixels = clean(self._raw)
        del self._raw  # Several pages are held at once.
        return pixels

    def read(self, pixels: np.ndarray, characters: str = "") -> list[OcrWord]:
        """Recognise a picture made from this page's pixels."""
        tsv = _run_tesseract(
            as_pnm(pixels),
            _remaining_seconds(self._deadline),
            dpi=self._dpi,
            output="tsv",
            characters=characters,
        )
        return _words_from_tsv(tsv)


def _picture(page: fitz.Page, turn: float, zoom: float) -> np.ndarray:
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom).prerotate(turn), colorspace=fitz.csGRAY, alpha=False
    )
    # The pixmap frees its memory, so the pixels have to be copied out of it.
    return np.array(pixmap.samples_mv).reshape(pixmap.height, pixmap.stride)


def _recognise(render: _Render, simplified: bool) -> tuple[OcrWord, ...]:
    """Read the page, or nothing when asked to simplify a page that is simple already."""
    if not simplified:
        return tuple(_to_page(word, render.scale, ()) for word in render.read(render.pixels))
    strips = separate_uneven_cells(render.pixels)
    if len(strips) == 1:
        return ()
    words = render.read(np.vstack([strip.pixels for strip in strips]))
    return tuple(_to_page(word, render.scale, strips) for word in words)


def _to_page(word: OcrWord, scale: float, strips: Sequence[Strip]) -> OcrWord:
    """Undo moved strips and enlargement, so that every page uses one scale."""
    moved = start = 0
    for strip in strips:
        if (word.y0 + word.y1) / 2 < start + len(strip.pixels):
            moved = strip.top - start
            break
        start += len(strip.pixels)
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


def _tilt_degrees(pixels: np.ndarray) -> float:
    """Measure tilt from the picture, because words on a tilted page read as nonsense.

    Sliding narrow slices of the page up or down by the right slope packs the ink
    into the sharpest lines.
    """
    ink = on_white_paper(pixels) < INK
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

    widest = tan(radians(_MAX_TILT_DEGREES))
    best = max(np.linspace(-widest, widest, 97), key=sharpness)
    best = max(best + np.linspace(-0.005, 0.005, 21), key=sharpness)
    return degrees(atan(best)) if sharpness(best) > 1.02 * sharpness(0.0) else 0.0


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
