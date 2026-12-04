"""Stages 5-6 (lld.md §8.2, §8.4, §8.5): turn the model's rows into bills and lines, and run the checks.

- Bills: a new bill starts on a page marked `starts_new_bill` when the open bill has printed its total or the page
  names a different bill, or when an item row follows a printed grand total (two bills on one page, R6).
- Amount column per bill (R3), number grounding per value (P2), row arithmetic, section and bill reconciliation (R4).
- Roles (M2, provisional until M3's §8.6): rows printed beneath a parent are `breakdown` of it, the rest `billable`.

Output: the contract `document` dict (project-overview.md, Output contract), all views' fields included.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.checks import arithmetic, columns, grounding
from app.models.internal import PageText
from app.models.llm_io import RowKind
from app.pipeline.extract import ExtractedPage

ZERO = Decimal("0")
SUMMARY_KINDS = {RowKind.SECTION_SUBTOTAL, RowKind.BILL_SUBTOTAL, RowKind.TAX, RowKind.DISCOUNT, RowKind.ROUND_OFF,
                 RowKind.GRAND_TOTAL}


@dataclass
class _Row:
    page_no: int
    row: object  # llm_io.Row
    cells: list


@dataclass
class _Bill:
    label: str | None
    rows: list[_Row] = field(default_factory=list)
    page_nos: list[int] = field(default_factory=list)
    has_total: bool = False


def _num(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def _norm_label(label: str | None) -> str:
    return "".join(ch for ch in (label or "").lower() if ch.isalnum())


def _really_new(current: _Bill, label: str | None) -> bool:
    """The model sees each batch fresh and often marks its first page as a new bill. Believe it only when the open
    bill has printed its total, or the page names a different bill."""
    if current.has_total:
        return True
    a, b = _norm_label(current.label), _norm_label(label)
    return bool(a and b and a != b)


def split_bills(pages: list[ExtractedPage]) -> list[_Bill]:
    bills: list[_Bill] = []
    for page in pages:
        ex = page.extraction
        if not bills or (ex.starts_new_bill and bills[-1].rows and _really_new(bills[-1], ex.bill_label_hint)):
            bills.append(_Bill(ex.bill_label_hint))
        for row in ex.rows:
            current = bills[-1]
            if row.row_kind is RowKind.ITEM and current.has_total and row.indent_level == 0:
                current = _Bill(ex.bill_label_hint)
                bills.append(current)
            if row.row_kind is RowKind.GRAND_TOTAL:
                current.has_total = True
            current.rows.append(_Row(page.page_no, row, columns.cells_of(row.numbers)))
            if page.page_no not in current.page_nos:
                current.page_nos.append(page.page_no)
        if bills[-1].label is None and ex.bill_label_hint:
            bills[-1].label = ex.bill_label_hint
    return [b for b in bills if b.rows]


def _summary_value(r: _Row) -> Decimal | None:
    values = [v for _, _, v in r.cells if v is not None]
    return values[-1] if values else None


def _printed(rows: list[_Row]) -> arithmetic.Printed:
    subtotal = grand = None
    tax = discount = round_off = None
    for r in rows:
        kind, value = r.row.row_kind, _summary_value(r)
        if value is None:
            continue
        if kind is RowKind.BILL_SUBTOTAL and subtotal is None:
            subtotal = value
        elif kind is RowKind.TAX:
            tax = (tax or ZERO) + value
        elif kind is RowKind.DISCOUNT:
            discount = (discount or ZERO) + abs(value)
        elif kind is RowKind.ROUND_OFF:
            round_off = (round_off or ZERO) + value
        elif kind is RowKind.GRAND_TOTAL:
            grand = value  # the last one: "Total" then "Net Payable"
    return arithmetic.Printed(subtotal, discount, tax, round_off, grand)


def _blocks(rows: list[_Row], items: list[_Row]) -> list[tuple[str | None, list[int], Decimal]]:
    """Printed section subtotals with the top-level item rows since the previous one (indexes into `items`)."""
    index = {id(r): i for i, r in enumerate(items)}
    out, open_block = [], []
    for r in rows:
        if r.row.row_kind is RowKind.ITEM and r.row.indent_level == 0:
            open_block.append(index[id(r)])
        elif r.row.row_kind is RowKind.SECTION_SUBTOTAL:
            value = _summary_value(r)
            if value is not None and open_block:
                name = items[open_block[-1]].row.section or r.row.section or r.row.item_name
                out.append((name, open_block, value))
            open_block = []
    return out


def build_bill(n: int, bill: _Bill, texts: dict[int, PageText], tokens: dict[int, list], tol: Decimal) -> dict:
    items = [r for r in bill.rows if r.row.row_kind is RowKind.ITEM]
    blocks = _blocks(bill.rows, items)
    printed = _printed(bill.rows)
    checks = [(idxs, value) for _, idxs, value in blocks]
    top = [i for i, r in enumerate(items) if r.row.indent_level == 0]
    for total in (printed.subtotal, printed.grand_total if printed.tax is None and printed.discount is None else None):
        if total is not None:
            checks.append((top, total))
    header = columns.choose_amount_header([r.cells for r in items], checks)

    lines, parent_id = [], None
    for i, r in enumerate(items, start=1):
        row, vals = r.row, columns.row_values(r.cells, header)
        line_id = f"b{n}-{i:04d}"
        page = texts.get(r.page_no)
        flags: list[str] = []
        grounds = {}
        for name, value in (("item_quantity", vals.quantity), ("item_rate", vals.rate), ("item_amount", vals.amount)):
            g = grounding.ground(value, tokens.get(r.page_no, []), page, row.item_name) if page else None
            if g is not None:
                grounds[name] = g
        statuses = {g.status for g in grounds.values()}
        if grounding.UNGROUNDED in statuses:
            flags.append("ungrounded_value")
        elif grounding.WEAK in statuses:
            flags.append("weakly_grounded")
        math = arithmetic.row_math_ok(vals.quantity, vals.rate, vals.amount, vals.gross_amount, vals.discount_amount,
                                      tol)
        if math is False:
            flags.append("row_math_mismatch")
        if vals.unparsed:
            flags.append("unparsed_number")
        if vals.amount is not None and vals.amount < 0:
            flags.append("negative_return")
        if row.indent_level > 0 and parent_id is not None:
            role, covered_by, parent = "breakdown", [parent_id], parent_id
        else:
            role, covered_by, parent = "billable", [], None
            parent_id = line_id
        amount_g = grounds.get("item_amount")
        lines.append({
            "line_id": line_id, "page_no": r.page_no, "section": row.section, "date": row.date,
            "item_name": row.item_name, "item_quantity": _num(vals.quantity), "item_rate": _num(vals.rate),
            "item_amount": _num(vals.amount), "role": role, "covered_by": covered_by, "parent_line_id": parent,
            "flags": flags, "confidence": None,
            "source": {"page_no": r.page_no,
                       "bbox": amount_g.bbox.model_dump() if amount_g and amount_g.bbox else None},
            "grounding": {k: g.status for k, g in grounds.items()},
            "gross_amount": _num(vals.gross_amount), "discount_amount": _num(vals.discount_amount),
            "chosen_amount_header": vals.amount_header,
        })

    def amount(i: int) -> Decimal:
        return Decimal(str(lines[i]["item_amount"])) if lines[i]["item_amount"] is not None else ZERO

    top_sum = sum((amount(i) for i in top), ZERO)
    rec = arithmetic.reconcile_bill(top_sum, printed, tol)
    sections = []
    for name, idxs, value in blocks:
        extracted = sum((amount(i) for i in idxs), ZERO)
        sections.append({"name": name, "printed_subtotal": float(value), "extracted_sum": float(extracted),
                         "status": arithmetic.section_status(extracted, value, tol)})
    billable_sum = sum((amount(i) for i, ln in enumerate(lines) if ln["role"] == "billable"), ZERO)
    return {
        "bill_id": f"b{n}", "label": bill.label, "page_nos": bill.page_nos,
        "is_partial": printed.grand_total is None,
        "confidence": None,
        "printed": {"subtotal": _num(printed.subtotal), "discount": _num(printed.discount), "tax": _num(printed.tax),
                    "round_off": _num(printed.round_off), "grand_total": _num(printed.grand_total)},
        "tax_mode": rec.tax_mode,
        "extracted": {"billable_sum": float(billable_sum)},
        "reconciliation": {"status": rec.status, "difference": _num(rec.difference), "reason": rec.reason},
        "sections": sections, "lines": lines,
    }


def build_document(document_id: str, source_file: str, pages: list[ExtractedPage], texts: list[PageText],
                   tol: Decimal) -> dict:
    by_page = {t.page_no: t for t in texts}
    tokens = {t.page_no: grounding.page_tokens(t) for t in texts}
    bills = [build_bill(n, b, by_page, tokens, tol) for n, b in enumerate(split_bills(pages), start=1)]
    reasons = []
    for b in bills:
        if b["reconciliation"]["status"] == "mismatch":
            reasons.append(f"{b['bill_id']}: {b['reconciliation']['reason']}")
    ungrounded = sum("ungrounded_value" in ln["flags"] for b in bills for ln in b["lines"])
    if ungrounded:
        reasons.append(f"{ungrounded} value(s) not found on the page")
    missing = [p.page_no for p in pages if p.missing]
    first = {}
    for p in pages:  # a page can have several entries (one per bill on it); describe each page once
        first.setdefault(p.page_no, p)
    handwritten = {n for n in first if any(p.extraction.is_handwritten for p in pages if p.page_no == n)}
    if missing:
        reasons.append(f"no answer from the model for page(s) {missing}")
    n_lines = sum(len(b["lines"]) for b in bills)
    status = "failed" if n_lines == 0 else ("flagged" if reasons else "passed")
    if n_lines == 0:
        reasons.append("no line items found")
    return {
        "schema_version": 2, "document_id": document_id, "source_file": source_file, "page_count": len(first),
        "status": status, "status_reasons": reasons, "confidence": None,
        "confidence_reason": "confidence is computed from M3 on",
        "pages": [{"page_no": n, "page_type": p.extraction.page_type.value,
                   "rotation_applied": by_page[n].rotation if n in by_page else 0,
                   "text_source": by_page[n].source.value if n in by_page else None,
                   "is_handwritten": n in handwritten} for n, p in sorted(first.items())],
        "bills": bills,
    }
