import pytest
from pydantic import ValidationError

from app.models.enums import TextSource
from app.models.internal import BBox, PageText, TextLine, Word

HASH = "a" * 64


def word(text, x0, y0=0.10, x1=None, y1=0.12, conf=1.0):
    return Word(text=text, bbox=BBox(x0=x0, y0=y0, x1=x1 if x1 is not None else x0 + 0.05, y1=y1), confidence=conf)


class TestBBox:
    def test_rejects_out_of_range_and_reversed(self):
        with pytest.raises(ValidationError):
            BBox(x0=0, y0=0, x1=1.2, y1=0.5)
        with pytest.raises(ValidationError):
            BBox(x0=0.5, y0=0, x1=0.4, y1=0.5)

    def test_union(self):
        u = BBox.union([BBox(x0=0.1, y0=0.2, x1=0.3, y1=0.25), BBox(x0=0.5, y0=0.18, x1=0.6, y1=0.24)])
        assert (u.x0, u.y0, u.x1, u.y1) == (0.1, 0.18, 0.6, 0.25)

    def test_union_of_nothing_fails(self):
        with pytest.raises(ValueError):
            BBox.union([])

    def test_vertical_overlap(self):
        a = BBox(x0=0, y0=0.10, x1=0.1, y1=0.12)
        assert a.vertical_overlap(BBox(x0=0.5, y0=0.11, x1=0.6, y1=0.13)) == pytest.approx(0.5)
        assert a.vertical_overlap(BBox(x0=0.5, y0=0.20, x1=0.6, y1=0.22)) == 0.0
        assert a.vertical_overlap(BBox(x0=0.5, y0=0.05, x1=0.6, y1=0.30)) == 1.0


class TestWord:
    def test_blank_text_rejected(self):
        with pytest.raises(ValidationError):
            word("  ", 0.1)

    def test_confidence_range(self):
        with pytest.raises(ValidationError):
            word("x", 0.1, conf=1.5)


class TestTextLine:
    def test_from_words_sorts_left_to_right_and_derives_text_and_box(self):
        line = TextLine.from_words([word("105.00", 0.80), word("CANNULA", 0.10), word("22", 0.30)])
        assert line.text == "CANNULA 22 105.00"
        assert line.bbox.x0 == 0.10 and line.bbox.x1 == pytest.approx(0.85)

    def test_inconsistent_text_rejected(self):
        w = word("A", 0.1)
        with pytest.raises(ValidationError):
            TextLine(words=(w,), bbox=w.bbox, text="B")

    def test_empty_rejected(self):
        with pytest.raises(ValueError):
            TextLine.from_words([])


class TestPageText:
    def make(self, **kw):
        lines = (TextLine.from_words([word("Item", 0.1), word("Amount", 0.7)]),
                 TextLine.from_words([word("Bed", 0.1, 0.2, None, 0.22), word("500.00", 0.7, 0.2, None, 0.22)]))
        return PageText(**{"page_no": 1, "page_hash": HASH, "source": TextSource.OCR, "lines": lines, **kw})

    def test_text_and_words(self):
        page = self.make()
        assert page.text == "Item Amount\nBed 500.00"
        assert [w.text for w in page.words] == ["Item", "Amount", "Bed", "500.00"]

    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_right_angles_accepted(self, rotation):
        assert self.make(rotation=rotation).rotation == rotation

    @pytest.mark.parametrize("field,value", [("rotation", 45), ("page_no", 0), ("page_hash", "xyz"),
                                             ("quality_score", 1.5)])
    def test_invalid_fields_rejected(self, field, value):
        with pytest.raises(ValidationError):
            self.make(**{field: value})

    def test_round_trips_through_json(self):
        page = self.make(source=TextSource.PDF_TEXT, quality_score=0.93)
        assert PageText.model_validate_json(page.model_dump_json()) == page
        assert '"source":"pdf_text"' in page.model_dump_json()
