"""Stage 1, ingest (lld.md §7.1): file bytes -> upright-as-uploaded RGB page images with stable hashes.

- The type is detected from the first bytes (PDF, JPEG, PNG); anything else is refused.
- PDFs are rendered page by page with pdf2image (poppler) at `RENDER_DPI`, exactly as the OCR benchmark rendered
  them, so benchmark results carry over. Damaged streams that poppler can still render are accepted.
- Images get their EXIF orientation applied (phone photos), then become one page.
- Rotating sideways scans upright is a separate step (rotation.py, M1.5), because it needs OCR.

Pure CPU work with no network or storage access; the runner calls it in a worker thread.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from pdf2image import convert_from_bytes
from pdf2image.exceptions import (PDFInfoNotInstalledError, PDFPageCountError, PDFPopplerTimeoutError,
                                  PDFSyntaxError, PopplerNotInstalledError)
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.settings import Settings
from app.models.enums import FileKind

PDF_MAGIC = b"%PDF-"
PDF_MAGIC_WINDOW = 1024  # PDF readers accept the header anywhere in the first 1 KB
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class IngestError(ValueError):
    """The file can't be turned into pages. `code` is stable and safe to return to the client."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class RenderedPage:
    page_no: int  # physical page in the file, from 1 (invariant 5)
    image: Image.Image  # RGB
    page_hash: str  # sha256 of the pixels; see page_hash()

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size


@dataclass(frozen=True)
class IngestedDocument:
    kind: FileKind
    file_sha256: str
    source_bytes: bytes  # kept for the PDF text layer (page_text.py)
    pages: tuple[RenderedPage, ...]

    @property
    def page_count(self) -> int:
        return len(self.pages)


def detect_kind(data: bytes) -> FileKind | None:
    if data.startswith(JPEG_MAGIC):
        return FileKind.JPEG
    if data.startswith(PNG_MAGIC):
        return FileKind.PNG
    if PDF_MAGIC in data[:PDF_MAGIC_WINDOW]:
        return FileKind.PDF
    return None


def page_hash(image: Image.Image) -> str:
    """sha256 of the RGB pixels plus the size. Unlike hashing an encoded PNG, it doesn't depend on the encoder."""
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    h = hashlib.sha256(f"{rgb.width}x{rgb.height}:".encode())
    h.update(rgb.tobytes())
    return h.hexdigest()


def _render_pdf(data: bytes, dpi: int) -> list[Image.Image]:
    try:
        images = convert_from_bytes(data, dpi=dpi)
    except (PDFInfoNotInstalledError, PopplerNotInstalledError) as exc:  # a server problem, not the user's file
        raise RuntimeError("poppler is not installed (pdfinfo / pdftoppm)") from exc
    except (PDFPageCountError, PDFSyntaxError) as exc:
        raise IngestError("unreadable_file", "The PDF could not be read") from exc
    except PDFPopplerTimeoutError as exc:
        raise IngestError("unreadable_file", "The PDF took too long to render") from exc
    if not images:
        raise IngestError("unreadable_file", "The PDF has no pages")
    return images


def _open_image(data: bytes, kind: FileKind) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise IngestError("unreadable_file", "The image could not be read") from exc
    if (image.format or "").lower() != kind.value:
        raise IngestError("unreadable_file", f"The file starts like a {kind.value.upper()} but isn't one")
    return ImageOps.exif_transpose(image)  # first frame only; applies the phone's orientation tag


def _to_rgb(image: Image.Image) -> Image.Image:
    """RGB, with any transparency painted onto white (a plain convert turns transparent areas black)."""
    if image.mode == "RGB":
        return image
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(background, rgba).convert("RGB")
    return image.convert("RGB")


def ingest(data: bytes, settings: Settings) -> IngestedDocument:
    if not data:
        raise IngestError("empty_file", "The file is empty")
    kind = detect_kind(data)
    if kind is None:
        raise IngestError("unsupported_type", "Only PDF, JPEG and PNG files are accepted")

    raw = _render_pdf(data, settings.render_dpi) if kind is FileKind.PDF else [_open_image(data, kind)]
    pages = []
    for page_no, image in enumerate(raw, start=1):
        rgb = _to_rgb(image)
        pages.append(RenderedPage(page_no=page_no, image=rgb, page_hash=page_hash(rgb)))
    return IngestedDocument(kind=kind, file_sha256=hashlib.sha256(data).hexdigest(), source_bytes=data,
                            pages=tuple(pages))
