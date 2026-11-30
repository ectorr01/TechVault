"""Test dei modelli dati (FASE 2).

Verificano la conversione tra `Resource` e le righe SQLite, in
particolare la gestione dei tag in JSON.
"""

from __future__ import annotations

import json

from techvault.models import Resource, ResourceStatus, parse_tags_json, utc_now_iso


def test_parse_tags_json_handles_missing_and_invalid_values():
    assert parse_tags_json(None) == []
    assert parse_tags_json("") == []
    assert parse_tags_json("non è json") == []
    assert parse_tags_json('{"non": "una lista"}') == []


def test_parse_tags_json_cleans_list():
    raw = json.dumps(["LLM", " LLM ", "", "Automazione"])

    assert parse_tags_json(raw) == ["LLM", "Automazione"]


def test_tags_json_preserves_unicode():
    resource = Resource(
        url="https://example.com",
        normalized_url="https://example.com",
        tags=["Città", "Intelligenza artificiale"],
    )

    assert "Città" in resource.tags_json  # niente escape \uXXXX


def test_to_row_and_from_row_roundtrip():
    resource = Resource(
        id=7,
        url="https://example.com/a",
        normalized_url="https://example.com/a",
        title="Titolo",
        domain="example.com",
        description=None,
        content_text="Testo",
        summary="Riassunto",
        category="Altro",
        tags=["uno", "due"],
        folder_path="Cartella/Sotto",
        published_at="2026-05-01",
        status=ResourceStatus.ERROR,
        error_message="Timeout",
        created_at="2026-05-02T10:00:00Z",
        updated_at="2026-05-02T11:00:00Z",
        processed_at=None,
    )

    row = resource.to_row()
    restored = Resource.from_row({"id": resource.id, **row})

    assert restored == resource
    assert row["status"] == "error"
    assert row["tags_json"] == '["uno", "due"]'


def test_status_labels_are_italian():
    assert ResourceStatus.PENDING.label == "In attesa"
    assert ResourceStatus.PROCESSED.label == "Elaborata"


def test_utc_now_iso_format():
    value = utc_now_iso()

    assert value.endswith("Z")
    assert len(value) == 20
