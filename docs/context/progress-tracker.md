# Progress Tracker

Update this file after every meaningful implementation change.

## Current Phase

- M0 done (2026-11-20). **Lean redesign chosen 2026-12-03 (owner)**: the next work is M1 of the lean pipeline (ingest and page text). Side track L (self-hosted GPUs for the live demo) is **paused**: Gemini, re-scored the same day, reads about as well as the 9B model (`architecture.md`, Lean Version).

## Current Goal

- M4 (lean) done and **live** 2026-12-04: the product page runs on `POST /v2/extract`. Next: owner's choice between P3/P5 checks (name on row, serial continuity), M1.5 rotation, and M5 tuning. Injected-error target still unmet for name shift and for dropped/duplicated rows on partial bills (needs P3/P5).

## Completed

- `CLAUDE.md` for the existing code (2026-11-19).
- Answer key: all 15 training samples hand-transcribed and checked. Every row's rate × quantity was checked against its amount, plus section and bill totals and the parent/breakdown sums. Saved to `../TRAINING_SAMPLES_extracted/` (2026-11-19).
- Spec and architecture drafted (2026-11-19), then converted to these context files (2026-11-20). The old `docs/spec.md` and `docs/architecture.md` were deleted.
- Low-level design written: `lld.md` (2026-11-20).
- P1–P7 approved by the owner (2026-11-20, "time to build").
- M0, part 1 (2026-11-20):
  - Answer key v2: `../TRAINING_SAMPLES_extracted/v2/`, 1,069 lines with roles (876 `billable`, 1 `summary`, 192 `breakdown`). Sample 13's 174 breakdown rows were transcribed from the page images (`source/children13.py`). The transcriptions were moved out of the session scratchpad into `../TRAINING_SAMPLES_extracted/source/`.
  - Scorer: `eval/` (adapters, matcher, metrics, run_eval, run_baseline, splits.yaml) and `tests/eval/test_scorer.py`. The key scores 100% against itself; the v1 key scored as old-pipeline output misses exactly the 193 summary/breakdown lines v1 dropped.
  - Project virtualenv `.venv` (Python 3.10). `.gitignore` excludes `eval/outputs/` and `eval/reports/`; `.dockerignore` excludes `.venv/` and `eval/`.

- Handwritten-bill fixes (2026-12-04, after the live "Two handwritten bills" sample was flagged): Rs/Ps-glued OCR numbers ground as `weakly_grounded`; `confirmed_by_total` (one unfound amount in a bill that reconciles with a total found on the page); the page's bill label now goes to the bill open at the top of the page, not to a second bill starting mid-page. Re-scored from cache (`lean-m4b`): same scores as `lean-m4` (recall 99.2% / 99.4%, trusted precision 100%), same document statuses, injected-error results unchanged (digit change still 100%). 253 offline tests pass.

## In Progress

- Product page + Cloud Run (2026-11-25): `GET /` serves `app/static/index.html` (overview, how it works, results, upload demo), replacing the redirect to `/docs`. Deployed to Cloud Run `bill-extractor` (`asia-south1`) with `deploy-cloudrun.sh`; keys in Secret Manager; live smoke test on a synthetic bill returned all 4 lines in ~6 s via Gemini. Render is no longer the demo (service not yet deleted). Not committed yet.

