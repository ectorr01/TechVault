"""Test del parser dei preferiti e dell'importazione (FASE 3).

Usano un file HTML di esempio in `tests/fixtures/`: nessuna richiesta di
rete, nessun dato reale.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from techvault import database, resource_service
from techvault.bookmark_importer import (
    Bookmark,
    parse_bookmarks_file,
    parse_bookmarks_html,
)
from techvault.models import ResourceStatus

FIXTURE = Path(__file__).parent / "fixtures" / "bookmarks_chrome.html"


@pytest.fixture(scope="module")
def bookmarks():
    return parse_bookmarks_file(FIXTURE)


@pytest.fixture()
def connection(tmp_path):
    conn = database.connect(tmp_path / "techvault.db")
    yield conn
    conn.close()


# --- Parser ---------------------------------------------------------------


def test_parser_reads_all_anchors_with_href(bookmarks):
    # 6 link con href; quello senza href viene ignorato.
    assert len(bookmarks) == 6


def test_parser_decodes_html_entities(bookmarks):
    assert bookmarks[0].title == "Guida agli LLM & agenti"


def test_parser_rebuilds_nested_folder_path(bookmarks):
    assert bookmarks[0].folder_path == "Barra dei preferiti/AI"
    assert bookmarks[1].folder_path == "Barra dei preferiti/AI/Articoli"


def test_parser_uses_url_when_title_is_empty(bookmarks):
    senza_titolo = bookmarks[5]

    assert senza_titolo.url == "https://example.com/senza-titolo"
    assert senza_titolo.title == "https://example.com/senza-titolo"


def test_parser_handles_multiline_titles():
    html = (
        '<DL><DT><A HREF="https://example.com/x">  Titolo\n'
        "   con   spazi  </A></DL>"
    )

    result = parse_bookmarks_html(html)

    assert result[0].title == "Titolo con spazi"


def test_parser_ignores_anchor_without_href():
    html = '<DL><DT><A NAME="ancora">Testo</A></DL>'

    assert parse_bookmarks_html(html) == []


def test_parser_returns_empty_list_for_empty_input():
    assert parse_bookmarks_html("") == []


# --- Anteprima ------------------------------------------------------------


def test_preview_counts_new_duplicates_and_invalid(connection, bookmarks):
    preview = resource_service.preview_bookmarks(connection, FIXTURE.read_text("utf-8"))

    assert preview.total == 6
    assert len(preview.new) == 3
    assert len(preview.duplicates) == 1
    assert len(preview.invalid) == 2
    assert preview.duplicates[0].url == "https://example.com/articolo?id=1"
    assert {b.url for b in preview.invalid} == {
        "javascript:void(0)",
        "ftp://example.com/file.zip",
    }


def test_preview_does_not_write_to_database(connection):
    resource_service.preview_bookmarks(connection, FIXTURE.read_text("utf-8"))

    assert resource_service.count_resources(connection) == 0


def test_preview_marks_urls_already_in_archive(connection, bookmarks):
    resource_service.import_bookmarks(connection, bookmarks[:1])

    preview = resource_service.preview_bookmarks(connection, FIXTURE.read_text("utf-8"))

    assert len(preview.new) == 2
    assert len(preview.duplicates) == 2


# --- Importazione ---------------------------------------------------------


def test_import_inserts_only_new_bookmarks_with_pending_status(connection, bookmarks):
    preview = resource_service.preview_bookmarks(connection, FIXTURE.read_text("utf-8"))

    result = resource_service.import_bookmarks(connection, preview.new)

    assert result.imported == 3
    assert result.skipped_duplicates == 0
    assert resource_service.count_resources(connection) == 3

    saved = resource_service.get_by_normalized_url(
        connection, "https://example.com/llm-guide"
    )
    assert saved is not None
    assert saved.status is ResourceStatus.PENDING
    assert saved.folder_path == "Barra dei preferiti/AI"
    assert saved.domain == "example.com"
    assert saved.title == "Guida agli LLM & agenti"
    assert saved.summary is None
    assert saved.content_text is None


def test_import_keeps_original_url_and_strips_tracking_for_comparison(connection, bookmarks):
    preview = resource_service.preview_bookmarks(connection, FIXTURE.read_text("utf-8"))

    resource_service.import_bookmarks(connection, preview.new)

    saved = resource_service.get_by_normalized_url(
        connection, "https://example.com/articolo?id=1"
    )
    assert saved is not None
    assert saved.url == "https://example.com/articolo?id=1&utm_source=newsletter"
    assert saved.folder_path == "Barra dei preferiti/AI/Articoli"


def test_second_import_skips_everything(connection):
    html = FIXTURE.read_text("utf-8")
    first = resource_service.preview_bookmarks(connection, html)
    resource_service.import_bookmarks(connection, first.new)

    second = resource_service.preview_bookmarks(connection, html)
    result = resource_service.import_bookmarks(connection, second.new)

    assert second.new == []
    assert result.imported == 0
    assert resource_service.count_resources(connection) == 3


def test_import_skips_invalid_urls(connection):
    result = resource_service.import_bookmarks(
        connection,
        [Bookmark(title="FTP", url="ftp://example.com/f.zip", folder_path="")],
    )

    assert result.imported == 0
    assert resource_service.count_resources(connection) == 0


def test_import_reports_duplicates_found_during_insert(connection):
    bookmark = Bookmark(
        title="Articolo", url="https://example.com/a", folder_path="AI"
    )
    resource_service.import_bookmarks(connection, [bookmark])

    result = resource_service.import_bookmarks(connection, [bookmark])

    assert result.imported == 0
    assert result.skipped_duplicates == 1
    assert resource_service.count_resources(connection) == 1
