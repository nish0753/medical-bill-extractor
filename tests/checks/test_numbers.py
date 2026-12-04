from decimal import Decimal as D

import pytest

from app.checks.numbers import numbers_in_text, parse_number


@pytest.mark.parametrize("text,value", [
    ("1,017.71", D("1017.71")), ("1,00,000.00", D("100000.00")), ("100,000.00", D("100000.00")),
    ("₹ 2,650.00", D("2650.00")), ("Rs. 500/-", D("500")), ("INR 1500", D("1500")), ("(250.00)", D("-250.00")),
    ("-30.00", D("-30.00")), ("30.00-", D("-30.00")), ("0.00", D("0.00")), ("−5", D("-5")),
])
def test_parses(text, value):
    assert parse_number(text) == value


@pytest.mark.parametrize("text", [None, "", "abc", "12,34", "1.2.3", "1,0000.00"])
def test_rejects(text):
    assert parse_number(text) is None


def test_numbers_in_text_keeps_printed_form():
    found = numbers_in_text("CONSULTATION 1 2,650.00 (30.00)")
    assert (D("2650.00"), "2,650.00") in found and (D("-30.00"), "(30.00)") in found
