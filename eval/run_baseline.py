"""Run the current (pre-redesign) pipeline on every training sample and save its API responses (M0 baseline).

    python -m eval.run_baseline --out eval/outputs/baseline-legacy [--only 3 7] [--force] [--pause 20]
    python -m eval.run_baseline --out eval/outputs/cord-legacy --inputs ../EXTERNAL_DATASETS/cord/images
    python -m eval.run_baseline --out eval/outputs/qwen36-legacy --backend qwen-modal --budget-usd 15 --gpu-rate 6.25
    python -m eval.run_baseline --out eval/outputs/qwen36-self --backend modal-vllm --budget-usd 10 --gpu-rate 4
    python -m eval.run_baseline --out eval/outputs/lean-m2 --pipeline new     # the lean pipeline (app/runner.py)

`--pipeline new` saves the contract document (score with `run_eval --format contract`); a failed run saves
{"status": "failed", "error": ...}. Gemini answers and OCR are cached in DATA_DIR, so re-runs cost no quota.

Backends: `gemini` (the app as it is) or `qwen-modal` (same pipeline, model call sent to a Modal endpoint;
env TOKENID / TOKEN_SECRET (Modal proxy-auth token); QWEN_BASE_URL; optional QWEN_MODEL) or `modal-vllm`
(our own deploy, serving/modal_vllm.py; same token; MODAL_VLLM_BASE_URL = the deploy URL + /v1; optional
MODAL_VLLM_MODEL, default medical-bill). See eval/backends.py.
--budget-usd stops the run once (elapsed time x --gpu-rate) passes the budget: a dedicated GPU endpoint
bills for time while it is up, not per request.

Calls app.extractor.extract_bill_data and app.main.build_response, i.e. exactly what
POST /extract-from-file returns, without starting the server. Needs GOOGLE_API_KEY (env or .env).
Existing outputs are skipped unless --force, so an interrupted run (quota) can be resumed.
Both splits are run; run_eval keeps the test split to aggregates.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PDFS = REPO.parent / "TRAINING_SAMPLES"


MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
OCR_BENCH = REPO / "eval" / "outputs" / "ocr-bench"
_ocr_pages: dict[str, dict] = {}  # page file -> {"lines": [...]}, when --ocr names a benchmark engine
_ocr_doc: dict[str, object] = {"stem": None, "next": 1}


def use_bench_ocr(engine: str) -> None:
    """Replace the pipeline's per-page Tesseract call with the saved output of an OCR-benchmark engine.

    The benchmark rendered the same PDFs at the same 200 DPI with pdf2image, so page k of a document is
    <stem>_p<k>.png there. The pipeline OCRs pages one at a time, in order, so a per-document counter maps
    each call to its page. Only the OCR text changes; images, prompt and batches stay as in the app.
    """
    from app import extractor

    if extractor.PDF_DPI != 200:
        raise SystemExit(f"--ocr needs PDF_DPI=200 (the benchmark's renders); it is {extractor.PDF_DPI}")
    path = OCR_BENCH / f"{engine}.json"
    if not path.exists():
        raise SystemExit(f"No OCR benchmark output {path}; see eval/ocr_bench.py")
    _ocr_pages.update(json.loads(path.read_text()))

    async def bench_ocr(_image) -> str:
        name = f"{_ocr_doc['stem']}_p{_ocr_doc['next']:02d}.png"
        _ocr_doc["next"] = int(_ocr_doc["next"]) + 1
        if name not in _ocr_pages:
            raise RuntimeError(f"{engine} has no OCR for {name}")
        return "\n".join(line["text"] for line in _ocr_pages[name]["lines"])

    extractor._extract_ocr_text = bench_ocr


_pipeline = {"name": "legacy"}


async def run_one_new(path: Path) -> dict:
    from app.pipeline.llm_client import QuotaExhausted
    from app.runner import run_document

    try:
        return await run_document(path.read_bytes(), path.name)
    except QuotaExhausted:
        raise
    except Exception as exc:
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500], "bills": [], "pages": []}


async def run_one(path: Path) -> dict:
    if _pipeline["name"] == "new":
        return await run_one_new(path)
    from app.extractor import extract_bill_data
    from app.main import build_response

    _ocr_doc.update(stem=path.stem, next=1)
    if _ocr_pages and path.suffix.lower() != ".pdf":
        raise SystemExit("--ocr covers the 15 training PDFs only")
    try:
        result = await extract_bill_data(path.read_bytes(), MIME[path.suffix.lower()])
        return build_response(result)
    except Exception as exc:  # the API turns any failure into is_success: false with HTTP 200
        return {"is_success": False, "error": f"{type(exc).__name__}: {exc}"[:500], "data": None}


async def run_all(files: list[Path], out: Path, force: bool, pause: float,
                  budget_usd: float | None = None, gpu_rate: float = 0.0) -> None:
    from . import backends

    t0 = time.monotonic()
    meta_path = out / "_run_meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    todo = [f for f in files if force or not (out / f"{f.stem}.json").exists()]
    print(f"{len(files) - len(todo)} already done, {len(todo)} to run", flush=True)
    for i, path in enumerate(todo):
        spent = (time.monotonic() - t0) / 3600 * gpu_rate
        if budget_usd is not None and spent >= budget_usd:
            print(f"BUDGET REACHED: ~${spent:.2f} of ${budget_usd:.2f}; stopping before {path.stem}", flush=True)
            break
        start = time.monotonic()
        n_calls = len(backends.USAGE)
        try:
            resp = await run_one(path)
        except Exception as exc:  # daily quota: stop, keep what is done; a re-run resumes from the cache
            print(f"STOPPED at {path.stem}: {exc}", flush=True)
            break
        secs = round(time.monotonic() - start, 1)
        (out / f"{path.stem}.json").write_text(json.dumps(resp, indent=2) + "\n")
        items = (resp.get("data") or {}).get("total_item_count") if "data" in resp else \
            sum(len(b.get("lines", [])) for b in resp.get("bills", []))
        ok = resp.get("is_success") if "data" in resp else resp.get("status") != "failed"
        calls = backends.USAGE[n_calls:]
        meta[path.stem] = {"seconds": secs, "is_success": ok, "status": resp.get("status"), "items": items, "error": resp.get("error"),
                           "model_calls": len(calls),
                           "prompt_tokens": sum(c["prompt_tokens"] or 0 for c in calls) or None,
                           "completion_tokens": sum(c["completion_tokens"] or 0 for c in calls) or None}
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
        print(f"{path.stem}: {'ok' if ok else 'FAILED'} in {secs}s, {items} items"
              + (f", {resp['status']}" if "status" in resp else "")
              + (f" ({resp.get('error')})" if not ok else ""), flush=True)
        if i < len(todo) - 1:
            await asyncio.sleep(pause)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", type=int, nargs="*", help="sample numbers (default: all 15)")
    ap.add_argument("--inputs", type=Path, help="folder of PDFs/images to run instead of the 15 training samples")
    ap.add_argument("--force", action="store_true", help="re-run samples that already have an output")
    ap.add_argument("--pause", type=float, default=20.0, help="seconds between documents (free-tier rate limits)")
    ap.add_argument("--pipeline", choices=("legacy", "new"), default="legacy")
    ap.add_argument("--backend", choices=("gemini", "qwen-modal", "modal-vllm"), default="gemini")
    ap.add_argument("--budget-usd", type=float, help="stop when elapsed time x --gpu-rate reaches this")
    ap.add_argument("--gpu-rate", type=float, default=0.0, help="USD per hour of the endpoint's GPU")
    ap.add_argument("--ocr", help="OCR text from an eval/outputs/ocr-bench engine (e.g. paddleocr, nemotron-parse-2.0) "
                                  "instead of the app's Tesseract; training PDFs only")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(REPO))
    from dotenv import load_dotenv

    load_dotenv(REPO / ".env")
    if not os.getenv("GOOGLE_API_KEY"):
        print("GOOGLE_API_KEY is not set (environment or .env). Nothing run.")
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    _pipeline["name"] = args.pipeline
    if args.inputs:
        files = sorted(f for f in args.inputs.iterdir() if f.suffix.lower() in MIME)
    else:
        files = [PDFS / f"train_sample_{n}.pdf" for n in (args.only or range(1, 16))]
    # One event loop for the whole run, as in the API server: the old pipeline caches its Gemini client,
    # which is bound to the loop it was created on. A loop per document breaks every call after the first.
    if args.backend in ("qwen-modal", "modal-vllm"):
        from .backends import use_openai_compatible

        url_var, model_var, hint = {
            "qwen-modal": ("QWEN_BASE_URL", "QWEN_MODEL", "https://...modal.direct/v1"),
            "modal-vllm": ("MODAL_VLLM_BASE_URL", "MODAL_VLLM_MODEL", "https://<workspace>--bill-vlm-serve.modal.run/v1"),
        }[args.backend]
        key = os.getenv("MODAL_PROXY_KEY") or os.getenv("TOKENID")
        secret = os.getenv("MODAL_PROXY_SECRET") or os.getenv("TOKEN_SECRET")
        if not (key and secret and os.getenv(url_var)):
            print(f"Missing in .env: Modal proxy-auth token (TOKENID / TOKEN_SECRET) or {url_var} "
                  f"(the endpoint's {hint} address)")
            return 1
        use_openai_compatible(
            base_url=os.environ[url_var],
            model=os.getenv(model_var, "medical-bill"),
            headers={"Modal-Key": key.strip(), "Modal-Secret": secret.strip()},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
    if args.ocr:
        use_bench_ocr(args.ocr)
        meta_path = args.out / "_run_meta.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        if meta.setdefault("_ocr", args.ocr) != args.ocr:
            print(f"{args.out} was run with --ocr {meta['_ocr']}; use another --out")
            return 1
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    try:
        asyncio.run(run_all(files, args.out, args.force, args.pause, args.budget_usd, args.gpu_rate))
    finally:
        from app import tracing

        tracing.flush()  # eval runs are traced too when LANGSMITH_TRACING=true
    return 0


if __name__ == "__main__":
    sys.exit(main())
