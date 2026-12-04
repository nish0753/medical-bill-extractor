"""Stage 4 (lld.md §7.4, lean version §0.1): Gemini reads the pages in batches of `BATCH_SIZE`.

Code, not the model, decides each page's number (invariant 5): the prompt names each image's physical page, the
model answers per `image_no`, and code maps that back. Context (section, column headers, bill label, last serial)
is carried from one batch to the next, so batches run one after another.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.core.settings import Settings
from app.models.internal import PageText
from app.models.llm_io import PageExtraction, PageType, RowKind
from app.pipeline import llm_client
from app.pipeline.ingest import RenderedPage

PROMPT_VERSION = "extract_v1"
PROMPT = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
MAX_HINT_CHARS = 6000  # per page; long enough for a dense table page


@dataclass(frozen=True)
class ExtractedPage:
    page_no: int
    extraction: PageExtraction
    missing: bool = False  # the model returned nothing for this page


def _context(prev: list[ExtractedPage]) -> dict:
    ctx: dict = {}
    for page in prev:
        ex = page.extraction
        if ex.bill_label_hint:
            ctx["bill_label"] = ex.bill_label_hint
        if ex.column_headers:
            ctx["column_headers"] = ex.column_headers
        if ex.section_at_page_end:
            ctx["section"] = ex.section_at_page_end
        serials = [r.serial_no for r in ex.rows if r.serial_no and r.row_kind is RowKind.ITEM]
        if serials:
            ctx["last_serial_no"] = serials[-1]
    return ctx


def build_prompt(pages: list[RenderedPage], texts: list[PageText], context: dict) -> str:
    page_list = ", ".join(f"image {i} is page {p.page_no}" for i, p in enumerate(pages, start=1))
    hints = []
    for i, text in enumerate(texts, start=1):
        body = text.text[:MAX_HINT_CHARS]
        hints.append(f"=== OCR text of image {i} (page {text.page_no}, source {text.source.value}) ===\n{body}")
    return PROMPT.format(n_images=len(pages), page_list=page_list,
                         context=json.dumps(context, ensure_ascii=False) if context else "none (first page)",
                         page_texts="\n\n".join(hints))


def _assign(batch: list[RenderedPage], answer: list[PageExtraction]) -> list[ExtractedPage]:
    """Model answers -> physical pages, in page order. Matched by `image_no` when every answer names an image of the
    batch; then an image may have several entries (the model often returns one per bill when two bills share a
    page: sample 7), all kept in order. Otherwise answers are taken in order, one per page."""
    if answer and all(1 <= p.image_no <= len(batch) for p in answer) and \
            {p.image_no for p in answer} == set(range(1, len(batch) + 1)):
        return [ExtractedPage(page.page_no, ex) for i, page in enumerate(batch, start=1)
                for ex in answer if ex.image_no == i]
    out = [ExtractedPage(page.page_no, ex) for page, ex in zip(batch, answer)]
    for page in batch[len(answer):]:
        empty = PageExtraction(image_no=1, page_type=PageType.OTHER, starts_new_bill=False, is_handwritten=False,
                               rows=[])
        out.append(ExtractedPage(page.page_no, empty, missing=True))
    return out


async def extract_pages(pages: tuple[RenderedPage, ...], texts: list[PageText], settings: Settings
                        ) -> list[ExtractedPage]:
    out: list[ExtractedPage] = []
    k = settings.batch_size
    for start in range(0, len(pages), k):
        batch, batch_texts = list(pages[start:start + k]), texts[start:start + k]
        prompt = build_prompt(batch, batch_texts, _context(out))
        answer = await llm_client.extract_batch(settings, prompt, [p.image for p in batch],
                                                [p.page_hash for p in batch])
        out.extend(_assign(batch, answer.pages))
    return out
