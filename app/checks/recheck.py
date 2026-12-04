"""Re-run every check on a contract document whose values were edited (lld.md §11.4 injected errors; later the
review page's "checks re-run on save"). Pure: takes the page texts, calls no model.

Roles are taken as given (an edit may change them); flags derived from the checks are recomputed from scratch.
"""
from __future__ import annotations

from decimal import Decimal

from app.checks import arithmetic, confidence, grounding
from app.models.internal import PageText

DERIVED = {"ungrounded_value", "weakly_grounded", "row_math_mismatch", "children_mismatch", "negative_return",
           "confirmed_by_total"}
ZERO = Decimal("0")


def _d(x) -> Decimal | None:
    return None if x is None else Decimal(str(x))


def recheck(doc: dict, texts: list[PageText], tol: Decimal) -> dict:
    by_page = {t.page_no: t for t in texts}
    tokens = {t.page_no: grounding.page_tokens(t) for t in texts}
    for bill in doc["bills"]:
        lines = bill["lines"]
        for ln in lines:
            flags = [f for f in ln.get("flags", []) if f not in DERIVED]
            page = by_page.get(ln["page_no"])
            grounds = {}
            if page is not None:
                for field in ("item_quantity", "item_rate", "item_amount"):
                    g = grounding.ground(_d(ln.get(field)), tokens[ln["page_no"]], page, ln.get("item_name") or "")
                    if g is not None:
                        grounds[field] = g.status
            ln["grounding"] = grounds
            statuses = set(grounds.values())
            if grounding.UNGROUNDED in statuses:
                flags.append("ungrounded_value")
            elif grounding.WEAK in statuses:
                flags.append("weakly_grounded")
            if arithmetic.row_math_ok(_d(ln.get("item_quantity")), _d(ln.get("item_rate")), _d(ln.get("item_amount")),
                                      _d(ln.get("gross_amount")), _d(ln.get("discount_amount")), tol) is False:
                flags.append("row_math_mismatch")
            if (_d(ln.get("item_amount")) or ZERO) < 0:
                flags.append("negative_return")
            ln["flags"] = flags
        for parent in lines:
            kids = [k for k in lines if k.get("parent_line_id") == parent["line_id"] and k["role"] == "breakdown"]
            total = sum((abs(_d(k["item_amount"]) or ZERO) for k in kids), ZERO)
            if kids and abs(total - abs(_d(parent["item_amount"]) or ZERO)) > tol:
                parent["flags"].append("children_mismatch")

        top = [ln for ln in lines if ln["role"] != "breakdown"]
        p = bill["printed"]
        printed = arithmetic.Printed(_d(p.get("subtotal")), _d(p.get("discount")), _d(p.get("tax")),
                                     _d(p.get("round_off")), _d(p.get("grand_total")))
        rec = arithmetic.reconcile_bill(sum((_d(ln["item_amount"]) or ZERO for ln in top), ZERO), printed, tol)
        total_found = printed.grand_total is not None and any(
            (g := grounding.ground(printed.grand_total, tokens.get(n, []), by_page[n])) is not None
            and g.status == grounding.GROUNDED for n in bill.get("page_nos", []) if n in by_page)
        grounding.confirm_by_total(lines, rec.status == "passed", total_found, {ln["line_id"] for ln in top})
        bill["reconciliation"] = {"status": rec.status, "difference": None if rec.difference is None
                                  else float(rec.difference), "reason": rec.reason}
        for section in bill.get("sections", []):
            members = [ln for ln in top if ln.get("section") == section["name"]]
            if not members or section.get("printed_subtotal") is None:
                section["status"] = "not_checkable"
                continue
            extracted = sum((_d(ln["item_amount"]) or ZERO for ln in members), ZERO)
            section["extracted_sum"] = float(extracted)
            section["status"] = arithmetic.section_status(extracted, _d(section["printed_subtotal"]), tol)
        bill["extracted"] = {"billable_sum": float(sum((_d(ln["item_amount"]) or ZERO for ln in lines
                                                        if ln["role"] == "billable"), ZERO))}
    doc["status_reasons"] = []
    return confidence.score(doc)
