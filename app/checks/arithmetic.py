"""Arithmetic checks (lld.md §8.5, counting rules R4, R7, R8). Pure functions. Values are never adjusted to make
a bill balance; a mismatch is reported with its difference (R8)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal("0")
RATE_ROUNDING = Decimal("0.005")  # a rate printed to 2 decimals can be off by half a paisa per unit


def row_math_ok(quantity: Decimal | None, rate: Decimal | None, amount: Decimal | None, gross: Decimal | None,
                discount: Decimal | None, tol: Decimal) -> bool | None:
    """rate × quantity = amount, allowing for a printed discount or Gross/Net pair. None when not checkable."""
    if amount is None:
        return None
    if gross is not None and discount is not None and abs(gross - abs(discount) - amount) <= tol:
        if quantity is None or rate is None:
            return True
    if quantity is None or rate is None:
        return None
    product = quantity * rate
    allowed = tol + abs(quantity) * RATE_ROUNDING
    for expected in (amount, gross, amount + abs(discount) if discount is not None else None):
        if expected is not None and abs(abs(product) - abs(expected)) <= allowed:
            return True
    return False


@dataclass(frozen=True)
class Printed:
    subtotal: Decimal | None = None
    discount: Decimal | None = None  # positive: the amount taken off
    tax: Decimal | None = None
    round_off: Decimal | None = None  # signed as it affects the total
    grand_total: Decimal | None = None


@dataclass(frozen=True)
class Reconciliation:
    status: str  # passed | mismatch | not_checkable
    difference: Decimal | None
    reason: str
    tax_mode: str  # inclusive | exclusive | unknown


def reconcile_bill(top_level_sum: Decimal, printed: Printed, tol: Decimal) -> Reconciliation:
    """Try the tax-inclusive and tax-exclusive formulas (R4); report the one that reconciles, or the closest."""
    total = printed.grand_total
    if total is None:  # R7: a partial bill is never reconciled against a subtotal or an invented total
        return Reconciliation("not_checkable", None, "no printed grand total (partial document?)", "unknown")
    discount = printed.discount or ZERO
    round_off = printed.round_off or ZERO
    formulas = {"inclusive": top_level_sum - discount + round_off}
    if printed.tax is not None:
        formulas["exclusive"] = top_level_sum + printed.tax - discount + round_off
    if round_off:  # bills often print "Round Off 0.18" without the minus it applies with
        formulas["inclusive, round-off subtracted"] = top_level_sum - discount - round_off
        if printed.tax is not None:
            formulas["exclusive, round-off subtracted"] = top_level_sum + printed.tax - discount - round_off
    diffs = {mode: total - value for mode, value in formulas.items()}
    label = min(diffs, key=lambda m: (abs(diffs[m]), m != "inclusive"))
    diff, mode = diffs[label], label.split(",")[0]
    if abs(diff) <= tol:
        return Reconciliation("passed", diff, f"lines reconcile with the printed total ({mode} of tax"
                              + ("; round-off applied as a deduction)" if "subtracted" in label else ")"), mode)
    if printed.round_off is None and total == total.to_integral_value() and abs(diff) < Decimal("0.50"):
        return Reconciliation("passed", diff, f"lines reconcile after implicit rounding of {diff}", mode)
    return Reconciliation("mismatch", diff, f"lines differ from the printed total by {diff} (closest: {mode} of tax)",
                          "unknown")


def section_status(extracted: Decimal, printed: Decimal | None, tol: Decimal) -> str:
    if printed is None:
        return "not_checkable"
    return "passed" if abs(extracted - printed) <= tol else "mismatch"
