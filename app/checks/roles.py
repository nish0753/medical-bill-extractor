"""Roles: each rupee counted once (lld.md §8.6, counting rules R1, R2, R5). Pure functions over the contract dict.

Runs after assembly. Lines arrive `billable`, or `breakdown` of the row above them when the model saw them
indented. Then:

R2, parents and children
  Children printed beneath a parent are `breakdown`. A page break loses the indent (each batch is read fresh), so
  rows at the top of the next page join the last parent when, and only when, they make its children add up to the
  parent exactly. Children worth more than their parent go back to `billable` (the indent was layout); children
  worth less flag the parent `children_mismatch`.

  Children the model did not indent at all are found by arithmetic: a line with a rate, followed by rate-less
  lines that add up exactly to it.

R1, summary and detail
  A. A line whose amount equals another bill's printed grand total is that bill's summary (sample 14's PHARMACY
     CHARGES = the pharmacy bill): `summary`, covered by that bill.
  B. Detail without a total of its own, next to a summary bill whose own lines add up (samples 4, 10): the money is
     already in the summary bill's total. If the detail is complete (every summary line is matched by a detail
     section with exactly its amount), the summary lines become `summary` and the detail stays `billable`.
     Otherwise the summary lines stay `billable` and the detail becomes `breakdown` of the matching summary line
     (or of the summary bill). The detail is merged into the summary bill.

R5: negative amounts stay `billable` (assembly flags them `negative_return`).
"""
from __future__ import annotations

import re
from decimal import Decimal

from rapidfuzz import fuzz

ZERO = Decimal("0")
NAME_MATCH = 80  # token-set ratio for a summary line name vs a detail section name


def _d(x) -> Decimal:
    return Decimal(str(x)) if x is not None else ZERO


