from decimal import Decimal as D

from app.checks.grounding import GROUNDED, UNGROUNDED, WEAK, confirm_by_total, ground, near, page_tokens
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


def test_rupees_and_paise_glued_by_ocr():
    p = page("Paracetamol 1100", "Exp 128228.")  # Rs 110 | Ps 0, and Exp 1/28 | Rs 228 (sample 11)
    toks = page_tokens(p)
    assert ground(D("110"), toks, p).status == WEAK
    assert ground(D("228"), toks, p).status == WEAK
    assert ground(D("11"), toks, p).status == UNGROUNDED  # too short to match inside another number
    assert ground(D("282"), toks, p).status == UNGROUNDED


def _line(i, flags, amount_status=UNGROUNDED, **grounds):
    return {"line_id": f"l{i}", "flags": list(flags), "grounding": {"item_amount": amount_status, **grounds}}


def test_confirm_by_total_only_one_summed_amount():
    lines = [_line(1, [], GROUNDED), _line(2, ["ungrounded_value"])]
    confirm_by_total(lines, True, True, {"l1", "l2"})
    assert lines[1]["flags"] == ["confirmed_by_total"]

    for reconciled, found, summed in ((False, True, {"l2"}), (True, False, {"l2"}), (True, True, {"l1"})):
        lines = [_line(2, ["ungrounded_value"])]
        confirm_by_total(lines, reconciled, found, summed)
        assert lines[0]["flags"] == ["ungrounded_value"]

    two = [_line(1, ["ungrounded_value"]), _line(2, ["ungrounded_value"])]
    confirm_by_total(two, True, True, {"l1", "l2"})
    assert all(ln["flags"] == ["ungrounded_value"] for ln in two)

    rate_missing = [_line(1, ["ungrounded_value"], item_rate=UNGROUNDED)]
    confirm_by_total(rate_missing, True, True, {"l1"})
    assert rate_missing[0]["flags"] == ["ungrounded_value"]
