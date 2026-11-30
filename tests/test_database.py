"""Test del database e delle operazioni sulle risorse (FASE 2).

Ogni test usa un database temporaneo: `data/techvault.db` non viene mai
toccato.
"""

from __future__ import annotations

import sqlite3

import pytest

from techvault import database, resource_service
from techvault.models import Resource, ResourceStatus

EXPECTED_COLUMNS = {
    "id",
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
    "created_at",
    "updated_at",
    "processed_at",
}


@pytest.fixture()
def connection(tmp_path):
    """Connessione a un database nuovo, chiusa a fine test."""
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


def make_resource(**overrides) -> Resource:
    """Risorsa valida minima, personalizzabile campo per campo."""
    data = {
        "url": "https://example.com/articolo",
        "normalized_url": "https://example.com/articolo",
        "title": "Un articolo",
        "domain": "example.com",
    }
    data.update(overrides)
    return Resource(**data)


# --- Schema ---------------------------------------------------------------


def test_connect_creates_database_with_expected_schema(tmp_path):
    db_path = tmp_path / "techvault.db"

    connection = database.connect(db_path)

    try:
        assert db_path.exists()
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(resources)")
        }
        assert columns == EXPECTED_COLUMNS
        assert database.get_schema_version(connection) == database.SCHEMA_VERSION
    finally:
        connection.close()


def test_connect_creates_missing_parent_directory(tmp_path):
    db_path = tmp_path / "cartella" / "nuova" / "techvault.db"

    connection = database.connect(db_path)
    connection.close()

    assert db_path.exists()


def test_init_db_is_idempotent(connection):
    database.init_db(connection)
    database.init_db(connection)

    assert resource_service.count_resources(connection) == 0


def test_status_check_constraint_rejects_unknown_values(connection):
    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(
                "INSERT INTO resources (url, normalized_url, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    "https://example.com/x",
                    "https://example.com/x",
                    "stato_inventato",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:00:00Z",
                ),
            )


# --- Inserimento e lettura ------------------------------------------------


def test_insert_and_get_roundtrip(connection):
    resource = make_resource(
        description="Descrizione",
        content_text="Testo completo dell'articolo",
        summary="Riassunto",
        category="Intelligenza artificiale e LLM",
        tags=["LLM", "Automazione", "Città"],
        folder_path="AI/LLM",
        published_at="2026-10-01",
    )

    saved = resource_service.insert_resource(connection, resource)

    assert saved.id is not None
    assert saved.created_at.endswith("Z")
    assert saved.updated_at == saved.created_at
    assert saved.status is ResourceStatus.PENDING

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.title == "Un articolo"
    assert loaded.tags == ["LLM", "Automazione", "Città"]
    assert loaded.folder_path == "AI/LLM"
    assert loaded.description == "Descrizione"
    assert loaded.content_text == "Testo completo dell'articolo"
    assert loaded.status is ResourceStatus.PENDING


def test_insert_keeps_original_and_normalized_url(connection):
    resource = make_resource(
        url="https://Example.com/Articolo?utm_source=newsletter",
        normalized_url="https://example.com/Articolo",
    )

    saved = resource_service.insert_resource(connection, resource)
    loaded = resource_service.get_by_normalized_url(
        connection, "https://example.com/Articolo"
    )

    assert saved.url == "https://Example.com/Articolo?utm_source=newsletter"
    assert loaded is not None
    assert loaded.id == saved.id


def test_insert_duplicate_raises_and_does_not_create_rows(connection):
    resource_service.insert_resource(connection, make_resource())

    with pytest.raises(resource_service.DuplicateResourceError):
        resource_service.insert_resource(connection, make_resource(title="Copia"))

    assert resource_service.count_resources(connection) == 1


def test_connection_still_usable_after_failed_insert(connection):
    resource_service.insert_resource(connection, make_resource())

    with pytest.raises(resource_service.DuplicateResourceError):
        resource_service.insert_resource(connection, make_resource())

    other = resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/altro",
            normalized_url="https://example.com/altro",
        ),
    )
    assert other.id is not None


def test_get_missing_resource_returns_none(connection):
    assert resource_service.get_resource(connection, 999) is None
    assert resource_service.get_by_normalized_url(connection, "https://nope/") is None


# --- Aggiornamento --------------------------------------------------------


def test_update_resource_changes_fields_and_timestamp(connection):
    saved = resource_service.insert_resource(
        connection,
        make_resource(created_at="2000-01-01T00:00:00Z"),
    )

    saved.summary = "Nuovo riassunto"
    saved.tags = ["Python", "Tutorial"]
    saved.category = "Programmazione e guide"
    saved.status = ResourceStatus.PROCESSED
    updated = resource_service.update_resource(connection, saved)

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.summary == "Nuovo riassunto"
    assert loaded.tags == ["Python", "Tutorial"]
    assert loaded.category == "Programmazione e guide"
    assert loaded.status is ResourceStatus.PROCESSED
    assert loaded.created_at == "2000-01-01T00:00:00Z"
    assert updated.updated_at != "2000-01-01T00:00:00Z"


