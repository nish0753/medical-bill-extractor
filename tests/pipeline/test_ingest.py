import io
import json
from pathlib import Path

import pytest
from PIL import Image

from app.core.settings import load_settings
from app.models.enums import FileKind
from app.pipeline.ingest import IngestError, detect_kind, ingest, page_hash

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO.parent / "TRAINING_SAMPLES"
KEY_DIR = REPO.parent / "TRAINING_SAMPLES_extracted" / "v2"
BENCH_PAGES = REPO / "eval" / "outputs" / "ocr-bench" / "pages"


@pytest.fixture
def settings():
    return load_settings({"RENDER_DPI": "72"}, env_file=None)  # small renders keep the tests fast


def encode(image: Image.Image, fmt: str, **kw) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format=fmt, **kw)
    return buf.getvalue()


def pdf_bytes(pages: int) -> bytes:
    images = [Image.new("RGB", (200, 300), (255, 255, 255 - 40 * i)) for i in range(pages)]
    return encode(images[0], "PDF", save_all=True, append_images=images[1:])


class TestDetectKind:
    def test_magic_bytes(self):
        assert detect_kind(b"%PDF-1.7\n...") is FileKind.PDF
        assert detect_kind(b"\xff\xd8\xff\xe0rest") is FileKind.JPEG
        assert detect_kind(b"\x89PNG\r\n\x1a\nrest") is FileKind.PNG

    def test_pdf_header_after_leading_junk(self):
        assert detect_kind(b"\x00" * 100 + b"%PDF-1.4") is FileKind.PDF
        assert detect_kind(b"\x00" * 2000 + b"%PDF-1.4") is None

    @pytest.mark.parametrize("data", [b"GIF89a....", b"hello", b"<html>%PDF"[:4]])
    def test_other_types_refused(self, data):
        assert detect_kind(data) is None


class TestIngestErrors:
    def test_empty(self, settings):
        with pytest.raises(IngestError) as e:
            ingest(b"", settings)
        assert e.value.code == "empty_file"

    def test_unsupported(self, settings):
        with pytest.raises(IngestError) as e:
            ingest(encode(Image.new("RGB", (10, 10)), "GIF"), settings)
        assert e.value.code == "unsupported_type"

    def test_broken_pdf(self, settings):
        with pytest.raises(IngestError) as e:
            ingest(b"%PDF-1.4\nthis is not a pdf", settings)
        assert e.value.code == "unreadable_file"

    def test_truncated_png(self, settings):
        data = encode(Image.new("RGB", (50, 50)), "PNG")
        with pytest.raises(IngestError) as e:
            ingest(data[:40], settings)
        assert e.value.code == "unreadable_file"

    def test_declared_by_magic_but_wrong_format(self, settings):
        with pytest.raises(IngestError) as e:
            ingest(b"\xff\xd8\xff" + encode(Image.new("RGB", (5, 5)), "PNG"), settings)
        assert e.value.code == "unreadable_file"


class TestIngestPdf:
    def test_pages_numbered_and_hashed(self, settings):
        doc = ingest(pdf_bytes(3), settings)
        assert doc.kind is FileKind.PDF and doc.page_count == 3
        assert [p.page_no for p in doc.pages] == [1, 2, 3]
        assert all(p.image.mode == "RGB" for p in doc.pages)
        assert len({p.page_hash for p in doc.pages}) == 3  # different pages, different hashes
        assert len(doc.file_sha256) == 64

    def test_render_dpi_sets_size(self):
        data = pdf_bytes(1)  # 200 x 300 px at Pillow's 72 DPI = 200 x 300 pt
        small = ingest(data, load_settings({"RENDER_DPI": "72"}, env_file=None)).pages[0]
        large = ingest(data, load_settings({"RENDER_DPI": "144"}, env_file=None)).pages[0]
        assert small.size == (200, 300) and large.size == (400, 600)

    def test_same_file_same_hashes(self, settings):
        data = pdf_bytes(2)
        assert [p.page_hash for p in ingest(data, settings).pages] == [p.page_hash for p in ingest(data, settings).pages]

    def test_source_bytes_kept_for_text_layer(self, settings):
        data = pdf_bytes(1)
        assert ingest(data, settings).source_bytes == data


class TestIngestImage:
    def test_png_one_page(self, settings):
        doc = ingest(encode(Image.new("RGB", (120, 80), "white"), "PNG"), settings)
        assert doc.kind is FileKind.PNG and doc.page_count == 1 and doc.pages[0].size == (120, 80)

    def test_exif_orientation_applied(self, settings):
        image = Image.new("RGB", (120, 80), "white")
        exif = image.getexif()
        exif[0x0112] = 6  # "rotate 90° clockwise to display"
        doc = ingest(encode(image, "JPEG", exif=exif), settings)
        assert doc.kind is FileKind.JPEG and doc.pages[0].size == (80, 120)

    def test_transparency_becomes_white_not_black(self, settings):
        image = Image.new("RGBA", (10, 10), (0, 0, 0, 0))  # fully transparent black
        page = ingest(encode(image, "PNG"), settings).pages[0]
        assert page.image.mode == "RGB" and page.image.getpixel((5, 5)) == (255, 255, 255)

    def test_grayscale_becomes_rgb(self, settings):
        page = ingest(encode(Image.new("L", (10, 10), 128), "PNG"), settings).pages[0]
        assert page.image.mode == "RGB" and page.image.getpixel((0, 0)) == (128, 128, 128)


class TestPageHash:
    def test_depends_on_pixels_and_size_not_encoding(self):
        a = Image.new("RGB", (10, 10), "white")
        assert page_hash(a) == page_hash(Image.open(io.BytesIO(encode(a, "PNG", compress_level=9))))
        assert page_hash(a) != page_hash(Image.new("RGB", (10, 10), "black"))
        assert page_hash(Image.new("RGB", (10, 20), "white")) != page_hash(Image.new("RGB", (20, 10), "white"))


@pytest.mark.skipif(not SAMPLES.exists() or not KEY_DIR.exists(), reason="training samples not present")
def test_small_sample_matches_answer_key_and_benchmark_render():
    """Sample 7 (one page, damaged text layer) renders with the answer key's page count, pixel for pixel as the
    OCR benchmark rendered it, so benchmark OCR results apply to these pages."""
    doc = ingest((SAMPLES / "train_sample_7.pdf").read_bytes(), load_settings({}, env_file=None))
    assert doc.page_count == json.loads((KEY_DIR / "train_sample_7.json").read_text())["page_count"]
    bench = BENCH_PAGES / "train_sample_7_p01.png"
    if bench.exists():
        assert doc.pages[0].page_hash == page_hash(Image.open(bench))
