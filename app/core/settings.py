"""All configuration for the new pipeline, read once (lld.md §2, lean subset in §0.1).

Nothing else in the new pipeline reads environment variables. Code calls `get_settings()`; tests build their
own object with `load_settings({...})` instead of monkeypatching module globals.

Precedence: real environment variables win over the `.env` file, which wins over the defaults. (The old
pipeline in `app/extractor.py` loads `.env` with override=True; that stays as it is until it is retired.)
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError

REPO = Path(__file__).resolve().parents[2]


class SettingsError(ValueError):
    """A setting is missing or invalid. The message names the variable."""


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    google_api_key: str | None = Field(default=None, repr=False)  # required only by the extraction stage
    data_dir: Path = REPO / "data"
    render_dpi: int = Field(default=200, ge=72, le=600)  # 200 matches the OCR benchmark's renders
    max_upload_mb: int = Field(default=20, ge=1, le=200)
    model_extract: str = "gemini-2.5-flash"
    batch_size: int = Field(default=2, ge=1, le=10)  # pages per extraction call (owner, 2026-12-03)
    ocr_workers: int = Field(default=max(1, (os.cpu_count() or 2) - 1), ge=1)
    money_tol: Decimal = Field(default=Decimal("0.01"), ge=0)
    # PDF text-layer check (P1, lld.md §7.2). Measured 2026-12-03: real layers (samples 9, 10) score >= 0.99,
    # sample 7's garbage layer 0.88. Below either limit the page is OCR'd instead.
    text_layer_min_words: int = Field(default=20, ge=1)
    text_layer_min_quality: float = Field(default=0.95, ge=0, le=1)

    def require_google_api_key(self) -> str:
        if not self.google_api_key:
            raise SettingsError("GOOGLE_API_KEY is not set (environment or .env)")
        return self.google_api_key


# Environment variable -> Settings field. Only these are read.
ENV_VARS: dict[str, str] = {
    "GOOGLE_API_KEY": "google_api_key",
    "DATA_DIR": "data_dir",
    "RENDER_DPI": "render_dpi",
    "MAX_UPLOAD_MB": "max_upload_mb",
    "MODEL_EXTRACT": "model_extract",
    "BATCH_SIZE": "batch_size",
    "OCR_WORKERS": "ocr_workers",
    "MONEY_TOL": "money_tol",
    "TEXT_LAYER_MIN_WORDS": "text_layer_min_words",
    "TEXT_LAYER_MIN_QUALITY": "text_layer_min_quality",
}


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().strip('"').strip("'")
    return value or None


def load_settings(env: Mapping[str, str | None] | None = None, env_file: Path | None = REPO / ".env") -> Settings:
    """Build Settings from `env` (default: os.environ) layered over `env_file`. Pass env_file=None to skip it."""
    merged: dict[str, str | None] = {}
    if env_file is not None and env_file.exists():
        merged.update(dotenv_values(env_file))
    merged.update(os.environ if env is None else env)

    values = {field: v for var, field in ENV_VARS.items() if (v := _clean(merged.get(var))) is not None}
    try:
        return Settings(**values)
    except ValidationError as exc:
        field_to_var = {f: v for v, f in ENV_VARS.items()}
        problems = "; ".join(
            f"{field_to_var.get(str(err['loc'][0]), err['loc'][0])}: {err['msg']}" for err in exc.errors()
        )
        raise SettingsError(f"Invalid settings: {problems}") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The process-wide settings, read on first use."""
    return load_settings()
