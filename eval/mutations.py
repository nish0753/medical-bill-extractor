"""Injected-error tests (lld.md §11.4, P6): break correct answer-key documents on purpose and see whether the checks
alone (no model) flag them.

    python -m eval.mutations [--split dev] [--per-doc 15]

Each dev answer-key document is first re-checked unchanged; documents the checks already flag (a bill whose own
arithmetic is wrong, R8, or handwriting OCR can't read) can't show a catch and are listed separately. Then each
error type is applied to up to `--per-doc` lines per document, one error per copy. A copy is caught when its status
becomes `flagged`. Target (M3): every type caught at least 95% of the time.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
KEY_DIR = REPO.parent / "TRAINING_SAMPLES_extracted" / "v2"
PDFS = REPO.parent / "TRAINING_SAMPLES"
TARGET = 0.95


def _billable(doc):
    return [(bi, li) for bi, b in enumerate(doc["bills"]) for li, ln in enumerate(b["lines"]) if ln["role"] == "billable"
            and ln["item_amount"] not in (None, 0)]


def _change_digit(value: float) -> float:
    """Change one digit of the amount to a digit that is not a known OCR confusion of it."""
    from app.checks.grounding import CONFUSIONS
    text = f"{abs(value):.2f}"
    for i, ch in enumerate(text):
        if ch.isdigit() and ch != "0":
            for step in (2, 3, 4):
                new = str((int(ch) + step) % 10)
                if frozenset((ch, new)) not in CONFUSIONS and not (i == 0 and new == "0"):
                    out = float(text[:i] + new + text[i + 1:])
                    return -out if value < 0 else out
    return value + 11.0


def mutate(doc: dict, kind: str, target: tuple[int, int], rnd: random.Random) -> dict | None:
    d = copy.deepcopy(doc)
    bi, li = target
    lines = d["bills"][bi]["lines"]
    ln = lines[li]
    if kind == "digit_change":
        ln["item_amount"] = _change_digit(ln["item_amount"])
    elif kind == "dropped_row":
        del lines[li]
    elif kind == "duplicated_row":
        dup = copy.deepcopy(ln)
        dup["line_id"] += "-dup"
        lines.insert(li + 1, dup)
    elif kind == "invented_row":
        fake = copy.deepcopy(ln)
        fake.update(line_id=ln["line_id"] + "-new", item_name="INVENTED ITEM", item_quantity=None, item_rate=None,
                    item_amount=round(rnd.uniform(100, 5000), 2), covered_by=[], parent_line_id=None)
        lines.insert(li + 1, fake)
    elif kind == "column_swap":
        if ln.get("gross_amount") in (None, ln["item_amount"]):
            return None
        ln["item_amount"] = ln["gross_amount"]
    elif kind == "name_shift":
        if li + 1 >= len(lines) or lines[li + 1]["item_name"] == ln["item_name"]:
            return None
        ln["item_name"], lines[li + 1]["item_name"] = lines[li + 1]["item_name"], ln["item_name"]
    elif kind == "role_error":
        others = [(b, i) for b, bill in enumerate(d["bills"]) for i, x in enumerate(bill["lines"])
                  if x["role"] in ("summary", "breakdown")]
        if not others:
            return None
        b, i = others[rnd.randrange(len(others))]
        d["bills"][b]["lines"][i]["role"] = "billable"
    return d


KINDS = ("digit_change", "dropped_row", "duplicated_row", "invented_row", "column_swap", "name_shift", "role_error")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", default="dev")
    ap.add_argument("--per-doc", type=int, default=15)
    args = ap.parse_args(argv)
    sys.path.insert(0, str(REPO))
    from app.checks.recheck import recheck
    from app.core.settings import load_settings
    from app.pipeline.ingest import ingest
    from app.runner import page_texts

    settings = load_settings()
    splits = yaml.safe_load((REPO / "eval" / "splits.yaml").read_text())
    docs = splits[args.split]
    rnd = random.Random(20261204)
    results = {k: [0, 0] for k in KINDS}  # caught, tried
    per_doc, skipped = {}, {}
    for n in docs:
        key = json.loads((KEY_DIR / f"train_sample_{n}.json").read_text())
        for b in key["bills"]:
            for ln in b["lines"]:
                ln.setdefault("flags", [])
        texts = page_texts(ingest((PDFS / f"train_sample_{n}.pdf").read_bytes(), settings), settings)
        clean = recheck(copy.deepcopy(key), texts, settings.money_tol)
        if clean["status"] != "passed":
            skipped[n] = clean["status_reasons"][:2]
            continue
        targets = _billable(key)
        rnd.shuffle(targets)
        per_doc[n] = {}
        for kind in KINDS:
            caught = tried = 0
            for target in targets[: args.per_doc]:
                broken = mutate(key, kind, target, rnd)
                if broken is None:
                    continue
                tried += 1
                caught += recheck(broken, texts, settings.money_tol)["status"] == "flagged"
            results[kind][0] += caught
            results[kind][1] += tried
            per_doc[n][kind] = f"{caught}/{tried}" if tried else "n/a"
        print(f"sample {n}: " + ", ".join(f"{k} {v}" for k, v in per_doc[n].items()), flush=True)

    md = [f"# Injected-error tests ({args.split})", "", f"- Date: {date.today().isoformat()}",
          f"- Up to {args.per_doc} lines per document and error type; caught = the document becomes `flagged`.",
          f"- Target: {TARGET:.0%} per type (lld.md §11.4).", "", "| Error type | Caught | Rate | Target met |",
          "|---|---|---|---|"]
    for kind, (caught, tried) in results.items():
        rate = caught / tried if tried else None
        md.append(f"| {kind} | {caught}/{tried} | {'n/a' if rate is None else f'{rate:.1%}'} | "
                  f"{'n/a' if rate is None else ('yes' if rate >= TARGET else 'no')} |")
    md += ["", "## Per document", "", "| Sample | " + " | ".join(KINDS) + " |", "|---" * (len(KINDS) + 1) + "|"]
    md += [f"| {n} | " + " | ".join(v[k] for k in KINDS) + " |" for n, v in per_doc.items()]
    if skipped:
        md += ["", "## Not measurable (the unchanged answer key is already flagged)", ""]
        md += [f"- sample {n}: {'; '.join(r)}" for n, r in skipped.items()]
    out = REPO / "eval" / "reports" / f"{date.today().isoformat()}_mutations-{args.split}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n")
    print("\n".join(md[6:6 + len(KINDS) + 2]))
    print(f"Report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
