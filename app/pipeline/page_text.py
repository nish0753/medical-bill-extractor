"""Stage 2, part 1 (lld.md §7.2): read words with positions from a PDF's own text layer, and check its quality.

A text layer is exact and free when it is real (digital bills, samples 9 and 10). Some PDFs carry a bad OCR layer
made by the scanner (sample 7), which must not be trusted; scanned pages usually have none at all. Pages whose
layer fails the check (P1) are OCR'd instead (ocr.py, M1.4).

Quality check, measured on the samples on 2026-12-03 (the lld's original "number-like tokens parse as numbers"
measure was dropped: real layers glue codes to names, e.g. "Equipment(999311)"):
- quality = the share of words made only of normal characters (letters and digits in any script, plus the
  punctuation printed bills use). Real layers score >= 0.99; sample 7 scores 0.88 (~ · • ¥ _ " \\ ? ...).
- the same share over words containing a digit, since amounts are what grounding needs.
The page's score is the lower of the two; it passes at `TEXT_LAYER_MIN_QUALITY` with at least
`TEXT_LAYER_MIN_WORDS` words.
"""
from __future__ import annotations

import io
import logging
import unicodedata
from dataclasses import dataclass

import pdfplumber
import pypdfium2 as pdfium

from app.core.settings import Settings
from app.models.enums import FileKind, TextSource
from app.models.internal import BBox, PageText, Word
from app.pipeline.ingest import IngestedDocument, RenderedPage
from app.pipeline.lines import group_lines

logger = logging.getLogger(__name__)

NORMAL_PUNCTUATION = frozenset(".,:;/-()%&#*+=@₹|[]'’")
INK_MAX_LUMINANCE = 160  # a word is visible if its box on the rendered page has a pixel at least this dark


@dataclass(frozen=True)
class TextLayerResult:
    """One page's text-layer outcome. `page_text` is set only when the layer passed the check."""

    page_no: int
    page_text: PageText | None
    reason: str  # ok | not_pdf | unreadable_layer | rotated_page | too_few_words | low_quality
    words: int = 0  # visible words
    hidden_words: int = 0  # words in the layer with no ink on the rendered page (dropped)
    quality: float | None = None

    @property
    def usable(self) -> bool:
        return self.page_text is not None


def _normal_char(ch: str) -> bool:
    # Combining marks count as letters: Devanagari vowel signs (e.g. "ा") are not isalnum() but are normal text.
    return ch.isalnum() or ch in NORMAL_PUNCTUATION or unicodedata.category(ch).startswith("M")


def is_normal(token: str) -> bool:
    return all(map(_normal_char, token))


def layer_quality(tokens: list[str]) -> float:
    """The lower of: normal-character share over all words, and over words containing a digit (1.0 if none)."""
    if not tokens:
        return 0.0
    overall = sum(map(is_normal, tokens)) / len(tokens)
    digits = [t for t in tokens if any(ch.isdigit() for ch in t)]
    numeric = sum(map(is_normal, digits)) / len(digits) if digits else 1.0
    return min(overall, numeric)


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def _words(page) -> list[Word]:
    """pdfplumber words -> Words with boxes normalised to the page (top-left origin, 0-1)."""
    x_origin, y_origin, x_end, y_end = page.bbox
    width, height = x_end - x_origin, y_end - y_origin
    out = []
    for w in page.extract_words():
        text = w["text"].strip()
        if not text:
            continue
        x0, x1 = sorted((_clamp((w["x0"] - x_origin) / width), _clamp((w["x1"] - x_origin) / width)))
        y0, y1 = sorted((_clamp((w["top"] - y_origin) / height), _clamp((w["bottom"] - y_origin) / height)))
        out.append(Word(text=text, bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1), confidence=1.0))
    return out


