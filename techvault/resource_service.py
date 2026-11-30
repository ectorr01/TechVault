"""Casi d'uso dell'applicazione (livello di servizio).

L'interfaccia Streamlit non parla direttamente con il database né con
il modello AI: chiama queste funzioni. Vantaggi:

- la logica è testabile senza avviare Streamlit;
- le regole (duplicati, stati, errori) vivono in un solo posto;
- in futuro si potrà aggiungere un client diverso senza riscrivere la UI.

Casi d'uso previsti:

- import_bookmarks(html)      -> anteprima e importazione (FASE 3)
- add_resource(url)           -> inserimento manuale (FASE 4)
- process_resource(id)        -> estrazione + riassunto (FASE 5-6)
- list_resources(filters)     -> archivio con filtri (FASE 7-8)
- search_resources(query)     -> ricerca testuale (FASE 8)
- export_resources_csv()      -> esportazione (FASE 8)
- backup_database()           -> copia di sicurezza del DB (FASE 8)

In questa fase sono implementate le operazioni di base sul database.
Ogni funzione riceve la connessione come primo parametro: chi la chiama
decide quando aprire e chiudere la connessione (dependency injection
semplice, molto comoda nei test).
"""

from __future__ import annotations

import csv
import io
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum

from techvault.article_extractor import ExtractionError, extract_article
from techvault.bookmark_importer import Bookmark, parse_bookmarks_html
from techvault.config import Settings, load_settings
from techvault.lm_studio_client import LMStudioError
from techvault.models import Resource, ResourceStatus, utc_now_iso
from techvault.security import (
    UnsafeUrlError,
    extract_domain,
    is_valid_http_url,
    normalize_url,
)
from techvault.summarizer import SummaryFormatError, summarize

# Colonne modificabili dopo l'inserimento. `id`, `created_at` e
# `updated_at` sono gestiti dal servizio, non dal chiamante.
_UPDATE_COLUMNS: tuple[str, ...] = (
    "url",
    "normalized_url",
    "title",
    "domain",
    "description",
    "content_text",
    "summary",
    "category",
    "tags_json",
    "folder_path",
    "published_at",
    "status",
    "error_message",
    "processed_at",
)

_INSERT_SQL = """
    INSERT INTO resources (
        url, normalized_url, title, domain, description, content_text,
        summary, category, tags_json, folder_path, published_at, status,
        error_message, created_at, updated_at, processed_at
    ) VALUES (
        :url, :normalized_url, :title, :domain, :description, :content_text,
        :summary, :category, :tags_json, :folder_path, :published_at, :status,
        :error_message, :created_at, :updated_at, :processed_at
    )
"""


class DuplicateResourceError(ValueError):
    """La risorsa esiste già (stesso `normalized_url`)."""

    def __init__(self, normalized_url: str) -> None:
        super().__init__(f"Risorsa già presente nell'archivio: {normalized_url}")
        self.normalized_url = normalized_url


class ResourceNotFoundError(LookupError):
    """La risorsa richiesta non esiste."""

    def __init__(self, resource_id: int) -> None:
        super().__init__(f"Nessuna risorsa con id {resource_id}")
        self.resource_id = resource_id


@dataclass(slots=True)
class ImportPreview:
    """Analisi di un file di preferiti, prima dell'importazione.

    Le tre liste restano separate perché l'interfaccia le mostra in
    tabelle diverse: l'utente deve poter vedere *quali* link sono
    duplicati o non validi, non solo quanti sono.
    """

    new: list[Bookmark] = field(default_factory=list)
    duplicates: list[Bookmark] = field(default_factory=list)
    invalid: list[Bookmark] = field(default_factory=list)

    @property
    def total(self) -> int:
        """Numero di collegamenti letti dal file."""
        return len(self.new) + len(self.duplicates) + len(self.invalid)


@dataclass(slots=True)
class ImportResult:
    """Esito di un'importazione effettiva."""

    imported: int = 0
    skipped_duplicates: int = 0


class UrlCheckStatus(StrEnum):
    """Esito del controllo di un URL inserito a mano."""

    VALID = "valid"
    DUPLICATE = "duplicate"
    INVALID = "invalid"


@dataclass(slots=True)
class UrlCheck:
    """Risultato di `check_url`, pronto da mostrare nella UI.

    Contiene sia l'esito sia il messaggio in italiano: la pagina "Aggiungi
    articolo" non deve ricostruire il testo dell'errore.
    """

    url: str
    status: UrlCheckStatus
    normalized_url: str | None = None
    existing: Resource | None = None
    message: str = ""

    @property
    def is_valid(self) -> bool:
        return self.status is UrlCheckStatus.VALID


