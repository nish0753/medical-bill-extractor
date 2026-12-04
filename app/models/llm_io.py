"""What Gemini returns for one batch of pages (lld.md §3.3, lean version §0.1).

The model copies; code decides. Every numeric cell comes back as printed text with its column header, and code
picks which number is the quantity, rate and charged amount (columns.py), parses it (numbers.py) and checks it
against the page text (grounding.py). Classification fields are returned per page instead of by a separate call.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class RowKind(str, Enum):
    ITEM = "item"  # a charged line, including returns, packages and parent rows with breakdowns beneath them
    SECTION_SUBTOTAL = "section_subtotal"  # the printed total of one section or group of rows
    BILL_SUBTOTAL = "bill_subtotal"  # the total of all items before tax, discount and round-off
    TAX = "tax"  # GST, CGST, SGST, service tax...
    DISCOUNT = "discount"
    ROUND_OFF = "round_off"
    GRAND_TOTAL = "grand_total"  # the final amount the bill charges (net payable / bill amount)
    SETTLEMENT = "settlement"  # after the bill total: advance, deposit, paid, refund, balance due, amount in words
    OTHER = "other"  # any other printed row with numbers that is none of the above


class PageType(str, Enum):
    DETAIL = "Bill Detail"
    FINAL = "Final Bill"
    PHARMACY = "Pharmacy"
    OTHER = "Other"


class Cell(BaseModel):
    header: str = Field(description="The column header this number sits under, as printed (e.g. 'Rate', 'Net Amt'). "
                                    "Use '' if the column has no header.")
    text: str = Field(description="The number exactly as printed, including commas, signs and brackets. "
                                  "Never compute, round or reformat it.")


class Row(BaseModel):
    row_kind: RowKind
    serial_no: str | None = Field(default=None, description="The printed serial number of the row, if any")
    date: str | None = Field(default=None, description="The row's date as printed, if the row has one")
    item_name: str = Field(description="The row's description as printed. Join a name wrapped over several "
                                       "lines into one. For total rows, the printed label (e.g. 'Net Payable').")
    numbers: list[Cell] = Field(description="Every numeric cell of the row, left to right, each with its header. "
                                            "Leave out serial numbers, dates, codes and percentages.")
    section: str | None = Field(default=None, description="The section or group heading the row is printed under")
    indent_level: int = Field(default=0, ge=0, description="0 for a top-level row; 1 or more for a row printed "
                                                           "beneath a parent row as its breakdown")
    continues_from_previous_page: bool = False


class PageExtraction(BaseModel):
    image_no: int = Field(ge=1, description="Which image of this request the page is: 1 for the first, 2 for the "
                                            "second")
    page_type: PageType
    starts_new_bill: bool = Field(description="True when a new bill (its own header, bill number or patient block) "
                                              "begins on this page")
    bill_label_hint: str | None = Field(default=None, description="The bill's title or number as printed, e.g. "
                                                                  "'Pharmacy Bill INV-123'")
    is_handwritten: bool = Field(description="True when the line items are handwritten")
    column_headers: list[str] = Field(default_factory=list, description="The line table's column headers in order")
    rows: list[Row] = Field(description="Every printed row of the bill tables, top to bottom, including subtotal, "
                                        "tax, discount, round-off, total and settlement rows")
    section_at_page_end: str | None = None


class BatchExtraction(BaseModel):
    pages: list[PageExtraction] = Field(description="One entry per image, in image order")
