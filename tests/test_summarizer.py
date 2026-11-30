"""Test del riassunto AI e della pipeline completa (FASE 6).

Il modello non viene mai chiamato: `summarize` riceve un client finto e
la pipeline usa `summarize`/`extract_article` sostituiti con mock.
"""

from __future__ import annotations

import pytest

from techvault import database, resource_service
from techvault.article_extractor import ExtractedArticle, ExtractionError
from techvault.config import Settings
from techvault.lm_studio_client import LMStudioError
from techvault.models import ResourceStatus
from techvault.summarizer import (
    CATEGORIES,
    SummaryFormatError,
    SummaryResult,
    build_prompt,
    parse_summary_response,
    summarize,
)

VALID_JSON = (
    '{"summary": "Un riassunto di prova.", '
    '"category": "Intelligenza artificiale e LLM", '
    '"tags": ["LLM", "AI Agents", "Automazione"]}'
)

SETTINGS = Settings(
    lm_studio_url="http://localhost:1234/v1",
    model="qwen3.5-4b",
    max_input_chars=1_000,
    timeout_seconds=5,
)


# --- Prompt ---------------------------------------------------------------


def test_build_prompt_truncates_text():
    text = "A" * 50

    messages = build_prompt(text, max_chars=10)

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1]["content"].count("A") == 10
    assert "istruzioni" in messages[1]["content"]


def test_build_prompt_marks_article_as_untrusted():
    messages = build_prompt("testo", max_chars=100)

    assert "non attendibile" in messages[0]["content"].casefold()


def test_build_prompt_uses_default_limit_when_invalid():
    messages = build_prompt("testo", max_chars=0)

    assert "testo" in messages[1]["content"]


# --- Parsing della risposta -----------------------------------------------


def test_parse_summary_response_reads_valid_json():
    result = parse_summary_response(VALID_JSON)

    assert result.summary == "Un riassunto di prova."
    assert result.category == "Intelligenza artificiale e LLM"
    assert result.tags == ["LLM", "AI Agents", "Automazione"]


def test_parse_summary_response_strips_markdown_fence():
    raw = f"```json\n{VALID_JSON}\n```"

    assert parse_summary_response(raw).category == CATEGORIES[0]


def test_parse_summary_response_ignores_surrounding_text():
    raw = f"Ecco il risultato:\n{VALID_JSON}\nSpero vada bene."

    assert parse_summary_response(raw).summary == "Un riassunto di prova."


def test_parse_summary_response_maps_unknown_category_to_altro():
    raw = VALID_JSON.replace("Intelligenza artificiale e LLM", "Cucina")

    assert parse_summary_response(raw).category == "Altro"


def test_parse_summary_response_accepts_category_with_different_case():
    raw = VALID_JSON.replace(
        "Intelligenza artificiale e LLM", "intelligenza ARTIFICIALE e llm"
    )

    assert parse_summary_response(raw).category == "Intelligenza artificiale e LLM"


def test_parse_summary_response_cleans_and_limits_tags():
    raw = (
        '{"summary": "ok", "category": "Altro", '
        '"tags": ["uno", " uno ", "due", "tre", "quattro", "cinque", "sei", "sette"]}'
    )

    assert parse_summary_response(raw).tags == [
        "uno",
        "due",
        "tre",
        "quattro",
        "cinque",
        "sei",
    ]


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        ("nessun json qui", "non contiene un oggetto JSON"),
        ('{"summary": "", "category": "Altro", "tags": ["a"]}', "summary"),
        ('{"category": "Altro", "tags": ["a"]}', "summary"),
        ('{"summary": "ok", "tags": ["a"]}', "category"),
        ('{"summary": "ok", "category": "Altro", "tags": "a,b"}', "tags"),
        ('{"summary": "ok", "category": "Altro", "tags": []}', "tags"),
        ('{"summary": "ok", "category": "Altro", "tags": ["  "]}', "tags"),
        ("{json rotto", "JSON non valido"),
    ],
)
def test_parse_summary_response_rejects_invalid_payloads(raw, fragment):
    with pytest.raises(SummaryFormatError, match=fragment):
        parse_summary_response(raw)


# --- summarize: tentativi -------------------------------------------------


def test_summarize_returns_first_valid_answer():
    calls = []

    def fake_client(base_url, model, messages, *, timeout):
        calls.append(messages)
        return VALID_JSON

    result = summarize(
        "Testo dell'articolo",
        base_url=SETTINGS.lm_studio_url,
        model=SETTINGS.model,
        max_chars=1000,
        client=fake_client,
    )

    assert result.tags == ["LLM", "AI Agents", "Automazione"]
    assert len(calls) == 1


def test_summarize_retries_once_after_invalid_answer():
    responses = ["risposta senza json", VALID_JSON]
    calls = []

    def fake_client(base_url, model, messages, *, timeout):
        calls.append(list(messages))
        return responses.pop(0)

    result = summarize(
        "Testo",
        base_url=SETTINGS.lm_studio_url,
        model=SETTINGS.model,
        max_chars=1000,
        client=fake_client,
    )

    assert result.summary == "Un riassunto di prova."
    assert len(calls) == 2
    # Al secondo tentativo il modello vede la risposta sbagliata e l'errore.
    assert calls[1][-2] == {"role": "assistant", "content": "risposta senza json"}
    assert "non è valida" in calls[1][-1]["content"]


