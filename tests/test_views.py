import pytest

from app.output.views import render

DOC = {"schema_version": 2, "document_id": "d", "source_file": "f.pdf", "page_count": 1, "status": "passed",
       "status_reasons": [], "confidence": 0.95, "confidence_reason": "ok", "missing_pages": [],
       "pages": [{"page_no": 1, "page_type": "Bill Detail", "text_source": "ocr", "rotation_applied": 0}],
       "bills": [{"bill_id": "b1", "label": None, "page_nos": [1], "is_partial": False, "confidence": 0.95,
                  "confidence_reason": "ok", "tax_mode": "inclusive", "printed": {}, "extracted": {},
                  "reconciliation": {}, "sections": [],
                  "lines": [{"line_id": "b1-0001", "page_no": 1, "section": None, "date": None, "item_name": "X",
                             "item_quantity": 1.0, "item_rate": 5.0, "item_amount": 5.0, "role": "billable",
                             "covered_by": [], "flags": [], "confidence": 0.95, "source": {"page_no": 1},
                             "grounding": {}, "gross_amount": None, "chosen_amount_header": "amount"}]}]}


def test_core_drops_check_details():
    core = render(DOC, "core")
    line = core["bills"][0]["lines"][0]
    assert "confidence" not in line and "source" not in line and line["item_amount"] == 5.0
    assert "missing_pages" not in core and "text_source" not in core["pages"][0] and core["confidence"] == 0.95


def test_full_is_a_copy():
    full = render(DOC, "full")
    full["bills"][0]["lines"][0]["item_amount"] = 9
    assert DOC["bills"][0]["lines"][0]["item_amount"] == 5.0


def test_bad_view():
    with pytest.raises(ValueError):
        render(DOC, "everything")
