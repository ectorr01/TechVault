"""Impostazioni locali dell'applicazione.

Le impostazioni non sono dati dell'archivio: vivono in un file JSON
leggibile (`data/config.json`) e non nel database SQLite. In questo modo
puoi modificarle anche a mano, e un backup del database resta
indipendente dalla configurazione.

Percorsi calcolati a partire dalla posizione di questo file, così
l'applicazione funziona anche se avviata da una directory diversa.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

# .../TechVault/techvault/config.py -> .../TechVault
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_FILE = DATA_DIR / "config.json"
DATABASE_FILE = DATA_DIR / "techvault.db"

# Indirizzo predefinito del server locale LM Studio (API OpenAI-compatible).
DEFAULT_LM_STUDIO_URL = "http://localhost:1234/v1"
# Modello preferito quando LM Studio lo espone.
PREFERRED_MODEL = "qwen/qwen3.5-9b"
# Limite di caratteri inviati al modello: evita prompt enormi e lenti.
DEFAULT_MAX_INPUT_CHARS = 12_000
DEFAULT_TIMEOUT_SECONDS = 60


@dataclass(slots=True)
class Settings:
    """Impostazioni modificabili dall'utente nella pagina Impostazioni."""

    lm_studio_url: str = DEFAULT_LM_STUDIO_URL
    model: str = ""
    max_input_chars: int = DEFAULT_MAX_INPUT_CHARS
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS


def ensure_data_dir() -> Path:
    """Crea la cartella `data/` se non esiste e ne restituisce il percorso."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def load_settings() -> Settings:
    """Legge le impostazioni da disco.

    Se il file manca, è illeggibile o contiene JSON non valido, restituisce
    i valori predefiniti invece di bloccare l'avvio: un file di
    configurazione rotto non deve impedire l'accesso all'archivio.
    Le chiavi sconosciute vengono ignorate.
    """
    defaults = Settings()

    if not CONFIG_FILE.exists():
        return defaults

    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults

    if not isinstance(raw, dict):
        return defaults

    known = {field.name for field in fields(Settings)}
    values = {key: value for key, value in raw.items() if key in known}
    return replace(defaults, **values)


def save_settings(settings: Settings) -> None:
    """Salva le impostazioni su `data/config.json` (UTF-8, indentato)."""
    ensure_data_dir()
    CONFIG_FILE.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