def test_update_missing_resource_raises(connection):
    ghost = make_resource(id=4242)

    with pytest.raises(resource_service.ResourceNotFoundError):
        resource_service.update_resource(connection, ghost)


def test_update_to_duplicate_url_raises(connection):
    first = resource_service.insert_resource(connection, make_resource())
    second = resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/secondo",
            normalized_url="https://example.com/secondo",
        ),
    )

    second.normalized_url = first.normalized_url

    with pytest.raises(resource_service.DuplicateResourceError):
        resource_service.update_resource(connection, second)


def test_set_status_processed_sets_processed_at(connection):
    saved = resource_service.insert_resource(connection, make_resource())

    resource_service.set_status(
        connection, saved.id, ResourceStatus.PROCESSED, error_message=None
    )

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded is not None
    assert loaded.status is ResourceStatus.PROCESSED
    assert loaded.processed_at is not None


def test_set_status_error_keeps_previous_processed_at(connection):
    saved = resource_service.insert_resource(connection, make_resource())
    resource_service.set_status(connection, saved.id, ResourceStatus.PROCESSED)
    processed_at = resource_service.get_resource(connection, saved.id).processed_at

    resource_service.set_status(
        connection, saved.id, ResourceStatus.ERROR, error_message="Timeout"
    )

    loaded = resource_service.get_resource(connection, saved.id)
    assert loaded.status is ResourceStatus.ERROR
    assert loaded.error_message == "Timeout"
    assert loaded.processed_at == processed_at


def test_set_status_missing_resource_raises(connection):
    with pytest.raises(resource_service.ResourceNotFoundError):
        resource_service.set_status(connection, 999, ResourceStatus.ERROR)


# --- Elenchi, filtri e conteggi -------------------------------------------


def test_list_resources_orders_newest_first(connection):
    for index, created_at in enumerate(
        ["2026-01-01T00:00:00Z", "2026-03-01T00:00:00Z", "2026-02-01T00:00:00Z"]
    ):
        resource_service.insert_resource(
            connection,
            make_resource(
                url=f"https://example.com/{index}",
                normalized_url=f"https://example.com/{index}",
                created_at=created_at,
            ),
        )

    titles = [r.normalized_url for r in resource_service.list_resources(connection)]

    assert titles == [
        "https://example.com/1",
        "https://example.com/2",
        "https://example.com/0",
    ]


def test_list_resources_applies_filters(connection):
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://ai.example.com/1",
            normalized_url="https://ai.example.com/1",
            domain="ai.example.com",
            category="Intelligenza artificiale e LLM",
            folder_path="AI",
            status=ResourceStatus.PENDING,
        ),
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://dev.example.com/2",
            normalized_url="https://dev.example.com/2",
            domain="dev.example.com",
            category="Programmazione e guide",
            folder_path="Dev",
            status=ResourceStatus.PROCESSED,
        ),
    )

    assert len(resource_service.list_resources(connection, domain="ai.example.com")) == 1
    assert (
        len(
            resource_service.list_resources(
                connection, category="Programmazione e guide"
            )
        )
        == 1
    )
    assert len(resource_service.list_resources(connection, folder_path="AI")) == 1
    assert (
        len(
            resource_service.list_resources(
                connection, status=ResourceStatus.PENDING
            )
        )
        == 1
    )
    assert (
        len(
            resource_service.list_resources(
                connection, status=ResourceStatus.PENDING, domain="dev.example.com"
            )
        )
        == 0
    )


def test_list_resources_respects_limit_and_offset(connection):
    for index in range(3):
        resource_service.insert_resource(
            connection,
            make_resource(
                url=f"https://example.com/{index}",
                normalized_url=f"https://example.com/{index}",
            ),
        )

    page = resource_service.list_resources(connection, limit=1, offset=1)

    assert len(page) == 1


def test_count_by_status_includes_empty_states(connection):
    first = resource_service.insert_resource(connection, make_resource())
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2",
            normalized_url="https://example.com/2",
        ),
    )
    resource_service.set_status(connection, first.id, ResourceStatus.PROCESSED)

    counts = resource_service.count_by_status(connection)

    assert counts[ResourceStatus.PROCESSED] == 1
    assert counts[ResourceStatus.PENDING] == 1
    assert counts[ResourceStatus.ERROR] == 0
    assert resource_service.count_resources(connection) == 2


# --- Cancellazione --------------------------------------------------------


def test_delete_resource(connection):
    saved = resource_service.insert_resource(connection, make_resource())

    assert resource_service.delete_resource(connection, saved.id) is True
    assert resource_service.delete_resource(connection, saved.id) is False
    assert resource_service.count_resources(connection) == 0
