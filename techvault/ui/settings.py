"""Pagina Impostazioni.

Configurazione dell'indirizzo di LM Studio, verifica della connessione,
scelta del modello tra quelli realmente disponibili e limite di testo
inviato al modello. Le impostazioni sono salvate in `data/config.json`.

La verifica della connessione è un'azione esplicita: contattare il server
a ogni rerun renderebbe l'interfaccia lenta quando LM Studio è spento.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import streamlit as st

from techvault import config, database, resource_service
from techvault.config import Settings, load_settings, save_settings
from techvault.lm_studio_client import LMStudioError, list_models, pick_preferred_model
from techvault.models import ResourceStatus
from techvault.ui.common import (
    escape_markdown,
    flash,
    format_date,
    process_with_feedback,
    show_flash,
)

MODELS_KEY = "available-models"
MODELS_URL_KEY = "available-models-url"


def render(connection: sqlite3.Connection) -> None:
    st.title("Impostazioni")
    show_flash()

    current = load_settings()

    _render_server_form(current)
    st.divider()
    _render_model_section(current)
    st.divider()
    _render_backup_section(connection)
    st.divider()
    _render_errors_section(connection)

    st.divider()
    st.caption(f"File di configurazione: `{config.CONFIG_FILE}`")
    st.caption(f"Database: `{config.DATABASE_FILE}`")


def _render_server_form(current: Settings) -> None:
    st.subheader("Server AI locale")

    with st.form("settings-form"):
        base_url = st.text_input(
            "Indirizzo di LM Studio",
            value=current.lm_studio_url,
            help="Endpoint compatibile OpenAI, di solito http://localhost:1234/v1",
        )
        max_chars = st.number_input(
            "Limite di caratteri inviati al modello",
            min_value=500,
            max_value=100_000,
            step=500,
            value=current.max_input_chars,
            help="Testi più lunghi vengono troncati prima di essere inviati.",
        )
        timeout = st.number_input(
            "Timeout delle richieste (secondi)",
            min_value=5,
            max_value=300,
            step=5,
            value=current.timeout_seconds,
        )
        submitted = st.form_submit_button("Salva impostazioni")

    if not submitted:
        return

    updated = replace(
        current,
        lm_studio_url=base_url.strip(),
        max_input_chars=int(max_chars),
        timeout_seconds=int(timeout),
    )
    save_settings(updated)
    flash("Impostazioni salvate.")
    st.rerun()


def _render_model_section(current: Settings) -> None:
    st.subheader("Connessione e modello")
    st.caption(f"Server configurato: `{current.lm_studio_url}`")

    if st.button("Verifica connessione"):
        try:
            models = list_models(current.lm_studio_url)
        except LMStudioError as exc:
            st.session_state[MODELS_KEY] = []
            st.session_state[MODELS_URL_KEY] = None
            st.error(str(exc))
        else:
            st.session_state[MODELS_KEY] = models
            st.session_state[MODELS_URL_KEY] = current.lm_studio_url
            st.success(f"Connesso. Modelli disponibili: {len(models)}.")

    models = st.session_state.get(MODELS_KEY) or []
    if st.session_state.get(MODELS_URL_KEY) != current.lm_studio_url:
        # L'elenco appartiene a un altro indirizzo: non è più affidabile.
        models = []

    if not models:
        if current.model:
            st.caption(f"Modello attualmente selezionato: `{current.model}`")
        else:
            st.caption("Nessun modello selezionato.")
        return

    preferred = (
        current.model
        if current.model in models
        else pick_preferred_model(models) or models[0]
    )
    index = models.index(preferred) if preferred in models else 0

    with st.form("model-form"):
        choice = st.selectbox("Modello da usare", models, index=index)
        saved = st.form_submit_button("Usa questo modello")

    if not saved:
        return

    save_settings(replace(current, model=choice))
    flash(f"Modello selezionato: {choice}")
    st.rerun()


def _render_backup_section(connection: sqlite3.Connection) -> None:
    st.subheader("Backup ed esportazione")

    columns = st.columns(2)

    # Il CSV è generato al volo: per qualche migliaio di righe costa
    # pochi millisecondi e resta sempre aggiornato.
    csv_text = resource_service.resources_to_csv(connection)
    columns[0].download_button(
        "Scarica l'archivio in CSV",
        data=csv_text.encode("utf-8"),
        file_name=f"techvault-{datetime.now():%Y-%m-%d}.csv",
        mime="text/csv",
        help="Separatore ';' e codifica UTF-8: si apre correttamente in Excel.",
    )

    if columns[1].button("Crea backup del database"):
        try:
            path = database.backup_database(connection)
        except (OSError, sqlite3.Error) as exc:
            st.error(f"Backup non riuscito: {exc}")
        else:
            flash(f"Backup creato: {path.name}")
            st.rerun()

    backups = _recent_backups()
    if backups:
        st.caption("Backup recenti:")
        for path in backups:
            size_kb = max(1, path.stat().st_size // 1024)
            st.caption(f"· {path.name} · {size_kb} KB")


def _recent_backups(limit: int = 5) -> list[Path]:
    """Gli ultimi backup presenti in `data/backups/`."""
    folder = config.DATA_DIR / "backups"
    if not folder.is_dir():
        return []

    files = sorted(
        folder.glob("*.db"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return files[:limit]


def _render_errors_section(connection: sqlite3.Connection) -> None:
    st.subheader("Ultimi errori")

    errors = resource_service.list_resources(
        connection, status=ResourceStatus.ERROR, limit=5
    )
    if not errors:
        st.caption("Nessun errore registrato.")
        return

    for resource in errors:
        with st.container(border=True):
            st.markdown(f"**{escape_markdown(resource.title)}**")
            st.caption(
                f"{resource.domain or 'dominio sconosciuto'} · "
                f"{format_date(resource.updated_at, with_time=True)}"
            )
            st.error(escape_markdown(resource.error_message or "Errore senza dettagli"))
            if st.button("Riprova", key=f"retry-{resource.id}"):
                if process_with_feedback(connection, resource):
                    st.rerun()
