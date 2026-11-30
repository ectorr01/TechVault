"""Client HTTP per LM Studio.

LM Studio espone un'API compatibile con quella di OpenAI:

    GET  {base_url}/models             -> elenco dei modelli caricati
    POST {base_url}/chat/completions   -> generazione della risposta

Usiamo `requests` direttamente, senza SDK: le richieste sono poche e
così il protocollo resta visibile e comprensibile.

Il server è locale, ma può essere spento: ogni funzione fallisce in modo
esplicito (`LMStudioError`) senza bloccare l'applicazione. La pagina
Impostazioni userà `list_models` anche come test di connessione.

Risposta attesa da `/models`:

    {"object": "list", "data": [{"id": "qwen3.5-4b", ...}, ...]}

Risposta attesa da `/chat/completions`:

    {"choices": [{"message": {"role": "assistant", "content": "..."}}]}
"""

from __future__ import annotations

from typing import Any

import requests

from techvault.config import PREFERRED_MODEL

# Timeout di connessione: se LM Studio è spento la connessione viene
# rifiutata subito, ma su Windows può restare in attesa qualche secondo.
CONNECT_TIMEOUT = 10

# Quanto testo dell'eventuale errore HTTP riportiamo nel messaggio.
_MAX_ERROR_DETAIL = 200


class LMStudioError(RuntimeError):
    """Errore di comunicazione o risposta non valida da LM Studio."""


def list_models(base_url: str, *, timeout: int = 10) -> list[str]:
    """Restituisce gli ID dei modelli disponibili."""
    base = _normalize_base_url(base_url)
    url = f"{base}/models"

    try:
        response = requests.get(url, timeout=(CONNECT_TIMEOUT, timeout))
    except requests.RequestException as exc:
        raise LMStudioError(
            f"LM Studio non raggiungibile su {base}. "
            "Controlla che il server locale sia avviato."
        ) from exc

    if response.status_code != 200:
        raise LMStudioError(
            f"LM Studio ha risposto con HTTP {response.status_code}{_detail(response)}"
        )

    payload = _json_payload(response)
    data = payload.get("data")

    if not isinstance(data, list):
        raise LMStudioError(
            "Risposta di LM Studio in formato inatteso: manca l'elenco 'data'"
        )

    models = [
        item["id"]
        for item in data
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]

    if not models:
        raise LMStudioError(
            "LM Studio non ha restituito modelli. Caricane uno nel server locale."
        )

    return models


def chat_completion(
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
    *,
    timeout: int = 180,
    temperature: float = 0.1,
) -> str:
    """Invia i messaggi e restituisce il testo della risposta.

    `temperature` bassa: vogliamo un output stabile e aderente al testo,
    non creativo. La generazione non è in streaming: aspettiamo la
    risposta completa, che per un riassunto breve richiede pochi secondi.
    """
    if not model.strip():
        raise LMStudioError(
            "Nessun modello selezionato: scegline uno nella pagina Impostazioni."
        )

    base = _normalize_base_url(base_url)
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }

    try:
        response = requests.post(
            url, json=payload, timeout=(CONNECT_TIMEOUT, timeout)
        )
    except requests.RequestException as exc:
        raise LMStudioError(
            f"LM Studio non raggiungibile su {base}. "
            "Controlla che il server locale sia avviato."
        ) from exc

    if response.status_code != 200:
        raise LMStudioError(
            f"LM Studio ha risposto con HTTP {response.status_code}{_detail(response)}"
        )

    body = _json_payload(response)

    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LMStudioError(
            "Risposta di LM Studio senza contenuto: formato inatteso"
        ) from exc

    if not isinstance(content, str) or not content.strip():
        raise LMStudioError("LM Studio ha restituito una risposta vuota")

    return content


def pick_preferred_model(
    models: list[str], preferred: str = PREFERRED_MODEL
) -> str | None:
    """Sceglie il modello preferito, se presente tra quelli disponibili.

    Il confronto ignora maiuscole, spazi e punteggiatura: `Qwen 3.5 4B`
    deve corrispondere a ID come `qwen3.5-4b` o `Qwen3.5-4B-Instruct`.
    Se non c'è corrispondenza si usa il primo modello disponibile, così
    l'applicazione resta utilizzabile anche con altri modelli.
    """
    if not models:
        return None

    target = _slug(preferred)
    for model in models:
        if _slug(model) == target:
            return model
    for model in models:
        if target in _slug(model):
            return model
    return models[0]


def _slug(value: str) -> str:
    """Riduce un nome a sole lettere e cifre minuscole."""
    return "".join(char for char in value.casefold() if char.isalnum())


def _normalize_base_url(base_url: str) -> str:
    """Toglie la barra finale e verifica che sia un URL http/https."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise LMStudioError("Indirizzo di LM Studio non configurato")
    if not base.startswith(("http://", "https://")):
        raise LMStudioError(
            f"Indirizzo di LM Studio non valido: {base!r} (serve http:// o https://)"
        )
    return base


def _json_payload(response: requests.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise LMStudioError("LM Studio ha restituito una risposta non JSON") from exc

    if not isinstance(payload, dict):
        raise LMStudioError("LM Studio ha restituito una risposta in formato inatteso")

    return payload


def _detail(response: requests.Response) -> str:
    """Riporta un estratto del corpo di errore, se utile."""
    text = (response.text or "").strip()
    if not text:
        return ""
    return f": {text[:_MAX_ERROR_DETAIL]}"
