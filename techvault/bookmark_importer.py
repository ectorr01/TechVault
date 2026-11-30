"""Importazione dei preferiti esportati da Chrome o Microsoft Edge.

Chrome ed Edge esportano un file HTML con una struttura precisa:

    <DL><p>
        <DT><H3>Cartella</H3>
        <DL><p>
            <DT><A HREF="https://...">Titolo</A>
        </DL><p>
    </DL><p>

I tag `<DL>` annidati rappresentano le cartelle: per ricostruire
`folder_path` (es. "AI/LLM/Articoli") bisogna tenere traccia dello stack
delle cartelle mentre si scorre il documento.

Perché `html.parser` della standard library: il formato è semplice e
regolare, non serve un parser tollerante come BeautifulSoup. In più è
event-driven: ogni tag arriva come chiamata a un metodo, e lo stack di
cartelle diventa naturale da gestire.

L'importazione è in due passaggi:
1. `parse_bookmarks_html` legge il file e restituisce un elenco di
   segnalibri con la loro cartella di origine;
2. `resource_service` confronta gli URL con il database e importa solo
   le novità (lo stato iniziale è sempre "pending": nessuna chiamata AI
   durante l'importazione).
"""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path


@dataclass(slots=True)
class Bookmark:
    """Un collegamento letto dal file HTML dei preferiti."""

    title: str
    url: str
    folder_path: str


class _BookmarkParser(HTMLParser):
    """Parser event-driven del formato HTML dei preferiti.

    Stato interno:
    - `_folders`: nomi delle cartelle attualmente aperte;
    - `_levels`: per ogni `<DL>` aperto, True se corrisponde a una
      cartella con nome, False se è il contenitore radice;
    - `_pending_folder`: nome dell'ultimo `<H3>` incontrato, che diventa
      una cartella quando si apre il `<DL>` successivo;
    - `_buffer`: testo accumulato per il titolo del link o della cartella.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bookmarks: list[Bookmark] = []
        self._folders: list[str] = []
        self._levels: list[bool] = []
        self._pending_folder: str | None = None
        self._in_h3 = False
        self._href: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()

        if tag == "h3":
            self._in_h3 = True
            self._buffer = []
        elif tag == "a":
            attributes = dict(attrs)
            self._href = attributes.get("href")
            self._buffer = []
        elif tag == "dl":
            if self._pending_folder is not None:
                self._folders.append(self._pending_folder)
                self._pending_folder = None
                self._levels.append(True)
            else:
                # Contenitore radice (o `<DL>` senza titolo): non è una
                # cartella, ma va comunque ricordato per il `</DL>`.
                self._levels.append(False)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()

        if tag == "h3":
            self._in_h3 = False
            self._pending_folder = _clean_text("".join(self._buffer))
            self._buffer = []
        elif tag == "a":
            if self._href is not None:
                title = _clean_text("".join(self._buffer)) or self._href
                self.bookmarks.append(
                    Bookmark(
                        title=title,
                        url=self._href.strip(),
                        folder_path="/".join(self._folders),
                    )
                )
            self._href = None
            self._buffer = []
        elif tag == "dl":
            if self._levels:
                was_folder = self._levels.pop()
                if was_folder and self._folders:
                    self._folders.pop()

    def handle_data(self, data: str) -> None:
        # Il testo interessa solo dentro <H3> o <A>: il resto (date,
        # descrizioni <DD>, intestazioni) viene ignorato.
        if self._in_h3 or self._href is not None:
            self._buffer.append(data)


def _clean_text(value: str) -> str:
    """Compatta gli spazi e rimuove quelli ai bordi."""
    return " ".join(value.split())


def parse_bookmarks_html(html: str) -> list[Bookmark]:
    """Estrae i segnalibri e le cartelle da un export HTML.

    I link privi di `href` vengono ignorati. Se il titolo è vuoto si usa
    l'URL, così l'archivio non mostra schede senza intestazione.
    """
    parser = _BookmarkParser()
    parser.feed(html)
    parser.close()
    return parser.bookmarks


def parse_bookmarks_file(path: str | Path) -> list[Bookmark]:
    """Legge un file di preferiti (UTF-8, con o senza BOM) e lo analizza."""
    # utf-8-sig elimina l'eventuale BOM iniziale che alcuni editor
    # aggiungono; se il BOM non c'è si comporta come utf-8.
    html = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    return parse_bookmarks_html(html)
