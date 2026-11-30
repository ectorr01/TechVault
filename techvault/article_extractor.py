"""Estrazione del contenuto delle pagine web.

Il modulo scarica una pagina e ne ricava titolo, dominio, descrizione,
data di pubblicazione e testo principale. L'estrazione del testo è
affidata a Trafilatura, che elimina menu, pubblicità e altri elementi
di contorno.

Regole:
- timeout obbligatorio e limite alla dimensione della pagina;
- nessun tentativo di aggirare paywall, login o protezioni;
- se l'estrazione fallisce, il collegamento resta comunque salvato e
  l'errore viene registrato;
- nessun metadato inventato: i campi mancanti restano `None`.

Tra `requests` (download) e Trafilatura (parsing) c'è `security.py`,
che blocca gli URL interni anche dopo i redirect.

Il download è fatto a mano (`allow_redirects=False`) invece di lasciare
che sia `requests` a seguire i redirect: così ogni salto passa da
`assert_public_url` e nessuna richiesta può finire su un indirizzo
interno senza controllo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

import requests
import trafilatura

from techvault.security import assert_public_url, extract_domain, is_valid_http_url

# Limite di sicurezza: una pagina più grande di così viene rifiutata
# prima di occupare memoria inutilmente.
MAX_DOWNLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REDIRECTS = 5

# Timeout (connect, read) in secondi. Il primo evita di restare appesi a
# un server che non risponde; il secondo limita l'attesa dei dati.
CONNECT_TIMEOUT = 10

# Ci identifichiamo: nessun travestimento da browser.
USER_AGENT = "TechVault/0.1 (archivio personale; +https://localhost)"

_HTML_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ExtractionError(RuntimeError):
    """Il contenuto non è scaricabile o non è un articolo leggibile."""


@dataclass(slots=True)
class ExtractedArticle:
    """Contenuto estratto da una pagina web."""

    title: str
    domain: str
    description: str | None
    published_at: str | None
    content_text: str


def fetch_html(
    url: str,
    *,
    timeout: int = 20,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    session: requests.Session | None = None,
) -> str:
    """Scarica una pagina HTML, seguendo i redirect in modo controllato.

    `session` è iniettabile per i test: così possiamo simulare risposte
    HTTP senza aprire connessioni reali.
    """
    if not is_valid_http_url(url):
        raise ExtractionError("URL non valido: sono accettati solo http e https")

    client = session or requests.Session()
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
    }

    current_url = url
    for _ in range(MAX_REDIRECTS + 1):
        # Controllo a ogni salto: il primo URL e ogni destinazione.
        assert_public_url(current_url)

        try:
            response = client.get(
                current_url,
                headers=headers,
                timeout=(CONNECT_TIMEOUT, timeout),
                stream=True,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise ExtractionError(
                f"Impossibile raggiungere la pagina: {exc}"
            ) from exc

        try:
            if response.status_code in _REDIRECT_CODES:
                location = response.headers.get("Location")
                if not location:
                    raise ExtractionError(
                        "La pagina ha risposto con un redirect senza destinazione"
                    )
                # Un Location può essere relativo ("/nuova-pagina").
                current_url = urljoin(current_url, location)
                continue

            _raise_for_status(response)
            _check_content_type(response)
            _check_declared_size(response, max_bytes)
            return _decode_body(response, max_bytes)
        finally:
            response.close()

    raise ExtractionError(
        f"La pagina reindirizza troppe volte (massimo {MAX_REDIRECTS})"
    )


def _raise_for_status(response: requests.Response) -> None:
    code = response.status_code

    if code in (401, 403):
        raise ExtractionError(
            f"La pagina richiede autenticazione o nega l'accesso (HTTP {code})"
        )
    if code == 404:
        raise ExtractionError("La pagina non esiste (HTTP 404)")
    if code == 429:
        raise ExtractionError("Troppe richieste al sito (HTTP 429): riprova più tardi")
    if code >= 400:
        raise ExtractionError(f"La pagina ha risposto con un errore HTTP {code}")


def _check_content_type(response: requests.Response) -> None:
    raw = response.headers.get("Content-Type", "")
    content_type = raw.split(";")[0].strip().lower()

    # Se il server non dichiara il tipo, proviamo comunque a leggerla:
    # molti siti lo omettono.
    if content_type and content_type not in _HTML_CONTENT_TYPES:
        raise ExtractionError(f"Il contenuto non è una pagina HTML ({content_type})")


def _check_declared_size(response: requests.Response, max_bytes: int) -> None:
    declared = response.headers.get("Content-Length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise ExtractionError(_size_message(max_bytes))


def _read_limited(response: requests.Response, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0

    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ExtractionError(_size_message(max_bytes))
        chunks.append(chunk)

    return b"".join(chunks)


def _size_message(max_bytes: int) -> str:
    return f"La pagina supera il limite di {max_bytes // (1024 * 1024)} MB"


def _decode_body(response: requests.Response, max_bytes: int) -> str:
    data = _read_limited(response, max_bytes)
    charset = _declared_charset(response.headers.get("Content-Type", ""))

    # Ordine dei tentativi: charset dichiarato dal server, poi UTF-8
    # (lo standard di fatto), infine cp1252 per i vecchi siti italiani.
    candidates = [charset] if charset else []
    candidates.extend(["utf-8", "cp1252"])

    for encoding in candidates:
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue

    # Ultima risorsa: non perdere il testo per pochi byte non validi.
    return data.decode("utf-8", errors="replace")


def _declared_charset(content_type: str) -> str | None:
    """Estrae `charset=...` dall'header, ignorando il default implicito.

    `requests` assume ISO-8859-1 per `text/*` senza charset: è la regola
    HTTP storica, ma oggi sbaglia quasi sempre. Leggendo l'header a mano
    usiamo quel valore solo se il server lo dichiara davvero.
    """
    for parameter in content_type.split(";")[1:]:
        key, _, value = parameter.strip().partition("=")
        if key.lower() == "charset" and value:
            return value.strip().strip('"').lower()
    return None


def extract_from_html(html: str, url: str) -> ExtractedArticle:
    """Estrae i dati da un HTML già scaricato (utile anche nei test)."""
    metadata = _safe_metadata(html, url)

    text = trafilatura.extract(
        html,
        url=url,
        include_comments=False,
        include_tables=False,
        favor_precision=True,
        output_format="txt",
    )

    if not text or not text.strip():
        raise ExtractionError(
            "Non è stato possibile riconoscere il testo principale della pagina"
        )

    title = _clean(metadata.title) if metadata else ""
    description = _clean(metadata.description) if metadata else ""
    published_at = _clean(metadata.date) if metadata else ""

    return ExtractedArticle(
        title=title,
        domain=extract_domain(url),
        description=description or None,
        # Accettiamo solo date complete: una data parziale o ambigua non
        # è un dato affidabile da mostrare.
        published_at=published_at if _ISO_DATE.match(published_at) else None,
        content_text=text.strip(),
    )


def _safe_metadata(html: str, url: str):
    """Legge i metadati senza far fallire l'estrazione del testo.

    I metadati sono un arricchimento: se il parser incontra HTML
    malformato, preferiamo perdere titolo e data piuttosto che l'intero
    articolo.
    """
    try:
        return trafilatura.extract_metadata(html, default_url=url)
    except Exception:  # noqa: BLE001 - parser di terze parti, input non fidato
        return None


def _clean(value: str | None) -> str:
    return " ".join((value or "").split())


def extract_article(url: str, *, timeout: int = 20) -> ExtractedArticle:
    """Scarica ed estrae il contenuto dell'articolo."""
    html = fetch_html(url, timeout=timeout)
    return extract_from_html(html, url)
