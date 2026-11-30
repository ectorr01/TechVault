"""Modelli dati condivisi da tutti i moduli.

`Resource` rappresenta una riga della tabella `resources`: una risorsa
salvata nell'archivio (un segnalibro arricchito). `ResourceStatus`
descrive il suo ciclo di vita:

    pending -> processing -> processed
                          \\-> error

Lo stato è importante perché l'elaborazione AI può fallire: in quel caso
la risorsa resta salvata (con `error_message`) e può essere rielaborata.

Convenzione sulle date: sono stringhe ISO 8601 in UTC
(`2026-11-27T14:30:00Z`). In questo formato l'ordine alfabetico coincide
con l'ordine cronologico, quindi SQLite può ordinarle direttamente.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Mapping


class ResourceStatus(StrEnum):
    """Stati possibili di una risorsa."""

    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    ERROR = "error"

    @property
    def label(self) -> str:
        """Etichetta in italiano, usata nell'interfaccia."""
        return _LABELS[self]


# Etichette separate dall'enum per non mescolare logica e presentazione.
_LABELS: dict[ResourceStatus, str] = {
    ResourceStatus.PENDING: "In attesa",
    ResourceStatus.PROCESSING: "In elaborazione",
    ResourceStatus.PROCESSED: "Elaborata",
    ResourceStatus.ERROR: "Errore",
}


def utc_now_iso() -> str:
    """Data e ora UTC nel formato usato dal database."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_tags_json(raw: str | None) -> list[str]:
    """Converte il contenuto di `tags_json` in una lista di stringhe.

    Un valore corrotto non deve rompere la lettura dell'archivio: in quel
    caso restituiamo una lista vuota invece di sollevare un'eccezione.
    """
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []

    if not isinstance(data, list):
        return []

    tags: list[str] = []
    for item in data:
        tag = str(item).strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


@dataclass(slots=True)
class Resource:
    """Una risorsa dell'archivio.

    `tags` è una lista Python; nel database viene salvata come testo JSON
    nella colonna `tags_json`. La conversione avviene solo in
    `to_row`/`from_row`, così il resto del codice lavora con tipi comodi.
    """

    # Campi obbligatori: senza URL non esiste una risorsa.
    url: str
    normalized_url: str

    # `id` è None finché la riga non è stata inserita nel database.
    id: int | None = None

    title: str = ""
    domain: str = ""
    description: str | None = None
    content_text: str | None = None
    summary: str | None = None
    category: str | None = None
    tags: list[str] = field(default_factory=list)
    folder_path: str = ""
    published_at: str | None = None
    status: ResourceStatus = ResourceStatus.PENDING
    error_message: str | None = None
    created_at: str = ""
    updated_at: str = ""
    processed_at: str | None = None

    @property
    def tags_json(self) -> str:
        """Rappresentazione JSON dei tag, come viene salvata su SQLite."""
        return json.dumps(self.tags, ensure_ascii=False)

    def to_row(self) -> dict[str, Any]:
        """Dizionario `colonna -> valore` per INSERT e UPDATE (senza `id`)."""
        return {
            "url": self.url,
            "normalized_url": self.normalized_url,
            "title": self.title,
            "domain": self.domain,
            "description": self.description,
            "content_text": self.content_text,
            "summary": self.summary,
            "category": self.category,
            "tags_json": self.tags_json,
            "folder_path": self.folder_path,
            "published_at": self.published_at,
            "status": self.status.value,
            "error_message": self.error_message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "processed_at": self.processed_at,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Resource:
        """Costruisce una `Resource` da una riga SQLite."""
        return cls(
            id=row["id"],
            url=row["url"],
            normalized_url=row["normalized_url"],
            title=row["title"],
            domain=row["domain"],
            description=row["description"],
            content_text=row["content_text"],
            summary=row["summary"],
            category=row["category"],
            tags=parse_tags_json(row["tags_json"]),
            folder_path=row["folder_path"],
            published_at=row["published_at"],
            status=ResourceStatus(row["status"]),
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            processed_at=row["processed_at"],
        )
