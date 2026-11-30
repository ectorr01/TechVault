"""Test di download ed estrazione dei contenuti (FASE 5).

Nessun test apre connessioni reali: le risposte HTTP sono simulate con
`FakeSession` e la risoluzione DNS è sostituita con `monkeypatch`.
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from techvault import article_extractor, database, resource_service, security
from techvault.article_extractor import (
    MAX_REDIRECTS,
    ExtractedArticle,
    ExtractionError,
    extract_article,
    extract_from_html,
    fetch_html,
)
from techvault.models import ResourceStatus
from techvault.security import UnsafeUrlError

PUBLIC_IP = "93.184.216.34"
ARTICLE_HTML = (Path(__file__).parent / "fixtures" / "article.html").read_text("utf-8")
ARTICLE_URL = "https://example.com/qwen-35-agenti-locali"


# --- Doppioni HTTP --------------------------------------------------------


class FakeResponse:
    """Risposta HTTP minima, sufficiente per `fetch_html`."""

    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self.status_code = status_code
        self.headers = dict(headers or {})
        self._body = body
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start : start + chunk_size]

    def close(self) -> None:
        self.closed = True


class FakeSession:
    """Restituisce le risposte nell'ordine indicato e registra gli URL."""

    def __init__(self, *responses: FakeResponse) -> None:
        self._responses = list(responses)
        self.requested: list[str] = []

    def get(self, url: str, **kwargs):
        self.requested.append(url)
        if not self._responses:
            raise AssertionError(f"Richiesta inattesa verso {url}")
        return self._responses.pop(0)


def fake_dns(monkeypatch, ip: str) -> None:
    def resolver(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 0))]

    monkeypatch.setattr(security.socket, "getaddrinfo", resolver)


@pytest.fixture()
def public_dns(monkeypatch):
    fake_dns(monkeypatch, PUBLIC_IP)


# --- Protezione SSRF ------------------------------------------------------


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.10",
        "172.16.0.1",
        "169.254.1.1",
        "0.0.0.0",
        "100.64.0.1",
        "192.0.2.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
    ],
)
def test_assert_public_url_blocks_non_public_addresses(monkeypatch, ip):
    fake_dns(monkeypatch, ip)

    with pytest.raises(UnsafeUrlError):
        security.assert_public_url("https://example.com/pagina")


def test_assert_public_url_accepts_public_address(public_dns):
    security.assert_public_url("https://example.com/pagina")  # non solleva


def test_assert_public_url_reports_unresolvable_host(monkeypatch):
    def failing_resolver(*args, **kwargs):
        raise socket.gaierror("nome non trovato")

    monkeypatch.setattr(security.socket, "getaddrinfo", failing_resolver)

    with pytest.raises(UnsafeUrlError, match="risolvere"):
        security.assert_public_url("https://dominio-inesistente.example/")


def test_fetch_html_blocks_private_address_before_request(monkeypatch):
    fake_dns(monkeypatch, "127.0.0.1")
    session = FakeSession()

    with pytest.raises(UnsafeUrlError):
        fetch_html("http://interno.example/pagina", session=session)

    assert session.requested == []


def test_fetch_html_blocks_redirect_towards_private_address(monkeypatch):
    def resolver(host, port, *args, **kwargs):
        ip = PUBLIC_IP if host == "pubblico.example" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 0))]

    monkeypatch.setattr(security.socket, "getaddrinfo", resolver)
    session = FakeSession(
        FakeResponse(302, {"Location": "http://interno.example/segreto"})
    )

    with pytest.raises(UnsafeUrlError):
        fetch_html("http://pubblico.example/pagina", session=session)

    # La seconda richiesta non è mai partita.
    assert session.requested == ["http://pubblico.example/pagina"]


# --- Download -------------------------------------------------------------


def test_fetch_html_returns_body(public_dns):
    session = FakeSession(
        FakeResponse(200, {"Content-Type": "text/html"}, b"<html><body>ciao</body></html>")
    )

    html = fetch_html("https://example.com/a", session=session)

    assert html == "<html><body>ciao</body></html>"
    assert session.requested == ["https://example.com/a"]


def test_fetch_html_follows_relative_redirect(public_dns):
    session = FakeSession(
        FakeResponse(301, {"Location": "/nuova-pagina"}),
        FakeResponse(200, {"Content-Type": "text/html"}, b"<html><body>ok</body></html>"),
    )

    html = fetch_html("https://example.com/vecchia", session=session)

    assert "ok" in html
    assert session.requested == [
        "https://example.com/vecchia",
        "https://example.com/nuova-pagina",
    ]


def test_fetch_html_stops_after_too_many_redirects(public_dns):
    session = FakeSession(
        *[FakeResponse(302, {"Location": "/loop"}) for _ in range(MAX_REDIRECTS + 1)]
    )

    with pytest.raises(ExtractionError, match="reindirizza"):
        fetch_html("https://example.com/a", session=session)

    assert len(session.requested) == MAX_REDIRECTS + 1


def test_fetch_html_rejects_redirect_without_location(public_dns):
    with pytest.raises(ExtractionError, match="senza destinazione"):
        fetch_html("https://example.com/a", session=FakeSession(FakeResponse(302)))


@pytest.mark.parametrize(
    ("status", "fragment"),
    [
        (401, "autenticazione"),
        (403, "autenticazione"),
        (404, "non esiste"),
        (429, "Troppe richieste"),
        (500, "HTTP 500"),
    ],
)
def test_fetch_html_reports_http_errors(public_dns, status, fragment):
    with pytest.raises(ExtractionError, match=fragment):
        fetch_html("https://example.com/a", session=FakeSession(FakeResponse(status)))


