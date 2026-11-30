"""Validazione degli URL e protezione dalle richieste verso la rete locale.

TechVault scarica pagine indicate dall'utente: senza controlli, un URL
come `http://127.0.0.1:8501` o `http://192.168.1.1` farebbe interrogare
al programma servizi interni (SSRF). Qui concentriamo le regole:

1. Sono ammessi solo schemi `http` e `https`.
2. L'host non deve risolvere a indirizzi privati, loopback, link-local
   o riservati (controllo in FASE 5, prima del download).
3. I redirect vanno controllati uno alla volta: un URL pubblico può
   rimandare a un indirizzo interno.
4. L'URL viene normalizzato per riconoscere i duplicati.

La normalizzazione non deve alterare il significato della risorsa:
conserviamo sempre l'URL originale in `resources.url` e usiamo la forma
normalizzata solo per il confronto.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import parse_qsl, urlencode, urlsplit

# Parametri di tracciamento aggiunti dai link condivisi: non identificano
# la risorsa, quindi vengono rimossi prima del confronto.
_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "yclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
        "ref_src",
        "ref_url",
    }
)

_ALLOWED_SCHEMES = frozenset({"http", "https"})


class UnsafeUrlError(ValueError):
    """L'URL non è valido o punta a un indirizzo non consentito."""


def is_valid_http_url(url: str) -> bool:
    """Vero se l'URL è assoluto, con schema http/https e host valido.

    Non controlla ancora che l'host sia pubblico: quello è compito di
    `assert_public_url`, che risolve il nome DNS.
    """
    if not isinstance(url, str):
        return False

    candidate = url.strip()
    if not candidate or any(char.isspace() for char in candidate):
        return False

    try:
        parts = urlsplit(candidate)
        # `parts.port` valida anche la porta (solleva ValueError se non
        # è un numero compreso tra 0 e 65535).
        _ = parts.port
    except ValueError:
        return False

    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        return False
    if not parts.netloc or not parts.hostname:
        return False

    return True


def extract_domain(url: str) -> str:
    """Restituisce il dominio in minuscolo, senza porta né credenziali.

    In caso di URL non valido restituisce stringa vuota: il dominio è un
    dato derivato, non deve mai far fallire un'importazione.
    """
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def normalize_url(url: str) -> str:
    """Restituisce la forma canonica usata per individuare i duplicati.

    Regole applicate (solo per il confronto, non per l'URL salvato):

    - schema e dominio in minuscolo, percorso invariato (maiuscole e
      minuscole possono contare sui server);
    - porta predefinita rimossa (80 per http, 443 per https);
    - credenziali `utente:password@` rimosse;
    - frammento `#sezione` rimosso;
    - parametri di tracciamento (`utm_*`, `fbclid`, ...) rimossi e
      rimanenti ordinati alfabeticamente;
    - barra finale rimossa dai percorsi non radice.

    Solleva `UnsafeUrlError` se l'URL non è valido.
    """
    if not is_valid_http_url(url):
        raise UnsafeUrlError(f"URL non valido: {url!r}")

    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()

    # Gli indirizzi IPv6 contengono ':' e vanno richiusi tra parentesi
    # quadre, altrimenti l'URL ricostruito sarebbe ambiguo.
    if ":" in host:
        host = f"[{host}]"

    port = parts.port
    default_port = 80 if scheme == "http" else 443
    netloc = host if port in (None, default_port) else f"{host}:{port}"

    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"

    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(key)
    ]
    query = urlencode(sorted(query_pairs), doseq=True)

    normalized = f"{scheme}://{netloc}{path}"
    if query:
        normalized = f"{normalized}?{query}"
    return normalized


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_PARAMS


def assert_public_url(url: str) -> None:
    """Solleva `UnsafeUrlError` se l'host è locale/privato/riservato.

    Il controllo avviene risolvendo il nome DNS e verificando *tutti* gli
    indirizzi restituiti: un dominio può puntare sia a un IP pubblico sia
    a uno interno. Va chiamato prima di ogni richiesta e dopo ogni
    redirect, perché un URL pubblico può rimandare a `127.0.0.1`.

    Limite noto: tra questo controllo e la connessione HTTP il DNS viene
    risolto di nuovo, quindi un attaccante che controlla il DNS potrebbe
    cambiare risposta nel frattempo (DNS rebinding). Per un'applicazione
    locale a utente singolo è un rischio accettabile; la difesa completa
    richiederebbe di fissare l'IP nella connessione.
    """
    if not is_valid_http_url(url):
        raise UnsafeUrlError(f"URL non valido: {url!r}")

    host = urlsplit(url).hostname or ""

    try:
        addresses = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"Impossibile risolvere il dominio {host}") from exc

    if not addresses:
        raise UnsafeUrlError(f"Impossibile risolvere il dominio {host}")

    for info in addresses:
        ip = ipaddress.ip_address(info[4][0])
        if not _is_public_address(ip):
            raise UnsafeUrlError(
                f"L'indirizzo {host} punta a una rete locale o riservata "
                f"({ip}) e non può essere scaricato"
            )


def _is_public_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Vero solo per indirizzi instradabili su Internet."""
    # Un indirizzo IPv4 "mappato" in IPv6 (::ffff:127.0.0.1) nasconde un
    # IPv4: va controllato l'indirizzo reale, non la forma IPv6.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_address(ip.ipv4_mapped)

    # is_global è False per loopback, reti private, link-local,
    # multicast, documentazione e altre riserve IANA.
    return ip.is_global