def insert_resource(connection: sqlite3.Connection, resource: Resource) -> Resource:
    """Inserisce una nuova risorsa e restituisce la copia con `id` e date.

    Solleva `DuplicateResourceError` se `normalized_url` è già presente:
    è il vincolo UNIQUE del database a garantirlo, non un controllo
    separato (che sarebbe soggetto a race condition).
    """
    now = utc_now_iso()
    row = resource.to_row()
    # Se il chiamante ha già impostato una data (es. importazione di
    # preferiti vecchi) la rispettiamo, altrimenti usiamo adesso.
    row["created_at"] = resource.created_at or now
    row["updated_at"] = row["created_at"]

    try:
        with connection:  # commit se tutto va bene, rollback se solleva
            cursor = connection.execute(_INSERT_SQL, row)
    except sqlite3.IntegrityError as exc:
        if "normalized_url" in str(exc):
            raise DuplicateResourceError(resource.normalized_url) from exc
        raise

    return replace(
        resource,
        id=int(cursor.lastrowid or 0),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_resource(connection: sqlite3.Connection, resource_id: int) -> Resource | None:
    """Restituisce la risorsa con quell'id, oppure None."""
    row = connection.execute(
        "SELECT * FROM resources WHERE id = ?", (resource_id,)
    ).fetchone()
    return Resource.from_row(row) if row else None


def get_by_normalized_url(
    connection: sqlite3.Connection, normalized_url: str
) -> Resource | None:
    """Cerca una risorsa tramite l'URL normalizzato (controllo duplicati)."""
    row = connection.execute(
        "SELECT * FROM resources WHERE normalized_url = ?", (normalized_url,)
    ).fetchone()
    return Resource.from_row(row) if row else None


def update_resource(connection: sqlite3.Connection, resource: Resource) -> Resource:
    """Aggiorna tutti i campi modificabili e la data `updated_at`."""
    if resource.id is None:
        raise ValueError("Impossibile aggiornare una risorsa senza id")

    now = utc_now_iso()
    row = resource.to_row()
    row["updated_at"] = now

    assignments = ", ".join(f"{column} = :{column}" for column in _UPDATE_COLUMNS)
    sql = f"UPDATE resources SET {assignments}, updated_at = :updated_at WHERE id = :id"

    try:
        with connection:
            cursor = connection.execute(sql, {**row, "id": resource.id})
    except sqlite3.IntegrityError as exc:
        if "normalized_url" in str(exc):
            raise DuplicateResourceError(resource.normalized_url) from exc
        raise

    if cursor.rowcount == 0:
        raise ResourceNotFoundError(resource.id)

    return replace(resource, updated_at=now)


def set_status(
    connection: sqlite3.Connection,
    resource_id: int,
    status: ResourceStatus,
    *,
    error_message: str | None = None,
) -> None:
    """Cambia solo lo stato (e l'eventuale errore) di una risorsa.

    Quando lo stato diventa `processed` registriamo anche `processed_at`.
    Negli altri casi `processed_at` resta com'è: rielaborare una risorsa
    non deve cancellare la prova che era già stata elaborata.
    """
    now = utc_now_iso()

    if status is ResourceStatus.PROCESSED:
        sql = (
            "UPDATE resources SET status = ?, error_message = ?, updated_at = ?, "
            "processed_at = ? WHERE id = ?"
        )
        params: tuple[object, ...] = (status.value, error_message, now, now, resource_id)
    else:
        sql = (
            "UPDATE resources SET status = ?, error_message = ?, updated_at = ? "
            "WHERE id = ?"
        )
        params = (status.value, error_message, now, resource_id)

    with connection:
        cursor = connection.execute(sql, params)

    if cursor.rowcount == 0:
        raise ResourceNotFoundError(resource_id)


def list_resources(
    connection: sqlite3.Connection,
    *,
    status: ResourceStatus | None = None,
    category: str | None = None,
    domain: str | None = None,
    folder_path: str | None = None,
    search: str | None = None,
    newest_first: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> list[Resource]:
    """Elenca le risorse con filtri e ricerca testuale opzionali.

    La ricerca cerca la stessa stringa in titolo, descrizione, riassunto,
    categoria e tag. `%` e `_` vengono trattati come caratteri normali,
    non come jolly: chi cerca "100%" non deve ottenere tutto l'archivio.

    I nomi delle colonne sono costanti del codice, i valori passano come
    parametri: la query resta sicura anche se un filtro arriva dalla UI.
    """
    clauses: list[str] = []
    params: dict[str, object] = {}

    if status is not None:
        clauses.append("status = :status")
        params["status"] = status.value
    if category is not None:
        clauses.append("category = :category")
        params["category"] = category
    if domain is not None:
        clauses.append("domain = :domain")
        params["domain"] = domain
    if folder_path is not None:
        clauses.append("folder_path = :folder_path")
        params["folder_path"] = folder_path

    term = (search or "").strip()
    if term:
        pattern = f"%{_escape_like(term)}%"
        params["pattern"] = pattern
        clauses.append(
            "("
            "title LIKE :pattern ESCAPE '\\' "
            "OR description LIKE :pattern ESCAPE '\\' "
            "OR summary LIKE :pattern ESCAPE '\\' "
            "OR category LIKE :pattern ESCAPE '\\' "
            "OR tags_json LIKE :pattern ESCAPE '\\'"
            ")"
        )

    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    direction = "DESC" if newest_first else "ASC"

    sql = (
        f"SELECT * FROM resources{where} "
        f"ORDER BY created_at {direction}, id {direction} "
        "LIMIT :limit OFFSET :offset"
    )
    params["limit"] = max(0, limit)
    params["offset"] = max(0, offset)

    rows = connection.execute(sql, params).fetchall()
    return [Resource.from_row(row) for row in rows]


def _escape_like(value: str) -> str:
    """Rende letterali i caratteri speciali di LIKE.

    In SQL `%` significa "qualsiasi cosa" e `_` "un carattere": senza
    escape, cercare `%` restituirebbe l'intero archivio.
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def count_resources(connection: sqlite3.Connection) -> int:
    """Numero totale di risorse salvate."""
    row = connection.execute("SELECT COUNT(*) FROM resources").fetchone()
    return int(row[0])


def count_by_status(connection: sqlite3.Connection) -> dict[ResourceStatus, int]:
    """Conteggio per stato; gli stati assenti valgono 0."""
    counts = {status: 0 for status in ResourceStatus}
    rows = connection.execute(
        "SELECT status, COUNT(*) AS total FROM resources GROUP BY status"
    ).fetchall()
    for row in rows:
        counts[ResourceStatus(row["status"])] = int(row["total"])
    return counts


# Colonne che l'utente può usare come filtro nella pagina Archivio.
_FILTERABLE_COLUMNS = frozenset({"category", "domain", "folder_path"})


def distinct_values(connection: sqlite3.Connection, column: str) -> list[str]:
    """Valori distinti e non vuoti di una colonna filtrabile.

    Serve a popolare i menu dei filtri con i valori realmente presenti.
    Il nome della colonna è verificato contro una lista chiusa: non può
    arrivare dall'esterno e finire dentro la query.
    """
    if column not in _FILTERABLE_COLUMNS:
        raise ValueError(f"Colonna non filtrabile: {column}")

    rows = connection.execute(
        f"SELECT DISTINCT {column} FROM resources "
        f"WHERE {column} IS NOT NULL AND {column} <> '' "
        f"ORDER BY {column} COLLATE NOCASE"
    ).fetchall()
    return [row[0] for row in rows]


def delete_resource(connection: sqlite3.Connection, resource_id: int) -> bool:
    """Elimina una risorsa. Restituisce False se non esisteva."""
    with connection:
        cursor = connection.execute("DELETE FROM resources WHERE id = ?", (resource_id,))
    return cursor.rowcount > 0


# --- Importazione dei preferiti ------------------------------------------


def bookmark_to_resource(bookmark: Bookmark) -> Resource:
    """Converte un segnalibro nel modello `Resource`.

    L'URL originale resta intatto; `normalized_url` è la forma usata per
    il confronto. Il dominio viene ricavato dall'URL, non dal file HTML:
    il file potrebbe non contenerlo o contenerlo sbagliato.
    """
    url = bookmark.url.strip()
    return Resource(
        url=url,
        normalized_url=normalize_url(url),
        title=bookmark.title.strip() or url,
        domain=extract_domain(url),
        folder_path=bookmark.folder_path,
        status=ResourceStatus.PENDING,
    )


def preview_bookmarks(connection: sqlite3.Connection, html: str) -> ImportPreview:
    """Analizza il file HTML senza scrivere nulla nel database.

    Un collegamento è considerato duplicato se:
    - esiste già nell'archivio (stesso `normalized_url`), oppure
    - compare più volte nello stesso file.

    Il secondo caso è frequente: lo stesso articolo salvato in due
    cartelle diverse.
    """
    preview = ImportPreview()
    seen: set[str] = set()

    for bookmark in parse_bookmarks_html(html):
        url = bookmark.url.strip()

        if not is_valid_http_url(url):
            preview.invalid.append(bookmark)
            continue

        normalized = normalize_url(url)
        if normalized in seen or get_by_normalized_url(connection, normalized):
            preview.duplicates.append(bookmark)
            continue

        seen.add(normalized)
        preview.new.append(bookmark)

    return preview


def import_bookmarks(
    connection: sqlite3.Connection, bookmarks: Iterable[Bookmark]
) -> ImportResult:
    """Inserisce i segnalibri indicati, saltando quelli non validi o già presenti.

    Ogni inserimento ha la propria transazione: se una riga fallisce, le
    altre vengono comunque salvate. Il controllo dei duplicati è
    ripetuto qui perché tra l'anteprima e l'importazione l'archivio
    potrebbe essere cambiato (o l'utente potrebbe chiamare la funzione
    direttamente).
    """
    result = ImportResult()

    for bookmark in bookmarks:
        url = bookmark.url.strip()
        if not is_valid_http_url(url):
            continue

        try:
            insert_resource(connection, bookmark_to_resource(bookmark))
        except DuplicateResourceError:
            result.skipped_duplicates += 1
            continue

        result.imported += 1

    return result


# --- Inserimento manuale -------------------------------------------------


def check_url(connection: sqlite3.Connection, url: str) -> UrlCheck:
    """Controlla un URL prima del salvataggio, senza scrivere nulla.

    Restituisce un esito con messaggio già in italiano: la UI mostra
    `check.message` e, se presente, il collegamento alla risorsa
    esistente (`check.existing`).
    """
    candidate = (url or "").strip()

    if not candidate:
        return UrlCheck(
            url=candidate,
            status=UrlCheckStatus.INVALID,
            message="Inserisci un indirizzo web.",
        )

    if not is_valid_http_url(candidate):
        return UrlCheck(
            url=candidate,
            status=UrlCheckStatus.INVALID,
            message=(
                "Indirizzo non valido: sono accettati solo URL completi "
                "che iniziano con http:// o https://."
            ),
        )

    normalized = normalize_url(candidate)
    existing = get_by_normalized_url(connection, normalized)

    if existing is not None:
        titolo = existing.title or existing.url
        return UrlCheck(
            url=candidate,
            status=UrlCheckStatus.DUPLICATE,
            normalized_url=normalized,
            existing=existing,
            message=f"Questo indirizzo è già nell'archivio: {titolo}",
        )

    return UrlCheck(
        url=candidate,
        status=UrlCheckStatus.VALID,
        normalized_url=normalized,
        message="Indirizzo pronto per il salvataggio.",
    )


def add_resource(
    connection: sqlite3.Connection,
    url: str,
    *,
    title: str = "",
    folder_path: str = "",
) -> Resource:
    """Salva una risorsa inserita a mano.

    - URL non valido -> `UnsafeUrlError` (messaggio già pronto);
    - URL già presente -> `DuplicateResourceError`;
    - altrimenti la risorsa viene salvata con stato `pending`.

    Il titolo è facoltativo: senza titolo si usa l'URL, che verrà
    sostituito dal titolo vero durante l'estrazione (FASE 5).
    """
    check = check_url(connection, url)

    if check.status is UrlCheckStatus.INVALID:
        raise UnsafeUrlError(check.message)

    if check.status is UrlCheckStatus.DUPLICATE:
        raise DuplicateResourceError(check.normalized_url or check.url)

    # Ramo difensivo: se `check_url` cambia in futuro, non salviamo mai
    # una risorsa senza URL normalizzato.
    if check.normalized_url is None:
        raise UnsafeUrlError(check.message)

    resource = Resource(
        url=check.url,
        normalized_url=check.normalized_url,
        title=title.strip() or check.url,
        domain=extract_domain(check.url),
        folder_path=folder_path.strip(),
        status=ResourceStatus.PENDING,
    )
    return insert_resource(connection, resource)


# --- Elaborazione: estrazione del contenuto ------------------------------


def process_extraction(
    connection: sqlite3.Connection,
    resource_id: int,
    *,
    timeout: int = 20,
) -> Resource:
    """Scarica ed estrae il contenuto di una risorsa, aggiornando il database.

    Sequenza:
    1. stato -> `processing` (visibile se la UI si aggiorna durante);
    2. download + estrazione;
    3. successo: titolo, descrizione, data e testo salvati, stato -> `pending`
       (manca ancora il riassunto AI, che arriverà in FASE 6);
    4. errore: stato -> `error` con messaggio, poi l'eccezione viene
       rilanciata perché la UI possa mostrarla.

    Il collegamento non viene mai eliminato in caso di errore.
    """
    resource = get_resource(connection, resource_id)
    if resource is None:
        raise ResourceNotFoundError(resource_id)

    set_status(connection, resource_id, ResourceStatus.PROCESSING)

    try:
        article = extract_article(resource.url, timeout=timeout)
    except ExtractionError as exc:
        set_status(
            connection,
            resource_id,
            ResourceStatus.ERROR,
            error_message=str(exc),
        )
        raise

    # Non sovrascriviamo il titolo con una stringa vuota: se la pagina non
    # ne espone uno, teniamo quello che avevamo (spesso l'URL).
    resource.title = article.title or resource.title
    resource.domain = article.domain or resource.domain
    resource.description = article.description
    resource.published_at = article.published_at
    resource.content_text = article.content_text
    resource.error_message = None
    resource.status = ResourceStatus.PENDING

    return update_resource(connection, resource)


# --- Elaborazione completa: estrazione + riassunto -----------------------


def process_resource(
    connection: sqlite3.Connection,
    resource_id: int,
    *,
    settings: Settings | None = None,
) -> Resource:
    """Esegue l'intera elaborazione di una risorsa.

    Passi:
    1. estrazione del contenuto (`process_extraction`), salvata subito;
    2. riassunto, categoria e tag tramite LM Studio;
    3. stato -> `processed` con `processed_at`.

    Se l'AI fallisce, il testo estratto **resta salvato** e la risorsa va
    in stato `error` con un messaggio diagnostico: non si perde il lavoro
    fatto e si può riprovare quando il server torna disponibile.
    """
    active = settings or load_settings()

    # Se questa parte fallisce, `process_extraction` ha già registrato
    # l'errore e il contenuto non esiste: non c'è nulla da riassumere.
    resource = process_extraction(
        connection, resource_id, timeout=active.timeout_seconds
    )

    try:
        result = summarize(
            resource.content_text or "",
            base_url=active.lm_studio_url,
            model=active.model,
            max_chars=active.max_input_chars,
            timeout=active.timeout_seconds,
        )
    except (SummaryFormatError, LMStudioError) as exc:
        set_status(
            connection,
            resource_id,
            ResourceStatus.ERROR,
            error_message=f"Riassunto non riuscito: {exc}",
        )
        raise

    resource.summary = result.summary
    resource.category = result.category
    resource.tags = result.tags
    resource.status = ResourceStatus.PROCESSED
    resource.processed_at = utc_now_iso()

    return update_resource(connection, resource)


# --- Esportazione ---------------------------------------------------------

_CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "url",
    "title",
    "domain",
    "description",
    "summary",
    "category",
    "tags",
    "folder_path",
    "published_at",
    "status",
    "error_message",
    "created_at",
    "updated_at",
    "processed_at",
)


def resources_to_csv(connection: sqlite3.Connection) -> str:
    """Restituisce l'intero archivio in formato CSV.

    Scelte deliberate:
    - separatore `;`: Excel italiano usa la virgola come separatore
      decimale, quindi il punto e virgola evita colonne incollate;
    - BOM iniziale: senza, Excel non riconosce l'UTF-8 e mostra `CittÃ `;
    - tag uniti con ` | ` invece del JSON grezzo: più leggibile;
    - stato in inglese (`pending`): è il valore del database, stabile per
      eventuali rielaborazioni o analisi.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(_CSV_COLUMNS)

    rows = connection.execute(
        "SELECT * FROM resources ORDER BY created_at ASC, id ASC"
    ).fetchall()

    for row in rows:
        resource = Resource.from_row(row)
        writer.writerow(
            [
                resource.id,
                resource.url,
                resource.title,
                resource.domain,
                resource.description or "",
                resource.summary or "",
                resource.category or "",
                " | ".join(resource.tags),
                resource.folder_path,
                resource.published_at or "",
                resource.status.value,
                resource.error_message or "",
                resource.created_at,
                resource.updated_at,
                resource.processed_at or "",
            ]
        )

    return "\ufeff" + buffer.getvalue()
