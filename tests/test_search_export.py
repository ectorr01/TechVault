"""Test di ricerca, esportazione CSV e backup (FASE 8)."""

from __future__ import annotations

import csv
import io
import sqlite3

import pytest

from techvault import database, resource_service
from techvault.models import Resource, ResourceStatus

CSV_HEADER = [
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
]


@pytest.fixture()
def connection(tmp_path):
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


def make_resource(**overrides) -> Resource:
    data = {
        "url": "https://example.com/a",
        "normalized_url": "https://example.com/a",
        "title": "Titolo",
        "domain": "example.com",
    }
    data.update(overrides)
    return Resource(**data)


@pytest.fixture()
def archive(connection):
    """Quattro risorse, ognuna con il termine di ricerca in un campo diverso."""
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/1",
            normalized_url="https://example.com/1",
            title="Guida a Qwen 3.5",
            category="Intelligenza artificiale e LLM",
            tags=["LLM"],
        ),
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2",
            normalized_url="https://example.com/2",
            title="Altro articolo",
            description="Approfondimento sui transformers",
            category="Nuove tecnologie e scienza",
        ),
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/3",
            normalized_url="https://example.com/3",
            title="Terzo",
            summary="Un riassunto sul caching delle risposte",
            category="Altro",
        ),
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/4",
            normalized_url="https://example.com/4",
            title="Quarto",
            category="Programmazione e guide",
            tags=["Rust", "Sicurezza"],
        ),
    )
    return connection


# --- Ricerca --------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected_title"),
    [
        ("qwen", "Guida a Qwen 3.5"),
        ("QWEN", "Guida a Qwen 3.5"),
        ("transformers", "Altro articolo"),
        ("caching", "Terzo"),
        ("programmazione", "Quarto"),
        ("rust", "Quarto"),
        ("Sicurezza", "Quarto"),
    ],
)
def test_search_uses_all_text_fields(archive, query, expected_title):
    results = resource_service.list_resources(archive, search=query)

    assert [resource.title for resource in results] == [expected_title]


def test_empty_search_returns_everything(archive):
    results = resource_service.list_resources(archive, search="   ")

    assert len(results) == 4


def test_search_treats_percent_as_literal(connection):
    resource_service.insert_resource(
        connection, make_resource(title="Sconto del 100% oggi")
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2",
            normalized_url="https://example.com/2",
            title="Nessuna percentuale",
        ),
    )

    results = resource_service.list_resources(connection, search="100%")

    assert [resource.title for resource in results] == ["Sconto del 100% oggi"]


def test_search_treats_underscore_as_literal(connection):
    resource_service.insert_resource(
        connection, make_resource(title="file_name con underscore")
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2",
            normalized_url="https://example.com/2",
            title="fileXname senza underscore",
        ),
    )

    results = resource_service.list_resources(connection, search="_")

    assert [resource.title for resource in results] == ["file_name con underscore"]


def test_search_combines_with_filters(archive):
    # "Quarto" è l'unica risorsa con categoria "Programmazione e guide".
    processed = resource_service.list_resources(archive, search="programmazione")[0]
    resource_service.set_status(archive, processed.id, ResourceStatus.PROCESSED)

    pending = resource_service.list_resources(
        archive, search="programmazione", status=ResourceStatus.PENDING
    )
    done = resource_service.list_resources(
        archive, search="programmazione", status=ResourceStatus.PROCESSED
    )

    assert pending == []
    assert [resource.title for resource in done] == ["Quarto"]


def test_search_does_not_match_outside_indexed_fields(connection):
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/segreto-nel-testo",
            normalized_url="https://example.com/segreto-nel-testo",
            title="Titolo pulito",
            content_text="parola nascosta solo nel contenuto",
        ),
    )

    results = resource_service.list_resources(connection, search="nascosta")

    assert results == []


# --- Esportazione CSV -----------------------------------------------------


def test_csv_contains_header_bom_and_all_rows(connection):
    resource_service.insert_resource(
        connection,
        make_resource(
            title="Prima",
            summary="Riassunto con ; punto e virgola",
            category="Altro",
            tags=["uno", "due"],
            folder_path="AI/LLM",
        ),
    )
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2",
            normalized_url="https://example.com/2",
            title="Seconda",
        ),
    )

    text = resource_service.resources_to_csv(connection)

    assert text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
    assert rows[0] == CSV_HEADER
    assert len(rows) == 3

    first = dict(zip(rows[0], rows[1]))
    assert first["title"] == "Prima"
    assert first["summary"] == "Riassunto con ; punto e virgola"
    assert first["tags"] == "uno | due"
    assert first["folder_path"] == "AI/LLM"
    assert first["status"] == "pending"
    assert first["id"] == "1"


def test_csv_keeps_newlines_inside_quoted_fields(connection):
    resource_service.insert_resource(
        connection,
        make_resource(summary="Prima riga\nSeconda riga"),
    )

    text = resource_service.resources_to_csv(connection)
    rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))

    assert rows[1][CSV_HEADER.index("summary")] == "Prima riga\nSeconda riga"
    assert all(len(row) == len(CSV_HEADER) for row in rows)


def test_csv_of_empty_archive_has_only_header(connection):
    rows = list(
        csv.reader(
            io.StringIO(resource_service.resources_to_csv(connection)[1:]),
            delimiter=";",
        )
    )

    assert rows == [CSV_HEADER]


# --- Backup ---------------------------------------------------------------


def test_backup_copies_every_row(connection, tmp_path):
    resource_service.insert_resource(connection, make_resource())
    resource_service.insert_resource(
        connection,
        make_resource(
            url="https://example.com/2", normalized_url="https://example.com/2"
        ),
    )
    target = tmp_path / "copia.db"

    result = database.backup_database(connection, target)

    assert result == target
    assert target.exists()

    copy = sqlite3.connect(target)
    try:
        assert copy.execute("SELECT COUNT(*) FROM resources").fetchone()[0] == 2
    finally:
        copy.close()


def test_backup_default_destination_is_data_backups(connection, tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATA_DIR", tmp_path / "data")

    path = database.backup_database(connection)

    assert path.parent == tmp_path / "data" / "backups"
    assert path.name.startswith("techvault-")
    assert path.suffix == ".db"


def test_backup_never_overwrites_an_existing_file(connection, tmp_path):
    target = tmp_path / "copia.db"

    first = database.backup_database(connection, target)
    second = database.backup_database(connection, target)

    assert first == target
    assert second == tmp_path / "copia-2.db"
    assert second.exists()


def test_backup_is_valid_with_wal_enabled(connection, tmp_path):
    resource_service.insert_resource(connection, make_resource())
    target = tmp_path / "wal.db"

    database.backup_database(connection, target)

    copy = sqlite3.connect(target)
    try:
        integrity = copy.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity == "ok"
    finally:
        copy.close()
