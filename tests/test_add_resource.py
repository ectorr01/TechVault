"""Test dell'inserimento manuale di un URL (FASE 4).

Verificano le tre strade possibili: URL valido, URL duplicato, URL non
valido. Nessun test scrive nel database reale.
"""

from __future__ import annotations

import pytest

from techvault import database, resource_service
from techvault.models import ResourceStatus
from techvault.resource_service import UrlCheckStatus
from techvault.security import UnsafeUrlError


@pytest.fixture()
def connection(tmp_path):
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


# --- add_resource ---------------------------------------------------------


def test_add_resource_saves_pending_resource(connection):
    saved = resource_service.add_resource(connection, "https://example.com/articolo")

    assert saved.id is not None
    assert saved.status is ResourceStatus.PENDING
    assert saved.title == "https://example.com/articolo"
    assert saved.domain == "example.com"
    assert saved.folder_path == ""
    assert saved.normalized_url == "https://example.com/articolo"


def test_add_resource_trims_input_and_keeps_given_title(connection):
    saved = resource_service.add_resource(
        connection,
        "  https://example.com/a  ",
        title="  Titolo manuale  ",
        folder_path="  Manuale  ",
    )

    assert saved.url == "https://example.com/a"
    assert saved.title == "Titolo manuale"
    assert saved.folder_path == "Manuale"


def test_add_resource_falls_back_to_url_for_blank_title(connection):
    saved = resource_service.add_resource(
        connection, "https://example.com/a", title="   "
    )

    assert saved.title == "https://example.com/a"


def test_add_resource_keeps_original_url_with_tracking(connection):
    saved = resource_service.add_resource(
        connection, "https://example.com/a?utm_source=news"
    )

    assert saved.url == "https://example.com/a?utm_source=news"
    assert saved.normalized_url == "https://example.com/a"


def test_add_resource_rejects_invalid_url(connection):
    with pytest.raises(UnsafeUrlError):
        resource_service.add_resource(connection, "ftp://example.com/file.zip")

    assert resource_service.count_resources(connection) == 0


def test_add_resource_rejects_duplicate(connection):
    resource_service.add_resource(connection, "https://example.com/a")

    with pytest.raises(resource_service.DuplicateResourceError):
        resource_service.add_resource(connection, "https://EXAMPLE.com/a/")

    assert resource_service.count_resources(connection) == 1


def test_add_resource_treats_http_and_https_as_distinct(connection):
    resource_service.add_resource(connection, "http://example.com/a")
    resource_service.add_resource(connection, "https://example.com/a")

    assert resource_service.count_resources(connection) == 2


# --- check_url ------------------------------------------------------------


def test_check_url_reports_valid_url(connection):
    check = resource_service.check_url(
        connection, "https://example.com/a?utm_source=x"
    )

    assert check.status is UrlCheckStatus.VALID
    assert check.is_valid is True
    assert check.normalized_url == "https://example.com/a"
    assert check.existing is None
    assert "pronto" in check.message


def test_check_url_reports_duplicate_with_existing_resource(connection):
    saved = resource_service.add_resource(
        connection, "https://example.com/a", title="Articolo"
    )

    check = resource_service.check_url(
        connection, "https://example.com/a/?utm_medium=email"
    )

    assert check.status is UrlCheckStatus.DUPLICATE
    assert check.is_valid is False
    assert check.existing is not None
    assert check.existing.id == saved.id
    assert "Articolo" in check.message


def test_check_url_reports_empty_and_invalid_input(connection):
    empty = resource_service.check_url(connection, "   ")
    invalid = resource_service.check_url(connection, "javascript:alert(1)")

    assert empty.status is UrlCheckStatus.INVALID
    assert empty.message == "Inserisci un indirizzo web."
    assert invalid.status is UrlCheckStatus.INVALID
    assert "http://" in invalid.message


def test_check_url_does_not_write_to_database(connection):
    resource_service.check_url(connection, "https://example.com/a")

    assert resource_service.count_resources(connection) == 0
