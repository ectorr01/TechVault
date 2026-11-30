"""Accesso al database SQLite.

Responsabilità:
- aprire le connessioni (con `row_factory` e vincoli attivi);
- creare la cartella `data/` e la tabella `resources` al primo avvio;
- offrire query parametrizzate e transazioni.

Flusso dati:

    resource_service -> database -> data/techvault.db

Regola di sicurezza: nessuna query viene costruita concatenando stringhe.
Si usano sempre i segnaposto `?` o `:nome` di sqlite3, così i valori
inseriti dall'utente non possono diventare codice SQL.

Perché WAL: `journal_mode=WAL` permette di leggere l'archivio mentre
l'applicazione scrive, senza blocchi reciproci. È utile quando una
elaborazione lunga aggiorna una risorsa mentre la UI mostra l'elenco.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from techvault.config import DATA_DIR, DATABASE_FILE, ensure_data_dir

# Versione dello schema: serve a capire se il database va aggiornato.
# Va incrementata quando cambia la struttura delle tabelle.
SCHEMA_VERSION = 1

# Ogni elemento è una singola istruzione: `execute` ne accetta una sola
# per volta, e tenerle separate rende esplicita la transazione.
SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS resources (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        url            TEXT NOT NULL,
        normalized_url TEXT NOT NULL UNIQUE,
        title          TEXT NOT NULL DEFAULT '',
        domain         TEXT NOT NULL DEFAULT '',
        description    TEXT,
        content_text   TEXT,
        summary        TEXT,
        category       TEXT,
        tags_json      TEXT NOT NULL DEFAULT '[]',
        folder_path    TEXT NOT NULL DEFAULT '',
        published_at   TEXT,
        status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'processing', 'processed', 'error')),
        error_message  TEXT,
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL,
        processed_at   TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_resources_status ON resources(status)",
    "CREATE INDEX IF NOT EXISTS idx_resources_created_at ON resources(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_resources_domain ON resources(domain)",
    "CREATE INDEX IF NOT EXISTS idx_resources_category ON resources(category)",
    "CREATE INDEX IF NOT EXISTS idx_resources_folder_path ON resources(folder_path)",
)


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Apre una connessione al database, creando cartella e tabelle se serve.

    Il percorso predefinito è `data/techvault.db`. Nei test si passa un
    file temporaneo (o `":memory:"`) per non toccare i dati reali.
    """
    path = Path(db_path) if db_path is not None else DATABASE_FILE
    in_memory = str(path) == ":memory:"

    if not in_memory:
        path.parent.mkdir(parents=True, exist_ok=True)

    # check_same_thread=False non serve: Streamlit usa un thread per sessione
    # e ogni sessione apre la propria connessione.
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    # Se un'altra connessione sta scrivendo, aspetta fino a 5 secondi
    # invece di fallire subito con "database is locked".
    connection.execute("PRAGMA busy_timeout = 5000")

    if not in_memory:
        connection.execute("PRAGMA journal_mode = WAL")

    init_db(connection)
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    """Crea tabelle e indici mancanti e registra la versione dello schema.

    È idempotente: può essere chiamata a ogni avvio. Le istruzioni sono
    eseguite in un'unica transazione, quindi o si applica tutto lo schema
    o non si applica nulla.
    """
    with connection:
        for statement in SCHEMA_STATEMENTS:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def get_schema_version(connection: sqlite3.Connection) -> int:
    """Legge la versione dello schema salvata nel file SQLite."""
    row = connection.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def get_database_path() -> Path:
    """Percorso del database attivo (utile per backup ed esportazioni)."""
    return DATABASE_FILE


def backup_database(
    connection: sqlite3.Connection, destination: Path | None = None
) -> Path:
    """Crea una copia consistente del database e restituisce il percorso.

    Usa l'API di backup di SQLite (`Connection.backup`), che legge il
    database in una transazione: la copia è valida anche con WAL attivo e
    mentre l'applicazione è in uso. Copiare il file `.db` a mano, invece,
    con WAL può produrre un backup incompleto.

    Senza `destination` il file finisce in `data/backups/` con data e ora;
    se esiste già un file con lo stesso nome viene aggiunto un contatore,
    così nessun backup precedente viene sovrascritto.
    """
    ensure_data_dir()

    if destination is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        destination = DATA_DIR / "backups" / f"techvault-{stamp}.db"

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination = _unique_path(destination)

    target = sqlite3.connect(destination)
    try:
        with target:
            connection.backup(target)
    finally:
        target.close()

    return destination


def _unique_path(path: Path) -> Path:
    """Aggiunge -2, -3, ... al nome finché il file non esiste."""
    if not path.exists():
        return path

    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1
