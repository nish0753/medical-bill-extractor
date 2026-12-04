"""Stage 2, part 2 (lld.md §7.2): RapidOCR on CPU for pages without a usable text layer.

Model: PP-OCRv5 mobile (owner's go-ahead 2026-12-04, measured 2026-12-03 with `eval/ocr_bench.py` on the 50 sample
pages): 99.3% of dev answer-key amounts found on the right page (98.0% test), ~4 s per page on the M2 CPU.
v5 server scored the same (99.1% / 99.7%) at 27-49 s per page; v6 tiny was faster but missed more (96.6%).

RapidOCR returns text boxes (usually one table cell or phrase each). Each box is split into words at spaces, with
the box's width shared out in proportion to character counts, then words are grouped into lines like the text
layer's. Positions are approximate within a box, which is enough for grounding (same page, nearest line).
"""
from __future__ import annotations

import logging
import threading
from functools import lru_cache

from app.models.enums import TextSource
from app.models.internal import BBox, PageText, Word
from app.pipeline.ingest import RenderedPage
from app.pipeline.lines import group_lines

logger = logging.getLogger(__name__)

_lock = threading.Lock()  # one engine per process; ONNX Runtime already uses every core for one page


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import LangDet, LangRec, ModelType, OCRVersion, RapidOCR

    return RapidOCR(params={
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE, "Det.lang_type": LangDet.CH,
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.CH,
        "Global.use_cls": True,
        "Global.max_side_len": 4000,  # the default 2000 would shrink 200-DPI pages; the benchmark used full size
        "Global.log_level": "warning",
    })


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def split_box(text: str, polygon, width: int, height: int, score: float) -> list[Word]:
    """One OCR box -> its words, each given a slice of the box's width by character position."""
    xs = [float(p[0]) for p in polygon]
    ys = [float(p[1]) for p in polygon]
    x0, x1 = _clamp(min(xs) / width), _clamp(max(xs) / width)
    y0, y1 = _clamp(min(ys) / height), _clamp(max(ys) / height)
    total = len(text)
    words, pos = [], 0
    for token in text.split(" "):
        start, pos = pos, pos + len(token) + 1
        if not token.strip():
            continue
        a = x0 + (x1 - x0) * start / total
        b = x0 + (x1 - x0) * (start + len(token)) / total
        words.append(Word(text=token.strip(), bbox=BBox(x0=a, y0=y0, x1=max(a, b), y1=y1),
                          confidence=_clamp(float(score))))
    return words


def ocr_page(page: RenderedPage) -> PageText:
    import numpy as np

    image = np.array(page.image.convert("RGB"))
    with _lock:
        result = _engine()(image)
    width, height = page.image.size
    words: list[Word] = []
    for polygon, text, score in zip(result.boxes if result.boxes is not None else (), result.txts or (),
                                    result.scores or ()):
        if text and text.strip():
            words.extend(split_box(text.strip(), polygon, width, height, score))
    return PageText(page_no=page.page_no, page_hash=page.page_hash, source=TextSource.OCR, lines=group_lines(words))
