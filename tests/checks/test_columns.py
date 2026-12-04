from decimal import Decimal as D

from app.checks.columns import cells_of, choose_amount_header, header_kind, row_values
from app.models.llm_io import Cell


def cells(**kw):
    return cells_of([Cell(header=h.replace("_", " "), text=t) for h, t in kw.items()])


def test_header_kinds():
    assert [header_kind(h) for h in ("Qty", "Rate", "MRP", "Net Amt", "Gross Amount", "Disc", "GST %", "Amount")] == \
        ["quantity", "rate", "rate", "amount", "amount", "discount", "skip", "amount"]


def test_net_beats_gross_when_subtotal_agrees():
    rows = [cells(Qty="1", Rate="100.00", Gross="100.00", Net="90.00"),
            cells(Qty="2", Rate="50.00", Gross="100.00", Net="90.00")]
    assert choose_amount_header(rows, [([0, 1], D("180.00"))]) == "net"


def test_subtotals_decide_even_against_preference():
    rows = [cells(Gross="100.00", Net="90.00"), cells(Gross="100.00", Net="90.00")]
    assert choose_amount_header(rows, [([0, 1], D("200.00"))]) == "gross"


def test_all_zero_column_is_ignored():
    rows = [cells(Amount="0.00", Company_Amount="500.00"), cells(Amount="0.00", Company_Amount="250.00")]
    assert choose_amount_header(rows, []) == "company amount"


def test_row_values_and_fallback():
    v = row_values(cells(Qty="2", Rate="50.00", Gross="100.00", Disc="10.00", Net="90.00"), "net")
    assert (v.quantity, v.rate, v.amount, v.gross_amount, v.discount_amount) == \
        (D("2"), D("50.00"), D("90.00"), D("100.00"), D("10.00"))
    v = row_values(cells(Qty="1", Total="70.00"), "net")  # no Net cell on this row: last amount-like number
    assert v.amount == D("70.00") and v.amount_header == "total"


def test_rupees_and_paise_columns_are_one_amount():
    v = row_values(cells(Qty="200", Rs="228.", Ps="1"), "amount")
    assert v.amount == D("228") and v.quantity == D("200")
    assert row_values(cells(Rs="194", Ps="39"), "amount").amount == D("194.39")
    assert row_values(cells(Rs="310", Ps="0"), "amount").amount == D("310")
