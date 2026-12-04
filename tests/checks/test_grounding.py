from decimal import Decimal as D

from app.checks.grounding import GROUNDED, UNGROUNDED, WEAK, ground, near, page_tokens
from app.models.enums import TextSource
from app.models.internal import BBox, PageText, TextLine, Word


def page(*rows):
    lines = []
    for i, row in enumerate(rows):
        y = 0.1 + 0.05 * i
        words = [Word(text=t, bbox=BBox(x0=0.1 + 0.15 * j, y0=y, x1=0.2 + 0.15 * j, y1=y + 0.02))
                 for j, t in enumerate(row.split())]
        lines.append(TextLine.from_words(words))
    return PageText(page_no=1, page_hash="0" * 64, source=TextSource.OCR, lines=tuple(lines))


def test_exact_near_and_missing():
    p = page("CONSULTATION 1 2,650.00", "SYRINGE 1 17.00")
    toks = page_tokens(p)
    assert ground(D("2650"), toks, p).status == GROUNDED
    assert ground(D("-17.00"), toks, p).status == GROUNDED  # sign is a printed form
    assert ground(D("11.00"), toks, p).status == WEAK  # 1 <-> 7
    assert ground(D("999.00"), toks, p).status == UNGROUNDED
    assert ground(None, toks, p) is None


def test_source_box_follows_the_row_name():
    p = page("CONSULTATION 1.00 500.00", "SYRINGE 1.00 17.00")
    g = ground(D("1.00"), page_tokens(p), p, "Syringe")
    assert g.bbox.y0 == p.lines[1].bbox.y0


def test_split_number_is_joined():
    p = page("BED ₹ 2,650.00")
    assert ground(D("2650"), page_tokens(p), p).status == GROUNDED


def test_near():
    assert near(D("170.00"), D("110.00")) and not near(D("120.00"), D("110.00")) and not near(D("1"), D("10"))
