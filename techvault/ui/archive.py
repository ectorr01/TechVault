"""Pagina Archivio.

Elenca le risorse con filtri per categoria, dominio, stato e cartella
originale. Ogni scheda mostra i dati principali e, per le risorse in
attesa o con errore, il pulsante per avviare l'elaborazione.
"""

from __future__ import annotations

import sqlite3

import streamlit as st

from techvault import resource_service
from techvault.models import ResourceStatus
from techvault.ui.common import (
    go_to,
    render_resource_card,
    show_flash,
)

_ALL = "Tutti"


def render(connection: sqlite3.Connection) -> None:
    st.title("Archivio")
    show_flash()

    total = resource_service.count_resources(connection)
    if total == 0:
        st.info(
            "Nessuna risorsa salvata. Importa i preferiti o aggiungi un "
            "articolo per iniziare."
        )
        if st.button("Importa preferiti", type="primary"):
            go_to("Importa preferiti")
        return

    category, domain, folder, status, newest_first = _render_filters(connection)

    search = st.text_input(
        "Cerca nell'archivio",
        placeholder="Titolo, riassunto, categoria, parole chiave…",
        key="search-query",
    )

    resources = resource_service.list_resources(
        connection,
        category=category,
        domain=domain,
        folder_path=folder,
        status=status,
        search=search or None,
        newest_first=newest_first,
        limit=500,
    )

    term = search.strip()
    if term:
        noun = "risultato" if len(resources) == 1 else "risultati"
        st.caption(f"{len(resources)} {noun} per «{term}» su {total} risorse")
    else:
        st.caption(f"{len(resources)} risorse trovate su {total} totali")

    if not resources:
        if term:
            st.warning(f"Nessuna risorsa contiene «{term}».")
        else:
            st.warning("Nessuna risorsa corrisponde ai filtri selezionati.")
        return

    for resource in resources:
        render_resource_card(resource, connection, show_content=True)


def _render_filters(
    connection: sqlite3.Connection,
) -> tuple[str | None, str | None, str | None, ResourceStatus | None, bool]:
    """Disegna i filtri e traduce le scelte in parametri per il servizio."""
    categories = [_ALL] + resource_service.distinct_values(connection, "category")
    domains = [_ALL] + resource_service.distinct_values(connection, "domain")
    folders = [_ALL] + resource_service.distinct_values(connection, "folder_path")

    # Le etichette italiane sono le chiavi; il valore è lo stato (o None).
    statuses: dict[str, ResourceStatus | None] = {_ALL: None}
    statuses.update({status.label: status for status in ResourceStatus})

    with st.expander("Filtri e ordinamento", expanded=False):
        columns = st.columns(4)
        category = columns[0].selectbox("Categoria", categories, key="filter-category")
        domain = columns[1].selectbox("Dominio", domains, key="filter-domain")
        folder = columns[2].selectbox("Cartella", folders, key="filter-folder")
        status_label = columns[3].selectbox(
            "Stato", list(statuses), key="filter-status"
        )
        newest_first = st.toggle(
            "Più recenti prima", value=True, key="filter-order"
        )

    return (
        None if category == _ALL else category,
        None if domain == _ALL else domain,
        None if folder == _ALL else folder,
        statuses[status_label],
        newest_first,
    )