def visible_words(words: list[Word], rendered: RenderedPage) -> list[Word]:
    """Only words with ink under their box on the rendered page.

    A PDF can carry text that is never drawn: clipped, covered by a white box, or in invisible render mode.
    Sample 9 has a whole column of it, in the same font and colour as the visible text, so the layer's own
    attributes can't tell. Hidden text must not ground values, so the rendered image decides. A word counts as
    visible if any part of its box has ink (a partly drawn word keeps all its text).
    """
    gray = rendered.image.convert("L")
    width, height = gray.size
    keep = []
    for word in words:
        b = word.bbox
        box = (int(b.x0 * width), int(b.y0 * height), max(int(b.x0 * width) + 1, int(round(b.x1 * width))),
               max(int(b.y0 * height) + 1, int(round(b.y1 * height))))
        darkest, _ = gray.crop(box).getextrema()
        if darkest <= INK_MAX_LUMINANCE:
            keep.append(word)
    return keep


def _char_counts(data: bytes) -> list[int] | None:
    """Characters per page from pdfium (fast C). pdfplumber parses every image on a page, which took 10 s on
    sample 12's six scanned pages; pages with fewer characters than the word minimum skip it entirely."""
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        return None
    try:
        counts = []
        for i in range(len(pdf)):
            page = pdf[i]
            textpage = page.get_textpage()
            counts.append(textpage.count_chars())
            textpage.close()
            page.close()
        return counts
    finally:
        pdf.close()


def read_text_layer(doc: IngestedDocument, settings: Settings) -> list[TextLayerResult]:
    """One result per page of `doc`, in page order."""
    if doc.kind is not FileKind.PDF:
        return [TextLayerResult(p.page_no, None, "not_pdf") for p in doc.pages]
    unreadable = [TextLayerResult(p.page_no, None, "unreadable_layer") for p in doc.pages]
    counts = _char_counts(doc.source_bytes)
    if counts is None or len(counts) != doc.page_count:
        logger.warning("PDF text layer unreadable or page count differs from the render; all pages go to OCR")
        return unreadable
    if all(c < settings.text_layer_min_words for c in counts):  # a scan: nothing worth parsing
        return [TextLayerResult(p.page_no, None, "too_few_words", words=0) for p in doc.pages]

    try:
        pdf = pdfplumber.open(io.BytesIO(doc.source_bytes))
    except Exception:  # pdfminer raises many types on damaged files; poppler could still render them
        logger.warning("PDF text layer unreadable; all pages go to OCR", exc_info=True)
        return unreadable

    results = []
    with pdf:
        if len(pdf.pages) != doc.page_count:
            logger.warning("Text layer has %d pages, render has %d; all pages go to OCR", len(pdf.pages), doc.page_count)
            return unreadable
        for rendered, page, chars in zip(doc.pages, pdf.pages, counts):
            if chars < settings.text_layer_min_words:
                results.append(TextLayerResult(rendered.page_no, None, "too_few_words", words=0))
            else:
                results.append(_check_page(rendered, page, settings))
    return results


def _check_page(rendered: RenderedPage, page, settings: Settings) -> TextLayerResult:
    page_no = rendered.page_no
    if (page.rotation or 0) % 360:
        # Coordinates of /Rotate pages would need turning to match the rendered image; OCR is the safe path.
        return TextLayerResult(page_no, None, "rotated_page")
    try:
        all_words = _words(page)
    except Exception:
        logger.warning("Text layer of page %d unreadable; it goes to OCR", page_no, exc_info=True)
        return TextLayerResult(page_no, None, "unreadable_layer")
    words = visible_words(all_words, rendered)
    hidden = len(all_words) - len(words)
    if len(words) < settings.text_layer_min_words:
        return TextLayerResult(page_no, None, "too_few_words", words=len(words), hidden_words=hidden)
    quality = round(layer_quality([w.text for w in words]), 4)
    if quality < settings.text_layer_min_quality:
        return TextLayerResult(page_no, None, "low_quality", words=len(words), hidden_words=hidden, quality=quality)
    page_text = PageText(page_no=page_no, page_hash=rendered.page_hash, source=TextSource.PDF_TEXT,
                         lines=group_lines(words), quality_score=quality)
    return TextLayerResult(page_no, page_text, "ok", words=len(words), hidden_words=hidden, quality=quality)
