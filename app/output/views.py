"""Output views (lld.md §10). `full` is the document as built; `core` keeps what a reader of the bill needs."""
from __future__ import annotations

import copy

CORE_LINE = ("line_id", "page_no", "section", "date", "item_name", "item_quantity", "item_rate", "item_amount", "role",
             "covered_by", "flags")
CORE_BILL = ("bill_id", "label", "page_nos", "is_partial", "confidence", "printed", "extracted", "reconciliation",
             "sections")
CORE_DOC = ("schema_version", "document_id", "source_file", "page_count", "status", "status_reasons", "confidence",
            "confidence_reason")
CORE_PAGE = ("page_no", "page_type")
VIEWS = ("core", "full")


def render(doc: dict, view: str = "core") -> dict:
    if view not in VIEWS:
        raise ValueError(f"view must be one of {VIEWS}, got {view!r}")
    if view == "full":
        return copy.deepcopy(doc)
    out = {k: copy.deepcopy(doc.get(k)) for k in CORE_DOC}
    out["pages"] = [{k: p.get(k) for k in CORE_PAGE} for p in doc.get("pages", [])]
    out["bills"] = []
    for bill in doc.get("bills", []):
        b = {k: copy.deepcopy(bill.get(k)) for k in CORE_BILL}
        b["lines"] = [{k: copy.deepcopy(ln.get(k)) for k in CORE_LINE} for ln in bill.get("lines", [])]
        out["bills"].append(b)
    return out
