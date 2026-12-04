"""Printed number text -> Decimal (lld.md §8.1). Pure functions.

Accepts Indian (1,00,000.00) and Western (100,000.00) grouping; strips ₹, Rs, Rs., INR, spaces and a trailing
'/-'; '(123.00)', '-123' and a trailing '-' are negative. Empty text is None; text that is not one number is None
(the caller flags it).
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_CURRENCY = re.compile(r"(?i)^(?:₹|rs\.?|inr)\s*|\s*(?:₹|rs\.?|inr)$")
_GROUPED = re.compile(r"^\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d+)?$|^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_PLAIN = re.compile(r"^\d+(?:\.\d+)?$|^\.\d+$")


def parse_number(text: str | None) -> Decimal | None:
    if text is None:
        return None
    s = text.strip().replace("−", "-")
    if s.endswith("/-"):
        s = s[:-2].strip()
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()
    s = _CURRENCY.sub("", s).strip()
    if s.startswith("-"):
        negative, s = True, s[1:].strip()
    elif s.endswith("-"):
        negative, s = True, s[:-1].strip()
    if s.startswith("+"):
        s = s[1:].strip()
    s = _CURRENCY.sub("", s).replace(" ", "")
    if s.endswith(".") and s[:-1].replace(",", "").isdigit():
        s = s[:-1]  # "228." (handwritten)
    if not s:
        return None
    if "," in s:
        if not _GROUPED.match(s):
            return None
        s = s.replace(",", "")
    elif not _PLAIN.match(s):
        return None
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


_TOKEN = re.compile(r"\(?[-₹]?\d[\d,]*(?:\.\d+)?\)?-?")


def numbers_in_text(text: str) -> list[tuple[Decimal, str]]:
    """Every number-looking token in a stretch of text, with the token as printed."""
    out = []
    for m in _TOKEN.finditer(text):
        token = m.group(0).rstrip(",")
        if token.endswith("-") and not token.startswith("("):
            token = token[:-1]  # "100-200" ranges and "12-Nov": keep the number, not a fake negative
        value = parse_number(token)
        if value is not None:
            out.append((value, token))
    return out