- LangSmith skills installed (2026-11-20) from langchain-ai/langsmith-skills into `../.claude/skills/` (7 skills; the LangSmith CLI installer was not run). Tracing now follows the langsmith-trace skill: `@traceable` on the plain-Python steps, traces addressed to agent `medical-bill-extractor` / `local`. LangChain upgraded to 1.x (`langchain-core` 1.7.7, `langgraph` 1.2) because LangSmith rejected agent-addressed runs from the 0.3 tracer; offline suite and one real Gemini call pass on the new versions.
- LangSmith tracing on the current pipeline (2026-11-20): `app/tracing.py` (setup, `span()`, `scrub()`, flush), spans on both API endpoints, `extract_bill` and `gemini_call`, LangChain/LangGraph auto-traces masked by the same client; eval runs flush traces; `tests/test_tracing.py` checks what would actually be sent. Smoke trace reached the owner's LangSmith.
- M0 complete (2026-11-20): baseline recorded (`eval/baselines/latest.json`, old pipeline + Gemini 2.5 Flash) and targets written into `project-overview.md` (Quality and Evaluation). Work committed on branch `m0-eval`.
- Model comparison on the old pipeline (2026-11-20), same prompt, images, OCR and batches; scored with pages ignored because the old pipeline copies the model's per-batch page numbers (fixed by invariant 5):

  | dev split (pages ignored) | Gemini 2.5 Flash (free) | Qwen3.6-35B-A3B (Modal B200, SGLang) |
  |---|---|---|
  | Line recall | 93.3% | 90.4% (skips sample 13's breakdown rows) |
  | Line precision | 96.7% | 99.3% |
  | Amount exact match | 97.1% | 99.7% |
  | Role accuracy | 75.0% | 82.2% |
  | Docs fully correct | 5/10 | 6/10 |
  | Time for 15 bills | 16.8 min (+ quota waits) | 3.7 min |

  With page numbers counted (the real contract), Gemini dev recall is 65.0% and Qwen 45.7%. (Scores updated after the matcher fix below.) Qwen on CORD (86 receipts): recall 84.4%, precision 85.2%; most misreads are Indonesian thousands separators read as decimals ("25.000" -> 25.00).
- Matcher fix (2026-11-20): names are compared lowercased with punctuation turned into spaces, so "Equipment(999311)" matches "Equipment" (sample 10). Baseline re-saved; changes were +0.3–0.4 points.
- Page-number fix on the old pipeline (2026-11-21): `build_batches` records each batch's physical page numbers, and `validate_aggregate` maps the model's labels onto them through `_resolve_page_no`. It accepts relative (1..k) or absolute labels, forces single-page batches to the physical page, falls back to entry order when labels clash (e.g. all "1"), merges duplicate entries for the same page and sorts by page. This applies invariant 5 early. Tests in `TestLangGraphBatchAggregation` cover batch sizes 1, 2, 3 and 5. The baseline in `eval/baselines/latest.json` predates this fix, so the page-counted scores above should improve on a re-run.
- Trace images opt-in (2026-11-21, owner's request): `LANGSMITH_INCLUDE_IMAGES=true` keeps the page images sent to Gemini in LangSmith traces, as a shrunk copy (max side 1200 px, JPEG quality 55: a sample page goes from 836 KB to 95 KB; Gemini still gets the original); raw OCR text and file bytes stay masked. Default off; on in the local `.env`. Test: `test_include_images_keeps_image_but_still_drops_ocr_and_bytes`.
- Self-hosted comparison endpoint **deployed** (2026-11-21): `serving/modal_vllm.py` as Modal app `bill-vlm` on 1× A100-80GB, URL in `.env` as `MODAL_VLLM_BASE_URL`; vLLM 0.33.0 serves Qwen3.6-35B-A3B with `--enforce-eager`. Measured: weights pre-fetched to the `hf-cache` volume in 8 min (one-off); cold start about 3–4.5 min (weights 78 s, 65.5 GiB, then ~2.5 min of vLLM memory profiling, plus container start); warm `/v1/models` 1 s; KV cache 3.2 GiB = 136K tokens (4 concurrent 32K requests), so the A100 fits. Smoke test: sample 1 (2 pages, 1 call) took 150 s on the warm GPU and returned 38 items with physical page numbers (sample 1 is in the test split: aggregate check only). Fix found: Modal answers requests over ~150 s with a 303, so `eval/backends.py` now follows redirects. Next: the full 15-sample comparison with page numbers counted.
- Comparison run on the A100, attempt 1 stopped (2026-11-21): with `--enforce-eager` generation ran at 18 tokens/s (~150 s per 2-page call). Turning it off made vLLM crash at startup (default `max_num_seqs` 256 > 114 Mamba cache blocks for CUDA-graph capture) and Modal restarted it in a loop; the owner stopped the container. Fixed with `--max-num-seqs 16` and eager off, redeployed, not yet started. Only sample 1 (eager mode) is saved in `eval/outputs/qwen36-self-a100/`. Lesson: test a config change with one request before a full run.
- **Self-hosted Qwen comparison done (2026-11-21)**, H100, vLLM 0.33.0, page-number fix in place, run `eval/outputs/qwen36-self-h100`: dev line recall 90.7% **with page numbers counted** (same as with pages ignored, so the page fix works), precision 99.4%, amount exact 99.7%, role accuracy 82.1%, docs fully correct 6/10 dev, 8/15 overall. Matches the 2026-11-20 SGLang/B200 run (90.4% / 99.3% / 99.7% / 82.2%), so engine and GPU don't change quality. Speed: 15 bills in 11.2 min including a ~3.5 min cold start (warm: 2–93 s per bill, 130–160 tokens/s); cost about $1.10. Gemini has not been re-run with the page fix (free-tier quota), so its page-counted score (65.0%) is still the buggy one.
- Self-hosted Qwen on CORD (2026-11-21, H100, `eval/outputs/qwen36-self-h100-cord`): all 86 receipts ok, 2.8 min of model time (~2 s each), about $0.40. Recall 83.9%, precision 85.1%, amount exact 85.9%, 62/86 fully correct, vs 84.4% / 85.2% / 86.0% / 63 on 2026-11-20 (B200, SGLang): the same within one receipt. The known weakness stays: Indonesian thousands separators read as decimals.
- **OCR benchmark (2026-11-21, owner's request): PaddleOCR vs Tesseract.** `eval/ocr_bench.py` (render, score) + `serving/modal_paddleocr.py` (PaddleOCR 3.7.0, PP-OCRv5 server det/rec, doc-orientation on, PaddlePaddle-GPU 3.3.1, Modal L4, ephemeral). Metric: share of answer-key amounts whose number appears in the OCR text of the right page (50 pages, 200 DPI). PaddleOCR 97.1% dev / 98.4% test vs Tesseract (today's pipeline) 91.0% / 91.8%; rates 97.9% vs 91.5% dev. Both ~1.5 s/page (PaddleOCR on the L4, Tesseract on the M2 CPU). Biggest gains: sample 7 (0/4 -> 4/4), 14 (84.8% -> 94.4%), 12 (92% -> 100%). Both miss sample 3's two handwritten amounts. GPU cost a few cents; the one-off image build took ~13 min. Report `eval/reports/2026-11-21_ocr-bench.md`. Open follow-up for M1: RapidOCR (the chosen engine) with the same PP-OCRv5 server models on CPU, to see whether it reaches PaddleOCR's score for free.
- **RapidOCR with PP-OCRv5 server models on CPU (2026-11-21):** RapidOCR 3.10.0 + onnxruntime 1.23.2 (the last release for Python 3.10), `max_side_len` raised to 4000 so pages aren't shrunk. Amounts on the right page: **99.1% dev / 99.7% test**, the best of the three (PaddleOCR GPU 97.1% / 98.4%, Tesseract 91.0% / 91.8%); it even reads one of sample 3's two handwritten amounts. But far too slow on the M2: median 29 s/page, 35 min for 50 pages (one page 669 s). A 90-page bill would need ~45 min of OCR. Installed in `.venv` only, not in requirements.txt yet. Next: the CPU-sized models (PP-OCRv6 small/medium, RapidOCR's default family) to find the accuracy/speed trade-off; the server models remain an option on a GPU.
- **NVIDIA Nemotron Parse vs PaddleOCR (2026-11-26, owner's request).** `serving/modal_nemotron_parse.py` (`NP_MODEL=2.0|3.5`, `NP_GPU`, `--mode single|double|triple`, `--only`): vLLM 0.26.0 in a Modal container, same OCR-bench JSON, raw output in `eval/outputs/ocr-bench/raw/<engine>/`. Both models < 1B params, OpenMDW licence (commercial OK), not gated; generative, so no confidence scores. Amounts on the right page, dev / test:
  - 3.5 single pass (L4): 93.4% / 98.7%, 3.7 s/page. Silently skipped the 47-row table on sample 14 p4 (finished normally after the header block). That's the dangerous failure mode for a grounding check.
  - 3.5 double pass (full page + table-crop re-read; L40S): **99.3% / 99.3%**, 4.6 s/page. Recovers sample 14 p4 (47/47; triple also does). But on sample 7 the crop shifted columns and dropped the Amount column (1/4).
  - 2.0 single pass (L40S): **99.0% / 97.7%**, 3.3 s/page. Sample 7 4/4, sample 14 195/197.
  - PaddleOCR (L4) 97.1% / 98.4%, 1.6 s/page; RapidOCR server CPU 99.1% / 99.7%.
  - Possible invented numbers (money-like values with paise that no other engine read on that page): 3.5 single 1, 3.5 double 1, RapidOCR 5, PaddleOCR 11, 2.0 17, Tesseract 88.
  - Caveats: GPUs differ (L4 vs L40S), so speeds aren't directly comparable; 3.5 output differed between runs (sample 7's amounts were read on L4, missed on L40S). One run each, 50 pages.
  - Setup gotchas: don't set `PYTHONPATH` on a Modal image (it breaks Modal's runtime: grpclib import error); `hf download --exclude` needs one flag per pattern; 2.0 on vLLM 0.26 outputs only `<s>` unless `lm_head.weight` is materialised from `decoder.embed_tokens.weight` (the card's sitecustomize patch silently didn't run); L4s were scarce on Modal that evening (a probe waited 249 s).
  - Not yet decided: whether to replace PaddleOCR on the live path (owner).
- **PaddleOCR with RapidOCR's detection settings (2026-11-26):** `PADDLE_VARIANT=rapidlike` in `serving/modal_paddleocr.py` (no shrinking below 4000 px long side, box threshold 0.5, unclip 1.6). 97.8% dev / 98.0% test (default 97.1% / 98.4%), 1.6 s/page on L4. Overall 1046/1069 vs 1042: detection settings are not why RapidOCR (99.3% overall, same PP-OCRv5 server models) does better; cause still unknown. Both engines sometimes read ₹ as "7" (₹51.56 -> 751.56).
- **L2 (partial) + L3 eval gate with Nemotron 2.0 OCR (2026-11-26, owner's request): FAILS.**
  - L2: `bill-vlm-live` deployed from `serving/modal_vllm.py` (new settings `SERVE_APP_NAME`, `SERVE_MODEL_REVISION`) with `SERVE_GPU=L40S SERVE_MODEL_ID=Qwen/Qwen3.5-9B SERVE_MODEL_REVISION=c202236235762e1c871ad0ccb60c8ee5ba337b9a`. Qwen3.5-9B is the newest Qwen VL near 8B (Qwen3.6 only has 27B and 35B-A3B). Cold start + first bill ~5.5 min. L2's "tokens/s recorded" is still open.
  - `eval/run_baseline.py --ocr <engine>` feeds each page the text an OCR-benchmark engine saved (same PDFs, 200 DPI, page order), instead of Tesseract; recorded as `_ocr` in `_run_meta.json`.
  - Run `eval/outputs/qwen35-9b-nemotron20`: 15/15 succeeded, 28 min of GPU time (~$0.90 at ~$1.95/hr). Dev, pages ignored: **line recall 89.9%** (gate ≥ 93.3%), **amount exact 90.7%** (gate ≥ 97.1%), precision 90.4%, roles 72.9%. Test: recall 95.8%, amounts 99.3%.
  - Cause: sample 12 alone, where 67 of 150 amounts are the **Gross** column instead of **Net** (80.00 vs 73.60). The Nemotron text has both columns, correctly labelled, so this is the 9B model's error; Gemini and the 35B get sample 12 150/150. Without sample 12 the 9B would match 755/763 dev lines (~99%). Sample 14 is better than both (194/197 vs Gemini 179, 35B 195); sample 13 218/221 (Gemini 212, 35B 153).
  - Owner decides (per the plan): the 35B on the live path, Gemini only, or tuning (e.g. a prompt rule to take the net/charged amount when gross and net columns both appear), then re-run the gate.
- **L3 re-run with the charged-amount rule (2026-11-27, owner chose tuning): PASSES.**
  - Rule 7 added to the extraction prompt in `app/extractor.py` (shared by Gemini, the eval backend and the live path), worded from spec rule R3: when a row prints several amounts (Gross/Net, Amount/Company Amount), `item_amount` is the charged one that adds up to the printed totals; `item_rate` stays as printed. Offline suite: 93 passed.
  - Run `eval/outputs/qwen35-9b-nemotron20-r3` (Qwen3.5-9B on L40S + Nemotron 2.0 OCR text): 15/15, 26.8 min GPU (~$0.87). Dev, pages ignored: **line recall 98.8%** (gate ≥ 93.3%), **amount exact 99.5%** (gate ≥ 97.1%), precision 99.1%, roles 75.3%. **Page-counted dev recall 98.8%** (Gemini's pre-page-fix baseline: 65.0%). Test: recall 95.8%, amounts 99.3% (Gemini 97.7% / 99.3%).
  - Sample 12 now 146/150. Remaining dev misses: sample 3 (handwritten, 0/2, as Gemini), sample 14 3, sample 12 4.
  - Caveats: the rule was found by looking at dev sample 12, so dev is optimistic; test recall is unchanged at 95.8% and stays below Gemini's 97.7%. Gemini has not been re-scored with rule 7. The gate used Nemotron 2.0 text, not the PaddleOCR text the plan specified.
  - Next per plan: L1/L4. Open for the owner: which OCR goes on the live path (Nemotron 2.0 used here; PaddleOCR + 9B not measured).
- **Gemini re-scored with the page fix and rule 7 (2026-12-03).** Run `eval/outputs/gemini-r7` (Gemini 2.5 Flash, Tesseract OCR, 2-page batches, as the app runs today), report `eval/reports/2026-12-03_gemini-r7.md`. All 15 ok, no quota errors (~30 calls).
  - Bug found and fixed first: `LLMLineItem.item_name` had a default, which made it optional in the function-calling schema, and Gemini omitted the name on 163 of 979 lines (raw reply checked on sample 7). `item_name` and `item_amount` are now required in `app/extractor.py`. This also affected the live demo. The broken run is kept in `eval/outputs/gemini-r7-blanknames` (dev recall 67.9%).
  - Dev, **pages counted**: line recall **92.3%** (was 65.0% before the page fix), precision 99.6%, amount exact 100.0%, roles 81.5%, 6/10 fully correct. Test: recall 99.0%, precision 99.0%, amounts 99.7%, roles 98.0%. Overall 8/15 fully correct.
  - vs Qwen3.5-9B + Nemotron 2.0 (L3 r3): dev recall 92.3% vs 98.8%, amounts 100.0% vs 99.5%; test recall 99.0% vs 95.8%. Gemini's dev misses are almost all sample 13's breakdown rows (164/221; 205 in the broken run, so this varies between runs) plus sample 3 (handwritten, 0/2). Sample 12 is 150/150. One run each.
- **Baseline re-saved (2026-12-03, owner):** `eval/baselines/latest.json` is now the Gemini r7 run (dev recall 92.3%, pages counted), so the regression gate compares new work with today's app, not the pre-page-fix run of 2026-11-20.
- **M1.1 done (2026-12-03):** `app/core/settings.py` (frozen `Settings`, `load_settings(env, env_file)`, cached `get_settings()`; environment beats `.env`; invalid values raise `SettingsError` naming the variable; the API key is checked only by `require_google_api_key()`), `app/models/enums.py` (`TextSource`), `app/models/internal.py` (`BBox` normalised 0–1 with `union` and `vertical_overlap`, `Word`, `TextLine.from_words`, `PageText`). Tests in `tests/core/`, `tests/models/` (31); offline suite 124 passed. `/data/` (the future `DATA_DIR`) is ignored by git, Docker and gcloud. The old pipeline is untouched.
- **M1.2 done (2026-12-03):** `app/pipeline/ingest.py`: `ingest(bytes, settings)` → `IngestedDocument` (kind, file sha256, source bytes kept for the text layer, `RenderedPage`s with `page_no`, RGB image, `page_hash`). Type from the first bytes (`%PDF-` anywhere in the first 1 KB, JPEG, PNG); `IngestError` with codes `empty_file`, `unsupported_type`, `unreadable_file`; poppler missing is a server error, not the user's. EXIF orientation applied to images; transparency painted onto white. `FileKind` added to `models/enums.py`. All 15 samples: 50 pages, page counts equal the answer key, **every page pixel-identical to the OCR benchmark's renders** (so benchmark OCR scores carry over), 9.3 s in total at 200 DPI on the M2. Tests: `tests/pipeline/test_ingest.py` (20); offline suite 144 passed. Note: all pages are held in memory (~11 MB each at 200 DPI), fine for the lean sync version; a page-count limit is still an open question.
- **M1.3 done (2026-12-03):** `app/pipeline/page_text.py` (`read_text_layer(doc, settings)` → one `TextLayerResult` per page) and `app/pipeline/lines.py` (`group_lines`, shared with OCR). pdfplumber chosen over pypdf (word boxes, reading order); pypdfium2 pre-count skips scans fast; both added to `requirements.txt`. Quality measure redefined from the samples (`lld.md` §7.2): sample 7 0.83 → rejected, samples 9 and 10 ≥ 0.99 → used, with all 70 answer-key amounts on the right page; 12 scanned samples → OCR. **Found: sample 9 has an invisible text column** (~100 words per page, same font and colour as visible text); words without ink on the rendered page are now dropped, so hidden text can't ground values. Hindi vowel signs count as normal text. Boxes checked visually against the render. Whole set: 1.4 s. Tests: `tests/pipeline/test_page_text.py`, `test_lines.py`, with a small text-PDF builder (`tests/pipeline/pdf_factory.py`); offline suite 182 passed.
- **M1.4 done (2026-12-04):** `app/pipeline/ocr.py`, RapidOCR **PP-OCRv5 mobile** on CPU (owner chose by going ahead with the recommendation; benchmark 2026-12-03: 99.3% dev / 98.0% test of answer-key amounts on the right page, ~4 s per page; v5 server 27–49 s per page, v6 tiny 96.6%). Boxes are split into words by character position, then grouped into lines like the text layer. OCR text is cached by page hash in `DATA_DIR/text/`. Sample 2: 52/52 amounts found. M1.5 (rotation) deferred: only sample 3 needs it.
- **M2 done (2026-12-04):** `models/llm_io.py` (per-page extraction: every row with `row_kind`, every numeric cell as `{header, text}`, `indent_level`, per-page classification fields), `pipeline/prompts/extract_v1.txt`, `pipeline/llm_client.py` (the only Gemini caller; responses cached in `DATA_DIR/llm/` by a hash of model + prompt + page hashes; daily limit raises `QuotaExhausted`), `pipeline/extract.py` (2-page batches, context carried, physical page numbers from code), `checks/numbers.py`, `columns.py`, `grounding.py`, `arithmetic.py`, `pipeline/assemble.py` (bills, lines, checks → contract dict), `storage/cache.py`, `runner.py`. Eval: `python -m eval.run_baseline --out eval/outputs/lean-m2 --pipeline new`, scored with `--format contract` (report `eval/reports/2026-12-04_lean-m2.md`). 15 samples took 27 Gemini calls (within one day's free quota) and ~9 min; re-runs from the cache take seconds and no quota. Offline suite 222 passed.

  | lean-m2 (Gemini 2.5 Flash, pages counted) | dev | test |
  |---|---|---|
  | Line recall | **99.2%** (r7 baseline 92.3%) | 99.0% |
  | Line precision | 99.2% | 99.0% |
  | Amount exact match | 99.6% | 99.7% |
  | Quantity / rate match | 74.3% / 85.6% | 100% / 100% |
  | Role accuracy (provisional roles) | 84.7% | 98.0% |
  | Ungrounded rate | 0.7% | 1.3% |
  | Trusted precision | 60.0% (= baseline) | 100% |
  | Flag recall | 60.0% | 100% |

  Lessons from the run (all fixed in code, no prompt change): the model returns dates, batch numbers and units ("1 No", "30 TAB") as cells despite the prompt, so `columns.py` drops non-number headers and reads numbers with units; mislabelled columns (sample 6 prints the rate under "AMOUNT", the charged amount under "TOTALAMT") are resolved by rate × qty = amount; the model marks the first page of every batch as a new bill (only believed when the open bill has printed its total or the label changes); and it returns two entries for one image when two bills share a page (sample 7: both kept). A partial bill is never reconciled against a subtotal (R7).
  Open, for M3: passed-but-wrong dev documents are 10 and 13 (roles: R1, R2). Sample 2's half-row shift is caught by the bill total (−30.00) but not located (name grounding P3 is deferred). Quantity/rate gaps on dev: sample 12 has no rate column (the key derives 80.00 from Gross), sample 13 prints no quantity on 12 pharmacy rows (the key assumes 1), sample 3 is rotated and handwritten (Rs/Ps columns, M1.5).
- **M3 done (2026-12-04):** `checks/roles.py` (R2: indented children; children continued across a page break only when they make the parent add up; un-indented children found by sum (a line with a rate followed by rate-less lines that add up to it); children worth more than the parent revert to billable (layout indent, sample 14); R1: a line equal to another bill's grand total is that bill's `summary` (sample 14 PHARMACY CHARGES); detail without a total next to a self-consistent summary bill becomes `breakdown` of the matching summary line, or the summary lines become `summary` when the detail is complete; the detail is merged into the summary bill), `checks/confidence.py` (§8.9 caps; flagged ⇒ confidence < 0.7), `checks/recheck.py` (re-run every check on an edited document), `output/views.py` (core/full). Round-off printed without its minus is tried both ways (sample 5). Product page: six one-click sample bills (three synthetic from `scripts/make_sample_bills.py`, handwritten samples 3, 8, 11; owner says the training bills are hackathon samples, OK to publish). Offline suite 233 passed.

  | lean-m3 (from the M2 cache, no new model calls) | dev | test |
  |---|---|---|
  | Line recall / precision | 99.2% / 99.2% | 99.0% / 99.0% |
  | Amount exact match | 99.6% | 99.7% |
  | Role accuracy | **100%** (M2: 84.7%) | 100% |
  | Billable total match (complete docs) | 66.7% | 75.0% |
  | Trusted precision | **100%** (M2: 60%) | 100% |
  | Flag recall | **100%** | 100% |
  | Documents fully correct | 7/10 | 3/5 (10/15 overall, M2: 5/15) |

  Injected-error tests (`python -m eval.mutations`, report `eval/reports/2026-12-04_mutations-dev.md`, 6 measurable dev docs): digit change 100%, invented row 100%, role error 96.7% (target 95% met); dropped row 66.7% and duplicated row 66.7% (caught on every complete bill, never on partial bills 9 and 13: needs coverage P4 or serial continuity P5); name shift 0% (needs name grounding P3); column swap not measurable (the key records no Gross amounts outside sample 12). Not measurable: samples 3 and 7 (handwriting OCR misses values), 12 (the key's rate is derived from Gross, so rate × qty ≠ Net), 14 (the bill's own ₹262.69 error, R8).
- **M4 done (2026-12-04), deployed:** `app/api_v2.py` `POST /v2/extract` (multipart `file` or JSON `{"url"}`, `?view=core|full`, errors `{error: {code, message}}`: 400/413/422/429/502/500; the upload's file name never reaches the pipeline or traces), rendering and OCR run off the event loop, product page switched to it (passed/flagged verdict, confidence, per-bill "adds up to the printed total", roles and flags per line; results stats updated). Dockerfile downloads the RapidOCR models at build; Cloud Run now 2 vCPU / 4 GiB / 900 s timeout / CPU boost (revision `bill-extractor-00004`). The old endpoints are unchanged. `deploy-cloudrun.sh` had stray text before its shebang (committed that way on 2026-11-25); removed.
  Live smoke tests: synthetic pharmacy invoice passed in 35 s with a cold start (7 lines); clinic receipt 9 s; handwritten pharmacy bill 43 s, flagged (OCR can't confirm one handwritten amount; the values are right). Found live and fixed: Rs/Ps split amount columns on handwritten bills (sample 11 total read as 0.50), a lone "Total" labelled as subtotal (clinic receipt), a confidence reason printed as "None". Re-scored from cache (`lean-m4`): dev 99.2% recall / 100% roles / 100% trusted precision; test 99.4% recall, 100% amounts; 11/15 documents fully correct.
- Tracing on Render (2026-11-21): no traces arrived because Render never had the LangSmith variables (`.env` is not in the image; `render.yaml` only set `GOOGLE_API_KEY`), and the old "tracing on" log line was lost because `tracing.setup()` runs before logging is configured. Fixed: `tracing.status()` is logged by `app/main.py` at startup with the reason when off; `render.yaml` lists the LangSmith variables (key `sync: false`, environment `production`, images off).
- Runner notes: `eval/backends.py` swaps only the model call (OpenAI-compatible API); images are re-saved as RGB because SGLang's Qwen processor rejects grayscale.

## Next Up

Lean M1 (owner, 2026-12-03). One unit at a time; each ends with offline tests and a tracker update. Design: `lld.md` §0.1 and §7.1–7.2.

| # | Unit | Done when |
|---|---|---|
| ~~M1.1~~ ✅ | `app/core/settings.py` (one settings object) and `app/models/internal.py` (`Word`, `TextLine`, `PageText`), new modules beside the old pipeline | Settings read once; models validated by tests; old pipeline and its tests untouched |
| ~~M1.2~~ ✅ | `pipeline/ingest.py`: detect type from first bytes, render PDF pages (200 DPI, matching the OCR benchmark), EXIF orientation for images, `page_hash` | All 15 samples render with the right page count, including damaged streams; offline tests |
| ~~M1.3~~ ✅ | `pipeline/page_text.py`: PDF text layer with word positions + quality check (P1) | Sample 7's garbage layer is rejected; samples 9 and 10 accepted; tests on both |
| ~~M1.4~~ ✅ | `pipeline/ocr.py`: RapidOCR (CPU) words → `TextLine`s; choose the model size by measuring | Seconds per page and share of answer-key amounts found (via `eval/ocr_bench.py`) recorded for server vs smaller models; choice recorded here |
| M1.5 (deferred to after M3) | `pipeline/rotation.py`: retry at 90/180/270° when text is weak | Sample 3 comes out upright; no upright page is rotated |

Lean milestones (owner, 2026-12-03). Deferred work is listed after them.

| # | Milestone | Done when |
|---|---|---|
| M0 | Answer key v2, scorer, baseline | Done 2026-11-20 |
| M1 | Ingest, page text with positions (stages 1–2) | Every sample page has words with positions from the right source; sample 3 upright |
| M2 ✅ 2026-12-04 | Extraction in 2-page batches, grounding, arithmetic (stages 4–6) | Contract output for all 15 samples; `run_eval --format contract` line recall ≥ the Gemini r7 run (dev 92.3%, pages counted); ungrounded rate measured |
| M3 ✅ 2026-12-04 (injected-error target partly met) | Roles, confidence and status, output views (stages 7, 10, 11); injected-error tests (§11.4) | Samples 4, 10, 13 and 14 get the right roles; every `passed` dev document fully correct; flag recall measured |
| M4 ✅ 2026-12-04 | Synchronous API for the new pipeline (`POST /v2/extract`), product page switched to it, Cloud Run deploy | New pipeline live behind the demo; old endpoints kept until then |
| M5 | Tune to targets | Targets in `project-overview.md` met on the test split |

Deferred (after the lean version works; each needs the owner's go-ahead):
- Stage 3 page classification (Flash-Lite); its few fields are returned by extraction instead (`lld.md` §0.1).
- Stage 8 repair and stage 9 second reading.
- Extra checks: name grounding (P3), coverage (P4), serial continuity (P5).
- Async jobs, SQLite queue and storage (old M4); 90-page bills.
- Review page (old M5).
- Side track L, units L1, L4, L5 (paused 2026-12-03; L2 and L3 done, table kept below for reference).

| # | Unit (paused) | Done when |
|---|---|---|
| L1 | `bill-ocr` on Modal: PaddleOCR web endpoint (`/ocr`, `/health`) + CPU `/claim` quota endpoint with `modal.Dict` | Deployed; one page OCR'd through proxy auth; cold and warm times recorded; claim refuses after the cap |
| L4 | App: `LIVE_BACKEND`, Modal client, fallback, quota gate, `GET /gpu-status`, trace fields | Offline tests cover success, each fallback trigger and both caps |
| L5 | Page warm-up status + Cloud Run deploy (Modal secrets, 600 s timeout) | Live: one cold GPU run, one warm run, and one forced fallback all return correct results |

## Open Questions

- RapidOCR speed on Cloud Run: v5 mobile takes ~3–6 s per scanned page on the M2; Cloud Run CPUs are slower, so a 10-page scan may take about a minute of OCR inside a synchronous request. Measure at M4; the GPU option (L1) stays available behind the same OCR interface.
- Gemini's daily limit today: ~30 calls ran on 2026-12-03 without a quota error, more than the 20/day measured on 2026-11-20. Measure before M2 sizes batches and budgets.
- ~~GPU for the self-hosted comparison endpoint~~ Resolved 2026-11-21: the owner chose 1× A100-80GB (default `SERVE_GPU` in `serving/modal_vllm.py`).

- Production auto-scaling: deferred. The public demo is on Cloud Run (decided 2026-11-25, replacing Render); revisit real production hosting after M6. **Before M4:** Render's free plan has no persistent disk, so the redesign's SQLite queue and local folders would be wiped on every restart or deploy. Options: a paid Render disk, an external store (e.g. a hosted Postgres and object storage), or accept losing in-flight jobs on the demo. The planned scaling path is in `architecture.md`, Scaling Path.
- Maximum file size and page count per job (today's limit is 20 MB).
- **Public demo quota.** *Partly addressed 2026-11-25 by side track L: GPU runs take load off the Gemini quota, but the fallback still hits it.* Gemini is the live model and the demo will be shown to interviewers, but the free tier allows 20 requests per model per day (about 4 ten-page bills). Options: enable paid Gemini with a budget alert (recommended; roughly ₹1–3 per 10-page bill), or stay free and show a clear "daily demo limit" message.
- GPT-OSS-120B on Groq (owner asked, 2026-11-20): text-only, so it can't replace Gemini for reading page images. Free plan: 30 requests/min, 1,000/day, 8K tokens/min, 200K tokens/day (Groq docs table). Candidate for stage 9 (second reading works on OCR text only), where a different model family also removes the correlated-errors concern. Decide in M3.
- Can the Gemini free tier process a 90-page bill in acceptable time? **Measured 2026-11-20: no, as designed.** The free tier allows only 20 requests per day per model (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, gemini-2.5-flash and gemini-flash-latest). One page per call means one 90-page bill alone needs ~90+ calls. Needs an owner decision before M2: batch several pages per call, spread calls across the free models (each has its own daily quota), accept multi-day processing, or revisit the no-paid-model rule. The old pipeline's fallbacks gemini-2.0-flash and gemini-2.5-flash-lite return 404 for this key.
- Privacy: revisit the decision to send full pages to the free tier before any real production use.
- Result retention period.
- Access control for the review page (at minimum a shared secret) before any public deployment.
- ~~Create `ui-context.md`~~ Created 2026-11-25 for the product page; extend it for the review page in M5.
- LangSmith free plan's monthly trace quota: check before tracing large eval runs (a 15-bill run is ~100 runs including the auto-traced nodes and model calls).
- RapidOCR, to be verified in M1 on the 50 sample pages (module layout decided 2026-12-03: the lean subset in `lld.md` §0.1):
  - seconds per page on the M2;
  - the share of answer-key amounts it finds on the right page;
  - whether the 90°/180°/270° retry correctly fixes sideways scans (sample 3).


## Architecture Decisions

- **Lean version first (2026-12-03, owner).** Build stages 1, 2, 4, 5, 6, 7, 10 and 11; defer 3 (classification), 8 (repair), 9 (second reading), the extra checks P3–P5, async jobs and the review page. Why: the full design is large, and the lean set already delivers roles, each rupee counted once, grounding, and passed/flagged with confidence, which the old pipeline can't do.
- **Keep our own scorer, no eval library (2026-12-03, owner).** Why: the metrics are exact table checks (amounts, pages, one-to-one matching, roles, trusted precision) that LLM-eval libraries don't provide; an LLM judge isn't needed. LangSmith experiments stay an optional viewer.
- **OCR: PDF text layer, else RapidOCR on CPU (2026-12-03, owner).** Why: free, local, word positions, best measured accuracy (99% of amounts). Its speed on scans is the known cost; the OCR module keeps one interface so a GPU engine can replace it later.
- **Synchronous first (2026-12-03, owner).** The new pipeline runs inside the request (`POST /v2/extract`); the queue, worker and storage wait until the pipeline works. Why: Cloud Run has no persistent disk, and a queue adds nothing until the stages exist. Invariant 6 is suspended until then.
- **2-page batches, not one page per call (2026-12-03, owner; reverses the 2026-11-20 decision).** Why: half the Gemini calls. Page numbers stay correct because code assigns them (invariant 5, as in today's `_resolve_page_no`), and context is carried from one batch to the next.
- **Side track L paused (2026-12-03, owner).** Gemini re-scored with the page fix and rule 7 reaches dev recall 92.3% / test 99.0% (9B: 98.8% / 95.8%), so the GPU path's cost and complexity aren't justified yet. Modal scripts stay for offline comparisons.

- **Live demo on self-hosted GPUs, Gemini fallback (2026-11-25, owner).** PaddleOCR on a Modal L4 + a ~8B Qwen VL on a Modal L40S, both scale-to-zero, called only when a request needs them. Gemini + Tesseract answer whenever Modal fails, is too slow, or the cap is used up. Why: better OCR (97.1% vs 91.0% of amounts found) and the self-hosted model's higher precision, with no bill while idle. The 8B model was chosen over the measured 35B for cost and faster cold starts, so it must pass the eval gate (L3) before it becomes the default. **This reverses** "free-tier Gemini only" (now: no paid APIs; self-hosted demo GPUs allowed) and "Qwen offline only".
- **Strict GPU spend cap (2026-11-25, owner):** about 10 GPU runs a day plus 2 per visitor; after that, Gemini. Why: a public button must not be able to run up the owner's Modal bill.

- **Every printed line is returned, each with a role** (`billable` / `summary` / `breakdown`). Why: the owner wants all lines, not just totals, and the samples show summary/detail and parent/breakdown duplication that would otherwise double-count.
- **An extended schema with `core` and `full` views.** Why: the owner was concerned about data size. Measured at about 250 bytes per line, so the full view is cheap, and `core` stays lean and close to the legacy schema.
- **Free-tier Gemini only; free local OCR.** Why: the owner requires zero model cost. *Narrowed 2026-11-25:* no paid APIs, but the live demo may use capped, scale-to-zero self-hosted GPUs on Modal.
- ~~**Gemini is the live model**~~ (2026-11-20, superseded 2026-11-25: Gemini is now the fallback and the default until the L3 eval gate passes). Why: the owner's choice for the deployed demo. Qwen on Modal stays an offline comparison backend only.
- **Comparison models are deployed from our own script (2026-11-21).** Why: the Modal-website endpoint chose GPU and engine itself; the owner wants control. `serving/modal_vllm.py` (vLLM, settings by env var, proxy-auth), client backend `modal-vllm`. See `architecture.md`, Self-hosted Comparison Endpoint.
- **Public demo on Google Cloud Run** (2026-11-25, replaces Render). Why: Render's free plan sleeps and stopped the project; Cloud Run scales to zero but cold-starts in seconds and stays in the free tier. Keys are in Secret Manager; `deploy-cloudrun.sh` does the whole deploy. `GET /` now serves a one-page product overview with an upload demo (`app/static/index.html`) instead of redirecting to `/docs`.
- ~~**Public demo on Render**~~ (2026-11-21, superseded 2026-11-25; replaced the 2026-11-20 Hugging Face Spaces plan). Why: it is already live there, with tracing to the LangSmith `production` environment; no second deployment needed.
- **LangSmith tracing now, rows but no page images** (2026-11-20). Why: the owner wants every trace in LangSmith; images and raw OCR text stay out to limit patient data in a third-party service.
- **Full pages are sent to the free tier, privacy risk accepted.** Why: the owner's choice. Redaction was offered and declined.
- **Async jobs, accuracy first.** Why: bills run to 90+ pages, and free-tier rate limits need queueing.
- **A simple review page for flagged results.** Why: a human closes the loop, and corrections grow the answer key.
- **Accuracy targets are set after a baseline.** Why: the owner prefers to measure the current pipeline before committing to numbers.
- ~~**One page per model call, with carried-over context.**~~ (superseded 2026-12-03 by 2-page batches, see above). Why it was chosen: today's 2-page batches caused wrong page numbers (since fixed in code) and hide cross-page context.
- **The stack is set (2026-11-20):**
  - plain Python stages (LangGraph dropped);
  - SQLite plus local folders for the queue and storage;
  - Jinja2 + HTMX for the review page;
  - rapidfuzz for the scorer;
  - runs on the owner's machine.

  Why: it's a learning project. The pipeline is a straight sequence that doesn't need a graph framework, and nothing here needs hosting or paid infrastructure yet.
- **RapidOCR is the OCR engine (2026-11-20).** Why:
  - The project runs on CPU only (Apple M2, no GPU).
  - RapidOCR gives PaddleOCR-level accuracy on scans and tables, with a much lighter install and decent CPU speed.
  - OCR accuracy matters more than speed, because OCR is the hallucination check. Gemini's free-tier rate limits, not OCR, set the overall processing time.
  - Tesseract and full PaddleOCR were dropped.
- **Document-level confidence in the output (2026-11-20).** Why: the owner wants one number saying how likely the whole result is correct. It is computed by code (weakest line, capped by what the bill's arithmetic could verify), never taken from the model, and must be calibrated on the answer key before it's trusted. Fields: `document.confidence`, `document.confidence_reason`, `bills[].confidence` (core view). Design in `lld.md` §8.9 and §11.3; built in M3.
- **CORD v2 receipts as an out-of-domain test set (2026-11-20).** Why: the owner wants results on data beyond the 15 bills. No public dataset of real Indian hospital bills was found. CORD (86 of 100 test receipts usable, 218 lines; converter `eval/datasets/cord.py`, data in `../EXTERNAL_DATASETS/cord/`) measures line reading only; it has no summary pages or parent/child rows, so it can't measure roles.
- **Bill checks add the bill's top-level lines (`billable` + `summary`), not just `billable` (2026-11-20).** Why: sample 14's main-bill total includes its PHARMACY CHARGES summary line. `billable_sum` still counts billable lines only, so nothing is counted twice across bills. Recorded in `lld.md` §8.5 with the implicit-rounding and settlement rules.
- **The answer key is rebuilt from the transcriptions, not from the v1 JSON (2026-11-20).** Why: v1 had flattened bills, sections and parent/child links away. The migration checks v2 against v1's totals, so nothing was lost.
- **LangSmith for observability, after M4 (2026-11-20).** Why: owner's choice; it's hosted, so no local Docker is needed. Isolated behind one tracing interface in `core/` (built in M1), off by default, failing open, with patient data masked.
- **Code does all maths, roles and confidence.** Why: the model's own totals can't be trusted, while arithmetic checks caught every error during the manual extraction.

- **Confirmed by the total (2026-12-04, owner).** One amount OCR could not find is accepted at confidence 0.7 when the bill reconciles exactly with a printed total that is on the page. Why: on handwritten bills OCR misreads single cells, and the exact total leaves only one possible value for that cell. Two or more unfound amounts stay flagged, because the total can't tell which is wrong.

## Session Notes

- Patterns in the samples that drive the design:
  - summary vs detail (4, 10, 14);
  - nested parent/breakdown rows (13);
  - wrong amount column (12: Gross/Net; 15: "Amount" all 0.00);
  - tax-inclusive line amounts (2, 5);
  - several bills per file (2, 5, 7, 11);
  - excerpts with no total (9, 10, 12, 13, 15);
  - the bill's own ₹262.69 inconsistency (14);
  - handwritten (3, 8, 11);
  - a garbage embedded text layer (7).
- Samples 9 and 10 are excerpts of the same 90-page bill. Sample 5's ₹71,925 implant invoice also appears as a line in sample 6.
- Sample 10's text layer contains a real patient's name, address and phone number. Keep these out of logs, docs and the answer key.
- Known bug in the current tests: `tests/test_api.py` patches `app.extractor.extract_bill_data`, which doesn't affect the endpoints. The tests pass only because the failure response has the same shape.
