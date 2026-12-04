"""Which printed number is the quantity, rate and charged amount (lld.md §8.4, counting rule R3). Pure functions.

The model returns every numeric cell with its header. Per bill:
1. Classify headers by name: quantity, rate, discount, percentages/tax (never the amount), the rest amount
   candidates.
2. Drop amount candidates that are zero on every row (sample 15's "Amount").
3. Score each candidate by how many printed subtotals and totals its sums match. Most matches wins.
4. Ties (or nothing checkable): prefer Net, then Amount, Total, Company/Payable, then anything else, Gross last.
Rows without the chosen header fall back to their last non-quantity, non-rate number.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from app.checks.numbers import parse_number

QTY = re.compile(r"\b(qty|quantity|units?|nos?|no\.? ?of|days?)\b")
RATE = re.compile(r"\b(rate|price|mrp|unit ?cost|charges? per)\b|tariff")
DISCOUNT = re.compile(r"\b(disc|discount|concession|less)\b")
NOT_AMOUNT = re.compile(r"%|\b(gst|cgst|sgst|igst|tax|hsn|sac|code|batch|b\. ?no|exp|expiry|mfg|mfrs?|serial|sl|s\.? ?no|"
                        r"date|dt|time|ref|refno|sch)\b")
_WITH_UNIT = re.compile(r"^\s*([\d.,]+)\s*[A-Za-z][A-Za-z./]{0,7}\s*$")  # "1 No", "30 TAB", "2 Vials"
_PRODUCT = re.compile(r"^\s*([\d.,]+)\s*[xX×*]\s*([\d.,]+)\s*$")  # "1180.00 x 1.00" under "Rate x Qty"
GROSS = re.compile(r"\bgross\b")
PREFERENCE = [re.compile(p) for p in (r"\bnet\b", r"\b(amount|amt)\b", r"\btotal\b", r"\b(company|payable|patient)\b")]


def norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", h.lower().replace("\n", " ")).strip()


def header_kind(h: str) -> str:
    """quantity | rate | discount | skip | amount"""
    h = norm_header(h)
    if NOT_AMOUNT.search(h):
        return "skip"
    if DISCOUNT.search(h):
        return "discount"
    if RATE.search(h) and not re.search(r"\b(amount|amt|total|net)\b", h):
        return "rate"
    if QTY.search(h) and not re.search(r"\b(amount|amt|total|net|rate)\b", h):
        return "quantity"
    return "amount"


def _preference(h: str) -> int:
    if GROSS.search(h):
        return len(PREFERENCE) + 1
    for i, pat in enumerate(PREFERENCE):
        if pat.search(h):
            return i
    return len(PREFERENCE)


@dataclass(frozen=True)
class RowValues:
    quantity: Decimal | None
    rate: Decimal | None
    amount: Decimal | None
    gross_amount: Decimal | None
    discount_amount: Decimal | None
    amount_header: str | None
    amount_text: str | None
    unparsed: bool  # a cell's text was not one number


RUPEES = re.compile(r"^(amount )?(rs\.?|rupees|₹)$")
PAISE = re.compile(r"^(ps\.?|p\.?|paise)$")


def _join_rupees_paise(numbers) -> list[tuple[str, str]]:
    """Handwritten Indian bills split amounts into a Rs and a Ps column (sample 11). One number again: paise count
    only as two clear digits; a dash, dot or single scribble in the Ps column means 00."""
    pairs = [(norm_header(c.header), c.text) for c in numbers]
    out, i = [], 0
    while i < len(pairs):
        header, text = pairs[i]
        if RUPEES.match(header) and i + 1 < len(pairs) and PAISE.match(pairs[i + 1][0]):
            rupees = text.strip().rstrip(".")
            paise = pairs[i + 1][1].strip().lstrip(".")
            joined = f"{rupees}.{paise}" if re.fullmatch(r"\d{2}", paise) else rupees
            out.append(("amount", joined))
            i += 2
            continue
        out.append((header, text))
        i += 1
    return out


def cells_of(numbers) -> list[tuple[str, str, Decimal | None]]:
    """(normalised header, printed text, value) per cell. Cells under non-number headers (dates, batch, expiry,
    codes) are dropped: the model returns them although asked not to. A number with a unit ("1 No") keeps the
    number; a "Rate x Qty" cell becomes two cells."""
    out = []
    for header, text in _join_rupees_paise(numbers):
        if header and header_kind(header) == "skip":
            continue
        value = parse_number(text)
        if value is None and (m := _PRODUCT.match(text)):
            a, b = parse_number(m.group(1)), parse_number(m.group(2))
            if a is not None and b is not None:
                first_qty = bool(QTY.search(header.split("x")[0])) if "x" in header else False
                names = ("qty", "rate") if first_qty else ("rate", "qty")
                out += [(names[0], m.group(1), a), (names[1], m.group(2), b)]
                continue
        if value is None and (m := _WITH_UNIT.match(text)):
            value = parse_number(m.group(1))
        out.append((header, text, value))
    return out


def choose_amount_header(item_rows: list, checks: list[tuple[list[int], Decimal]]) -> str | None:
    """`item_rows`: each row's cells. `checks`: (indexes of rows that add up to it, printed total).
    Returns the chosen amount header, or None when no row has a named amount column."""
    candidates: dict[str, list[Decimal]] = {}
    for cells in item_rows:
        for header, _, value in cells:
            if header and header_kind(header) == "amount" and value is not None:
                candidates.setdefault(header, []).append(value)
    candidates = {h: vals for h, vals in candidates.items() if any(v != 0 for v in vals)}
    if not candidates:
        return None

    def matches(header: str) -> int:
        n = 0
        for idxs, printed in checks:
            total = Decimal("0")
            for i in idxs:
                values = [v for h, _, v in item_rows[i] if h == header and v is not None]
                total += values[0] if values else Decimal("0")
            n += abs(total - printed) <= Decimal("1.00")
        return n

    def products(header: str) -> int:
        """Rows where this column's value is the product of two other numbers of the row (rate x qty)."""
        n = 0
        for cells in item_rows:
            values = [v for h, _, v in cells if h == header and v]
            others = [v for h, _, v in cells if h != header and v]
            n += bool(values) and _pair(others, values[-1]) is not None
        return n

    coverage = {h: len(v) for h, v in candidates.items()}
    most = max(coverage.values())
    return min(candidates, key=lambda h: (-matches(h), -products(h), coverage[h] < most / 2, _preference(h), h))


