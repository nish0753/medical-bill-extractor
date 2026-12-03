"""Group words into visual lines by vertical overlap (lld.md §3.2). Shared by the PDF text layer and OCR."""
from __future__ import annotations

from collections.abc import Iterable

from app.models.internal import BBox, TextLine, Word

SAME_LINE_OVERLAP = 0.5  # share of the shorter box's height two words must share to sit on one line


def group_lines(words: Iterable[Word], min_overlap: float = SAME_LINE_OVERLAP) -> tuple[TextLine, ...]:
    """Lines top to bottom, words left to right. A word joins the open line it overlaps most vertically
    (at least `min_overlap`); otherwise it starts a new line. Words are visited top to bottom."""
    groups: list[tuple[BBox, list[Word]]] = []
    for word in sorted(words, key=lambda w: ((w.bbox.y0 + w.bbox.y1) / 2, w.bbox.x0)):
        best, best_overlap = None, min_overlap
        for i, (box, _) in enumerate(groups):
            overlap = box.vertical_overlap(word.bbox)
            if overlap >= best_overlap:
                best, best_overlap = i, overlap
        if best is None:
            groups.append((word.bbox, [word]))
        else:
            box, members = groups[best]
            members.append(word)
            # Keep the line's band from the first word's height so a tall word can't swallow the next line.
            groups[best] = (BBox(x0=min(box.x0, word.bbox.x0), y0=box.y0,
                                 x1=max(box.x1, word.bbox.x1), y1=box.y1), members)
    lines = [TextLine.from_words(members) for _, members in groups]
    return tuple(sorted(lines, key=lambda line: (line.bbox.y0, line.bbox.x0)))
