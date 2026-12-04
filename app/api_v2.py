"""`POST /v2/extract`: the lean pipeline, synchronous (lld.md §0.1, error shape from §5.1).

Request: multipart `file`, or JSON `{"url": "https://..."}`; `?view=core|full` (default core).
Success: 200 with the Document in the requested view (`status` passed | flagged | failed is inside it).
Errors, always `{"error": {"code", "message"}}`:
  400 bad_url, empty_file, unsupported_type, unreadable_file, download_failed · 413 too_large · 422 invalid_body,
  invalid_view · 429 quota_exhausted · 502 extraction_failed · 500 internal_error.
"""
from __future__ import annotations

import asyncio
import logging
import os
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import tracing
from app.core.settings import get_settings
from app.output.views import VIEWS, render
from app.pipeline.ingest import IngestError
from app.pipeline.llm_client import ExtractionFailed, QuotaExhausted

logger = logging.getLogger(__name__)
router = APIRouter()


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _download(url: str, limit: int) -> bytes:
    try:
        with requests.get(url, timeout=30, stream=True) as res:
            res.raise_for_status()
            if int(res.headers.get("Content-Length") or 0) > limit:
                raise ApiError(413, "too_large", f"The file is larger than {limit // (1024 * 1024)} MB.")
            data = bytearray()
            for chunk in res.iter_content(64 * 1024):
                data += chunk
                if len(data) > limit:
                    raise ApiError(413, "too_large", f"The file is larger than {limit // (1024 * 1024)} MB.")
            return bytes(data)
    except requests.RequestException as exc:
        raise ApiError(400, "download_failed", f"Could not download the file ({type(exc).__name__}).") from None


async def _read_input(request: Request, limit: int) -> tuple[bytes, str]:
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise ApiError(422, "invalid_body", "Send the bill as a multipart field named 'file'.")
        data = await upload.read(limit + 1)
        if len(data) > limit:
            raise ApiError(413, "too_large", f"The file is larger than {limit // (1024 * 1024)} MB.")
        ext = os.path.splitext(upload.filename or "")[1].lower()
        return data, f"upload{ext}"
    if ctype.startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            raise ApiError(422, "invalid_body", "The body is not valid JSON.") from None
        url = (body.get("url") or "").strip() if isinstance(body, dict) else ""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ApiError(400, "bad_url", "Send {\"url\": \"https://...\"} with an http or https address.")
        data = await asyncio.to_thread(_download, url, limit)
        return data, os.path.basename(parsed.path) or "download"
    raise ApiError(422, "invalid_body", "Send multipart/form-data with a 'file', or JSON with a 'url'.")


@router.post("/v2/extract", tags=["v2"], summary="Extract every line item, with roles, checks and confidence")
async def extract_v2(request: Request, view: str = "core"):
    from app.runner import run_document

    if view not in VIEWS:
        return _error(422, "invalid_view", f"view must be one of {', '.join(VIEWS)}.")
    settings = get_settings()
    with tracing.span("POST /v2/extract", inputs={"view": view}, endpoint="/v2/extract") as sp:
        try:
            data, name = await _read_input(request, settings.max_upload_mb * 1024 * 1024)
            if not data:
                raise ApiError(400, "empty_file", "The file is empty.")
            # File names often carry the patient's name: only the extension is kept.
            doc = await run_document(data, "document" + os.path.splitext(name)[1].lower(), settings)
        except ApiError as exc:
            sp.set(error=exc.code)
            return _error(exc.status, exc.code, exc.message)
        except IngestError as exc:
            sp.set(error=exc.code)
            return _error(400, exc.code, str(exc))
        except QuotaExhausted:
            sp.set(error="quota_exhausted")
            return _error(429, "quota_exhausted", "The free AI model's daily limit is used up. Please try again "
                                                  "tomorrow.")
        except ExtractionFailed as exc:
            logger.error("Extraction failed: %s", exc)
            sp.set(error="extraction_failed")
            return _error(502, "extraction_failed", "The AI model did not return a usable answer. Please try again.")
        except Exception:
            logger.exception("Unexpected error in /v2/extract")
            sp.set(error="internal_error")
            return _error(500, "internal_error", "Something went wrong on our side.")
        sp.set(status=doc["status"], lines=sum(len(b["lines"]) for b in doc["bills"]))
        return JSONResponse(render(doc, view))
