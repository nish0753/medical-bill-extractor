"""Build tiny PDFs with a real text layer for tests (Pillow can only make image-only PDFs).

Each page is a list of `Text(x, y, string, hidden=False)` in PDF points from the top-left corner of a
612 x 792 page (US Letter, like samples 9 and 10). `hidden=True` uses render mode 3 (invisible text).
"""
from __future__ import annotations

from dataclasses import dataclass

WIDTH, HEIGHT = 612, 792


@dataclass(frozen=True)
class Text:
    x: float
    y: float  # from the top, like pdfplumber's `top`
    s: str
    hidden: bool = False
    size: float = 10


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[list[Text]], rotate: int = 0) -> bytes:
    objects: list[bytes] = []
    n_pages = len(pages)
    font_id = 3 + 2 * n_pages
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, texts in enumerate(pages):
        ops = []
        for t in texts:
            mode = 3 if t.hidden else 0
            ops.append(f"BT /F1 {t.size} Tf {mode} Tr {t.x} {HEIGHT - t.y - t.size} Td ({_escape(t.s)}) Tj ET")
        stream = "\n".join(ops).encode("latin-1")
        rot = f" /Rotate {rotate}" if rotate else ""
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {WIDTH} {HEIGHT}]{rot} "
                       f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode())
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def table_rows(n: int, top: float = 100, first: str = "ITEM") -> list[Text]:
    """`n` bill rows of 4 words each: name, qty, rate, amount."""
    rows = []
    for i in range(n):
        y = top + 20 * i
        rows += [Text(72, y, f"{first}{i}"), Text(300, y, "1.00"), Text(380, y, f"{100 + i}.00"),
                 Text(480, y, f"{100 + i}.00")]
    return rows
