"""Test del client LM Studio (FASE 6).

Le chiamate HTTP sono simulate: nessun modello e nessun server locale
devono essere attivi per eseguire i test.
"""

from __future__ import annotations

import pytest
import requests

from techvault import lm_studio_client
from techvault.lm_studio_client import (
    LMStudioError,
    chat_completion,
    list_models,
    pick_preferred_model,
)

BASE_URL = "http://localhost:1234/v1"
MODELS_PAYLOAD = {
    "object": "list",
    "data": [{"id": "qwen3.5-4b"}, {"id": "llama-3-8b"}],
}
CHAT_PAYLOAD = {
    "choices": [{"message": {"role": "assistant", "content": '{"summary": "ok"}'}}]
}


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("corpo non JSON")
        return self._payload


# --- list_models ----------------------------------------------------------


def test_list_models_returns_ids(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests, "get", lambda url, **kwargs: FakeResponse(200, MODELS_PAYLOAD)
    )

    assert list_models(BASE_URL) == ["qwen3.5-4b", "llama-3-8b"]


def test_list_models_builds_url_without_double_slash(monkeypatch):
    captured = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        return FakeResponse(200, MODELS_PAYLOAD)

    monkeypatch.setattr(lm_studio_client.requests, "get", fake_get)

    list_models("http://localhost:1234/v1/")

    assert captured["url"] == "http://localhost:1234/v1/models"


def test_list_models_reports_server_offline(monkeypatch):
    def failing_get(url, **kwargs):
        raise requests.ConnectionError("connessione rifiutata")

    monkeypatch.setattr(lm_studio_client.requests, "get", failing_get)

    with pytest.raises(LMStudioError, match="non raggiungibile"):
        list_models(BASE_URL)


def test_list_models_reports_http_error_with_detail(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests,
        "get",
        lambda url, **kwargs: FakeResponse(500, text="errore interno del server"),
    )

    with pytest.raises(LMStudioError, match="HTTP 500"):
        list_models(BASE_URL)


def test_list_models_rejects_non_json(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests, "get", lambda url, **kwargs: FakeResponse(200)
    )

    with pytest.raises(LMStudioError, match="non JSON"):
        list_models(BASE_URL)


def test_list_models_rejects_unexpected_shape(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests,
        "get",
        lambda url, **kwargs: FakeResponse(200, {"modelli": []}),
    )

    with pytest.raises(LMStudioError, match="formato inatteso"):
        list_models(BASE_URL)


def test_list_models_reports_no_models(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests,
        "get",
        lambda url, **kwargs: FakeResponse(200, {"data": []}),
    )

    with pytest.raises(LMStudioError, match="non ha restituito modelli"):
        list_models(BASE_URL)


def test_list_models_requires_http_base_url():
    with pytest.raises(LMStudioError, match="non valido"):
        list_models("localhost:1234")


# --- chat_completion ------------------------------------------------------


def test_chat_completion_sends_expected_payload(monkeypatch):
    captured = {}

    def fake_post(url, json=None, **kwargs):
        captured["url"] = url
        captured["json"] = json
        return FakeResponse(200, CHAT_PAYLOAD)

    monkeypatch.setattr(lm_studio_client.requests, "post", fake_post)

    content = chat_completion(
        BASE_URL, "qwen3.5-4b", [{"role": "user", "content": "ciao"}]
    )

    assert content == '{"summary": "ok"}'
    assert captured["url"] == f"{BASE_URL}/chat/completions"
    assert captured["json"]["model"] == "qwen3.5-4b"
    assert captured["json"]["stream"] is False
    assert captured["json"]["temperature"] == 0.1
    assert captured["json"]["messages"] == [{"role": "user", "content": "ciao"}]


def test_chat_completion_requires_model(monkeypatch):
    def unexpected_post(*args, **kwargs):
        raise AssertionError("Non deve partire nessuna richiesta")

    monkeypatch.setattr(lm_studio_client.requests, "post", unexpected_post)

    with pytest.raises(LMStudioError, match="Nessun modello"):
        chat_completion(BASE_URL, "   ", [])


def test_chat_completion_reports_connection_error(monkeypatch):
    def failing_post(*args, **kwargs):
        raise requests.Timeout("tempo scaduto")

    monkeypatch.setattr(lm_studio_client.requests, "post", failing_post)

    with pytest.raises(LMStudioError, match="non raggiungibile"):
        chat_completion(BASE_URL, "qwen", [])


def test_chat_completion_rejects_missing_content(monkeypatch):
    monkeypatch.setattr(
        lm_studio_client.requests,
        "post",
        lambda *args, **kwargs: FakeResponse(200, {"choices": []}),
    )

    with pytest.raises(LMStudioError, match="senza contenuto"):
        chat_completion(BASE_URL, "qwen", [])


def test_chat_completion_rejects_empty_content(monkeypatch):
    payload = {"choices": [{"message": {"content": "   "}}]}
    monkeypatch.setattr(
        lm_studio_client.requests,
        "post",
        lambda *args, **kwargs: FakeResponse(200, payload),
    )

    with pytest.raises(LMStudioError, match="risposta vuota"):
        chat_completion(BASE_URL, "qwen", [])


# --- Scelta del modello ---------------------------------------------------


def test_pick_preferred_model_matches_normalized_name():
    models = ["llama-3-8b", "qwen3.5-4b-instruct"]

    assert pick_preferred_model(models) == "qwen3.5-4b-instruct"


def test_pick_preferred_model_exact_match_wins():
    models = ["qwen3.5-4b-instruct", "qwen3.5-4b"]

    assert pick_preferred_model(models) == "qwen3.5-4b"


def test_pick_preferred_model_falls_back_to_first():
    assert pick_preferred_model(["llama-3-8b", "mistral"]) == "llama-3-8b"


def test_pick_preferred_model_with_empty_list():
    assert pick_preferred_model([]) is None
