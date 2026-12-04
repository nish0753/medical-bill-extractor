from decimal import Decimal as D

from app.checks.arithmetic import Printed, reconcile_bill, row_math_ok, section_status

TOL = D("0.01")


def test_row_math():
    assert row_math_ok(D("2"), D("50"), D("100"), None, None, TOL) is True
    assert row_math_ok(D("3"), D("33.33"), D("100.00"), None, None, TOL) is True  # rate rounded to 2 decimals
    assert row_math_ok(D("2"), D("50"), D("90"), D("100"), D("10"), TOL) is True  # net after a printed discount
    assert row_math_ok(D("2"), D("50"), D("120"), None, None, TOL) is False
    assert row_math_ok(None, D("50"), D("120"), None, None, TOL) is None
    assert row_math_ok(D("-1"), D("50"), D("-50"), None, None, TOL) is True  # a return


def test_inclusive_and_exclusive():
    assert reconcile_bill(D("1000"), Printed(discount=D("100"), grand_total=D("900")), TOL).tax_mode == "inclusive"
    r = reconcile_bill(D("1000"), Printed(tax=D("180"), grand_total=D("1180")), TOL)
    assert (r.status, r.tax_mode) == ("passed", "exclusive")
    r = reconcile_bill(D("1000"), Printed(tax=D("152.54"), grand_total=D("1000")), TOL)  # GST printed, included
    assert (r.status, r.tax_mode) == ("passed", "inclusive")


def test_round_off_and_implicit_rounding():
    assert reconcile_bill(D("999.60"), Printed(round_off=D("0.40"), grand_total=D("1000")), TOL).status == "passed"
    r = reconcile_bill(D("999.60"), Printed(grand_total=D("1000")), TOL)
    assert r.status == "passed" and "implicit" in r.reason


def test_mismatch_is_reported_not_fixed():
    r = reconcile_bill(D("1262.69"), Printed(grand_total=D("1000")), TOL)
    assert r.status == "mismatch" and r.difference == D("-262.69")


def test_partial():
    assert reconcile_bill(D("500"), Printed(), TOL).status == "not_checkable"
    assert section_status(D("10"), None, TOL) == "not_checkable"
    assert section_status(D("10"), D("10.00"), TOL) == "passed"


def test_round_off_printed_without_its_minus():
    r = reconcile_bill(D("3814.65"), Printed(discount=D("381.46"), tax=D("192.75"), round_off=D("0.18"),
                                             grand_total=D("3433")), TOL)
    assert r.status == "passed" and r.tax_mode == "inclusive"
