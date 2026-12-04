"""Confidence and status (lld.md §8.9, lean caps from §0.1). Pure functions over the contract dict.

Confidence is computed from the checks, never from the model. Caps are starting values, to be tuned on dev until
calibrated. Every condition that flags a document caps it below 0.7, so `flagged` ⇒ confidence < 0.7 and
`passed` ⇒ confidence ≥ 0.7.
"""
from __future__ import annotations

# (flag, cap, plain words). The lowest cap that applies sets a line's confidence.
LINE_CAPS = [
    ("ungrounded_value", 0.3, "an amount, rate or quantity was not found on the page"),
    ("unparsed_number", 0.5, "a printed number could not be read as a number"),
    ("row_math_mismatch", 0.5, "rate × quantity does not equal the amount"),
    ("children_mismatch", 0.6, "the rows beneath a line do not add up to it"),
    ("confirmed_by_total", 0.7, "an amount OCR could not read, confirmed only by the bill's printed total"),
    ("weakly_grounded", 0.7, "a value matched the page only up to a common OCR confusion"),
    ("handwritten", 0.7, "handwritten line"),
]
RECONCILED_FLOOR = 0.95
BILL_CAPS = {"passed": 1.0, "sections_passed": 0.8, "nothing_checkable": 0.7, "mismatch": 0.4}
MISSING_PAGE_CAP = 0.5
FLAGGING = {"ungrounded_value", "children_mismatch"}  # line flags that flag the document


def _line_confidence(line: dict, handwritten: bool, reconciled: bool) -> tuple[float, str | None]:
    flags = set(line["flags"]) | ({"handwritten"} if handwritten else set())
    value, reason = 1.0, None
    for flag, cap, words in LINE_CAPS:
        if flag in flags and cap < value:
            value, reason = cap, words
    # The total cannot vouch twice for an amount it was the only evidence for.
    if reconciled and not flags & {"ungrounded_value", "confirmed_by_total"} and value < RECONCILED_FLOOR:
        # The printed total confirms the line's amount.
        value, reason = RECONCILED_FLOOR, f"{reason}, but the bill's printed total confirms the amounts"
    return value, reason


def _bill_state(bill: dict) -> tuple[str, str]:
    rec = bill["reconciliation"]["status"]
    sections = [s["status"] for s in bill["sections"]]
    if rec == "mismatch":
        return "mismatch", bill["reconciliation"]["reason"]
    if "mismatch" in sections:
        bad = [s["name"] for s in bill["sections"] if s["status"] == "mismatch"]
        return "mismatch", f"section total does not match: {', '.join(str(b) for b in bad[:3])}"
    if rec == "passed":
        return "passed", "lines reconcile with the printed total"
    if "passed" in sections:
        return "sections_passed", "no printed bill total; the printed section totals match"
    return "nothing_checkable", "partial document: no printed total to check against"


def score(doc: dict) -> dict:
    """Fills line, bill and document confidence, document status and reasons."""
    handwritten = {p["page_no"] for p in doc["pages"] if p.get("is_handwritten")}
    reasons: list[str] = list(doc.get("status_reasons_extra", []))
    doc_value, doc_reason = 1.0, None
    flag_counts: dict[str, int] = {}

    for bill in doc["bills"]:
        state, state_reason = _bill_state(bill)
        reconciled = state == "passed"
        weakest, weakest_reason = 1.0, None
        for line in bill["lines"]:
            value, why = _line_confidence(line, line["page_no"] in handwritten, reconciled)
            line["confidence"] = round(value, 3)
            if value < weakest:
                weakest, weakest_reason = value, f"{line['item_name']}: {why}"
            for flag in FLAGGING & set(line["flags"]):
                flag_counts[flag] = flag_counts.get(flag, 0) + 1
        cap = BILL_CAPS[state]
        value, why = (weakest, weakest_reason) if weakest < cap else (cap, state_reason)
        bill["confidence"] = round(value, 3)
        bill["confidence_reason"] = why
        if state == "mismatch":
            reasons.append(f"{bill['bill_id']}: {state_reason}")
        if value < doc_value:
            doc_value, doc_reason = value, f"{bill['bill_id']}: {why}"

    if flag_counts.get("ungrounded_value"):
        reasons.append(f"{flag_counts['ungrounded_value']} line(s) with a value not found on the page")
    if flag_counts.get("children_mismatch"):
        reasons.append(f"{flag_counts['children_mismatch']} line(s) whose breakdown rows do not add up")
    missing = doc.get("missing_pages") or []
    if missing:
        reasons.append(f"no answer from the model for page(s) {missing}")
        if MISSING_PAGE_CAP < doc_value:
            doc_value, doc_reason = MISSING_PAGE_CAP, f"page(s) {missing} could not be read"

    n_lines = sum(len(b["lines"]) for b in doc["bills"])
    if n_lines == 0:
        doc.update(status="failed", status_reasons=["no line items found"], confidence=0.0,
                   confidence_reason="no line items found")
        return doc
    status = "flagged" if reasons else "passed"
    if status == "passed" and doc_value < 0.7:  # keep the promise: passed ⇒ confidence ≥ 0.7
        status, reasons = "flagged", [doc_reason or "low confidence"]
    if status == "flagged" and doc_value >= 0.7:
        doc_value, doc_reason = 0.69, reasons[0]
    doc.update(status=status, status_reasons=reasons, confidence=round(doc_value, 3),
               confidence_reason=doc_reason or "every check passed")
    return doc
