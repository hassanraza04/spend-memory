"""Clean a picture of a page, so that only dark print on white paper is left."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

INK = 160
_MAX_RULE_THICKNESS = 9
# Anything as light as this share of the paper around it is paper. Print is darker, and
# keeps its shade so that thin strokes do not fade.
_PAPER = 0.85
_PRINT = 0.75


def clean(pixels: np.ndarray) -> np.ndarray:
    if min(pixels.shape) < 64:
        return pixels  # Too small to hold a line of print.
    return _without_rules(_without_bands(on_white_paper(pixels)))


def as_pnm(pixels: np.ndarray) -> bytes:
    height, width = pixels.shape
    return b"P5 %d %d 255\n" % (width, height) + pixels.tobytes()


def on_white_paper(pixels: np.ndarray) -> np.ndarray:
    """Turn grey, speckled or shaded paper white."""
    size = 32
    height, width = (side // size * size for side in pixels.shape)
    if not height or not width:
        return pixels
    blocks = pixels[:height:2, :width:2].reshape(height // size, size // 2, width // size, size // 2)
    paper = np.median(blocks, axis=(1, 3)).astype(np.float32)
    # A dark heading keeps its fill, because its print is lighter than that.
    paper = np.maximum(paper, 0.6 * np.median(paper))
    paper = _stretch(paper, pixels.shape[0], size, axis=0)
    steep = (1 - _PRINT) / (_PAPER - _PRINT)
    white = np.empty_like(pixels)
    for part in _parts(pixels):
        shade = _stretch(paper[part], pixels.shape[1], size, axis=1)
        share = pixels[part] / np.maximum(shade, 1)
        share = np.where(share < _PRINT, share, _PRINT + (share - _PRINT) * steep)
        white[part] = 255 * np.minimum(share, 1)
    return white


def _parts(pixels: np.ndarray) -> list[slice]:
    """Rows to work on at a time, since the numbers behind a whole page fill the memory."""
    return [slice(top, top + 256) for top in range(0, len(pixels), 256)]


def _stretch(blocks: np.ndarray, length: int, size: int, axis: int) -> np.ndarray:
    """Spread one value for each block over its pixels, changing smoothly between them."""
    places = np.clip((np.arange(length) + 0.5) / size - 0.5, 0, blocks.shape[axis] - 1)
    before = places.astype(int)
    after = np.minimum(before + 1, blocks.shape[axis] - 1)
    share = (places - before).astype(np.float32)
    share = share[:, None] if axis == 0 else share
    return blocks.take(before, axis) * (1 - share) + blocks.take(after, axis) * share


def _without_bands(pixels: np.ndarray) -> np.ndarray:
    """Print light names on a dark band, as many headings have, as dark on light."""
    ink = pixels < INK
    bands = [
        (top, bottom)
        for top, bottom in runs(ink.mean(axis=1) >= 0.5, 2)
        if bottom - top > _MAX_RULE_THICKNESS
    ]
    if not bands:
        return pixels
    pixels = pixels.copy()
    for top, bottom in bands:
        inked = np.flatnonzero(ink[top:bottom].mean(axis=0) >= 0.5)
        if len(inked):
            band = pixels[top:bottom, inked[0] : inked[-1] + 1]
            fill = int(np.median(band))
            band[:] = 255 - np.clip((band.astype(int) - fill) * 255 // (256 - fill), 0, 255)
    return pixels


def _without_rules(pixels: np.ndarray) -> np.ndarray:
    """Whiten rules, which OCR otherwise reads together with the print beside them."""
    ink = pixels < INK
    shortest = max(pixels.shape) // 30
    erased = _ruled(ink, shortest) | _ruled(ink.T, shortest).T
    return np.where(erased, np.uint8(255), pixels) if erased.any() else pixels


def _ruled(ink: np.ndarray, shortest: int) -> np.ndarray:
    """Mark horizontal rules, with the paler edge around them."""
    erased = np.zeros_like(ink)
    # A rule is dark in two places half its length apart, which rules out most rows.
    sampled = ink[:, :: shortest // 2]
    likely = (sampled[:, 1:] & sampled[:, :-1]).any(axis=1)
    if not likely.any():
        return erased
    margin = _MAX_RULE_THICKNESS + 3
    near = np.convolve(likely, np.ones(2 * margin + 1), mode="same") > 0
    rows = ink[near]
    thin = ~_in_runs(rows.T, _MAX_RULE_THICKNESS + 1).T
    rules = _in_runs(rows, shortest) & thin
    edges = rules.copy()
    for shift in (1, 2):
        edges[shift:] |= rules[:-shift]
        edges[:-shift] |= rules[shift:]
    # Print that touches a rule is taller than the rule is thick.
    erased[near] = edges & thin
    return erased


def _in_runs(ink: np.ndarray, shortest: int) -> np.ndarray:
    """Mark the pixels in horizontal dark runs of at least this length."""
    return np.vstack([_run_lengths(ink[part]) >= shortest for part in _parts(ink)])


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
    return np.cumsum(lengths[:-1], dtype=np.int32).reshape(height, width + 1)[:, :width]


@dataclass(frozen=True)
class Strip:
    """Rows of pixels, and where their first row sat on the page."""

    pixels: np.ndarray
    top: int


def separate_uneven_cells(pixels: np.ndarray) -> list[Strip]:
    """Move wrapped cells below the single-line cells printed beside them.

    When a date sits halfway between two lines of description, OCR reads all three
    as one garbled line. Giving the wrapped cells their own strip avoids that.
    """
    ink = pixels < INK
    blocks = [
        (top, bottom) for top, bottom in runs(ink.sum(axis=1) >= 3, 2) if bottom - top >= 6
    ]
    if not blocks:
        return [Strip(pixels, 0)]
    line = float(np.percentile([bottom - top for top, bottom in blocks], 25))
    strips: list[Strip] = []
    done = 0
    for top, bottom in blocks:
        if not 1.5 * line < bottom - top < 8 * line:
            continue
        wrapped = []
        single_lines = 0
        for left, right in runs(ink[top:bottom].any(axis=0), round(0.9 * line)):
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
            Strip(pixels[done:top], done),
            Strip(np.vstack([beside, space]), top),
            Strip(np.vstack([below, space]), top),
        ]
        done = bottom
    return [*strips, Strip(pixels[done:], done)]


def runs(marked: np.ndarray, largest_gap: int) -> list[tuple[int, int]]:
    """Start and end of each marked stretch, joining those a small gap apart."""
    places = np.flatnonzero(marked)
    if not len(places):
        return []
    breaks = np.flatnonzero(np.diff(places) > largest_gap)
    starts = [places[0], *places[breaks + 1]]
    ends = [*places[breaks], places[-1]]
    return [(int(start), int(end) + 1) for start, end in zip(starts, ends, strict=True)]
