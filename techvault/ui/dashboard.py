"""Pagina Dashboard.

Mostra i numeri dell'archivio e le ultime risorse aggiunte. Se il
database è vuoto non inventa dati: spiega da dove iniziare e offre i
collegamenti alle due azioni possibili (importare o aggiungere).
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


def render(connection: sqlite3.Connection) -> None:
    st.title("Dashboard")
    show_flash()

    total = resource_service.count_resources(connection)
    counts = resource_service.count_by_status(connection)

    columns = st.columns(4)
    columns[0].metric("Risorse totali", total, border=True)
    columns[1].metric("Elaborate", counts[ResourceStatus.PROCESSED], border=True)
    columns[2].metric(
        "In attesa",
        counts[ResourceStatus.PENDING] + counts[ResourceStatus.PROCESSING],
        border=True,
    )
    columns[3].metric("Con errori", counts[ResourceStatus.ERROR], border=True)

    if total == 0:
        st.info(
            "L'archivio è vuoto. Importa i preferiti esportati da Chrome o "
            "Edge, oppure incolla l'URL di un articolo."
        )
        actions = st.columns(3)
        if actions[0].button("Importa preferiti", type="primary"):
            go_to("Importa preferiti")
        if actions[1].button("Aggiungi articolo"):
            go_to("Aggiungi articolo")
        return

    st.divider()
    st.subheader("Ultime risorse aggiunte")

    latest = resource_service.list_resources(connection, limit=5)
    for resource in latest:
        render_resource_card(resource, connection)

    st.divider()
    st.subheader("Accesso rapido")
    actions = st.columns(3)
    if actions[0].button("Vai all'archivio"):
        go_to("Archivio")
    if actions[1].button("Aggiungi articolo"):
        go_to("Aggiungi articolo")
    if actions[2].button("Importa preferiti"):
        go_to("Importa preferiti")
