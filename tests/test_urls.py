"""Test di validazione e normalizzazione degli URL (FASE 3).

La normalizzazione serve solo a riconoscere i duplicati: l'URL salvato
resta sempre quello originale.
"""

from __future__ import annotations

import pytest

from techvault.security import (
    UnsafeUrlError,
    extract_domain,
    is_valid_http_url,
    normalize_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://example.com/percorso?x=1#frammento",
        "https://sottodominio.example.co.uk/a",
        "https://example.com:8080/porta",
        "http://localhost:1234/v1",
        "https://[2001:db8::1]/pagina",
    ],
)
def test_accepts_valid_http_urls(url):
    assert is_valid_http_url(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "example.com",
        "/percorso/relativo",
        "ftp://example.com/file.zip",
        "javascript:void(0)",
        "mailto:qualcuno@example.com",
        "file:///C:/Windows/win.ini",
        "https://exa mple.com",
        "https://example.com:99999/porta-non-valida",
        "https://",
    ],
)
def test_rejects_invalid_urls(url):
    assert is_valid_http_url(url) is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # schema e dominio in minuscolo, percorso invariato
        ("HTTPS://Example.COM/Percorso", "https://example.com/Percorso"),
        # porta predefinita rimossa
        ("https://example.com:443/a", "https://example.com/a"),
        ("http://example.com:80/a", "http://example.com/a"),
        # porta non predefinita conservata
        ("http://example.com:8080/a", "http://example.com:8080/a"),
        # frammento rimosso
        ("https://example.com/a#sezione", "https://example.com/a"),
        # parametri di tracciamento rimossi, gli altri conservati
        (
            "https://example.com/a?utm_source=news&id=7&fbclid=abc",
            "https://example.com/a?id=7",
        ),
        # parametri ordinati per confronto stabile
        ("https://example.com/a?b=2&a=1", "https://example.com/a?a=1&b=2"),
        # barra finale rimossa (tranne la radice)
        ("https://example.com/a/", "https://example.com/a"),
        ("https://example.com/", "https://example.com/"),
        ("https://example.com", "https://example.com/"),
        # credenziali rimosse
        ("https://utente:segreta@example.com/a", "https://example.com/a"),
        # spazi e maiuscole nel percorso non vengono toccati
        ("https://example.com/A%20B", "https://example.com/A%20B"),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


def test_normalize_url_is_idempotent():
    once = normalize_url("HTTPS://Example.com/A/?utm_source=x#frag")

    assert normalize_url(once) == once


def test_http_and_https_are_different_resources():
    assert normalize_url("http://example.com/a") != normalize_url(
        "https://example.com/a"
    )


def test_normalize_url_rejects_invalid_input():
    with pytest.raises(UnsafeUrlError):
        normalize_url("ftp://example.com/file.zip")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://Example.com/A", "example.com"),
        ("https://www.example.com:8443/a", "www.example.com"),
        ("https://utente@example.com/a", "example.com"),
        ("non un url", ""),
        ("", ""),
    ],
)
def test_extract_domain(url, expected):
    assert extract_domain(url) == expected
