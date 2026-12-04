# Medical Bill Extractor

A FastAPI service that reads hospital bills and invoices (PDFs or images) and returns every line item as structured JSON: item name, quantity, rate and amount, page by page.

Built originally for the Bajaj Finserv Datathon (ranked 44th), now being redesigned around one principle: **the model reads, deterministic code checks.** Gemini turns page images into rows; code verifies every value against the page text and the bill's own arithmetic, and flags anything it can't confirm.

![Python](https://img.shields.io/badge/Python-3.10-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green)
![Gemini](https://img.shields.io/badge/Gemini-2.5%20Flash-orange)
![LangSmith](https://img.shields.io/badge/Tracing-LangSmith-2a7f62)

## How it works

```mermaid
flowchart LR
    A[PDF or image] --> B[Render pages]
    B --> C[OCR text<br/>Tesseract]
    B --> D[Gemini 2.5 Flash<br/>structured output]
    C --> D
    D --> E[Merge and normalise]
    E --> F[JSON response]
```

1. PDFs are rendered to page images (pdf2image); single images are cleaned up with Pillow.
2. Tesseract OCR text is sent alongside each page image as extra context.
3. Gemini extracts the rows through LangChain structured output, inside a small LangGraph pipeline, with retries and model fallbacks on quota errors.
4. The API normalises the result into a fixed response schema.

Every request is traced in LangSmith (see [Observability](#observability)).

## Quick start

Requirements: Python 3.10, plus `poppler` and `tesseract` (`brew install poppler tesseract`, or `apt-get install poppler-utils tesseract-ocr`).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env    # or create .env by hand, see Configuration
uvicorn app.main:app --reload --port 8000
```

Open http://127.0.0.1:8000 for the product page and upload demo, or http://127.0.0.1:8000/docs for the interactive API.

Deploy to Google Cloud Run (scales to zero, so it stays within the free tier):

```bash
./deploy-cloudrun.sh    # REGION=..., SERVICE=... to override; needs gcloud and GOOGLE_API_KEY + LANGSMITH_API_KEY in .env
```

With Docker:

```bash
docker build -t bill-extractor .
docker run -p 10000:10000 --env-file .env bill-extractor
```

## API

| Method | Path | Input |
|---|---|---|
| `POST` | `/extract-from-file` | multipart upload, field `file` (PDF, PNG or JPEG, up to 20 MB) |
| `POST` | `/extract-bill-data` | JSON `{"document": "https://.../bill.pdf"}` |
| `GET` | `/health` | — |

```bash
curl -X POST http://127.0.0.1:8000/extract-from-file -F "file=@bill.pdf"
```

Response:

```json
{
  "is_success": true,
  "token_usage": {"total_tokens": 0, "input_tokens": 0, "output_tokens": 0},
  "data": {
    "pagewise_line_items": [
      {
        "page_no": "1",
        "page_type": "Bill Detail",
        "bill_items": [
          {"item_name": "CBC", "item_amount": 240.0, "item_rate": 240.0, "item_quantity": 1.0}
        ]
      }
    ],
    "total_item_count": 1
  },
  "error": null
}
```

Extraction failures return HTTP 200 with `is_success: false` and an `error` message. The schema is fixed by the original Datathon contract.

## Configuration

Set in `.env` or the environment.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `GOOGLE_API_KEY` | yes | — | Gemini API key |
| `GEMINI_MODEL` | | `gemini-2.5-flash` | Main model |
| `GEMINI_MODEL_FALLBACKS` | | `gemini-flash-latest,gemini-2.0-flash` | Tried in order on quota errors |
| `BATCH_SIZE` | | `2` | Pages per model call |
| `PDF_DPI` | | `200` | Page render resolution |
| `MAX_RETRIES` | | `10` | Retries per model |
| `USE_MOCK_MODE` | | `false` | Return sample data without calling Gemini |
| `LANGSMITH_TRACING` | | — | `true` to send traces to LangSmith |
| `LANGSMITH_API_KEY` | for tracing | — | LangSmith key |
| `LANGSMITH_ENDPOINT` | | `https://api.smith.langchain.com` | LangSmith API |
| `LANGSMITH_AGENT_ID` | for tracing | — | `medical-bill-extractor` |
| `LANGSMITH_AGENT_ENVIRONMENT` | for tracing | — | `local`, `development`, `staging` or `production` |
| `LANGSMITH_INCLUDE_IMAGES` | | `false` | `true` adds a small copy of each page image to traces |
| `MODAL_VLLM_BASE_URL` | for model comparisons | — | Self-hosted model endpoint (see `serving/`) |

Don't set `LANGSMITH_PROJECT` together with the agent variables; LangSmith then records nothing.

## Observability

Each request produces one LangSmith trace: the API call, page rendering, OCR, every Gemini call (model, retries, tokens, latency) and the extracted rows.

Bills contain patient data, so all tracing goes through [`app/tracing.py`](app/tracing.py), which removes file bytes and raw OCR text before anything leaves the machine. Page images are left out too, unless `LANGSMITH_INCLUDE_IMAGES=true`; then a downscaled copy is sent (about 9× smaller), while Gemini still gets the full page. File names and full document URLs are never traced. If LangSmith is unreachable, requests run normally.

## Evaluation

The `eval/` harness compares the pipeline's output with a hand-made answer key and reports line recall, line precision, amount accuracy and bill-total matches. Lines are matched by page, exact amount and fuzzy item name. The answer key and sample bills stay outside this repository because they contain patient data.

```bash
python -m eval.run_baseline --out eval/outputs/my-run          # run the pipeline on the samples
python -m eval.run_eval --outputs eval/outputs/my-run --format legacy --label my-run --compare
```

## Results

Measured on 15 hand-checked bills (50 pages). "Dev" is the 10 bills used for tuning; scores are from the current pipeline, with only the model or OCR engine swapped.

### Which model reads bills best?

| Dev split | Gemini 2.5 Flash | Qwen3.6-35B-A3B (self-hosted) |
|---|---|---|
| Lines found | 93.3% | 90.7% |
| Lines correct (precision) | 96.7% | 99.4% |
| Amounts exactly right | 97.1% | 99.7% |
| Bills fully correct | 5 of 10 | 6 of 10 |
| Time for all 15 bills | 17 min + quota waits | 11 min |
| Cost | free tier | about $1 (Modal H100) |

On 86 out-of-domain receipts (CORD) the self-hosted Qwen finds 83.9% of lines.

### Fixing page numbers

Pages are sent to the model in batches, and each batch used to number its pages from 1. The pipeline now assigns the real page number itself.

| Lines found, page number must be right | Before | After |
|---|---|---|
| Qwen3.6-35B-A3B | 45.7% | 90.7% |

### Which OCR reads the amounts?

Share of the answer key's amounts that appear in the OCR text of the right page.

| OCR engine | Amounts found (dev) | Seconds per page |
|---|---|---|
| RapidOCR, PP-OCRv5 server models (CPU) | 99.1% | 29 |
| PaddleOCR, PP-OCRv5 server models (GPU) | 97.1% | 1.6 |
| Tesseract (used today) | 91.0% | 1.6 |

Reports are written to `eval/reports/` (kept out of git because they quote real bill lines). To rerun: `python -m eval.ocr_bench --help` for OCR, and the commands under Evaluation for models.

## Tests

```bash
pytest -q -m "not integration"    # offline, no API calls
pytest -q                          # also calls Gemini (needs a key and quota)
```

## Project layout

```text
app/
  main.py          API routes and response normalisation
  extractor.py     extraction pipeline (render, OCR, Gemini, merge)
  tracing.py       LangSmith tracing and data masking
  schemas.py       response models
eval/              answer-key scorer, baseline runner, OCR benchmark, dataset converters
serving/           Modal GPU scripts for comparison models (vLLM, PaddleOCR); never called by the app
tests/             API, pipeline, tracing and scorer tests
docs/context/      design docs: overview, architecture, low-level design, progress
```

## Roadmap

The redesign is specified in [`docs/context/`](docs/context/) and tracked in [`progress-tracker.md`](docs/context/progress-tracker.md):

- every printed line returned with a role (billable, summary or breakdown), so totals never double-count;
- per-line source locations and confidence, checked against OCR text and the bill's own totals;
- async jobs for long bills, and a review page for flagged documents;
- a public demo on Google Cloud Run (`./deploy-cloudrun.sh`).