def _pair(values: list[Decimal], amount: Decimal) -> tuple[Decimal, Decimal] | None:
    """Two of `values` whose product is `amount` (as rate x qty), as (quantity, rate): the smaller is the quantity."""
    allowed = Decimal("0.01")
    for i, a in enumerate(values):
        for b in values[i + 1:]:
            if abs(a * b - amount) <= allowed + min(abs(a), abs(b)) * Decimal("0.005"):
                return (a, b) if abs(a) <= abs(b) else (b, a)
    return None


def row_values(cells: list[tuple[str, str, Decimal | None]], amount_header: str | None) -> RowValues:
    unparsed = any(value is None for _, _, value in cells)  # cells_of already dropped dates, codes and batches
    quantity = rate = discount = gross = None
    amount = None
    amount_hdr = amount_text = None
    leftovers = []
    for header, text, value in cells:
        if value is None:
            continue
        kind = header_kind(header) if header else "amount"
        if kind == "quantity" and quantity is None:
            quantity = value
        elif kind == "rate" and rate is None:
            rate = value
        elif kind == "discount" and discount is None:
            discount = value
        elif kind == "amount":
            if amount_header is not None and header == amount_header and (amount is None or amount == 0):
                amount, amount_hdr, amount_text = value, header, text
            elif GROSS.search(header):
                gross = value
            leftovers.append((header, text, value))
    if amount is None and leftovers:
        amount_hdr, amount_text, amount = leftovers[-1]
    if gross is not None and gross == amount:
        gross = None
    if amount and (quantity is None or rate is None):
        # Unnamed or mislabelled columns (sample 6 prints the rate under "AMOUNT"): two numbers of the row whose
        # product is the amount are the quantity and rate. Only fills what the headers left empty.
        others, skipped = [], False
        for h, t, v in cells:
            if not skipped and h == (amount_hdr or "") and t == amount_text and v == amount:
                skipped = True  # the amount cell itself; a repeated equal cell (unnamed columns) stays
            elif v:
                others.append(v)
        if quantity is not None:
            rate = rate or next((v for v in others if v != quantity and abs(v * quantity - amount) <= Decimal("0.01")
                                 + abs(quantity) * Decimal("0.005")), None)
        elif rate is not None:
            quantity = next((v for v in others if v != rate and abs(v * rate - amount) <= Decimal("0.01")
                             + abs(v) * Decimal("0.005")), None)
        elif (pair := _pair(others, amount)) is not None:
            quantity, rate = pair
    return RowValues(quantity, rate, amount, gross, discount, amount_hdr or None, amount_text, unparsed)
