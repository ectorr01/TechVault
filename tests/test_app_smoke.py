"""Test dell'interfaccia Streamlit (FASE 7).

`AppTest` esegue `app.py` in memoria, senza avviare un server web. Ogni
test usa un database e un file di configurazione temporanei: i dati
reali non vengono mai toccati.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from techvault import config, database, resource_service

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")

EXPECTED_PAGES = [
    "Dashboard",
    "Archivio",
    "Aggiungi articolo",
    "Importa preferiti",
    "Impostazioni",
]


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Database, configurazione e backup in una cartella temporanea."""
    monkeypatch.setattr(database, "DATABASE_FILE", tmp_path / "techvault.db")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    # `database` e `settings` importano `DATA_DIR` a loro volta: vanno
    # aggiornati entrambi i riferimenti, non solo quello in `config`.
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(database, "DATA_DIR", tmp_path / "data")


def _run_app() -> AppTest:
    app = AppTest.from_file(APP_PATH, default_timeout=60)
    app.run()
    return app


def _open_page(page: str) -> AppTest:
    app = _run_app()
    app.radio[0].set_value(page).run()
    return app


def _button(app: AppTest, label: str):
    """Cerca un pulsante per etichetta.

    L'indice posizionale è fragile: aggiungere un pulsante in pagina
    sposterebbe tutti i test successivi. L'etichetta no.
    """
    return next(button for button in app.button if button.label == label)


def _count_resources() -> int:
    connection = database.connect()
    try:
        return resource_service.count_resources(connection)
    finally:
        connection.close()


# --- Avvio e navigazione --------------------------------------------------


def test_app_starts_without_exceptions():
    app = _run_app()

    assert not app.exception
    assert app.title[0].value == "Dashboard"


def test_sidebar_lists_all_sections():
    app = _run_app()

    assert app.radio[0].options == EXPECTED_PAGES


@pytest.mark.parametrize("page", EXPECTED_PAGES)
def test_every_page_renders_with_empty_archive(page):
    app = _open_page(page)

    assert not app.exception
    assert app.title[0].value == page


# --- Dashboard ------------------------------------------------------------


def test_dashboard_shows_zero_metrics_on_empty_archive():
    app = _run_app()

    metrics = {metric.label: metric.value for metric in app.metric}

    assert int(metrics["Risorse totali"]) == 0
    assert int(metrics["Elaborate"]) == 0
    assert int(metrics["Con errori"]) == 0


def test_dashboard_explains_empty_state():
    app = _run_app()

    assert any("archivio è vuoto" in info.value for info in app.info)


# --- Aggiungi articolo ----------------------------------------------------


def test_add_resource_form_saves_entry():
    app = _open_page("Aggiungi articolo")

    app.text_input[0].input("https://example.com/articolo")
    _button(app, "Salva nell'archivio").click()
    app.run()

    assert not app.exception
    assert _count_resources() == 1


def test_add_resource_form_rejects_invalid_url():
    app = _open_page("Aggiungi articolo")

    app.text_input[0].input("ftp://example.com/file.zip")
    _button(app, "Salva nell'archivio").click()
    app.run()

    assert _count_resources() == 0
    assert any("non valido" in error.value for error in app.error)


def test_add_resource_form_warns_about_duplicate():
    connection = database.connect()
    try:
        resource_service.add_resource(connection, "https://example.com/articolo")
    finally:
        connection.close()

    app = _open_page("Aggiungi articolo")
    app.text_input[0].input("https://example.com/articolo?utm_source=news")
    _button(app, "Salva nell'archivio").click()
    app.run()

    assert _count_resources() == 1
    assert any("già nell'archivio" in warning.value for warning in app.warning)


# --- Archivio -------------------------------------------------------------


def test_archive_lists_saved_resource():
    connection = database.connect()
    try:
        resource_service.add_resource(
            connection,
            "https://example.com/articolo",
            title="Titolo di prova",
            folder_path="AI/LLM",
        )
    finally:
        connection.close()

    app = _open_page("Archivio")

    assert not app.exception
    rendered = " ".join(markdown.value for markdown in app.markdown)
    captions = " ".join(caption.value for caption in app.caption)
    assert "Titolo di prova" in rendered
    assert "example.com" in captions
    assert "AI/LLM" not in captions  # la cartella non è mostrata nella scheda


def test_archive_filters_by_status():
    connection = database.connect()
    try:
        resource_service.add_resource(
            connection, "https://example.com/a", title="Senza errori"
        )
    finally:
        connection.close()

    app = _open_page("Archivio")
    app.selectbox(key="filter-status").set_value("Errore").run()

    assert not app.exception
    assert any(
        "Nessuna risorsa corrisponde" in warning.value for warning in app.warning
    )


def test_archive_search_limits_cards_to_matches():
    connection = database.connect()
    try:
        resource_service.add_resource(
            connection, "https://example.com/qwen", title="Guida a Qwen"
        )
        resource_service.add_resource(
            connection, "https://example.com/altro", title="Altro articolo"
        )
    finally:
        connection.close()

    app = _open_page("Archivio")
    app.text_input(key="search-query").input("qwen").run()

    assert not app.exception
    rendered = " ".join(markdown.value for markdown in app.markdown)
    captions = " ".join(caption.value for caption in app.caption)
    assert "Guida a Qwen" in rendered
    assert "Altro articolo" not in rendered
    assert "1 risultato per «qwen»" in captions


def test_archive_search_without_matches_explains_why():
    connection = database.connect()
    try:
        resource_service.add_resource(connection, "https://example.com/a", title="Titolo")
    finally:
        connection.close()

    app = _open_page("Archivio")
    app.text_input(key="search-query").input("inesistente").run()

    assert not app.exception
    assert any("Nessuna risorsa contiene" in warning.value for warning in app.warning)


# --- Elaborazione senza modello -------------------------------------------


def test_process_without_model_shows_warning():
    connection = database.connect()
    try:
        resource_service.add_resource(connection, "https://example.com/a")
    finally:
        connection.close()

    app = _open_page("Archivio")
    _button(app, "Elabora ora").click()
    app.run()

    assert any(
        "Nessun modello selezionato" in warning.value for warning in app.warning
    )


# --- Impostazioni ---------------------------------------------------------


def test_settings_saves_server_url():
    app = _open_page("Impostazioni")

    app.text_input[0].input("http://127.0.0.1:4321/v1")
    _button(app, "Salva impostazioni").click()
    app.run()

    assert not app.exception
    assert config.load_settings().lm_studio_url == "http://127.0.0.1:4321/v1"


def test_settings_shows_configuration_paths():
    app = _open_page("Impostazioni")

    captions = " ".join(caption.value for caption in app.caption)
    assert "config.json" in captions
    assert "techvault.db" in captions
