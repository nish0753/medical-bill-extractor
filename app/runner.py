"""Runs the lean pipeline for one document (lld.md §0.1): ingest -> page text -> extract -> checks -> contract.

Synchronous per request in the lean version: the API calls `run_document` inside the request.
"""
from __future__ import annotations

import asyncio
import logging
import time

from app import tracing
from app.core.settings import Settings, get_settings
from app.models.internal import PageText
from app.pipeline import ocr
from app.pipeline.assemble import build_document
from app.pipeline.extract import extract_pages
from app.pipeline.ingest import IngestedDocument, ingest
from app.pipeline.page_text import read_text_layer
from app.storage import cache

logger = logging.getLogger(__name__)


def page_texts(doc: IngestedDocument, settings: Settings) -> list[PageText]:
    """Text layer where it passes the check (P1); otherwise OCR, cached by page hash."""
    out = []
    for page, layer in zip(doc.pages, read_text_layer(doc, settings)):
        if layer.usable:
            out.append(layer.page_text)
            continue
        text = cache.get_page_text(settings, page.page_hash, page.page_no)
        if text is None:
            start = time.monotonic()
            text = ocr.ocr_page(page)
            cache.put_page_text(settings, text)
            logger.info("OCR page %d (%s): %d lines in %.1f s", page.page_no, layer.reason, len(text.lines),
                        time.monotonic() - start)
        out.append(text)
    return out


async def run_document(data: bytes, source_file: str, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    settings.require_google_api_key()
    with tracing.span("run_document", inputs={"source_file": source_file}) as sp:
        # Rendering and OCR are CPU work: off the event loop, so the server stays responsive meanwhile.
        doc = await asyncio.to_thread(ingest, data, settings)
        texts = await asyncio.to_thread(page_texts, doc, settings)
        pages = await extract_pages(doc.pages, texts, settings)
        document_id = doc.file_sha256[:16]
        result = build_document(document_id, source_file, pages, texts, settings.money_tol)
        sp.set(pages=doc.page_count, status=result["status"],
               lines=sum(len(b["lines"]) for b in result["bills"]))
    return result
