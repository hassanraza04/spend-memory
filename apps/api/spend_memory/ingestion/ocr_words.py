"""Recognised words."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OcrWord:
    """One recognised word, positioned in rendered pixels."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    confidence: float
