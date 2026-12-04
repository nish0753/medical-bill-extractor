"""Enumerations shared by the new pipeline (lld.md §3.1). Only the ones in use so far; the rest are added with
the stage that needs them."""
from __future__ import annotations

from enum import Enum


class FileKind(str, Enum):
    """Accepted upload types, detected from the file's first bytes, never from its declared type."""

    PDF = "pdf"
    JPEG = "jpeg"
    PNG = "png"


class TextSource(str, Enum):
    """Where a page's words came from."""

    PDF_TEXT = "pdf_text"
    OCR = "ocr"
