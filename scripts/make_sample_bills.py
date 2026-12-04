"""Make the synthetic sample bills offered on the product page (app/static/samples/).

Every hospital, person, address and number here is made up, and each page carries a "SAMPLE BILL" mark. The
real training bills hold patient details and must never be served. The arithmetic is computed here, so each
sample adds up exactly (rows, sections, tax, round-off, totals) and works as a known-good test.

    .venv/bin/python scripts/make_sample_bills.py
"""
from __future__ import annotations

import random
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "app" / "static" / "samples"
FONT_DIRS = [Path("/System/Library/Fonts/Supplemental"), Path("/usr/share/fonts/truetype/dejavu")]
D = Decimal
CENT = D("0.01")


def font(size: int, bold: bool = False):
    names = (["Arial Bold.ttf", "DejaVuSans-Bold.ttf"] if bold else ["Arial.ttf", "DejaVuSans.ttf"])
    for folder in FONT_DIRS:
        for name in names:
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default(size)


def money(x: Decimal) -> str:
    """Indian grouping: 1,23,456.00"""
    x = x.quantize(CENT, ROUND_HALF_UP)
    sign = "-" if x < 0 else ""
    whole, frac = f"{abs(x):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups) + "," + tail
    return f"{sign}{whole}.{frac}"


