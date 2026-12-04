"""File cache in `DATA_DIR` (lld.md §0.1: the lean version's only storage). Lost on a Cloud Run restart, which only
costs a re-read. Writes are atomic (temp file + rename), so a crash never leaves half a JSON file."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.core.settings import Settings
from app.models.internal import PageText


def _path(settings: Settings, kind: str, key: str) -> Path:
    if not key.replace("-", "").isalnum():
        raise ValueError(f"bad cache key: {key!r}")
    return settings.data_dir / kind / f"{key}.json"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def get_json(settings: Settings, kind: str, key: str) -> dict | None:
    path = _path(settings, kind, key)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def put_json(settings: Settings, kind: str, key: str, value: dict) -> None:
    _write(_path(settings, kind, key), json.dumps(value, ensure_ascii=False))


def get_page_text(settings: Settings, page_hash: str, page_no: int) -> PageText | None:
    """OCR text by page hash. The same image on another page number keeps its text, with its own page_no."""
    data = get_json(settings, "text", page_hash)
    if data is None:
        return None
    data["page_no"] = page_no
    return PageText.model_validate(data)


def put_page_text(settings: Settings, page: PageText) -> None:
    put_json(settings, "text", page.page_hash, page.model_dump(mode="json"))
