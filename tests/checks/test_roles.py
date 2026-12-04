from decimal import Decimal as D

from app.checks.confidence import score
from app.checks.roles import apply_roles

TOL = D("0.01")


def line(i, amount, page=1, qty=1.0, rate=None, role="billable", parent=None, section=None, name=None, bill="b1"):
    return {"line_id": f"{bill}-{i:04d}", "page_no": page, "section": section, "date": None,
            "item_name": name or f"ITEM{i}", "item_quantity": qty, "item_rate": rate, "item_amount": amount,
            "role": role, "covered_by": [parent] if parent else [], "parent_line_id": parent, "flags": [],
            "confidence": None}


def bill(lines, total=None, status="not_checkable", bill_id="b1", pages=None):
    return {"bill_id": bill_id, "label": None, "page_nos": pages or sorted({ln["page_no"] for ln in lines}),
            "is_partial": total is None, "confidence": None,
            "printed": {"subtotal": None, "discount": None, "tax": None, "round_off": None, "grand_total": total},
            "extracted": {}, "reconciliation": {"status": status, "difference": None, "reason": ""},
            "sections": [], "lines": lines}


def doc(*bills):
    return {"bills": list(bills), "pages": [], "status_reasons": []}


def roles(d):
    return [ln["role"] for b in d["bills"] for ln in b["lines"]]


def test_children_continue_across_a_page_break_only_when_they_add_up():
    lines = [line(1, 100.0, rate=100.0), line(2, 60.0, role="breakdown", parent="b1-0001"),
             line(3, 40.0, page=2), line(4, 500.0, page=2)]
    d = apply_roles(doc(bill(lines)), TOL)
    assert roles(d) == ["billable", "breakdown", "breakdown", "billable"]
    lines = [line(1, 100.0, rate=100.0), line(2, 60.0, role="breakdown", parent="b1-0001"), line(3, 45.0, page=2)]
    d = apply_roles(doc(bill(lines)), TOL)
    assert roles(d) == ["billable", "breakdown", "billable"] and "children_mismatch" in lines[0]["flags"]


def test_unindented_children_found_by_their_sum():
    lines = [line(1, -50.0, rate=50.0), line(2, 20.0), line(3, 30.0), line(4, 70.0, rate=70.0), line(5, 70.0)]
    d = apply_roles(doc(bill(lines)), TOL)
    assert roles(d) == ["billable", "breakdown", "breakdown", "billable", "breakdown"]
    assert not lines[0]["flags"]  # a return's children are printed positive


def test_children_worth_more_than_the_parent_were_layout():
    lines = [line(1, 100.0, rate=100.0), line(2, 900.0, rate=900.0, role="breakdown", parent="b1-0001")]
    d = apply_roles(doc(bill(lines)), TOL)
    assert roles(d) == ["billable", "billable"]


def test_line_equal_to_another_bills_total_is_its_summary():
    main = bill([line(1, 1000.0, rate=1000.0), line(2, 250.0, qty=None, name="PHARMACY CHARGES")], total=1250.0,
                status="passed")
    pharmacy = bill([line(1, 100.0, rate=100.0, bill="b2"), line(2, 150.0, rate=150.0, bill="b2")], total=250.0,
                    status="passed", bill_id="b2", pages=[2])
    d = apply_roles(doc(main, pharmacy), TOL)
    assert roles(d) == ["billable", "summary", "billable", "billable"]
    assert main["lines"][1]["covered_by"] == ["b2"] and main["extracted"]["billable_sum"] == 1000.0


def test_incomplete_detail_becomes_breakdown_of_its_summary_line():
    summary = bill([line(1, 900.0, qty=None, name="Consultation"), line(2, 300.0, qty=None, name="Drugs")],
                   total=1200.0, status="passed")
    detail = bill([line(1, 800.0, page=2, rate=800.0, section="Consultation", bill="b2"),
                   line(2, 50.0, page=2, rate=50.0, section="Drugs", bill="b2")], bill_id="b2")
    d = apply_roles(doc(summary, detail), TOL)
    merged = d["bills"][0]
    assert [ln["role"] for ln in merged["lines"]] == ["billable", "billable", "breakdown", "breakdown"]
    assert merged["lines"][2]["covered_by"] == ["b1-0001"] and merged["page_nos"] == [1, 2] and not detail["lines"]


def test_complete_detail_makes_the_summary_lines_summary():
    summary = bill([line(1, 900.0, qty=None, name="Consultation")], total=900.0, status="passed")
    detail = bill([line(1, 500.0, page=2, rate=500.0, section="Consultation", bill="b2"),
                   line(2, 400.0, page=2, rate=400.0, section="Consultation", bill="b2")], bill_id="b2")
    d = apply_roles(doc(summary, detail), TOL)
    assert roles(d)[:3] == ["summary", "billable", "billable"]


def test_confidence_and_status_agree():
    good = bill([line(1, 100.0, rate=100.0)], total=100.0, status="passed")
    d = score({"bills": [good], "pages": [], "status_reasons": []})
    assert d["status"] == "passed" and d["confidence"] == 1.0
    bad = bill([line(1, 100.0, rate=100.0)], total=100.0, status="passed")
    bad["lines"][0]["flags"] = ["ungrounded_value"]
    d = score({"bills": [bad], "pages": [], "status_reasons": []})
    assert d["status"] == "flagged" and d["confidence"] == 0.3 and "not found on the page" in d["confidence_reason"]
    partial = bill([line(1, 100.0, rate=100.0)])
    d = score({"bills": [partial], "pages": [{"page_no": 1, "is_handwritten": True}], "status_reasons": []})
    assert d["status"] == "passed" and d["confidence"] == 0.7
    mismatch = bill([line(1, 100.0, rate=100.0)], total=90.0, status="mismatch")
    d = score({"bills": [mismatch], "pages": [], "status_reasons": []})
    assert d["status"] == "flagged" and d["confidence"] < 0.7
    assert score({"bills": [], "pages": [], "status_reasons": []})["status"] == "failed"


def test_reconciled_floor_keeps_a_readable_reason():
    b = bill([line(1, 100.0, rate=100.0)], total=100.0, status="passed")
    d = score({"bills": [b], "pages": [{"page_no": 1, "is_handwritten": True}], "status_reasons": []})
    assert d["confidence"] == 0.95 and "None" not in d["confidence_reason"]
    assert "printed total confirms" in d["confidence_reason"]