def _name(s: str | None) -> str:
    s = re.sub(r"\(.*?\)", " ", (s or "").lower())  # "Consultation(999311 )" -> "consultation"
    s = re.sub(r"\b(charges?|total|bill)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def apply_roles(doc: dict, tol: Decimal) -> dict:
    for bill in doc["bills"]:
        _continue_children(bill["lines"], tol)
        _children_by_sum(bill["lines"], tol)
        _flag_children(bill["lines"], tol)
    _bill_summaries(doc, tol)
    _summary_and_detail(doc, tol)
    for bill in doc["bills"]:
        bill["extracted"]["billable_sum"] = float(sum((_d(ln["item_amount"]) for ln in bill["lines"]
                                                       if ln["role"] == "billable"), ZERO))
    return doc


# --- R2 ------------------------------------------------------------------------------------------------------------
def _children(lines: list[dict], parent_id: str) -> list[dict]:
    return [ln for ln in lines if ln.get("parent_line_id") == parent_id]


def _continue_children(lines: list[dict], tol: Decimal) -> None:
    by_id = {ln["line_id"]: i for i, ln in enumerate(lines)}
    parents = [ln for ln in lines if _children(lines, ln["line_id"])]
    for parent in parents:
        kids = _children(lines, parent["line_id"])
        missing = _d(parent["item_amount"]) - sum((_d(k["item_amount"]) for k in kids), ZERO)
        if missing <= tol:
            continue
        last = by_id[kids[-1]["line_id"]]
        nxt = last + 1
        if nxt >= len(lines) or lines[nxt]["page_no"] == lines[last]["page_no"]:
            continue  # only a page break loses the indent
        run, total = [], ZERO
        for ln in lines[nxt:]:
            if ln["role"] != "billable" or _children(lines, ln["line_id"]):
                break
            run.append(ln)
            total += _d(ln["item_amount"])
            if abs(total - missing) <= tol or total > missing + tol:
                break
        if run and abs(total - missing) <= tol:
            for ln in run:
                ln.update(role="breakdown", covered_by=[parent["line_id"]], parent_line_id=parent["line_id"])


def _children_by_sum(lines: list[dict], tol: Decimal) -> None:
    """Children the model did not indent (sample 13, page 5): a line that prints a rate, followed on the same page
    by a run of lines without a rate whose amounts add up exactly to it (in size: a return's children are printed
    positive). The run is the whole stretch up to the next line with a rate, so a partial sum never qualifies."""
    i = 0
    while i < len(lines):
        parent = lines[i]
        j = i + 1
        while j < len(lines) and lines[j]["item_rate"] is None and lines[j]["page_no"] == parent["page_no"] \
                and lines[j]["role"] == "billable" and not _children(lines, lines[j]["line_id"]):
            j += 1
        run = lines[i + 1:j]
        if (run and parent["role"] == "billable" and parent["item_rate"] is not None
                and parent["item_amount"] is not None and not _children(lines, parent["line_id"])
                and all(ln["item_amount"] is not None for ln in run)
                and abs(sum((abs(_d(ln["item_amount"])) for ln in run), ZERO) - abs(_d(parent["item_amount"]))) <= tol):
            for ln in run:
                ln.update(role="breakdown", covered_by=[parent["line_id"]], parent_line_id=parent["line_id"])
            i = j
        else:
            i += 1


def _flag_children(lines: list[dict], tol: Decimal) -> None:
    """Children worth more than their parent were never its breakdown: the indent was layout (sample 14 indents a
    whole table under its first row), so they go back to `billable`. Children worth less are an incomplete
    breakdown: they stay, and the parent is flagged `children_mismatch`. Sizes are compared, since a return's
    children are printed positive."""
    for parent in lines:
        kids = _children(lines, parent["line_id"])
        if not kids:
            continue
        total = sum((abs(_d(k["item_amount"])) for k in kids), ZERO)
        target = abs(_d(parent["item_amount"]))
        if total > target + tol:
            for k in kids:
                k.update(role="billable", covered_by=[], parent_line_id=None)
        elif target - total > tol and "children_mismatch" not in parent["flags"]:
            parent["flags"].append("children_mismatch")


# --- R1 ------------------------------------------------------------------------------------------------------------
def _bill_summaries(doc: dict, tol: Decimal) -> None:
    """Case A: a line equal to another bill's grand total summarises that bill."""
    totals = {b["bill_id"]: _d(b["printed"]["grand_total"]) for b in doc["bills"]
              if b["printed"]["grand_total"] is not None and b["lines"]}
    for bill in doc["bills"]:
        for ln in bill["lines"]:
            if ln["role"] != "billable" or ln["item_amount"] is None or ln["item_quantity"] is not None:
                continue
            for other, total in totals.items():
                if other != bill["bill_id"] and total > 0 and abs(_d(ln["item_amount"]) - total) <= tol:
                    ln.update(role="summary", covered_by=[other])
                    break


def _self_consistent(bill: dict, tol: Decimal) -> bool:
    top = sum((_d(ln["item_amount"]) for ln in bill["lines"] if ln["role"] != "breakdown"), ZERO)
    p = bill["printed"]
    return bill["reconciliation"]["status"] == "passed" or any(
        v is not None and abs(top - _d(v)) <= tol for v in (p["subtotal"], p["grand_total"]))


def _summary_and_detail(doc: dict, tol: Decimal) -> None:
    """Case B: detail bills without a total, next to a summary bill that adds up."""
    summaries = [b for b in doc["bills"] if b["printed"]["grand_total"] is not None and b["lines"]
                 and _self_consistent(b, tol)]
    if not summaries:
        return
    for detail in [b for b in doc["bills"] if b["printed"]["grand_total"] is None and b["lines"]]:
        target = _nearest(summaries, detail)
        heads = [ln for ln in target["lines"] if ln["role"] == "billable" and ln["item_quantity"] is None]
        if not heads:
            continue
        groups: dict[str, list[dict]] = {}
        for ln in detail["lines"]:
            if ln["role"] == "billable":
                groups.setdefault(ln["section"] or "", []).append(ln)
        match = {}
        for section, group in groups.items():
            best = max(heads, key=lambda h: fuzz.token_set_ratio(_name(h["item_name"]), _name(section)))
            if section and fuzz.token_set_ratio(_name(best["item_name"]), _name(section)) >= NAME_MATCH:
                match[section] = best
        if not match:
            continue  # nothing ties this detail to the summary bill: leave both as they are
        sums = {section: sum((_d(ln["item_amount"]) for ln in groups[section]), ZERO) for section in match}
        complete = len(match) == len(groups) and {id(h) for h in match.values()} == {id(h) for h in heads} and all(
            abs(sums[s] - _d(h["item_amount"])) <= tol for s, h in match.items())
        if complete:
            for section, head in match.items():
                head.update(role="summary", covered_by=[ln["line_id"] for ln in groups[section]])
        else:
            for section, group in groups.items():
                head = match.get(section)
                for ln in group:
                    ln.update(role="breakdown", covered_by=[head["line_id"] if head else target["bill_id"]],
                              parent_line_id=head["line_id"] if head else None)
        _merge(target, detail)


def _nearest(summaries: list[dict], detail: dict) -> dict:
    first = min(detail["page_nos"])
    before = [b for b in summaries if max(b["page_nos"]) <= first]
    return before[-1] if before else summaries[0]


def _merge(target: dict, detail: dict) -> None:
    """The detail pages belong to the summary bill (one bill, as printed)."""
    target["lines"].extend(detail["lines"])
    target["page_nos"] = sorted(set(target["page_nos"]) | set(detail["page_nos"]))
    target["sections"].extend(detail["sections"])
    detail["lines"], detail["sections"] = [], []
    detail["merged_into"] = target["bill_id"]
