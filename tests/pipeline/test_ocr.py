import pytest

from app.pipeline.ocr import split_box


def test_box_split_into_words_by_character_position():
    words = split_box("BED 2,650.00", [(100, 200), (220, 200), (220, 220), (100, 220)], 1000, 1000, 0.9)
    assert [w.text for w in words] == ["BED", "2,650.00"]
    assert words[0].bbox.x0 == pytest.approx(0.1) and words[1].bbox.x1 == pytest.approx(0.22)
    assert words[0].bbox.x1 <= words[1].bbox.x0
    assert all(w.bbox.y0 == pytest.approx(0.2) and w.confidence == pytest.approx(0.9) for w in words)


def test_box_outside_the_page_is_clamped():
    [w] = split_box("X", [(-5, -5), (2000, -5), (2000, 30), (-5, 30)], 1000, 1000, 1.2)
    assert (w.bbox.x0, w.bbox.x1, w.confidence) == (0.0, 1.0, 1.0)
