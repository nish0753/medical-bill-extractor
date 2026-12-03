from decimal import Decimal
from pathlib import Path

import pytest

from app.core.settings import Settings, SettingsError, get_settings, load_settings


def test_defaults_without_env_or_file():
    s = load_settings({}, env_file=None)
    assert s.render_dpi == 200
    assert s.batch_size == 2
    assert s.model_extract == "gemini-2.5-flash"
    assert s.max_upload_mb == 20
    assert s.money_tol == Decimal("0.01")
    assert s.ocr_workers >= 1
    assert s.google_api_key is None


def test_env_values_are_parsed_and_cleaned(tmp_path: Path):
    s = load_settings({"RENDER_DPI": "250", "BATCH_SIZE": " 1 ", "GOOGLE_API_KEY": '"abc"',
                       "DATA_DIR": str(tmp_path), "MONEY_TOL": "0.05"}, env_file=None)
    assert (s.render_dpi, s.batch_size, s.google_api_key) == (250, 1, "abc")
    assert s.data_dir == tmp_path
    assert s.money_tol == Decimal("0.05")


def test_environment_overrides_env_file(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("RENDER_DPI=300\nBATCH_SIZE=3\n")
    s = load_settings({"RENDER_DPI": "150"}, env_file=env_file)
    assert s.render_dpi == 150  # environment wins
    assert s.batch_size == 3  # file fills the rest


def test_blank_values_fall_back_to_defaults():
    assert load_settings({"RENDER_DPI": "  ", "GOOGLE_API_KEY": ""}, env_file=None).render_dpi == 200


def test_unrelated_variables_are_ignored():
    load_settings({"PATH": "/bin", "GEMINI_MODEL": "x"}, env_file=None)


@pytest.mark.parametrize("var,value", [("RENDER_DPI", "abc"), ("BATCH_SIZE", "0"), ("MAX_UPLOAD_MB", "-1")])
def test_invalid_values_name_the_variable(var, value):
    with pytest.raises(SettingsError, match=var):
        load_settings({var: value}, env_file=None)


def test_settings_are_immutable():
    s = load_settings({}, env_file=None)
    with pytest.raises(Exception):
        s.batch_size = 5


def test_api_key_required_only_when_asked():
    with pytest.raises(SettingsError, match="GOOGLE_API_KEY"):
        load_settings({}, env_file=None).require_google_api_key()
    assert load_settings({"GOOGLE_API_KEY": "k"}, env_file=None).require_google_api_key() == "k"


def test_api_key_not_in_repr():
    assert "secret-key" not in repr(Settings(google_api_key="secret-key"))


def test_get_settings_is_read_once():
    get_settings.cache_clear()
    try:
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()
