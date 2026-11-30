"""Pagina Importa preferiti.

Caricamento del file HTML esportato da Chrome o Edge, anteprima con
numero di collegamenti nuovi, duplicati e URL non validi, quindi
importazione effettiva.

L'anteprima non scrive nulla: il database viene modificato solo quando
l'utente preme "Importa".
"""

from __future__ import annotations

import sqlite3

import streamlit as st

from techvault import resource_service
from techvault.bookmark_importer import Bookmark
from techvault.ui.common import flash, show_flash


def render(connection: sqlite3.Connection) -> None:
    st.title("Importa preferiti")
    show_flash()

    st.caption(
        "Chrome: menu ⋮ → Preferiti → Gestione preferiti → ⋮ → Esporta "
        "preferiti. Edge: menu … → Preferiti → Gestisci preferiti → … → "
        "Esporta preferiti. Carica qui il file HTML ottenuto."
    )

    uploaded = st.file_uploader("File HTML dei preferiti", type=["html", "htm"])
    if uploaded is None:
        st.info(
            "Seleziona un file per vedere l'anteprima. Nessuna modifica viene "
            "fatta finché non confermi l'importazione."
        )
        return

    # utf-8-sig elimina il BOM che alcuni editor aggiungono; errors="replace"
    # evita di bloccare tutto per un byte non valido in un titolo.
    html = uploaded.getvalue().decode("utf-8-sig", errors="replace")
    preview = resource_service.preview_bookmarks(connection, html)

    columns = st.columns(4)
    columns[0].metric("Collegamenti nel file", preview.total, border=True)
    columns[1].metric("Nuovi", len(preview.new), border=True)
    columns[2].metric("Già presenti", len(preview.duplicates), border=True)
    columns[3].metric("Non validi", len(preview.invalid), border=True)

    new_tab, duplicates_tab, invalid_tab = st.tabs(
        [
            f"Nuovi ({len(preview.new)})",
            f"Già presenti ({len(preview.duplicates)})",
            f"Non validi ({len(preview.invalid)})",
        ]
    )

    with new_tab:
        _render_table(preview.new, "Nessun collegamento nuovo da importare.")
    with duplicates_tab:
        _render_table(
            preview.duplicates,
            "Nessun duplicato: tutti i collegamenti sono nuovi.",
        )
    with invalid_tab:
        _render_table(
            preview.invalid,
            "Nessun URL non valido nel file.",
        )

    st.divider()

    if not preview.new:
        st.success("Non ci sono nuovi collegamenti da importare.")
        return

    if st.button(
        f"Importa {len(preview.new)} collegamenti", type="primary"
    ):
        result = resource_service.import_bookmarks(connection, preview.new)
        message = f"Importati {result.imported} collegamenti."
        if result.skipped_duplicates:
            message += (
                f" {result.skipped_duplicates} erano già presenti "
                "e sono stati saltati."
            )
        flash(message)
        st.rerun()


def _render_table(bookmarks: list[Bookmark], empty_message: str) -> None:
    if not bookmarks:
        st.caption(empty_message)
        return

    st.dataframe(
        [
            {
                "Titolo": bookmark.title,
                "URL": bookmark.url,
                "Cartella": bookmark.folder_path or "—",
            }
            for bookmark in bookmarks
        ],
        hide_index=True,
        width="stretch",
    )