class Page:
    """An A4 page at 150 DPI (1240 x 1754) with a simple text-and-rules layout."""

    W, H = 1240, 1754

    def __init__(self):
        self.img = Image.new("RGB", (self.W, self.H), "white")
        self.d = ImageDraw.Draw(self.img)
        self.y = 70

    def text(self, x, s, size=22, bold=False, anchor="la", fill="black", y=None):
        self.d.text((x, self.y if y is None else y), s, font=font(size, bold), fill=fill, anchor=anchor)

    def rule(self, gap=14, width=2):
        self.d.line((70, self.y + gap // 2, self.W - 70, self.y + gap // 2), fill="black", width=width)
        self.y += gap

    def mark(self):
        mark = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        md = ImageDraw.Draw(mark)
        md.text((self.W // 2, self.H // 2), "SAMPLE BILL", font=font(150, True), fill=(200, 40, 40, 38), anchor="mm")
        mark = mark.rotate(30, center=(self.W // 2, self.H // 2))
        self.img = Image.alpha_composite(self.img.convert("RGBA"), mark).convert("RGB")
        self.d = ImageDraw.Draw(self.img)
        self.d.text((self.W // 2, self.H - 50), "Synthetic sample for testing. Not a real bill, hospital or patient.",
                    font=font(18), fill=(120, 120, 120), anchor="mm")


def header(p: Page, name: str, lines: list[str], title: str):
    p.text(p.W // 2, name, 38, True, "ma")
    p.y += 50
    for line in lines:
        p.text(p.W // 2, line, 20, anchor="ma")
        p.y += 28
    p.y += 6
    p.rule(width=3)
    p.text(p.W // 2, title, 26, True, "ma")
    p.y += 44


def table(p: Page, cols: list[tuple[str, int, str]], rows: list[list[str]], bold_rows: set[int] = frozenset(),
          row_h=34):
    """cols: (header, x, align 'l'|'r'). Right-aligned columns are anchored at x."""
    for head, x, align in cols:
        p.text(x, head, 20, True, "ra" if align == "r" else "la")
    p.y += 30
    p.rule(8, 1)
    for i, row in enumerate(rows):
        for (head, x, align), cell in zip(cols, row):
            p.text(x, cell, 20, i in bold_rows, "ra" if align == "r" else "la")
        p.y += row_h


def totals(p: Page, items: list[tuple[str, str]], x_label=700, x_value=1170, bold_last=True):
    for i, (label, value) in enumerate(items):
        bold = bold_last and i == len(items) - 1
        p.text(x_label, label, 22, bold)
        p.text(x_value, value, 22, bold, "ra")
        p.y += 34


def scanned(img: Image.Image, angle: float, seed: int) -> Image.Image:
    """Make a clean render look like a phone photo/scan: grey paper, slight tilt, blur and noise."""
    rnd = random.Random(seed)
    img = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(236, 233, 226))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    for _ in range(img.size[0] * img.size[1] // 60):
        x, y = rnd.randrange(img.size[0]), rnd.randrange(img.size[1])
        v = rnd.randint(150, 235)
        px[x, y] = (v, v, v)
    return img


# --- 1. Two-page hospital bill (PDF): sections with subtotals, discount, advance -----------------------------
def hospital_bill() -> list[Image.Image]:
    sections = [
        ("ROOM CHARGES", [("Semi-Private Room (per day)", 3, D("2500")), ("Nursing Charges (per day)", 3, D("600")),
                          ("Diet Charges (per day)", 3, D("350"))]),
        ("CONSULTATION", [("Physician Visit - General Medicine", 4, D("700")), ("Specialist Consultation - Cardiology", 1,
                                                                                  D("1200"))]),
        ("LABORATORY", [("Complete Blood Count (CBC)", 2, D("350")), ("Liver Function Test (LFT)", 1, D("650")),
                        ("Serum Electrolytes", 2, D("480")), ("HbA1c", 1, D("520"))]),
        ("RADIOLOGY", [("X-Ray Chest PA View", 1, D("450")), ("Ultrasound Abdomen", 1, D("1400"))]),
        ("PHARMACY & CONSUMABLES", [("Inj. Ceftriaxone 1g", 6, D("62.50")), ("Paracetamol 650mg Tab (strip of 15)", 2,
                                                                              D("31.20")),
                                    ("IV Set with Cannula", 2, D("145.75")), ("Normal Saline 500ml", 4, D("38.40")),
                                    ("Surgical Gloves (pair)", 10, D("12.60"))]),
    ]
    cols = [("S.No", 80, "l"), ("Description", 160, "l"), ("Qty", 790, "r"), ("Rate", 960, "r"), ("Amount", 1170, "r")]
    pages, gross, serial = [], D("0"), 1
    split = 3  # sections on page 1
    for page_no, group in enumerate((sections[:split], sections[split:]), start=1):
        p = Page()
        header(p, "SUNRISE CARE HOSPITAL", ["12 Example Road, Sample Nagar, Pune 411000 (fictional)",
                                            "Phone 020-0000-0000  |  GSTIN: NOT-A-REAL-GSTIN"],
               "IN-PATIENT FINAL BILL" + ("" if page_no == 1 else " (continued)"))
        if page_no == 1:
            for left, right in (("Patient: Demo Patient A", "Bill No: SCH/IP/0001"),
                                ("UHID: SAMPLE-0001", "Bill Date: 05-Jan-2026"),
                                ("Admitted: 02-Jan-2026", "Discharged: 05-Jan-2026")):
                p.text(80, left, 21)
                p.text(1170, right, 21, anchor="ra")
                p.y += 32
            p.rule()
        for name, items in group:
            p.text(80, name, 22, True)
            p.y += 36
            rows, sub = [], D("0")
            for desc, qty, rate in items:
                amt = (rate * qty).quantize(CENT)
                sub += amt
                rows.append([str(serial), desc, str(qty), money(rate), money(amt)])
                serial += 1
            table(p, cols, rows)
            p.text(790, f"{name.title()} Total", 21, True, "ra")
            p.text(1170, money(sub), 21, True, "ra")
            p.y += 48
            gross += sub
        if page_no == 2:
            discount = (gross * D("0.05")).quantize(CENT)
            net = gross - discount
            p.rule()
            totals(p, [("Gross Total", money(gross)), ("Less: Discount (5%)", money(discount)),
                       ("Net Payable", money(net))])
            p.y += 10
            totals(p, [("Advance Paid", money(D("10000"))), ("Balance Due", money(net - D("10000")))], bold_last=False)
        p.text(1170, f"Page {page_no} of 2", 18, anchor="ra", y=p.H - 90)
        p.mark()
        pages.append(p.img)
    return pages


# --- 2. Pharmacy invoice (JPEG, looks scanned): MRP, discount, GST added on top, round-off ---------------------
def pharmacy_bill() -> Image.Image:
    items = [("Amoxicillin 500mg Cap", "AMX2511", "08/27", 10, D("11.80"), 10),
             ("Pantoprazole 40mg Tab", "PNT0932", "11/26", 15, D("8.45"), 10),
             ("Cetirizine 10mg Tab", "CTZ7781", "03/27", 10, D("2.10"), 0),
             ("Cough Syrup 100ml", "CSY4410", "06/26", 1, D("118.00"), 5),
             ("Vitamin D3 60K Cap", "VD36022", "01/27", 4, D("32.50"), 10),
             ("ORS Sachet 21g", "ORS1185", "09/26", 6, D("21.00"), 0),
             ("Crepe Bandage 10cm", "CRB0457", "12/28", 2, D("96.00"), 5)]
    p = Page()
    header(p, "GREENLEAF PHARMACY", ["Shop 4, Demo Market, Example City (fictional)",
                                     "DL No: SAMPLE/DL/000  |  GSTIN: NOT-A-REAL-GSTIN"], "TAX INVOICE")
    p.text(80, "Customer: Demo Customer B", 21)
    p.text(1170, "Inv No: GL-2026-0042   Date: 14-Feb-2026", 21, anchor="ra")
    p.y += 40
    cols = [("Sl", 80, "l"), ("Product", 130, "l"), ("Batch", 500, "l"), ("Exp", 640, "l"), ("Qty", 790, "r"),
            ("MRP", 900, "r"), ("Disc%", 1010, "r"), ("Amount", 1170, "r")]
    rows, sub = [], D("0")
    for i, (name, batch, exp, qty, mrp, disc) in enumerate(items, start=1):
        amt = (mrp * qty * (100 - disc) / 100).quantize(CENT, ROUND_HALF_UP)
        sub += amt
        rows.append([str(i), name, batch, exp, str(qty), money(mrp), str(disc), money(amt)])
    table(p, cols, rows)
    p.rule()
    cgst = (sub * D("0.06")).quantize(CENT, ROUND_HALF_UP)
    sgst = cgst
    before = sub + cgst + sgst
    rounded = before.quantize(D("1"), ROUND_HALF_UP)
    totals(p, [("Sub Total", money(sub)), ("CGST @ 6%", money(cgst)), ("SGST @ 6%", money(sgst)),
               ("Round Off", f"{rounded - before:+.2f}"), ("Net Amount", money(rounded))])
    p.y += 30
    p.text(80, "Thank you. Get well soon!", 20)
    p.mark()
    return scanned(p.img, 1.2, seed=7)


# --- 3. Clinic receipt (PNG): amounts only, no quantity or rate -----------------------------------------------
def clinic_receipt() -> Image.Image:
    items = [("Consultation Fee", D("800")), ("Wound Dressing", D("250")), ("ECG", D("350")),
             ("Injection Administration", D("100"))]
    p = Page()
    header(p, "LOTUS FAMILY CLINIC", ["Plot 7, Sample Colony, Demo Town (fictional)"], "PAYMENT RECEIPT")
    p.text(80, "Received from: Demo Patient C", 21)
    p.text(1170, "Receipt No: LFC-0193   Date: 20-Mar-2026", 21, anchor="ra")
    p.y += 44
    table(p, [("Sl.No", 80, "l"), ("Service", 200, "l"), ("Amount (Rs.)", 1170, "r")],
          [[str(i), n, money(a)] for i, (n, a) in enumerate(items, start=1)], row_h=38)
    p.rule()
    totals(p, [("Total", money(sum((a for _, a in items), D("0"))))])
    p.text(80, "Paid by UPI", 20)
    p.mark()
    return p.img.crop((0, 0, p.W, 900))


def thumb(img: Image.Image, path: Path):
    t = img.copy()
    t.thumbnail((240, 340))
    t.save(path, "PNG", optimize=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pages = hospital_bill()
    pages[0].save(OUT / "hospital-bill.pdf", "PDF", resolution=150, save_all=True, append_images=pages[1:])
    thumb(pages[0], OUT / "hospital-bill.thumb.png")
    ph = pharmacy_bill()
    ph.save(OUT / "pharmacy-invoice.jpg", "JPEG", quality=82)
    thumb(ph, OUT / "pharmacy-invoice.thumb.png")
    cr = clinic_receipt()
    cr.save(OUT / "clinic-receipt.png", "PNG", optimize=True)
    thumb(cr, OUT / "clinic-receipt.thumb.png")
    for f in sorted(OUT.iterdir()):
        print(f"{f.name}: {f.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
