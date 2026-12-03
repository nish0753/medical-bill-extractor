"""Working models for page text (lld.md §3.2): words with positions, grouped into lines, per page.

Coordinates are normalised to the page: (0, 0) is the top-left corner and (1, 1) the bottom-right, so text from
the PDF layer and from OCR at any DPI can be compared directly. The page is the upright page, after rotation.
"""
from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .enums import TextSource

ROTATIONS = (0, 90, 180, 270)


class BBox(BaseModel):
    """A box on the page, normalised to 0–1."""

    model_config = ConfigDict(frozen=True)

    x0: float = Field(ge=0, le=1)
    y0: float = Field(ge=0, le=1)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> "BBox":
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError(f"bbox corners out of order: ({self.x0}, {self.y0}, {self.x1}, {self.y1})")
        return self

    @classmethod
    def union(cls, boxes: Sequence["BBox"]) -> "BBox":
        if not boxes:
            raise ValueError("union of no boxes")
        return cls(x0=min(b.x0 for b in boxes), y0=min(b.y0 for b in boxes),
                   x1=max(b.x1 for b in boxes), y1=max(b.y1 for b in boxes))

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def vertical_overlap(self, other: "BBox") -> float:
        """Shared height as a share of the shorter box (0 = none, 1 = the shorter one lies inside the other)."""
        shared = min(self.y1, other.y1) - max(self.y0, other.y0)
        shorter = min(self.height, other.height)
        if shared <= 0:
            return 0.0
        return 1.0 if shorter == 0 else min(1.0, shared / shorter)


class Word(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str = Field(min_length=1)
    bbox: BBox
    confidence: float = Field(default=1.0, ge=0, le=1)  # 1.0 for PDF text; the engine's score for OCR

    @field_validator("text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("word text is blank")
        return v


class TextLine(BaseModel):
    """Words on one visual line, left to right. `bbox` and `text` are derived from the words."""

    model_config = ConfigDict(frozen=True)

    words: tuple[Word, ...] = Field(min_length=1)
    bbox: BBox
    text: str

    @classmethod
    def from_words(cls, words: Sequence[Word]) -> "TextLine":
        ordered = tuple(sorted(words, key=lambda w: (w.bbox.x0, w.bbox.y0)))
        if not ordered:
            raise ValueError("a line needs at least one word")
        return cls(words=ordered, bbox=BBox.union([w.bbox for w in ordered]),
                   text=" ".join(w.text for w in ordered))

    @model_validator(mode="after")
    def _consistent(self) -> "TextLine":
        if self.text != " ".join(w.text for w in self.words):
            raise ValueError("line text must be its words joined by spaces; build lines with TextLine.from_words")
        return self


class PageText(BaseModel):
    """All text of one page, from one source."""

    model_config = ConfigDict(frozen=True)

    page_no: int = Field(ge=1)  # physical page in the file (invariant 5)
    page_hash: str = Field(pattern=r"^[0-9a-f]{64}$")  # sha256 of the rendered page
    source: TextSource
    rotation: int = 0  # degrees applied to make the page upright
    lines: tuple[TextLine, ...] = ()
    quality_score: float | None = Field(default=None, ge=0, le=1)  # text-layer check (P1); None for OCR

    @field_validator("rotation")
    @classmethod
    def _right_angle(cls, v: int) -> int:
        if v not in ROTATIONS:
            raise ValueError(f"rotation must be one of {ROTATIONS}, got {v}")
        return v

    @property
    def words(self) -> list[Word]:
        return [w for line in self.lines for w in line.words]

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)
