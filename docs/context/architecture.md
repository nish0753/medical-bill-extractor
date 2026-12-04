# Architecture Context

**Guiding principle:** the LLM reads; deterministic code checks. Gemini turns page images into rows. Code verifies every value against the page text and the bill's own arithmetic, assigns line roles, and computes confidence. We never trust a total or count that the model computed itself.

## Stack

| Layer | Technology | Role |
|---|---|---|
| Language / runtime | Python 3.10 | Whole service (matches the current Dockerfile) |
| Framework | FastAPI, Pydantic | Async job API, request validation, output schemas |
| Pipeline runner | Plain Python functions (LangGraph removed) | Runs the stages in order (`app/runner.py` in the lean version; repair loop deferred) |
| PDF / images | pdf2image (poppler), Pillow, pypdf | Render pages; read the PDF text layer |
| OCR | The PDF text layer when it passes the quality check, otherwise RapidOCR (PaddleOCR's models on ONNX Runtime, CPU only) for the redesigned pipeline (confirmed for the lean version, owner 2026-12-03; model size chosen in M1.4). The old pipeline keeps Tesseract. *(Paused 2026-12-03: PaddleOCR on a Modal L4 for the live demo, see Live Self-hosted Path.)* | Free, local; words with positions. Chosen over full PaddleOCR (about 1 GB and slow on CPU) and Tesseract (weaker on messy scans and small digits). On a GPU, PaddleOCR is fast (1.6 s/page) and found 97.1% of dev amounts vs Tesseract's 91.0% |
| LLM | **Gemini 2.5 Flash** (free tier), the only live model (2026-12-03: side track L paused; the self-hosted ~8B Qwen on Modal passed its eval gate but Gemini, re-scored, reads about as well) | Line extraction, 2 pages per call; in the lean version extraction also returns the per-page classification fields. Qwen3.6-35B-A3B on a Modal H100 stays for offline comparisons (`eval/backends.py`, see Self-hosted Comparison Endpoint) |
| Queue and job state | SQLite (**deferred**: the lean version runs synchronously inside the request, owner 2026-12-03) | Job queue, job status, document metadata. One worker processing one job at a time, since files are uploaded one by one. The queue stays because long bills run for minutes under Gemini rate limits |
| File storage | Local folders | Original files, page images, page text, stage outputs (cache), results |
| Evaluation | Python + rapidfuzz | Answer-key scorer, with fuzzy matching of item names |
| Observability | LangSmith (`langsmith` SDK) | Traces of every request and eval run (see Observability) |
| Review page | FastAPI + Jinja2 templates + HTMX | Server-rendered pages in the same app; no separate front-end build |
| Deployment | **Google Cloud Run** (service `bill-extractor`, `asia-south1`, built from the Dockerfile by `deploy-cloudrun.sh`; owner's decision 2026-11-25, replacing Render, whose free plan sleeps). GPU models on **Modal**, called over HTTPS. The developer's machine for development | Scales to zero and stays in the free tier; cold start a few seconds. Keys in GCP Secret Manager. Stateless: no persistent disk, so the redesign's SQLite queue and local folders still need another store (open question). Production auto-scaling stays deferred |

## System Boundaries

- `app/`: the service. Today it has `main.py` (routes and response normalisation), `extractor.py` (the old pipeline) and `schemas.py` (response models). The module layout for the new pipeline is decided in M1.
- `tests/`: pytest suite. Offline by default; tests that call the network are marked `integration`.
- `docs/context/`: these context files, the source of truth for scope and design.
- `serving/`: Modal deploy scripts: the comparison model, and (2026-11-25) the live OCR and vision endpoints. Never imported by `app/`, which calls the live endpoints over HTTPS only; not part of the Docker image.
- `app/static/`: the public product page served at `GET /` (see `ui-context.md`).
- `../TRAINING_SAMPLES/` and `../TRAINING_SAMPLES_extracted/`: input bills and the answer key, kept outside the repo. Read-only except through an approved migration or the review page.

### Pipeline stages

**Lean version (owner, 2026-12-03):** stages 1, 2, 4, 5, 6, 7, 10 and 11 are built first; stages 3, 8 and 9 are deferred. Extraction sends **2 pages per call** (not one) and also returns each page's classification fields, replacing stage 3. Full list of changes: `lld.md` §0.1.

Each stage stores its output, so stages can be re-run individually without spending model quota again.

| # | Stage | Input → output | Tool |
|---|---|---|---|
| 1 | Ingest | file → page images (200–300 DPI), rotation fixed, page hashes | pdf2image, Pillow, RapidOCR (rotation: if OCR at 0° finds little confident text, retry at 90°/180°/270° and keep the best) |
| 2 | Page text and positions (OCR) | page → words with positions | PDF text layer, **if it passes a quality check** (sample 7 has an unreadable embedded OCR layer); otherwise RapidOCR. Pages are OCR'd in parallel across CPU cores |
| 3 | Page classification *(deferred)* | image + text → `page_type`, new-bill marker, column headers, handwritten, totals-only | Gemini 2.5 Flash-Lite |
| 4 | Line extraction | **two pages** (lean; one page in the full design) + carried-over context (bill ID, current section, column map) → every printed row | Gemini 2.5 Flash, structured output |
| 5 | Grounding | rows + page words → `source` box, or `weakly_grounded` / `ungrounded_value` | code |
| 6 | Arithmetic | rows → row, section, parent-child and bill check results | code |
| 7 | Role resolution | rows + page classes + checks → `billable` / `summary` / `breakdown`; amount-column choice | code (counting rules R1–R3) |
| 8 | Repair *(deferred)* | failed sections → targeted re-ask ("rows add up to X, section prints Y"), at most 2 attempts | Gemini Flash (Pro if the free quota allows) |
| 9 | Second reading *(deferred)* | failed or low-confidence sections → agree / disagree | Gemini Flash on the OCR text only, no image |
| 10 | Confidence and status | all signals → line confidence, document status | code |
| 11 | Output | `core` and `full` views; flagged documents go to the review queue | code |

### Confidence rules

| Signal | Effect |
|---|---|
| Ungrounded value | line confidence ≤ 0.3 |
| Weakly grounded value | ≤ 0.7 |
| Row maths fails | ≤ 0.5 |
| Section reconciles | lines in that section ≥ 0.95 |
| Bill reconciles | all billable lines ≥ 0.95 |
| Second reading disagrees | disputed lines ≤ 0.5 |
| Handwritten page | capped at 0.7 |

Bills and documents also get a confidence: the weakest line, capped by how much of the bill's arithmetic could be checked (reconciled 1.0, only sections checked 0.8, nothing checkable 0.7, mismatch 0.4). Details in `lld.md` §8.9.

Thresholds are tuned against trusted precision and confidence calibration. Because stages 4 and 9 both use Gemini, their errors may be correlated (candidate fix: GPT-OSS-120B on Groq for stage 9, see `progress-tracker.md`). Grounding and arithmetic are the primary defence; agreement between readings is supporting evidence only.

### Rate limits and caching

- A queue-based per-model budget (requests per minute and per day) keeps within free-tier limits. Jobs wait instead of failing.
- Model results are cached by page hash plus prompt version.
- Quota errors back off and retry. Validation errors go to repair or get flagged; they are never retried with the same input.
- Each document has a maximum number of model calls. Going over marks the document `flagged` with its partial results.

## Storage Model

- **SQLite database**: jobs (queue position, status, timestamps, errors) and document metadata (pages, bills, status). Small rows only.
- **Local folders**, under a configurable data directory:
  - original files and rendered pages, keyed by document ID and page hash;
  - per-page text with word positions, model outputs and stage outputs, keyed by page hash plus prompt version (this doubles as the cache);
  - results as gzipped JSON per document, about 500 KB uncompressed for a 90-page bill.
- Storage is reached only through a thin storage module, so a later move to Postgres or cloud storage doesn't touch the pipeline.

### Scaling Path (deferred)

When load needs more than one worker, the setup changes as follows. The pipeline code doesn't change, because it only uses the queue and storage modules.

| Today | Later | Why |
|---|---|---|
| SQLite queue | **RabbitMQ** | Hands each job to one of many workers and redelivers it if a worker dies |
| SQLite job status | **Postgres** | RabbitMQ can't answer status queries; job status needs a real database |
| Local folders | **Shared object storage** (S3-compatible, e.g. MinIO) | Workers on different machines need the same files |
| Rate limiting inside one process | **A shared rate limiter** (Redis) | The Gemini free-tier limit is per API key, across all workers |

RabbitMQ settings for this workload:
- Acknowledge a message only after its job is finished. Redelivery is cheap because cached pages aren't re-sent to Gemini.
- Prefetch = 1, since bills can take minutes.
- A dead-letter queue for jobs that keep failing.
- Optionally one message per page for large bills, with the bill-level checks run once all of its pages are done.

## Observability

**Tool: LangSmith** (owner's decision, 2026-11-20). It is a hosted service, so there is nothing to run locally. **Built for the current pipeline on 2026-11-20** (moved forward from "after M4" at the owner's request); the new pipeline reuses the same module.
- All tracing goes through `app/tracing.py`: `setup()`, a `span(name, inputs=..., **metadata)` context manager, and `flush()`. Only that module imports the LangSmith SDK; tracing is off unless `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true` are set. Traces are addressed to the LangSmith **agent `medical-bill-extractor`**, environment from `LANGSMITH_AGENT_ENVIRONMENT` (`local` on the developer's machine; use `production` on Render). The code never names a project, and `LANGSMITH_PROJECT` must not be set beside the agent variables: the SDK then leaves runs untraced. This needs `langsmith>=0.14.9` and `langchain-core>=1.6.11`; older LangChain tracers add a default project, which LangSmith rejects for agent-addressed runs.
- `setup()` installs one global client whose `hide_inputs`/`hide_outputs` run `scrub()`. LangChain and LangGraph trace themselves automatically and use the same client, so their runs (the Gemini call, the graph nodes) are masked too.
- Plain-Python steps use `tracing.traceable(name, inputs=..., outputs=...)` (the langsmith-trace skill's `@traceable` pattern), with summarisers so only sizes and counts are sent: `download_document`, `render_pdf_pages`, `preprocess_image`, `ocr_page` (character and line counts, never the text).
- Today's trace tree (verified in LangSmith 2026-11-20): `POST /extract-…` → `extract_bill` → LangGraph → `prepare_pages` (`render_pdf_pages` or `preprocess_image`, `ocr_page` per page) → `build_batches` → `extract_batches` → `gemini_call` (model, attempts, quota errors, items) → `ChatGoogleGenerativeAI` (tokens, latency) → `validate_aggregate`.
- Trace shape: one trace per job; a span per pipeline stage; a child span per model call with model, prompt version, tokens, latency, cost and cache hit; check results, confidence and status as span metadata. Evaluation runs are sent as LangSmith datasets/experiments, with the scorer's metrics as feedback scores.
- **Tracing fails open:** if LangSmith is unreachable or misconfigured, requests run exactly as without it (tested against a closed port). Spans are sent in a background thread. A local JSONL fallback for unsent spans is still planned for the new pipeline's data folder.
- **Privacy:** traces go to LangSmith's servers, a third party. Owner's decision (2026-11-20): **extracted rows, no page images**, revised 2026-11-21: **page images are opt-in** with `LANGSMITH_INCLUDE_IMAGES=true` (on in the developer's local `.env`, off by default and for the public demo). Traces keep the prompt, extracted rows (item names, amounts), timings, tokens, model, retries and errors. `scrub()` removes page images (base64 data URLs) unless that flag is on, in which case it sends a shrunk copy (max side 1200 px, JPEG quality 55) and the model still gets the original; all raw bytes, and the raw OCR text (dropped by key, and cut from the prompt at the OCR marker). The API traces only the URL's host and the upload's file extension, never the file name or full URL. Tests run with tracing forced off (`tests/conftest.py`). Retention follows the LangSmith plan.
- **Limits:** the free LangSmith plan caps traces per month; check the current quota before enabling tracing on large runs, and sample evaluation runs if needed.

## Self-hosted Comparison Endpoint

Added 2026-11-21 at the owner's request: the Qwen endpoint used for the 2026-11-20 comparison was created on Modal's website, which picked the GPU and engine itself. We now deploy it from code so every setting is ours and versioned.
- **File:** `serving/modal_vllm.py`. The folder is not called `modal/`, which would shadow the `modal` package. One Modal app, `bill-vlm`, with one web function that runs vLLM's OpenAI-compatible server (`/v1/chat/completions`, `/v1/models`, `/health`).
- **Settings**, read from environment variables at deploy time and baked into the container so both sides agree:

  | Variable | Default | Meaning |
  |---|---|---|
  | `SERVE_GPU` | `H100` (owner, 2026-11-21; the A100-80GB was too slow) | Modal GPU string, e.g. `L40S`, `A100-80GB`, `H100`, `H100:2`. The count after `:` sets vLLM's tensor parallelism |
  | `SERVE_MODEL_ID` | `Qwen/Qwen3.6-35B-A3B` | Hugging Face model |
  | `SERVE_MODEL_NAME` | `medical-bill` | Name clients send as `model` (same as the 2026-11-20 endpoint) |
  | `SERVE_MAX_MODEL_LEN` | `32768` | Context length; two 200-DPI pages plus OCR text fit comfortably |
  | `SERVE_MAX_CONTAINERS` | `1` | Spend cap: at most this many GPUs at once |
  | `SERVE_SCALEDOWN_SECONDS` | `300` | Idle time after the last request before the GPU shuts down (billing stops); the next request starts it again automatically (owner, 2026-11-21) |
  | `SERVE_ENFORCE_EAGER` | `0` | `1` skips torch.compile and CUDA-graph capture: about a minute faster per cold start, but measured 18 tokens/s on the A100 (2026-11-21), far too slow for eval runs. Off by default |

  Fixed in code: vLLM pinned to `0.33.0`; scale to zero (`min_containers=0`); up to 8 concurrent requests per GPU; `--max-num-seqs 16` (vLLM's default 256 needs one Mamba cache block per sequence for CUDA-graph capture, and one A100-80GB has ~114, so startup crash-looped on 2026-11-21); at most 4 images per request.
- **Weights** are cached in the Modal Volume `hf-cache`, so only the first start downloads them. `modal run serving/modal_vllm.py::download` fills it ahead of time without a GPU.
- **Auth:** Modal proxy auth (`requires_proxy_auth=True`). Callers send `Modal-Key` / `Modal-Secret`, the same proxy-auth token already in `.env` (`TOKENID` / `TOKEN_SECRET`). No unauthenticated access.
- **Client:** the `modal-vllm` backend in `eval/run_baseline.py` (`MODAL_VLLM_BASE_URL`, optional `MODAL_VLLM_MODEL`). It reuses `eval/backends.use_openai_compatible`, so prompt, images, OCR text and schema are identical to the Gemini run and a score difference is a model difference.
- **Privacy:** same as the Gemini path: full bill pages leave the machine, here to the owner's Modal workspace. Nothing is stored there except model weights; vLLM keeps no request log.
- **Scope:** offline comparisons only. The live app never calls this 35B endpoint; it calls the smaller live endpoints below.

## Live Self-hosted Path (Modal)

**Paused 2026-12-03 (owner).** L2 and L3 were done (Qwen3.5-9B passed the gate); L1, L4 and L5 were not built, and the app never calls Modal. Kept as the design to resume from.

Added 2026-11-25 (owner's decisions). The live demo reads bills with self-hosted GPU models that run only while a request needs them, and falls back to Gemini whenever they can't answer in time.

- **Endpoints** (both `min_containers=0`, `max_containers=1`, `requires_proxy_auth=True`, short `scaledown_window`, model files in Modal Volumes):

  | App | GPU | Serves | Interface |
  |---|---|---|---|
  | `bill-ocr` | L4 | PaddleOCR 3.x, PP-OCRv5 server det/rec, doc orientation on (same settings as the OCR benchmark) | `POST /ocr`: one page image in, `{lines: [{text, score, box}], seconds}` out; `GET /health` |
  | `bill-vlm-live` | L40S | ~8B Qwen vision-language model on vLLM (the newest Qwen VL instruct model near 8B on Hugging Face at build time, e.g. `Qwen/Qwen3-VL-8B-Instruct`; pin the exact ID in the tracker) | OpenAI-compatible `/v1/chat/completions`, `/health` |

  `bill-vlm-live` reuses `serving/modal_vllm.py` with its own app name, model, GPU and scaledown (`SERVE_APP_NAME` is added for that), so the 35B comparison deploy stays untouched.
- **Request flow** (`LIVE_BACKEND=modal`):
  1. The quota gate claims one GPU run (below). If none is left, use Gemini.
  2. Render pages exactly as today, then OCR each page on `bill-ocr`, which replaces Tesseract on this path.
  3. Send the same prompt, page images and OCR text to `bill-vlm-live` in the same batches. This reuses the OpenAI-compatible call from `eval/backends.py` (moved into `app/` so the app doesn't import `eval/`).
  4. Merge and normalise exactly as the Gemini path does (same response schema, invariant 5 page numbers).
- **Fallback to Gemini + Tesseract** happens on: a quota refusal, any HTTP or parse error, or the run passing its time budget (`MODAL_COLD_START_BUDGET_S`, default 240 s for the first response, then per-call timeouts). Fallback is per request, all or nothing, so one response never mixes models. The trace records which backend answered and why it fell back.
- **Spend caps** (owner chose strict):
  - At most **10 GPU runs per day** (UTC), counted in a persistent `modal.Dict` behind a small CPU `POST /claim` endpoint on `bill-ocr`. Cloud Run is stateless and restarts often, so the counter can't live in the app.
  - At most **2 GPU runs per visitor per day**, by hashed client IP, held in the Cloud Run process memory. This is best-effort; the daily cap is the hard limit.
  - `max_containers=1` on both apps, plus a spending limit in the owner's Modal workspace settings as the final backstop.
  - Rough worst case: 10 runs × ~6 GPU-minutes on each of the L40S and L4 is about $3 a day (estimate; measure in the eval run).
- **Warm-up status:** `GET /gpu-status` asks both `/health` endpoints with a 2 s timeout and reports `cold`, `warming` or `ready` per model, plus the GPU runs left today. The page polls it while a GPU run is in progress, so visitors see "starting the GPU…" instead of a silent wait. It never starts a GPU by itself.
- **Timeouts:** Cloud Run's request timeout is raised to 600 s to cover a cold start plus extraction. Long requests on Modal may answer with a 303 redirect (seen 2026-11-21), so the client follows redirects.
- **Eval gate:** `LIVE_BACKEND` stays `gemini` until the 8B model + PaddleOCR text is scored on the dev split with `eval/run_baseline.py`. It becomes the default only if dev line recall ≥ 93.3% and amount exact ≥ 97.1% (Gemini's numbers, pages ignored), with page-counted recall reported too. If it misses, the owner decides between the 35B model on the live path, Gemini only, or tuning.
- **Privacy:** full pages go to the owner's Modal workspace, as with the comparison endpoint. Nothing is stored there except model weights and the quota counter. Traces follow the same masking rules.

## Auth and Access Model

No users or access control are defined yet. The review page will need at least a shared secret before it is deployed anywhere public; this is tracked in `progress-tracker.md`.

## Security and Data Handling

- **Secrets**: the Gemini API key is read from the `GOOGLE_API_KEY` environment variable or an untracked `.env` file, and never committed. On Cloud Run, `GOOGLE_API_KEY`, `LANGSMITH_API_KEY` and the Modal proxy-auth token (`MODAL_PROXY_KEY` / `MODAL_PROXY_SECRET`) come from GCP Secret Manager, readable only by the service's account.
- **Sensitive data**: bills contain patient names, addresses and diagnoses. Full pages are sent to the Gemini **free tier**, which may use inputs to improve Google's products. **The owner accepted this risk** (2026-11-19). Revisit before real production use.
- **Retention**: not decided yet (tracked in `progress-tracker.md`).

## Invariants

1. The LLM never computes totals, counts, roles or confidence. Code does.
2. A value is never altered to make a bill reconcile. Mismatches are reported.
3. Values that aren't printed are `null`, never `0`.
4. Every line has a role. A bill's `billable_sum` includes only `billable` lines.
5. `page_no` is the physical page in the file, assigned by code rather than by the model.
6. Request handlers never run extraction. They only enqueue jobs and read results. *(Suspended in the lean version, which is synchronous; applies again once the queue is built.)*
7. No model call happens without a cache key (page hash plus prompt version).
8. A failed validation is never retried with the identical input.
9. All queue access goes through the queue module, and all file and database access through the storage module. Nothing else imports SQLite, the file system paths or (later) RabbitMQ directly.