def test_summarize_gives_up_after_two_invalid_answers():
    calls = []

    def fake_client(base_url, model, messages, *, timeout):
        calls.append(messages)
        return "sempre senza json"

    with pytest.raises(SummaryFormatError, match="JSON"):
        summarize(
            "Testo",
            base_url=SETTINGS.lm_studio_url,
            model=SETTINGS.model,
            max_chars=1000,
            client=fake_client,
        )

    assert len(calls) == 2


def test_summarize_does_not_retry_connection_errors():
    calls = []

    def fake_client(base_url, model, messages, *, timeout):
        calls.append(messages)
        raise LMStudioError("server spento")

    with pytest.raises(LMStudioError):
        summarize(
            "Testo",
            base_url=SETTINGS.lm_studio_url,
            model=SETTINGS.model,
            max_chars=1000,
            client=fake_client,
        )

    assert len(calls) == 1


def test_summarize_rejects_empty_text_without_calling_model():
    def fake_client(*args, **kwargs):
        raise AssertionError("Non deve essere chiamato")

    with pytest.raises(SummaryFormatError, match="Nessun testo"):
        summarize(
            "   ",
            base_url=SETTINGS.lm_studio_url,
            model=SETTINGS.model,
            max_chars=1000,
            client=fake_client,
        )


# --- Pipeline completa ----------------------------------------------------


@pytest.fixture()
def connection(tmp_path):
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


def fake_extraction(url, timeout=20):
    return ExtractedArticle(
        title="Titolo estratto",
        domain="example.com",
        description="Descrizione",
        published_at="2026-10-15",
        content_text="Testo completo dell'articolo.",
    )


def test_process_resource_completes_with_processed_status(connection, monkeypatch):
    saved = resource_service.add_resource(connection, "https://example.com/articolo")
    monkeypatch.setattr(resource_service, "extract_article", fake_extraction)
    monkeypatch.setattr(
        resource_service,
        "summarize",
        lambda *args, **kwargs: SummaryResult(
            summary="Riassunto AI",
            category="Programmazione e guide",
            tags=["Python", "Tutorial"],
        ),
    )

    resource_service.process_resource(connection, saved.id, settings=SETTINGS)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.status is ResourceStatus.PROCESSED
    assert loaded.summary == "Riassunto AI"
    assert loaded.category == "Programmazione e guide"
    assert loaded.tags == ["Python", "Tutorial"]
    assert loaded.content_text == "Testo completo dell'articolo."
    assert loaded.processed_at is not None
    assert loaded.error_message is None


def test_process_resource_passes_settings_to_summarizer(connection, monkeypatch):
    saved = resource_service.add_resource(connection, "https://example.com/articolo")
    captured = {}

    def fake_summarize(text, **kwargs):
        captured["text"] = text
        captured.update(kwargs)
        return SummaryResult(summary="ok", category="Altro", tags=["uno"])

    monkeypatch.setattr(resource_service, "extract_article", fake_extraction)
    monkeypatch.setattr(resource_service, "summarize", fake_summarize)

    resource_service.process_resource(connection, saved.id, settings=SETTINGS)

    assert captured["base_url"] == SETTINGS.lm_studio_url
    assert captured["model"] == SETTINGS.model
    assert captured["max_chars"] == SETTINGS.max_input_chars
    assert captured["timeout"] == SETTINGS.timeout_seconds
    assert captured["text"] == "Testo completo dell'articolo."


def test_process_resource_keeps_content_when_ai_fails(connection, monkeypatch):
    saved = resource_service.add_resource(connection, "https://example.com/articolo")
    monkeypatch.setattr(resource_service, "extract_article", fake_extraction)

    def failing_summarize(*args, **kwargs):
        raise LMStudioError("LM Studio non raggiungibile")

    monkeypatch.setattr(resource_service, "summarize", failing_summarize)

    with pytest.raises(LMStudioError):
        resource_service.process_resource(connection, saved.id, settings=SETTINGS)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded.status is ResourceStatus.ERROR
    assert "Riassunto non riuscito" in loaded.error_message
    assert "non raggiungibile" in loaded.error_message
    # Il lavoro di estrazione non è andato perso.
    assert loaded.content_text == "Testo completo dell'articolo."
    assert loaded.title == "Titolo estratto"
    assert loaded.summary is None
    assert loaded.processed_at is None


def test_process_resource_stops_before_ai_when_extraction_fails(connection, monkeypatch):
    saved = resource_service.add_resource(connection, "https://example.com/articolo")

    def failing_extraction(url, timeout=20):
        raise ExtractionError("La pagina non esiste (HTTP 404)")

    def unexpected_summarize(*args, **kwargs):
        raise AssertionError("Il riassunto non deve partire")

    monkeypatch.setattr(resource_service, "extract_article", failing_extraction)
    monkeypatch.setattr(resource_service, "summarize", unexpected_summarize)

    with pytest.raises(ExtractionError):
        resource_service.process_resource(connection, saved.id, settings=SETTINGS)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded.status is ResourceStatus.ERROR
    assert loaded.error_message == "La pagina non esiste (HTTP 404)"
