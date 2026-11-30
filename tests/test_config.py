"""Test delle impostazioni locali (FASE 1).

Verificano che un file di configurazione mancante o corrotto non
impedisca l'avvio dell'applicazione e che il salvataggio sia reversibile.
"""

from __future__ import annotations

import json

import pytest

from techvault import config


@pytest.fixture()
def config_file(tmp_path, monkeypatch):
    """Fa puntare config.CONFIG_FILE a un file temporaneo, non a data/."""
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_FILE", path)
    return path


def test_load_settings_returns_defaults_when_file_missing(config_file):
    settings = config.load_settings()

    assert settings.lm_studio_url == config.DEFAULT_LM_STUDIO_URL
    assert settings.model == ""
    assert settings.max_input_chars == config.DEFAULT_MAX_INPUT_CHARS


def test_save_and_load_roundtrip(config_file):
    original = config.Settings(
        lm_studio_url="http://127.0.0.1:1234/v1",
        model="qwen3.5-4b",
        max_input_chars=500,
    )

    config.save_settings(original)

    assert json.loads(config_file.read_text(encoding="utf-8"))["model"] == "qwen3.5-4b"
    assert config.load_settings() == original


def test_load_settings_survives_corrupt_file(config_file):
    config_file.write_text("{non è json", encoding="utf-8")

    assert config.load_settings() == config.Settings()


def test_load_settings_ignores_unknown_keys(config_file):
    config_file.write_text(
        json.dumps({"lm_studio_url": "http://esempio/v1", "chiave_ignota": 1}),
        encoding="utf-8",
    )

    settings = config.load_settings()

    assert settings.lm_studio_url == "http://esempio/v1"
    assert settings.max_input_chars == config.DEFAULT_MAX_INPUT_CHARS
