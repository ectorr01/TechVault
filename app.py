"""Punto di ingresso di TechVault.

Avvio (dalla cartella del progetto, con il venv attivo):

    python -m streamlit run app.py --server.address 127.0.0.1

Il file si occupa solo della navigazione: apre una connessione al
database per la singola esecuzione della pagina, la passa alla pagina
scelta e la chiude alla fine.

Perché non una connessione condivisa: Streamlit riesegue lo script a
ogni interazione, anche da thread diversi. Aprire e chiudere una
connessione SQLite locale costa pochi millisecondi ed evita del tutto i
problemi di connessioni usate da thread non proprietari.
"""

from __future__ import annotations

import sqlite3

import streamlit as st

from techvault import __version__, config, database
from techvault.ui import (
    add_resource,
    archive,
    dashboard,
    import_bookmarks,
    settings,
)

# Etichetta mostrata -> funzione che disegna la pagina.
PAGES = {
    "Dashboard": dashboard.render,
    "Archivio": archive.render,
    "Aggiungi articolo": add_resource.render,
    "Importa preferiti": import_bookmarks.render,
    "Impostazioni": settings.render,
}

NAVIGATION_KEY = "navigation"
GOTO_KEY = "goto"


def main() -> None:
    # set_page_config deve essere il primo comando Streamlit eseguito.
    st.set_page_config(
        page_title="TechVault",
        page_icon="📚",
        layout="wide",
    )

    # Al primo avvio crea data/ e il database.
    config.ensure_data_dir()

    # I pulsanti delle pagine (es. "Importa preferiti" in Dashboard)
    # chiedono il cambio pagina scrivendo in `goto`. Va applicato prima
    # di creare il radio: dopo, Streamlit non permetterebbe di cambiarlo.
    target = st.session_state.get(GOTO_KEY)
    if target in PAGES:
        del st.session_state[GOTO_KEY]
        st.session_state[NAVIGATION_KEY] = target

    st.sidebar.title("📚 TechVault")
    st.sidebar.caption("Archivio intelligente di risorse tecnologiche")

    selected = st.sidebar.radio(
        "Navigazione",
        options=list(PAGES),
        key=NAVIGATION_KEY,
        label_visibility="collapsed",
    )

    st.sidebar.divider()
    st.sidebar.caption(f"Versione {__version__} · dati locali")

    try:
        connection = database.connect()
    except sqlite3.Error as exc:
        st.error(f"Impossibile aprire il database: {exc}")
        return

    try:
        PAGES[selected](connection)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
