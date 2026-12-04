from app.models.internal import BBox, Word
from app.pipeline.lines import group_lines


def w(text, x0, y0, y1=None, x1=None):
    return Word(text=text, bbox=BBox(x0=x0, y0=y0, x1=x1 if x1 is not None else x0 + 0.05, y1=y1 if y1 is not None else y0 + 0.02))


def test_words_on_one_band_form_one_line_left_to_right():
    lines = group_lines([w("105.00", 0.8, 0.300), w("CANNULA", 0.1, 0.301), w("1", 0.5, 0.299)])
    assert [line.text for line in lines] == ["CANNULA 1 105.00"]


def test_lines_top_to_bottom():
    lines = group_lines([w("second", 0.1, 0.40), w("first", 0.1, 0.30), w("third", 0.1, 0.50)])
    assert [line.text for line in lines] == ["first", "second", "third"]


def test_small_overlap_starts_a_new_line():
    # 0.010 of shared height on 0.02-high words = 0.5 -> same line; 0.004 shared = 0.2 -> new line
    assert len(group_lines([w("a", 0.1, 0.300), w("b", 0.5, 0.310)])) == 1
    assert len(group_lines([w("a", 0.1, 0.300), w("b", 0.5, 0.316)])) == 2


def test_tall_word_does_not_merge_two_lines():
    tall = w("BIG", 0.05, 0.30, y1=0.36)  # spans both rows
    lines = group_lines([tall, w("row1", 0.3, 0.30), w("row2", 0.3, 0.34)])
    assert len(lines) == 2


def test_empty():
    assert group_lines([]) == ()
