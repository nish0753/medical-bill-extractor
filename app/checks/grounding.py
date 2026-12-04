"""Number grounding (lld.md §8.2, P2). Pure functions.

Each quantity, rate and amount must appear in its page's text (PDF layer or OCR):
- `grounded`: a token on the page has the same value (signs ignored: "(30.00)" and "-30.00" are both printed forms
  of 30.00);
- `weakly_grounded` (P2): a token on the page differs by one known OCR confusion (1↔7, 0↔8, 5↔6, 3↔8, 1↔4);
- `weakly_grounded` also when OCR glued the value to a neighbouring cell (Rs|Ps columns, "1100" for 110);
- `ungrounded` otherwise. A bill's printed total can still confirm one such amount (`confirm_by_total`).

When several tokens match, the one on the line that best matches the row's name gives the source box, so a common
value such as 1.00 points at the right row.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from rapidfuzz import fuzz

from app.checks.numbers import numbers_in_text, parse_number
from app.models.internal import BBox, PageText

CONFUSIONS = {frozenset(p) for p in ("17", "08", "56", "38", "14")}

GROUNDED, WEAK, UNGROUNDED = "grounded", "weakly_grounded", "ungrounded"


@dataclass(frozen=True)
class Token:
    value: Decimal
    text: str
    line_no: int
    bbox: BBox


@dataclass(frozen=True)
class Grounding:
    status: str
    bbox: BBox | None = None


def page_tokens(page: PageText) -> list[Token]:
    """Number tokens per word, plus numbers split by spaces inside a line ("1, 017.71" -> also "1,017.71")."""
    out = []
    for i, line in enumerate(page.lines):
        for word in line.words:
            for value, text in numbers_in_text(word.text):
                out.append(Token(abs(value), text, i, word.bbox))
        for a, b in zip(line.words, line.words[1:]):  # OCR sometimes splits "1, 017.71" or "₹ 2,650"
            joined = parse_number(a.text + b.text)
            if joined is not None:
                out.append(Token(abs(joined), a.text + b.text, i, BBox.union([a.bbox, b.bbox])))
    return out


def _digits(value: Decimal) -> str:
    return f"{abs(value):.2f}"


def near(a: Decimal, b: Decimal) -> bool:
    """One digit differs, by a known OCR confusion pair."""
    da, db = _digits(a), _digits(b)
    if len(da) != len(db):
        return False
    diffs = [(x, y) for x, y in zip(da, db) if x != y]
    return len(diffs) == 1 and frozenset(diffs[0]) in CONFUSIONS


def _value_digits(value: Decimal) -> str:
    """Digits as a bill would write them in Rs/Ps columns: 110.00 -> "110", 194.39 -> "19439"."""
    q = abs(value).quantize(Decimal("0.01"))
    rupees, paise = f"{q:.2f}".split(".")
    return rupees if paise == "00" else rupees + paise


def glued(value: Decimal, token: Token) -> bool:
    """OCR runs Rs and Ps columns, or a neighbouring cell, into one number on handwritten bills (sample 11): "1100"
    for Rs 110 | Ps 0, "128228." for Exp 1/28 | Rs 228. The value's digits must start the token followed only by
    paise zeros, or end it; at least three digits, so short common numbers never match this way."""
    want = _value_digits(value)
    have = re.sub(r"\D", "", token.text)
    if len(want) < 3 or len(have) <= len(want):
        return False
    rest_after = have[len(want):] if have.startswith(want) else None
    return (rest_after is not None and len(rest_after) <= 2 and set(rest_after) == {"0"}) or have.endswith(want)


def ground(value: Decimal | None, tokens: list[Token], page: PageText, item_name: str = "") -> Grounding | None:
    if value is None:
        return None
    target = abs(value)
    exact = [t for t in tokens if t.value == target]
    if exact:
        return Grounding(GROUNDED, _best(exact, page, item_name).bbox)
    close = [t for t in tokens if near(t.value, target)]
    if close:
        return Grounding(WEAK, _best(close, page, item_name).bbox)
    stuck = [t for t in tokens if glued(target, t)]
    if stuck:
        return Grounding(WEAK, _best(stuck, page, item_name).bbox)
    return Grounding(UNGROUNDED)


def confirm_by_total(lines: list[dict], reconciled: bool, total_grounded: bool, summed: set[str]) -> None:
    """Owner's decision 2026-12-04: when a bill adds up exactly to a printed total that is itself on the page, and
    exactly one line's amount could not be found on the page (its quantity and rate, if any, were), that amount is
    the only one that makes the sum work, so the total confirms it. The line is flagged `confirmed_by_total`
    instead of `ungrounded_value` (confidence 0.7, not flagged). Two or more unconfirmed amounts stay flagged, and
    so does a line that is not part of the reconciled sum (`summed`: the line_ids added up against the total)."""
    if not (reconciled and total_grounded):
        return
    unconfirmed = [ln for ln in lines if "ungrounded_value" in ln["flags"]]
    if len(unconfirmed) != 1:
        return
    ln = unconfirmed[0]
    g = ln.get("grounding", {})
    if ln["line_id"] not in summed or g.get("item_amount") != UNGROUNDED or any(g.get(f) == UNGROUNDED for f in ("item_quantity", "item_rate")):
        return
    ln["flags"] = [f for f in ln["flags"] if f != "ungrounded_value"] + ["confirmed_by_total"]
    g["item_amount"] = "confirmed_by_total"


def _best(tokens: list[Token], page: PageText, item_name: str) -> Token:
    if len(tokens) == 1 or not item_name:
        return tokens[0]
    name = item_name.lower()
    return max(tokens, key=lambda t: fuzz.partial_ratio(name, page.lines[t.line_no].text.lower()))