def test_fetch_html_rejects_non_html_content(public_dns):
    session = FakeSession(
        FakeResponse(200, {"Content-Type": "application/pdf"}, b"%PDF-1.7")
    )

    with pytest.raises(ExtractionError, match="non è una pagina HTML"):
        fetch_html("https://example.com/file.pdf", session=session)


def test_fetch_html_accepts_missing_content_type(public_dns):
    session = FakeSession(FakeResponse(200, {}, b"<html><body>ok</body></html>"))

    assert "ok" in fetch_html("https://example.com/a", session=session)


def test_fetch_html_rejects_oversized_declared_length(public_dns):
    session = FakeSession(
        FakeResponse(
            200,
            {"Content-Type": "text/html", "Content-Length": "5000"},
            b"<html></html>",
        )
    )

    with pytest.raises(ExtractionError, match="supera il limite"):
        fetch_html("https://example.com/a", max_bytes=100, session=session)


def test_fetch_html_rejects_oversized_stream(public_dns):
    session = FakeSession(
        FakeResponse(200, {"Content-Type": "text/html"}, b"a" * 200)
    )

    with pytest.raises(ExtractionError, match="supera il limite"):
        fetch_html("https://example.com/a", max_bytes=100, session=session)


def test_fetch_html_decodes_utf8_without_charset(public_dns):
    body = "<html><body>Città</body></html>".encode("utf-8")
    session = FakeSession(FakeResponse(200, {"Content-Type": "text/html"}, body))

    assert "Città" in fetch_html("https://example.com/a", session=session)


def test_fetch_html_honours_declared_charset(public_dns):
    body = "<html><body>Città</body></html>".encode("cp1252")
    session = FakeSession(
        FakeResponse(200, {"Content-Type": "text/html; charset=windows-1252"}, body)
    )

    assert "Città" in fetch_html("https://example.com/a", session=session)


def test_fetch_html_rejects_invalid_url():
    with pytest.raises(ExtractionError, match="URL non valido"):
        fetch_html("ftp://example.com/file.zip", session=FakeSession())


# --- Estrazione -----------------------------------------------------------


def test_extract_from_html_returns_metadata_and_clean_text():
    article = extract_from_html(ARTICLE_HTML, ARTICLE_URL)

    assert article.title == "Qwen 3.5: cosa cambia per gli agenti AI locali"
    assert article.domain == "example.com"
    assert article.published_at == "2026-10-15"
    assert article.description is not None
    assert article.description.startswith("Analisi delle novità")
    assert "hardware consumer" in article.content_text
    # Menu e footer non fanno parte dell'articolo.
    assert "Contatti" not in article.content_text
    assert "Pubblicità" not in article.content_text


def test_extract_from_html_without_article_raises():
    with pytest.raises(ExtractionError, match="testo principale"):
        extract_from_html("<html><body></body></html>", "https://example.com/a")


def test_extract_from_html_leaves_missing_metadata_as_none():
    paragraph = "Questo paragrafo contiene testo sufficiente per l'estrazione. " * 3
    html = f"<html><body><article><p>{paragraph}</p><p>{paragraph}</p></article></body></html>"

    article = extract_from_html(html, "https://example.com/a")

    assert article.published_at is None
    assert article.description is None
    assert article.content_text


def test_extract_article_uses_fetch_html(monkeypatch):
    monkeypatch.setattr(
        article_extractor, "fetch_html", lambda url, timeout=20: ARTICLE_HTML
    )

    article = extract_article(ARTICLE_URL)

    assert article.title.startswith("Qwen 3.5")


# --- Servizio di elaborazione ---------------------------------------------


@pytest.fixture()
def connection(tmp_path):
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


def test_process_extraction_updates_resource(connection, monkeypatch):
    saved = resource_service.add_resource(connection, ARTICLE_URL)
    monkeypatch.setattr(
        resource_service,
        "extract_article",
        lambda url, timeout=20: ExtractedArticle(
            title="Titolo vero",
            domain="example.com",
            description="Descrizione",
            published_at="2026-10-15",
            content_text="Testo estratto",
        ),
    )

    resource_service.process_extraction(connection, saved.id)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.title == "Titolo vero"
    assert loaded.description == "Descrizione"
    assert loaded.published_at == "2026-10-15"
    assert loaded.content_text == "Testo estratto"
    assert loaded.error_message is None
    # Il riassunto AI non è ancora stato fatto.
    assert loaded.status is ResourceStatus.PENDING
    assert loaded.processed_at is None


def test_process_extraction_records_error_and_keeps_link(connection, monkeypatch):
    saved = resource_service.add_resource(connection, ARTICLE_URL)

    def failing_extraction(url, timeout=20):
        raise ExtractionError("La pagina non esiste (HTTP 404)")

    monkeypatch.setattr(resource_service, "extract_article", failing_extraction)

    with pytest.raises(ExtractionError, match="HTTP 404"):
        resource_service.process_extraction(connection, saved.id)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.status is ResourceStatus.ERROR
    assert loaded.error_message == "La pagina non esiste (HTTP 404)"
    assert loaded.content_text is None
    assert loaded.url == ARTICLE_URL


def test_process_extraction_keeps_existing_title_if_page_has_none(
    connection, monkeypatch
):
    saved = resource_service.add_resource(connection, ARTICLE_URL)
    monkeypatch.setattr(
        resource_service,
        "extract_article",
        lambda url, timeout=20: ExtractedArticle(
            title="",
            domain="example.com",
            description=None,
            published_at=None,
            content_text="Testo",
        ),
    )

    resource_service.process_extraction(connection, saved.id)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded.title == ARTICLE_URL


def test_process_extraction_missing_resource_raises(connection):
    with pytest.raises(resource_service.ResourceNotFoundError):
        resource_service.process_extraction(connection, 999)
