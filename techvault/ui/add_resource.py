"""Pagina Aggiungi articolo.

Modulo per incollare un URL: validazione, controllo dei duplicati,
salvataggio con stato "pending". Sotto il modulo restano visibili le
risorse in attesa, così l'elaborazione può essere avviata subito.
"""

from __future__ import annotations

import sqlite3

import streamlit as st

from techvault import resource_service
from techvault.models import ResourceStatus
from techvault.resource_service import UrlCheckStatus
from techvault.ui.common import flash, render_resource_card, show_flash


def render(connection: sqlite3.Connection) -> None:
    st.title("Aggiungi articolo")
    show_flash()

    st.caption(
        "Incolla l'indirizzo di un articolo. Sono accettati solo URL "
        "completi con schema http:// o https://."
    )

    with st.form("add-resource-form", clear_on_submit=True):
        url = st.text_input("URL", placeholder="https://esempio.it/articolo")
        title = st.text_input(
            "Titolo (facoltativo)",
            help="Se vuoto viene usato l'URL, finché l'estrazione non trova il titolo vero.",
        )
        folder = st.text_input(
            "Cartella (facoltativa)",
            placeholder="es. AI/LLM",
            help="Utile per ritrovare la risorsa insieme ai preferiti importati.",
        )
        submitted = st.form_submit_button("Salva nell'archivio", type="primary")

    if submitted:
        _handle_submit(connection, url, title, folder)

    st.divider()
    st.subheader("Risorse in attesa")

    pending = resource_service.list_resources(
        connection, status=ResourceStatus.PENDING, limit=5
    )
    if not pending:
        st.caption("Nessuna risorsa in attesa di elaborazione.")
        return

    st.caption(
        "Avvia l'elaborazione con il pulsante sulla scheda: il testo viene "
        "estratto e riassunto dal modello locale."
    )
    for resource in pending:
        render_resource_card(resource, connection)


def _handle_submit(
    connection: sqlite3.Connection, url: str, title: str, folder: str
) -> None:
    """Valida l'URL e salva, mostrando un messaggio adatto al caso."""
    check = resource_service.check_url(connection, url)

    if check.status is UrlCheckStatus.INVALID:
        st.error(check.message)
        return

    if check.status is UrlCheckStatus.DUPLICATE:
        st.warning(check.message)
        if check.existing is not None:
            st.link_button("Apri la risorsa esistente", check.existing.url)
        return

    saved = resource_service.add_resource(
        connection, url, title=title, folder_path=folder
    )
    flash(f"Risorsa salvata: {saved.title}")
    st.rerun()
