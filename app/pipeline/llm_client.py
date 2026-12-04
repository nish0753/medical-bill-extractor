"""The only module that calls Gemini (lld.md §1, §6.2, lean version §0.1).

Responses are cached in `DATA_DIR/llm/` by a key over everything the answer depends on (model, prompt version,
page images, page text, context), so a re-run of the same document costs no quota and gives the same answer.
Rate limits: quota errors back off and retry; a daily limit fails at once with `QuotaExhausted` (no queue in the
lean version).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import re

from app import tracing
from app.core.settings import Settings
from app.models.llm_io import BatchExtraction
from app.storage import cache

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
IMAGE_MAX_SIDE = 2400  # 200-DPI A4 is 1654 x 2339: sent at full size


class QuotaExhausted(RuntimeError):
    """The model's daily request limit is used up."""


class ExtractionFailed(RuntimeError):
    pass


def cache_key(model: str, prompt: str, page_hashes: list[str]) -> str:
    h = hashlib.sha256()
    for part in (model, prompt, *page_hashes):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()


def _jpeg(image) -> bytes:
    img = image.convert("RGB")
    if max(img.size) > IMAGE_MAX_SIDE:
        img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


_llms: dict[tuple[str, str], object] = {}


def _llm(settings: Settings, model: str):
    from langchain_google_genai import ChatGoogleGenerativeAI

    key = settings.require_google_api_key()
    if (key, model) not in _llms:
        _llms[(key, model)] = ChatGoogleGenerativeAI(model=model, google_api_key=key, temperature=0, max_retries=0,
                                                     ).with_structured_output(BatchExtraction)
    return _llms[(key, model)]


def _is_daily_limit(msg: str) -> bool:
    return "PerDay" in msg or "per day" in msg.lower() or "limit: 0" in msg


async def extract_batch(settings: Settings, prompt: str, images: list, page_hashes: list[str]) -> BatchExtraction:
    """One Gemini call for a batch of page images, through the cache."""
    from langchain_core.messages import HumanMessage

    model = settings.model_extract
    key = cache_key(model, prompt, page_hashes)
    hit = cache.get_json(settings, "llm", key)
    if hit is not None:
        return BatchExtraction.model_validate(hit)

    content: list[dict] = [{"type": "image_url",
                            "image_url": "data:image/jpeg;base64," + base64.b64encode(_jpeg(img)).decode()}
                           for img in images]
    content.append({"type": "text", "text": prompt})
    with tracing.span("extract_batch", run_type="llm", inputs={"pages": len(images)}, model=model,
                      pages=len(images)) as sp:
        last = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                result = await _llm(settings, model).ainvoke([HumanMessage(content=content)])
                if result is None:
                    raise ExtractionFailed("the model returned no parsable output")
                break
            except Exception as exc:  # the SDK raises many types; classify by message
                msg = str(exc)
                last = exc
                quota = "429" in msg or "RESOURCE_EXHAUSTED" in msg or "Quota exceeded" in msg
                if quota and _is_daily_limit(msg):
                    raise QuotaExhausted(f"{model}: daily request limit reached") from exc
                if attempt == MAX_ATTEMPTS:
                    raise ExtractionFailed(f"{model}: {type(exc).__name__}: {msg[:300]}") from exc
                wait = _retry_delay(msg) if quota else 2 * attempt
                logger.warning("Extraction attempt %d failed (%s); retrying in %ss", attempt, type(exc).__name__, wait)
                await asyncio.sleep(wait)
        sp.set(attempts=attempt, rows=sum(len(p.rows) for p in result.pages))
    cache.put_json(settings, "llm", key, result.model_dump(mode="json"))
    return result


def _retry_delay(msg: str) -> float:
    m = re.search(r"retry in ([\d.]+)s", msg) or re.search(r"retryDelay['\"]?: ?['\"](\d+)s", msg)
    return min(float(m.group(1)) + 1, 65.0) if m else 20.0
