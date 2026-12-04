from decimal import Decimal as D

from app.models.enums import TextSource
from app.models.internal import BBox, PageText, TextLine, Word
from app.models.llm_io import Cell, PageExtraction, PageType, Row, RowKind
from app.pipeline.assemble import build_document
from app.pipeline.extract import ExtractedPage, _assign


def text(page_no, *rows):
    lines = []
    for i, row in enumerate(rows):
        y = 0.1 + 0.05 * i
        lines.append(TextLine.from_words([Word(text=t, bbox=BBox(x0=0.1 + 0.1 * j, y0=y, x1=0.18 + 0.1 * j, y1=y + 0.02))
                                          for j, t in enumerate(row.split())]))
    return PageText(page_no=page_no, page_hash=f"{page_no:064x}", source=TextSource.OCR, lines=tuple(lines))


def item(name, qty, rate, amount, indent=0, section=None):
    return Row(row_kind=RowKind.ITEM, item_name=name, section=section, indent_level=indent,
               numbers=[Cell(header="Qty", text=qty), Cell(header="Rate", text=rate), Cell(header="Amount", text=amount)])


def total(kind, label, value):
    return Row(row_kind=kind, item_name=label, numbers=[Cell(header="Amount", text=value)])


def page(n, rows, new=False):
    return ExtractedPage(n, PageExtraction(image_no=1, page_type=PageType.DETAIL, starts_new_bill=new,
                                           is_handwritten=False, rows=rows))


def test_two_bills_on_one_page_reconcile_separately():
    rows = [item("CONSULTATION", "1", "500.00", "500.00"), item("BED", "2", "1,000.00", "2,000.00"),
            total(RowKind.GRAND_TOTAL, "Net Payable", "2,500.00"),
            item("PARACETAMOL", "10", "2.00", "20.00"), total(RowKind.GRAND_TOTAL, "Total", "20.00")]
    t = text(1, "CONSULTATION 1 500.00 500.00", "BED 2 1,000.00 2,000.00", "Net Payable 2,500.00",
             "PARACETAMOL 10 2.00 20.00", "Total 20.00")
    doc = build_document("d", "f.pdf", [page(1, rows, new=True)], [t], D("0.01"))
    assert [len(b["lines"]) for b in doc["bills"]] == [2, 1]
    assert [b["reconciliation"]["status"] for b in doc["bills"]] == ["passed", "passed"]
    assert doc["status"] == "passed" and doc["bills"][0]["lines"][1]["item_amount"] == 2000.0


def test_flags_and_breakdown():
    rows = [item("PACKAGE", "1", "900.00", "900.00"), item("ROOM", "1", "400.00", "400.00", indent=1),
            item("GHOST", "1", "77.00", "99.00"), total(RowKind.GRAND_TOTAL, "Total", "999.00")]
    t = text(1, "PACKAGE 1 900.00 900.00", "ROOM 1 400.00 400.00", "Total 999.00")
    doc = build_document("d", "f.pdf", [page(1, rows, new=True)], [t], D("0.01"))
    lines = doc["bills"][0]["lines"]
    assert lines[1]["role"] == "breakdown" and lines[1]["covered_by"] == [lines[0]["line_id"]]
    assert "ungrounded_value" in lines[2]["flags"] and "row_math_mismatch" in lines[2]["flags"]
    assert doc["bills"][0]["reconciliation"]["status"] == "passed"  # 900 + 99: the breakdown is not added
    assert doc["status"] == "flagged"


def test_partial_bill_and_sections():
    rows = [item("A", "1", "10.00", "10.00", section="LAB"), item("B", "1", "5.00", "5.00", section="LAB"),
            total(RowKind.SECTION_SUBTOTAL, "Lab Total", "15.00"), item("C", "1", "7.00", "7.00", section="X")]
    t = text(1, "A 1 10.00 10.00", "B 1 5.00 5.00", "Lab Total 15.00", "C 1 7.00 7.00")
    bill = build_document("d", "f.pdf", [page(1, rows)], [t], D("0.01"))["bills"][0]
    assert bill["is_partial"] and bill["reconciliation"]["status"] == "not_checkable"
    assert bill["sections"] == [{"name": "LAB", "printed_subtotal": 15.0, "extracted_sum": 15.0, "status": "passed"}]


def test_page_numbers_come_from_code():
    class P:  # stand-in for RenderedPage
        def __init__(self, n):
            self.page_no = n
    a = PageExtraction(image_no=2, page_type=PageType.DETAIL, starts_new_bill=False, is_handwritten=False, rows=[])
    b = a.model_copy(update={"image_no": 1})
    assert [p.page_no for p in _assign([P(7), P(8)], [a, b])] == [7, 8]
    assert [p.extraction.image_no for p in _assign([P(7), P(8)], [a, b])] == [1, 2]
    out = _assign([P(7), P(8)], [a])  # one page missing from the answer
    assert [p.page_no for p in out] == [7, 8] and out[1].missing


