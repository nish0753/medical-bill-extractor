import io
import sys
from pathlib import Path

import pytest
from PIL import Image

from app.core.settings import load_settings
from app.models.enums import TextSource
from app.pipeline.ingest import ingest
from app.pipeline.page_text import is_normal, layer_quality, read_text_layer

from .pdf_factory import WIDTH, Text, make_pdf, table_rows

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO.parent / "TRAINING_SAMPLES"
KEY_DIR = REPO.parent / "TRAINING_SAMPLES_extracted" / "v2"


@pytest.fixture
def settings():
    return load_settings({"RENDER_DPI": "100"}, env_file=None)


def run(pdf: bytes, settings):
    return read_text_layer(ingest(pdf, settings), settings)


class TestQualityMeasure:
    @pytest.mark.parametrize("token", ["CONSULTATION", "1,000.00", "₹1,18,000.00", "Equipment(999311)", "19-Nov-2025",
                                       "13:54:38", "Dr.", "दवा", "50%", "[ICU]", "INT2043376"])
    def test_normal_tokens(self, token):
        assert is_normal(token)

    @pytest.mark.parametrize("token", ["?~H.0-202.", "CASH-·-·", "___", "aa\\b", "¥5", '"x', "•"])
    def test_garbage_tokens(self, token):
        assert not is_normal(token)

    def test_quality_is_lower_of_overall_and_digit_words(self):
        assert layer_quality(["BED", "CHARGES", "500.00"]) == 1.0
        assert layer_quality(["a", "b", "c", "~"]) == 0.75
        # 9 clean words, but 1 of the 2 words with digits is garbage -> 0.5
        assert layer_quality(["w"] * 8 + ["100.00", "1~0"]) == 0.5
        assert layer_quality([]) == 0.0


class TestReadTextLayer:
    def test_real_layer_is_used_with_positions_and_lines(self, settings):
        [res] = run(make_pdf([table_rows(8)]), settings)
        assert res.reason == "ok" and res.usable and res.words == 32 and res.hidden_words == 0
        page = res.page_text
        assert page.source is TextSource.PDF_TEXT and page.quality_score == 1.0 and page.rotation == 0
        assert [line.text for line in page.lines][:2] == ["ITEM0 1.00 100.00 100.00", "ITEM1 1.00 101.00 101.00"]
        first = page.lines[0].words[0].bbox
        assert first.x0 == pytest.approx(72 / WIDTH, abs=0.005)  # positions normalised to the page
        assert first.y0 == pytest.approx(100 / 792, abs=0.01)

    def test_page_hash_matches_render(self, settings):
        doc = ingest(make_pdf([table_rows(8)]), settings)
        assert read_text_layer(doc, settings)[0].page_text.page_hash == doc.pages[0].page_hash

    def test_hidden_text_is_dropped(self, settings):
        texts = table_rows(8) + [Text(200, 100 + 20 * i, f"999{i}.99", hidden=True) for i in range(8)]
        [res] = run(make_pdf([texts]), settings)
        assert res.usable and res.hidden_words == 8 and res.words == 32
        assert "999" not in res.page_text.text  # an invisible number can never ground a value

    def test_garbage_layer_rejected(self, settings):
        texts = table_rows(6) + [Text(72, 300 + 15 * i, "~~?_" + str(i)) for i in range(10)]
        [res] = run(make_pdf([texts]), settings)
        assert res.reason == "low_quality" and not res.usable and res.quality < 0.95

    def test_too_few_words(self, settings):
        [res] = run(make_pdf([[Text(72, 100, "1")]]), settings)
        assert res.reason == "too_few_words" and not res.usable

    def test_scan_without_text(self, settings):
        image_pdf = io.BytesIO()
        Image.new("RGB", (200, 300), "white").save(image_pdf, format="PDF")
        assert [r.reason for r in run(image_pdf.getvalue(), settings)] == ["too_few_words"]

    def test_rotated_page_goes_to_ocr(self, settings):
        [res] = run(make_pdf([table_rows(8)], rotate=90), settings)
        assert res.reason == "rotated_page" and not res.usable

    def test_each_page_judged_on_its_own(self, settings):
        results = run(make_pdf([table_rows(8), [Text(72, 100, "x")], table_rows(8, first="DRUG")]), settings)
        assert [r.reason for r in results] == ["ok", "too_few_words", "ok"]
        assert [r.page_no for r in results] == [1, 2, 3]

    def test_thresholds_come_from_settings(self):
        strict = load_settings({"RENDER_DPI": "100", "TEXT_LAYER_MIN_WORDS": "100"}, env_file=None)
        assert run(make_pdf([table_rows(8)]), strict)[0].reason == "too_few_words"

    def test_images_are_not_pdfs(self, settings):
        png = io.BytesIO()
        Image.new("RGB", (50, 50), "white").save(png, format="PNG")
        assert [r.reason for r in run(png.getvalue(), settings)] == ["not_pdf"]


@pytest.mark.skipif(not SAMPLES.exists() or not KEY_DIR.exists(), reason="training samples not present")
@pytest.mark.parametrize("n,expected", [(7, "low_quality"), (9, "ok"), (10, "ok"), (11, "too_few_words")])
def test_samples(n, expected):
    """Sample 7's garbage layer is rejected; samples 9 and 10 are used and hold every answer-key amount on the
    right page; sample 11's single stray character is ignored."""
    sys.path.insert(0, str(REPO))
    from eval.ocr_bench import key_values, numbers_in

    settings = load_settings({}, env_file=None)
    results = read_text_layer(ingest((SAMPLES / f"train_sample_{n}.pdf").read_bytes(), settings), settings)
    assert {r.reason for r in results} == {expected}
    if expected == "ok":
        nums = {r.page_no: numbers_in(r.page_text.text) for r in results}
        amounts = [(p, v) for p, f, v in key_values(n) if f == "item_amount"]
        assert all(v in nums[p] for p, v in amounts)
