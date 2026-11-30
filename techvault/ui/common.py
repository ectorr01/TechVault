"""Elementi condivisi dalle pagine dell'interfaccia.

Qui vivono le piccole funzioni che altrimenti verrebbero copiate in ogni
pagina: formattazione delle date, badge di stato, scheda di una risorsa,
messaggi "usa e getta" dopo un rerun e avvio dell'elaborazione.

Regola importante: tutto il testo che arriva dal web (titoli, riassunti,
messaggi di errore) passa da `escape_markdown` prima di finire in
`st.markdown`. Streamlit non interpreta HTML non sicuro, ma il markdown
sì: senza escape un titolo come `*ciao*` diventerebbe corsivo e un link
costruito ad arte potrebbe apparire come se fosse nostro.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

import streamlit as st

from techvault.article_extractor import ExtractionError
from techvault.config import load_settings
from techvault.lm_studio_client import LMStudioError
from techvault.models import Resource, ResourceStatus
from techvault.resource_service import process_resource
from techvault.summarizer import SummaryFormatError

STATUS_ICONS: dict[ResourceStatus, str] = {
    ResourceStatus.PENDING: "🕓",
    ResourceStatus.PROCESSING: "⏳",
    ResourceStatus.PROCESSED: "✅",
    ResourceStatus.ERROR: "⚠️",
}

# Caratteri che hanno un significato speciale nel markdown.
_MARKDOWN_SPECIALS = "\\`*_{}[]()#+-.!|>~"

# Quanto testo mostrare nell'espansione "Testo estratto".
_MAX_PREVIEW_CHARS = 20_000


def escape_markdown(text: str) -> str:
    """Neutralizza i caratteri markdown in un testo di provenienza esterna."""
    return "".join(
        f"\\{char}" if char in _MARKDOWN_SPECIALS else char for char in text
    )


def format_date(value: str | None, *, with_time: bool = False) -> str:
    """Converte una data ISO del database nel formato italiano.

    Le date con fuso orario vengono portate nell'ora locale; quelle senza
    (es. `2026-10-15`, data di pubblicazione) restano invariate.
    """
    if not value:
        return "—"

    text = value.strip()
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return text

    if moment.tzinfo is not None:
        moment = moment.astimezone()

    return moment.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")


def status_label(status: ResourceStatus) -> str:
    """Badge testuale con icona, es. `✅ Elaborata`."""
    return f"{STATUS_ICONS[status]} {status.label}"


def flash(message: str, *, kind: str = "success") -> None:
    """Salva un messaggio da mostrare dopo il prossimo `st.rerun()`.

    Senza questo accorgimento un `st.success` seguito da `st.rerun()`
    sparirebbe prima che l'utente lo veda.
    """
    st.session_state["flash"] = (kind, message)


def show_flash() -> None:
    """Mostra e consuma il messaggio salvato da `flash`."""
    if "flash" not in st.session_state:
        return

    kind, message = st.session_state["flash"]
    del st.session_state["flash"]

    renderer = {
        "success": st.success,
        "warning": st.warning,
        "error": st.error,
        "info": st.info,
    }.get(kind, st.info)
    renderer(message)


def go_to(page: str) -> None:
    """Chiede a `app.py` di cambiare pagina al prossimo rerun."""
    st.session_state["goto"] = page
    st.rerun()


def process_with_feedback(
    connection: sqlite3.Connection, resource: Resource
) -> bool:
    """Elabora una risorsa mostrando avanzamento ed errori.

    Restituisce True se l'elaborazione è riuscita. In quel caso il
    chiamante fa `st.rerun()` per aggiornare la scheda.
    """
    if resource.id is None:
        return False

    current = load_settings()
    if not current.model.strip():
        st.warning(
            "Nessun modello selezionato. Apri Impostazioni, verifica la "
            "connessione a LM Studio e scegli un modello."
        )
        return False

    with st.spinner("Estrazione del contenuto e riassunto in corso…"):
        try:
            process_resource(connection, resource.id, settings=current)
        except (ExtractionError, LMStudioError, SummaryFormatError) as exc:
            st.error(f"Elaborazione non riuscita: {exc}")
            return False

    flash(f"Elaborazione completata: {resource.title}")
    return True


def render_resource_card(
    resource: Resource,
    connection: sqlite3.Connection | None = None,
    *,
    show_content: bool = False,
) -> None:
    """Disegna la scheda di una risorsa.

    `connection` è necessaria solo per offrire il pulsante "Elabora ora":
    nella Dashboard, dove le schede sono solo informative, si può omettere.
    """
    with st.container(border=True):
        st.markdown(f"#### {escape_markdown(resource.title)}")

        meta = [resource.domain or "dominio sconosciuto"]
        if resource.published_at:
            meta.append(f"pubblicato il {format_date(resource.published_at)}")
        meta.append(status_label(resource.status))
        st.caption(" · ".join(meta))

        if resource.category:
            st.markdown(f"**Categoria:** {escape_markdown(resource.category)}")

        if resource.tags:
            tags = " · ".join(escape_markdown(tag) for tag in resource.tags)
            st.markdown(f"**Parole chiave:** {tags}")

        if resource.summary:
            st.markdown(escape_markdown(resource.summary))
        elif resource.description:
            st.caption(escape_markdown(resource.description))

        if resource.error_message:
            st.error(escape_markdown(resource.error_message))

        if show_content and resource.content_text:
            with st.expander("Testo estratto"):
                preview = resource.content_text[:_MAX_PREVIEW_CHARS]
                if len(resource.content_text) > _MAX_PREVIEW_CHARS:
                    preview += "\n\n[… testo troncato nell'anteprima]"
                st.text(preview)

        actions = st.columns([1, 1, 3])
        actions[0].link_button("Apri fonte", resource.url, icon="🔗")

        if connection is not None and resource.status in (
            ResourceStatus.PENDING,
            ResourceStatus.ERROR,
        ):
            if actions[1].button("Elabora ora", key=f"process-{resource.id}"):
                if process_with_feedback(connection, resource):
                    st.rerun()

        st.caption(f"Aggiunta il {format_date(resource.created_at, with_time=True)}")