def test_batch_start_is_not_a_new_bill_unless_the_bill_closed():
    p1 = page(1, [item("A", "1", "10.00", "10.00")], new=True)
    p2 = page(2, [item("B", "1", "5.00", "5.00")], new=True)  # first page of the next batch
    t = [text(1, "A 1 10.00 10.00"), text(2, "B 1 5.00 5.00")]
    doc = build_document("d", "f.pdf", [p1, p2], t, D("0.01"))
    assert len(doc["bills"]) == 1 and doc["bills"][0]["page_nos"] == [1, 2]
    p1b = page(1, [item("A", "1", "10.00", "10.00"), total(RowKind.GRAND_TOTAL, "Total", "10.00")], new=True)
    t[0] = text(1, "A 1 10.00 10.00", "Total 10.00")
    assert len(build_document("d", "f.pdf", [p1b, p2], t, D("0.01"))["bills"]) == 2


def test_two_entries_for_one_image_are_both_kept():
    class P:
        def __init__(self, n):
            self.page_no = n
    a = PageExtraction(image_no=1, page_type=PageType.PHARMACY, starts_new_bill=True, is_handwritten=False,
                       rows=[item("A", "1", "10.00", "10.00")])
    b = a.model_copy(update={"rows": [item("B", "1", "5.00", "5.00")], "is_handwritten": True})
    out = _assign([P(1)], [a, b])
    assert [(p.page_no, p.extraction.rows[0].item_name) for p in out] == [(1, "A"), (1, "B")]
    doc = build_document("d", "f.pdf", out, [text(1, "A 1 10.00 10.00", "B 1 5.00 5.00")], D("0.01"))
    assert doc["page_count"] == 1 and len(doc["pages"]) == 1 and doc["pages"][0]["is_handwritten"]
    assert sum(len(b["lines"]) for b in doc["bills"]) == 2


def test_lone_final_subtotal_is_the_total():
    rows = [item("A", "1", "800.00", "800.00"), item("B", "1", "700.00", "700.00"),
            total(RowKind.BILL_SUBTOTAL, "Total", "1,500.00")]
    t = text(1, "A 1 800.00 800.00", "B 1 700.00 700.00", "Total 1,500.00")
    b = build_document("d", "f.png", [page(1, rows, new=True)], [t], D("0.01"))["bills"][0]
    assert b["reconciliation"]["status"] == "passed" and not b["is_partial"]
    rows.append(item("C", "1", "5.00", "5.00"))  # more rows after it: a page subtotal, not the bill's total
    t = text(1, "A 1 800.00 800.00", "B 1 700.00 700.00", "Total 1,500.00", "C 1 5.00 5.00")
    b = build_document("d", "f.png", [page(1, rows, new=True)], [t], D("0.01"))["bills"][0]
    assert b["reconciliation"]["status"] == "not_checkable"


def amount_only(name, value):
    return Row(row_kind=RowKind.ITEM, item_name=name, numbers=[Cell(header="Amount", text=value)])


def test_printed_total_confirms_one_unreadable_amount():
    rows = [amount_only("CONSULTATION", "500.00"), amount_only("DRESSING", "200.00"),
            total(RowKind.GRAND_TOTAL, "Total", "700.00")]
    t = text(1, "CONSULTATION 500.00", "DRESSING smudge", "Total 700.00")
    doc = build_document("d", "f.pdf", [page(1, rows, new=True)], [t], D("0.01"))
    line = doc["bills"][0]["lines"][1]
    assert line["flags"] == ["confirmed_by_total"] and line["confidence"] == 0.7
    assert doc["status"] == "passed"

    t = text(1, "CONSULTATION smudge", "DRESSING smudge", "Total 700.00")  # two unreadable: the total can't pick
    doc = build_document("d", "f.pdf", [page(1, rows, new=True)], [t], D("0.01"))
    assert doc["status"] == "flagged"


def test_page_label_belongs_to_the_first_bill_on_the_page():
    rows = [item("CONSULTATION", "1", "500.00", "500.00"), total(RowKind.GRAND_TOTAL, "Total", "500.00"),
            item("PARACETAMOL", "10", "2.00", "20.00"), total(RowKind.GRAND_TOTAL, "Total", "20.00")]
    t = text(1, "CONSULTATION 1 500.00 500.00", "Total 500.00", "PARACETAMOL 10 2.00 20.00", "Total 20.00")
    ex = ExtractedPage(1, PageExtraction(image_no=1, page_type=PageType.DETAIL, starts_new_bill=True,
                                         bill_label_hint="OPD Bill 17", is_handwritten=False, rows=rows))
    doc = build_document("d", "f.pdf", [ex], [t], D("0.01"))
    assert [b["label"] for b in doc["bills"]] == ["OPD Bill 17", None]
